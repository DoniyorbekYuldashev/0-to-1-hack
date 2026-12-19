"""The "sms" channel of docs/outreach-contract.md."""

from __future__ import annotations

import contextlib
import logging
import math
import threading
from collections.abc import Callable
from datetime import datetime, timedelta

from .config import Settings
from .contacts import FakeResolver, HttpResolver, Resolver
from .messages import TASHKENT, parse_time
from .phone import looks_like_phone, mask_phone, normalize_phone, scrub
from .providers import FakeProvider, Provider, make_provider, parse_callback
from .segments import count_segments, normalize
from .store import Row, Store

log = logging.getLogger("outreach_sms")

# A status only moves up this ladder, so late or repeated callbacks cannot undo anything.
_RANK = {"queued": 0, "sent": 1, "failed": 2, "delivered": 3}
# Statuses that count towards the frequency cap.
_CONTACTED = ("sent", "delivered")
_PLANNED = ("queued", "sent", "delivered")


class Channel:
    name = "sms"

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        store: Store | None = None,
        provider: Provider | None = None,
        resolver: Resolver | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings or Settings.from_env()
        self.store = store or Store(self.settings.db_path)
        self._base_clock = clock or (lambda: datetime.now(TASHKENT))
        # Contract v1.2: a dry-run request may carry simulate.now, the clock for that request only.
        self._sim = threading.local()
        self.clock = self._clock
        self._provider = provider
        self._resolver = resolver
        # Dry-run never touches the real provider or real contacts.
        self.dry_provider = FakeProvider()
        self.dry_resolver = FakeResolver()
        self._lock = threading.RLock()
        self._recover()

    # ---- contract -------------------------------------------------------

    def estimate_cost(self, req: dict) -> int:
        return self.estimate(req)["cost_uzs"]

    def estimate(self, req: dict) -> dict:
        """estimate_cost plus the numbers behind it."""
        text = self._text(req)
        info = count_segments(text)
        price = self.settings.price_uzs_per_segment
        control = req.get("variant") == "control"
        return {
            "cost_uzs": 0 if control else info.segments * price,
            "segments": info.segments,
            "encoding": info.encoding,
            "chars": info.chars,
            "non_gsm7": info.non_gsm7,
            "price_uzs_per_segment": price,
            "message": text,
        }

    def check(self, req: dict, now: datetime | None = None) -> dict:
        with self._simulated_clock(req):
            reason, _ = self._evaluate(req, parse_time(now or self.clock()), self._is_dry_run(req))
        return {"allowed": reason is None, "reason": reason}

    def send(self, req: dict) -> dict:
        with self._simulated_clock(req):
            return self._send(req)

    # ---- simulated clock (dry-run only) ------------------------------------

    def _clock(self) -> datetime:
        return getattr(self._sim, "now", None) or self._base_clock()

    @contextlib.contextmanager
    def _simulated_clock(self, req: dict):
        """simulate.now (contract v1.2) is honored only for dry runs: Refill can run a simulated campaign at any
        hour while every rule (quiet hours, caps, expiry) is still applied, on the simulated clock."""
        sim = req.get("simulate") if isinstance(req, dict) else None
        moment = None
        if isinstance(sim, dict) and sim.get("now") and self._is_dry_run(req):
            try:
                moment = parse_time(sim["now"])
            except (TypeError, ValueError):
                moment = None
        previous = getattr(self._sim, "now", None)
        self._sim.now = moment or previous
        try:
            yield
        finally:
            self._sim.now = previous

    def _send(self, req: dict) -> dict:
        request_id = str(req.get("request_id") or "")
        dry_run = self._is_dry_run(req)
        now = parse_time(self.clock())
        with self._lock:
            row = self.store.get(request_id) if request_id else None
            # Same id again: return what happened. Blocked sent nothing, so it is re-evaluated,
            # and a dry run does not use up the id for a later live send.
            if row and row.status != "blocked" and (dry_run or not row.dry_run):
                return row.result
            reason, slot = self._evaluate(req, now, dry_run)
            if reason:
                result = self._result(request_id, "blocked", dry_run, reason=reason)
                self._event(result, "blocked", reason, now)
                if request_id and reason != "invalid_request":
                    self.store.save(
                        result,
                        restaurant_id=str(req["restaurant_id"]),
                        guest_ref=str(req["guest_ref"]),
                        slot_at=now.timestamp(),
                    )
                return result
            result = self._result(request_id, "queued", dry_run)
            self._event(result, "queued", f"send at {slot.isoformat()}", now)
            payload = {key: req.get(key) for key in ("message", "language", "offer")}
            self.store.save(
                result,
                restaurant_id=str(req["restaurant_id"]),
                guest_ref=str(req["guest_ref"]),
                slot_at=slot.timestamp(),
                request=payload,
            )
        if slot <= now:
            return self._dispatch(request_id)
        return result

    def status(self, request_id: str) -> dict:
        row = self.store.get(request_id)
        if row:
            return row.result
        return self._result(request_id, "failed", True, reason="unknown_request")

    # ---- queue, events, opt-out ------------------------------------------

    def run_due(self) -> list[dict]:
        """Send queued messages whose time has come. The service calls this periodically."""
        now = parse_time(self.clock())
        return [self._dispatch(request_id) for request_id in self.store.due(now.timestamp())]

    def opt_out(self, guest_ref: str, restaurant_id: str | None = None) -> int:
        """Never contact this guest by SMS again. Returns how many queued messages were cancelled."""
        now = parse_time(self.clock())
        with self._lock:
            self.store.opt_out(guest_ref, restaurant_id, now.isoformat())
            cancelled = 0
            for row in self.store.queued_for_guest(guest_ref):
                self._finish(row, "blocked", "opted_out", now)
                cancelled += 1
        return cancelled

    def handle_event(self, payload: dict) -> dict:
        """Body of POST /events: an opt-out or a provider delivery callback."""
        if payload.get("event") == "opt_out":
            row = self.store.get(str(payload.get("request_id") or ""))
            guest_ref = payload.get("guest_ref") or (row.guest_ref if row else None)
            if not guest_ref or looks_like_phone(str(guest_ref)):
                return {"ok": False, "error": "guest_ref or a known request_id is required"}
            restaurant_id = payload.get("restaurant_id") or (row.restaurant_id if row else None)
            return {"ok": True, "cancelled": self.opt_out(str(guest_ref), restaurant_id)}
        updated = unknown = 0
        now = parse_time(self.clock())
        for report in parse_callback(payload):
            with self._lock:
                row = self.store.find_by_ref(report.provider_ref)
                if not row or row.dry_run:
                    unknown += 1
                    continue
                result = row.result
                if _RANK.get(report.status, 0) > _RANK.get(result["status"], 0):
                    result["status"] = report.status
                    result["reason"] = "delivery_failed" if report.status == "failed" else None
                if report.segments:
                    result["cost_uzs"] = report.segments * self.settings.price_uzs_per_segment
                self._event(result, report.status, scrub(report.detail), now)
                self.store.save(
                    result, restaurant_id=row.restaurant_id, guest_ref=row.guest_ref, slot_at=row.slot_at
                )
                updated += 1
        return {"ok": True, "updated": updated, "unknown": unknown}

    # ---- internals ---------------------------------------------------------

    def _is_dry_run(self, req: dict) -> bool:
        return self.settings.dry_run or req.get("dry_run", True) is not False

    def _text(self, req: dict) -> str:
        message = req.get("message")
        return normalize(message.strip(), req.get("language")) if isinstance(message, str) else ""

    def _in_window(self, moment: datetime) -> bool:
        return self.settings.window_start <= moment.time() < self.settings.window_end

    def _next_window_start(self, moment: datetime) -> datetime:
        start = datetime.combine(moment.date(), self.settings.window_start, tzinfo=TASHKENT)
        return start if moment < start else start + timedelta(days=1)

    def _window_seconds_left(self, moment: datetime) -> int:
        end = datetime.combine(moment.date(), self.settings.window_end, tzinfo=TASHKENT)
        return max(60, math.floor((end - moment).total_seconds()))

    @staticmethod
    def _offer_expired(offer: object, at: datetime) -> bool:
        if not isinstance(offer, dict):
            return False
        valid_to = parse_time(offer.get("valid_to"))
        return valid_to is not None and valid_to <= at

    def _over_cap(self, restaurant_id: str, guest_ref: str, at: float, **filters) -> bool:
        span = self.settings.frequency_days * 86400
        count = self.store.count_contacts(
            restaurant_id, guest_ref, since=at - span, until=at + span, **filters
        )
        return count >= self.settings.frequency_cap

    def _evaluate(self, req: dict, now: datetime, dry_run: bool) -> tuple[str | None, datetime | None]:
        """(block reason, None) or (None, moment the message should go out)."""
        if req.get("variant") == "control":
            return "control_group" if self._has_ids(req) else "invalid_request", None
        if not self._has_ids(req) or req.get("channel", "sms") != "sms" or not self._text(req):
            return "invalid_request", None
        try:
            send_at = parse_time(req.get("send_at")) or now
            expired_at_send = self._offer_expired(req.get("offer"), max(send_at, now))
        except (TypeError, ValueError):
            return "invalid_request", None
        consent = req.get("consent")
        if not isinstance(consent, dict) or consent.get("sms") is not True:
            return "no_consent", None
        guest_ref = str(req["guest_ref"])
        if self.store.is_opted_out(guest_ref):
            return "opted_out", None
        if not self._in_window(send_at):
            return "quiet_hours", None
        slot = max(send_at, now)
        if not self._in_window(slot):
            if self.settings.late_policy == "drop":
                return "quiet_hours", None
            slot = self._next_window_start(slot)
            expired_at_send = self._offer_expired(req.get("offer"), slot)
        if expired_at_send:
            return "offer_expired", None
        if self._over_cap(
            str(req["restaurant_id"]),
            guest_ref,
            slot.timestamp(),
            exclude=str(req["request_id"]),
            include_dry_run=dry_run,
            statuses=_PLANNED,
        ):
            return "frequency_cap", None
        return None, slot

    @staticmethod
    def _has_ids(req: dict) -> bool:
        ids = [str(req.get(key) or "") for key in ("request_id", "restaurant_id", "guest_ref")]
        # A phone number used as guest_ref would end up in the database and logs.
        return all(ids) and not looks_like_phone(ids[2])

    def _dispatch(self, request_id: str) -> dict:
        with self._lock:
            if not self.store.claim(request_id):
                return self.status(request_id)
            row = self.store.get(request_id)
            stopped = self._recheck(row)
            if stopped:
                return stopped
        return self._deliver(row)

    def _recheck(self, row: Row) -> dict | None:
        """Time has passed since queuing: apply the rules again. None means send now."""
        now = parse_time(self.clock())
        offer = row.request.get("offer")
        if self.store.is_opted_out(row.guest_ref):
            return self._finish(row, "blocked", "opted_out", now)
        if not self._in_window(now):
            next_start = self._next_window_start(now)
            if self.settings.late_policy == "drop":
                return self._finish(row, "blocked", "quiet_hours", now)
            if self._offer_expired(offer, next_start):
                return self._finish(row, "blocked", "offer_expired", now)
            self._event(row.result, "queued", f"too late today, send at {next_start.isoformat()}", now)
            self.store.save(
                row.result,
                restaurant_id=row.restaurant_id,
                guest_ref=row.guest_ref,
                slot_at=next_start.timestamp(),
                request=row.request,
            )
            return row.result
        if self._offer_expired(offer, now):
            return self._finish(row, "blocked", "offer_expired", now)
        if self._over_cap(
            row.restaurant_id,
            row.guest_ref,
            now.timestamp(),
            exclude=row.request_id,
            include_dry_run=row.dry_run,
            statuses=_CONTACTED,
        ):
            return self._finish(row, "blocked", "frequency_cap", now)
        return None

    def _deliver(self, row: Row) -> dict:
        text = self._text(row.request)
        cost = count_segments(text).segments * self.settings.price_uzs_per_segment
        # The master switch also covers messages queued while live sending was on.
        dry_run = row.result["dry_run"] = row.result["dry_run"] or self.settings.dry_run
        try:
            provider = self.dry_provider if dry_run else self._live_provider()
            resolver = self.dry_resolver if dry_run else self._live_resolver()
        except ValueError as error:
            log.error("live sending is not configured: %s", error)
            return self._finish(row, "failed", "not_configured", parse_time(self.clock()))
        try:
            contact = resolver(row.restaurant_id, row.guest_ref)
        except Exception as error:  # the resolver is someone else's code and may echo the number
            log.error("contact resolver failed: %s", type(error).__name__)
            return self._finish(row, "failed", "contact_error", parse_time(self.clock()))
        phone = normalize_phone((contact or {}).get("phone"))
        if not phone:
            return self._finish(row, "failed", "no_contact", parse_time(self.clock()))

        # The resolver may have been slow; never submit outside the window.
        now = parse_time(self.clock())
        if not self._in_window(now):
            with self._lock:
                return self._recheck(row)
        try:
            receipt = provider.send(
                phone, text, row.request_id, ttl_seconds=self._window_seconds_left(now)
            )
        except Exception as error:  # send() of the contract never raises
            log.error("provider %s raised %s", provider.name, type(error).__name__)
            return self._finish(row, "failed", "provider_error", now, detail=type(error).__name__)

        masked = mask_phone(phone)
        if not receipt.ok:
            log.warning("send failed request_id=%s to=%s: %s", row.request_id, masked, scrub(receipt.detail))
            return self._finish(row, "failed", "provider_error", now, detail=scrub(receipt.detail))
        prefix = "dry run, nothing sent: " if dry_run else ""
        log.info("%ssms request_id=%s to=%s cost=%d", prefix, row.request_id, masked, cost)
        row.result["provider_ref"] = receipt.provider_ref
        row.result["cost_uzs"] = cost
        return self._finish(row, "sent", None, now, detail=f"{prefix}{provider.name} to {masked}")

    def _live_provider(self) -> Provider:
        if self._provider is None:
            self._provider = make_provider(self.settings)
        return self._provider

    def _live_resolver(self) -> Resolver:
        if self._resolver is None:
            if not self.settings.contact_resolver_url:
                raise ValueError("SMS_CONTACT_RESOLVER_URL is not set")
            self._resolver = HttpResolver(self.settings.contact_resolver_url)
        return self._resolver

    def _finish(
        self, row: Row, status: str, reason: str | None, now: datetime, detail: str | None = None
    ) -> dict:
        result = row.result
        result["status"], result["reason"] = status, reason
        self._event(result, status, detail or reason or "", now)
        # A real send keeps the time it actually went out, which the frequency cap counts from.
        slot = now.timestamp() if status == "sent" else row.slot_at
        self.store.save(result, restaurant_id=row.restaurant_id, guest_ref=row.guest_ref, slot_at=slot)
        return result

    def _recover(self) -> None:
        now = parse_time(self.clock())
        for row in self.store.interrupted():
            # It may or may not have gone out: do not send again.
            self._finish(row, "failed", "interrupted", now)

    @staticmethod
    def _result(request_id: str, status: str, dry_run: bool, *, reason: str | None = None) -> dict:
        return {
            "request_id": request_id,
            "channel": "sms",
            "status": status,
            "reason": reason,
            "cost_uzs": 0,
            "provider_ref": None,
            "outcome": None,
            "events": [],
            "dry_run": dry_run,
        }

    @staticmethod
    def _event(result: dict, status: str, detail: str, at: datetime) -> None:
        result["events"].append({"at": at.isoformat(timespec="seconds"), "status": status, "detail": detail})
