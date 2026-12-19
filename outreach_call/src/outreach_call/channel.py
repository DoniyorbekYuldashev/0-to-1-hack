"""The "call" channel of docs/outreach-contract.md."""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable
from datetime import datetime, timedelta

from .config import Settings
from .contacts import FakeResolver, HttpResolver, Resolver
from .dialog.llm import make_nlu
from .dialog.nlu import KeywordNLU
from .dialog.script import CallContext, CallScript
from .dialog.simulator import SimulatedGuest, pick_persona
from .privacy import looks_like_phone, mask_phone, normalize_phone, scrub
from .store import Row, Store
from .telephony import Telephony, make_telephony
from .timeutil import TASHKENT, iso, parse_time

log = logging.getLogger("outreach_call")

LANGUAGES = ("uz_latn", "uz_cyrl", "ru")
# A status only moves up this ladder, so late or repeated callbacks cannot undo anything.
_RANK = {"queued": 0, "sent": 1, "answered": 2, "no_answer": 3, "failed": 3, "completed": 4}
_FINAL = ("blocked", "failed", "no_answer", "completed")


class CallChannel:
    name = "call"

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        store: Store | None = None,
        resolver: Resolver | None = None,
        telephony: Telephony | None = None,
        nlu=None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings or Settings.from_env()
        self.store = store or Store(self.settings.db_path)
        self.clock = clock or (lambda: datetime.now(TASHKENT))
        self._resolver = resolver
        self._telephony = telephony
        self._nlu = nlu
        # Dry runs never touch real contacts; simulated guests speak canonical phrases, keywords suffice.
        self.dry_resolver = FakeResolver()
        self.sim_nlu = KeywordNLU()
        self._lock = threading.RLock()
        self._recover()

    @property
    def nlu(self):
        """NLU for calls with a real person on the line (voice demo, live calls)."""
        if self._nlu is None:
            self._nlu = make_nlu(self.settings)
        return self._nlu

    # ================================================================ contract

    def estimate_cost(self, req: dict) -> int:
        return self.estimate(req)["cost_uzs"]

    def estimate(self, req: dict) -> dict:
        """estimate_cost plus the numbers behind it: cost of one answered call of the expected length."""
        seconds = self.settings.expected_call_seconds
        control = req.get("variant") == "control"
        return {
            "cost_uzs": 0 if control else self.call_cost(seconds),
            "expected_seconds": seconds,
            "price_uzs_per_min": self.settings.price_uzs_per_min,
            "ai_price_uzs_per_min": self.settings.ai_price_uzs_per_min,
            "billing_increment_sec": self.settings.billing_increment_sec,
            "note": "unanswered calls cost 0",
        }

    def check(self, req: dict, now: datetime | None = None) -> dict:
        reason, _ = self._evaluate(req, parse_time(now or self.clock()), self._is_dry_run(req))
        return {"allowed": reason is None, "reason": reason}

    def send(self, req: dict) -> dict:
        request_id = str(req.get("request_id") or "")
        dry_run = self._is_dry_run(req)
        now = parse_time(self.clock())
        with self._lock:
            row = self.store.get(request_id) if request_id else None
            # Same id again: return what happened. Blocked placed no call, so it is evaluated again,
            # and a dry run does not use up the id for a later live call.
            if row and row.result["status"] != "blocked" and (dry_run or not row.dry_run):
                return row.result
            reason, slot = self._evaluate(req, now, dry_run)
            if reason:
                return self._block(req, request_id, dry_run, reason, now)
            result = self._result(request_id, "queued", dry_run)
            self._event(result, "queued", f"call at {iso(slot)}", now)
            self.store.save(result, restaurant_id=str(req["restaurant_id"]), guest_ref=str(req["guest_ref"]),
                            slot_at=slot.timestamp(), state="queued", request=self._payload(req))
        if slot <= now:
            return self._dispatch(request_id)
        return result

    def status(self, request_id: str) -> dict:
        row = self.store.get(request_id)
        if row:
            return row.result
        return self._result(request_id, "failed", True, reason="unknown_request")

    # ================================================================ queue, opt-out, events

    def run_due(self) -> list[dict]:
        """Place queued calls whose time has come. The service calls this periodically."""
        now = parse_time(self.clock())
        return [self._dispatch(request_id) for request_id in self.store.due(now.timestamp())]

    def opt_out(self, guest_ref: str, restaurant_id: str | None = None, *, dry_run: bool = False,
                source: str = "api") -> int:
        """Never call this guest again (dry_run=True: only blocks further simulated calls).
        Returns how many queued calls were cancelled."""
        now = parse_time(self.clock())
        with self._lock:
            self.store.opt_out(guest_ref, restaurant_id=restaurant_id, dry_run=dry_run, at=iso(now), source=source)
            cancelled = 0
            for row in self.store.queued_for_guest(guest_ref):
                if dry_run and not row.dry_run:
                    continue
                self._finish(row, "blocked", "opted_out", now)
                cancelled += 1
        log.info("opt-out guest=%s dry_run=%s source=%s cancelled=%d", guest_ref, dry_run, source, cancelled)
        return cancelled

    def handle_event(self, payload: dict) -> dict:
        """Body of POST /events: an opt-out, or a carrier status callback."""
        if payload.get("event") == "opt_out":
            row = self.store.get(str(payload.get("request_id") or ""))
            guest_ref = payload.get("guest_ref") or (row.guest_ref if row else None)
            if not guest_ref or looks_like_phone(str(guest_ref)):
                return {"ok": False, "error": "guest_ref or a known request_id is required"}
            restaurant_id = payload.get("restaurant_id") or (row.restaurant_id if row else None)
            dry_run = bool(row and row.dry_run)
            return {"ok": True, "cancelled": self.opt_out(str(guest_ref), restaurant_id, dry_run=dry_run,
                                                          source=str(payload.get("source") or "event"))}
        ref = str(payload.get("provider_ref") or "")
        row = self.store.find_by_ref(ref) if ref else self.store.get(str(payload.get("request_id") or ""))
        if not row:
            return {"ok": False, "error": "unknown call"}
        status = str(payload.get("status") or "")
        if status not in _RANK:
            return {"ok": False, "error": f"unknown status {status!r}"}
        now = parse_time(self.clock())
        with self._lock:
            result = row.result
            if _RANK[status] > _RANK.get(result["status"], -1):
                result["status"] = status
                result["reason"] = scrub(str(payload.get("reason") or "")) or None
            outcome = payload.get("outcome")
            if outcome in ("interested", "not_interested", "callback", "opt_out"):
                result["outcome"] = outcome
                if outcome == "opt_out":
                    self.store.opt_out(row.guest_ref, restaurant_id=row.restaurant_id, dry_run=row.dry_run,
                                       at=iso(now), source="call")
            seconds = payload.get("duration_sec")
            if isinstance(seconds, (int, float)) and seconds > 0:
                result["cost_uzs"] = self.call_cost(seconds)
            self._event(result, status, scrub(str(payload.get("detail") or "")), now)
            state = "done" if result["status"] in _FINAL else row.state
            self.store.save(result, restaurant_id=row.restaurant_id, guest_ref=row.guest_ref, slot_at=row.slot_at,
                            state=state)
        return {"ok": True, "status": result["status"]}

    def transcript(self, request_id: str) -> list[dict] | None:
        row = self.store.get(request_id)
        return row.transcript if row else None

    # ================================================================ voice demo (browser, no phone line)

    def open_call(self, req: dict, *, ignore_hours: bool = False) -> tuple[dict, CallScript | None]:
        """Start a call where a real person talks through the browser. Always a dry run: no phone is dialed.
        Same rules as send(); ignore_hours lets a rehearsal run outside 09:00-18:00 (marked in the events)."""
        request_id = str(req.get("request_id") or "")
        now = parse_time(self.clock())
        with self._lock:
            reason, _ = self._evaluate(req, now, True, ignore_hours=ignore_hours)
            if reason:
                return self._block(req, request_id, True, reason, now), None
            result = self._result(request_id, "sent", True)
            self._event(result, "queued", "voice demo", now)
            if ignore_hours and not self._in_window(now):
                self._event(result, "queued", "quiet hours ignored for a rehearsal (demo only)", now)
            masked = mask_phone(self.dry_resolver(str(req["restaurant_id"]), str(req["guest_ref"]))["phone"])
            self._event(result, "sent", f"dry run, browser call instead of dialing {masked}", now)
            self._event(result, "answered", "guest picked up in the browser", now)
            result["status"] = "answered"
            self.store.save(result, restaurant_id=str(req["restaurant_id"]), guest_ref=str(req["guest_ref"]),
                            slot_at=now.timestamp(), state="dialing", request=self._payload(req))
        script = self._script(req, now, self.nlu, dry_run=True, source="voice_demo")
        return result, script

    def close_call(self, request_id: str, script: CallScript, talk_seconds: float) -> dict:
        row = self.store.get(request_id)
        if row is None:
            return self.status(request_id)
        now = parse_time(self.clock())
        with self._lock:
            row.result["outcome"] = script.outcome
            row.result["cost_uzs"] = self.call_cost(talk_seconds)
            detail = f"outcome={script.outcome}, {talk_seconds:.0f} s talk, simulated cost"
            row.transcript = script.transcript
            return self._finish(row, "completed", None, now, detail=detail)

    # ================================================================ money

    def call_cost(self, talk_seconds: float) -> int:
        s = self.settings
        if talk_seconds <= 0:
            return 0
        billed_min = math.ceil(talk_seconds / s.billing_increment_sec) * s.billing_increment_sec / 60
        return round(billed_min * s.price_uzs_per_min + talk_seconds / 60 * s.ai_price_uzs_per_min)

    # ================================================================ rules

    def _is_dry_run(self, req: dict) -> bool:
        return self.settings.dry_run or req.get("dry_run", True) is not False

    def _in_window(self, moment: datetime) -> bool:
        """The whole call (up to max_call_seconds) must fit inside the legal window."""
        latest = datetime.combine(moment.date(), self.settings.window_end, tzinfo=TASHKENT) - timedelta(
            seconds=self.settings.max_call_seconds)
        start = datetime.combine(moment.date(), self.settings.window_start, tzinfo=TASHKENT)
        return start <= moment <= latest

    def _next_window_start(self, moment: datetime) -> datetime:
        start = datetime.combine(moment.date(), self.settings.window_start, tzinfo=TASHKENT)
        return start if moment < start else start + timedelta(days=1)

    @staticmethod
    def _offer_expired(offer: object, at: datetime) -> bool:
        if not isinstance(offer, dict):
            return False
        valid_to = parse_time(offer.get("valid_to"))
        return valid_to is not None and valid_to <= at

    @staticmethod
    def _has_ids(req: dict) -> bool:
        ids = [str(req.get(key) or "") for key in ("request_id", "restaurant_id", "guest_ref")]
        # A phone number used as guest_ref would end up in the database and logs.
        return all(ids) and not looks_like_phone(ids[2])

    def _over_cap(self, req_or_row, at: float, dry_run: bool) -> bool:
        restaurant_id, guest_ref, request_id = (
            (req_or_row.restaurant_id, req_or_row.guest_ref, req_or_row.request_id) if isinstance(req_or_row, Row)
            else (str(req_or_row["restaurant_id"]), str(req_or_row["guest_ref"]), str(req_or_row["request_id"]))
        )
        span = self.settings.frequency_days * 86400
        count = self.store.count_contacts(restaurant_id, guest_ref, since=at - span, until=at + span,
                                          exclude=request_id, include_dry_run=dry_run)
        return count >= self.settings.frequency_cap

    def _evaluate(self, req: dict, now: datetime, dry_run: bool, *, ignore_hours: bool = False
                  ) -> tuple[str | None, datetime | None]:
        """(block reason, None) or (None, moment the call should be placed). Permanent reasons come first."""
        if req.get("variant") == "control":
            return ("control_group" if self._has_ids(req) else "invalid_request"), None
        if not self._has_ids(req) or req.get("channel", "call") != "call":
            return "invalid_request", None
        if req.get("language", "uz_latn") not in LANGUAGES:
            return "invalid_request", None
        try:
            send_at = parse_time(req.get("send_at")) or now
            offer = req.get("offer")
            if offer is not None and not isinstance(offer, dict):
                return "invalid_request", None
            self._offer_expired(offer, now)  # validates the times
        except (TypeError, ValueError):
            return "invalid_request", None
        consent = req.get("consent")
        if not isinstance(consent, dict) or consent.get("call") is not True:
            return "no_consent", None
        if self.store.is_opted_out(str(req["guest_ref"]), include_dry_run=dry_run):
            return "opted_out", None
        slot = max(send_at, now)
        if not ignore_hours:
            if not self._in_window(send_at):
                return "quiet_hours", None
            if not self._in_window(slot):
                if self.settings.late_policy == "drop":
                    return "quiet_hours", None
                slot = self._next_window_start(slot)
        if self._offer_expired(offer, slot):
            return "offer_expired", None
        if self._over_cap(req, slot.timestamp(), dry_run):
            return "frequency_cap", None
        return None, slot

    def _recheck(self, row: Row) -> dict | None:
        """Time has passed since queuing: apply the rules again. None means call now."""
        now = parse_time(self.clock())
        if self.store.is_opted_out(row.guest_ref, include_dry_run=row.dry_run):
            return self._finish(row, "blocked", "opted_out", now)
        offer = row.request.get("offer")
        if not self._in_window(now):
            if self.settings.late_policy == "drop":
                return self._finish(row, "blocked", "quiet_hours", now)
            next_start = self._next_window_start(now)
            if self._offer_expired(offer, next_start):
                return self._finish(row, "blocked", "offer_expired", now)
            self._event(row.result, "queued", f"too late today, call at {iso(next_start)}", now)
            self.store.save(row.result, restaurant_id=row.restaurant_id, guest_ref=row.guest_ref,
                            slot_at=next_start.timestamp(), state="queued")
            return row.result
        if self._offer_expired(offer, now):
            return self._finish(row, "blocked", "offer_expired", now)
        if self._over_cap(row, now.timestamp(), row.dry_run):
            return self._finish(row, "blocked", "frequency_cap", now)
        return None

    # ================================================================ placing the call

    def _dispatch(self, request_id: str) -> dict:
        with self._lock:
            if not self.store.claim(request_id):
                return self.status(request_id)
            row = self.store.get(request_id)
            stopped = self._recheck(row)
            if stopped:
                return stopped
        # The master switch also covers calls queued while live calling was on.
        row.result["dry_run"] = row.result["dry_run"] or self.settings.dry_run
        return self._simulate(row) if row.result["dry_run"] else self._dial(row)

    def _contact(self, row: Row, resolver: Resolver) -> str | None:
        try:
            contact = resolver(row.restaurant_id, row.guest_ref)
        except Exception as error:  # the resolver is someone else's code and may echo the number
            log.error("contact resolver failed: %s", type(error).__name__)
            return None
        return normalize_phone((contact or {}).get("phone"))

    def _simulate(self, row: Row) -> dict:
        """Dry run: a text dialog with a simulated guest instead of a phone call."""
        now = parse_time(self.clock())
        phone = self._contact(row, self.dry_resolver)
        masked = mask_phone(phone)
        persona = pick_persona(row.request_id, (row.request.get("simulate") or {}).get("persona"))
        self._event(row.result, "sent", f"dry run, nothing dialed: would call {masked}", now)
        log.info("dry run call request_id=%s to=%s persona=%s", row.request_id, masked, persona)
        if persona == "no_answer":
            return self._finish(row, "no_answer", None, now, detail="simulated: no answer")
        self._event(row.result, "answered", f"simulated guest ({persona})", now)
        req = {**row.request, "request_id": row.request_id, "restaurant_id": row.restaurant_id,
               "guest_ref": row.guest_ref}
        script = self._script(req, now, self.sim_nlu, dry_run=True, source="simulated_call")
        guest = SimulatedGuest(persona, script.ctx.lang)
        turn = script.start()
        while not turn.done:
            turn = script.hear(guest.reply(script.state))
        seconds = simulated_talk_seconds(script.transcript)
        row.result["outcome"] = script.outcome
        row.result["cost_uzs"] = self.call_cost(seconds)
        row.transcript = script.transcript
        return self._finish(row, "completed", None, now,
                            detail=f"outcome={script.outcome}, ~{seconds:.0f} s talk, simulated cost")

    def _dial(self, row: Row) -> dict:
        now = parse_time(self.clock())
        try:
            telephony = self._live_telephony()
            resolver = self._live_resolver()
        except ValueError as error:
            log.error("live calling is not configured: %s", error)
            return self._finish(row, "failed", "not_configured", now, detail=str(error))
        phone = self._contact(row, resolver)
        if not phone:
            return self._finish(row, "failed", "no_contact", now)
        now = parse_time(self.clock())
        if not self._in_window(now):  # the resolver may have been slow
            with self._lock:
                return self._recheck(row) or self._finish(row, "blocked", "quiet_hours", now)
        try:
            dialed = telephony.dial(phone, row.request_id, max_seconds=self.settings.max_call_seconds)
        except Exception as error:  # send() of the contract never raises
            log.error("telephony %s raised %s", telephony.name, type(error).__name__)
            return self._finish(row, "failed", "provider_error", now, detail=type(error).__name__)
        masked = mask_phone(phone)
        if not dialed.ok:
            log.warning("dial failed request_id=%s to=%s: %s", row.request_id, masked, scrub(dialed.detail))
            reason = "not_configured" if telephony.name == "none" else "provider_error"
            return self._finish(row, "failed", reason, now, detail=scrub(dialed.detail))
        row.result["provider_ref"] = dialed.provider_ref
        row.result["status"] = "sent"
        self._event(row.result, "sent", f"{telephony.name} dialing {masked}", now)
        self.store.save(row.result, restaurant_id=row.restaurant_id, guest_ref=row.guest_ref,
                        slot_at=now.timestamp(), state="dialing")
        return row.result

    def _live_telephony(self) -> Telephony:
        if self._telephony is None:
            self._telephony = make_telephony(self.settings.telephony)
        return self._telephony

    def _live_resolver(self) -> Resolver:
        if self._resolver is None:
            if not self.settings.contact_resolver_url:
                raise ValueError("CALL_CONTACT_RESOLVER_URL is not set")
            self._resolver = HttpResolver(self.settings.contact_resolver_url)
        return self._resolver

    def _script(self, req: dict, now: datetime, nlu, *, dry_run: bool, source: str) -> CallScript:
        ctx = CallContext(
            request_id=str(req["request_id"]),
            language=req.get("language") or "uz_latn",
            restaurant=self.settings.restaurant_name(str(req["restaurant_id"])),
            offer=req.get("offer"),
            now=now,
        )
        guest_ref, restaurant_id = str(req["guest_ref"]), str(req["restaurant_id"])
        return CallScript(ctx, nlu, on_opt_out=lambda: self.opt_out(guest_ref, restaurant_id, dry_run=dry_run,
                                                                     source=source))

    # ================================================================ bookkeeping

    def _block(self, req: dict, request_id: str, dry_run: bool, reason: str, now: datetime) -> dict:
        result = self._result(request_id, "blocked", dry_run, reason=reason)
        self._event(result, "blocked", reason, now)
        if request_id and reason != "invalid_request":
            self.store.save(result, restaurant_id=str(req["restaurant_id"]), guest_ref=str(req["guest_ref"]),
                            slot_at=now.timestamp(), state="done")
        return result

    @staticmethod
    def _payload(req: dict) -> dict:
        keep = ("campaign_id", "variant", "language", "message", "offer", "send_at", "simulate")
        return {key: req.get(key) for key in keep if key in req}

    def _finish(self, row: Row, status: str, reason: str | None, now: datetime, detail: str | None = None) -> dict:
        result = row.result
        result["status"], result["reason"] = status, reason
        self._event(result, status, detail or reason or "", now)
        keep_transcript = result["dry_run"] or self.settings.store_live_transcripts
        self.store.save(result, restaurant_id=row.restaurant_id, guest_ref=row.guest_ref,
                        slot_at=now.timestamp() if status in ("completed", "no_answer") else row.slot_at,
                        state="done", transcript=row.transcript if keep_transcript else None)
        return result

    def _recover(self) -> None:
        now = parse_time(self.clock())
        for row in self.store.in_progress():
            # It may or may not have rung: do not call again.
            self._finish(row, "failed", "interrupted", now)

    @staticmethod
    def _result(request_id: str, status: str, dry_run: bool, *, reason: str | None = None) -> dict:
        return {
            "request_id": request_id,
            "channel": "call",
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
        result["events"].append({"at": iso(at), "status": status, "detail": detail})


# The contract names the class `Channel`.
Channel = CallChannel

_CHARS_PER_SEC = 14.0  # Uzbek / Russian TTS speaking rate


def simulated_talk_seconds(transcript: list[dict]) -> float:
    seconds = 3.0  # pick-up and hello
    for entry in transcript:
        if entry["role"] == "agent":
            seconds += len(entry["text"]) / _CHARS_PER_SEC + 0.8
        else:
            seconds += 0.4 * max(1, len(entry["text"].split())) + 1.0
    return seconds
