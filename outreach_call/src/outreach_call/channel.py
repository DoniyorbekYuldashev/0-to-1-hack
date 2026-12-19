"""The "call" channel of docs/outreach-contract.md."""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

from .config import Settings
from .contacts import FakeResolver, HttpResolver, Resolver
from .dialog.grounding import grounded_keyword_insight
from .dialog.interview import InterviewScript
from .dialog.interview_sim import InterviewGuest, pick_answer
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
PURPOSES = ("offer", "interview")
OUTCOMES = ("interested", "not_interested", "callback", "opt_out", "interviewed", "declined")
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
        insight=None,
        webhook=None,
    ) -> None:
        self.settings = settings or Settings.from_env()
        self.store = store or Store(self.settings.db_path)
        self.clock = clock or (lambda: datetime.now(TASHKENT))
        self._resolver = resolver
        self._telephony = telephony
        self._nlu = nlu
        self._insight = insight
        self._webhook = webhook
        # Dry runs never touch real contacts; simulated guests speak canonical phrases, keywords suffice.
        self.dry_resolver = FakeResolver()
        self.sim_nlu = KeywordNLU()
        self._lock = threading.RLock()
        # simulate.now of a dry-run request: a per-thread clock override for that one request.
        self._local = threading.local()
        self._recover()

    # ================================================================ clock

    def _now(self) -> datetime:
        """The request's simulated clock (dry runs with simulate.now), else the channel clock."""
        override = getattr(self._local, "now", None)
        return override if override is not None else parse_time(self.clock())

    def _simulated_now(self, req: dict) -> datetime | None:
        sim = req.get("simulate")
        if not self._is_dry_run(req) or not isinstance(sim, dict) or not sim.get("now"):
            return None
        try:
            return parse_time(sim["now"])
        except (TypeError, ValueError):
            return None  # _evaluate blocks it as invalid_request

    @contextmanager
    def _clock_for(self, req: dict) -> Iterator[datetime | None]:
        simulated = self._simulated_now(req)
        previous = getattr(self._local, "now", None)
        if simulated is not None:
            self._local.now = simulated
        try:
            yield simulated
        finally:
            self._local.now = previous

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
        with self._clock_for(req):
            reason, _ = self._evaluate(req, parse_time(now) if now else self._now(), self._is_dry_run(req))
        return {"allowed": reason is None, "reason": reason}

    def send(self, req: dict) -> dict:
        with self._clock_for(req) as simulated:
            return self._send(req, simulated is not None)

    def _send(self, req: dict, simulated_clock: bool) -> dict:
        request_id = str(req.get("request_id") or "")
        dry_run = self._is_dry_run(req)
        now = self._now()
        with self._lock:
            row = self.store.get(request_id) if request_id else None
            # Same id again: return what happened. Blocked placed no call, so it is evaluated again,
            # and a dry run does not use up the id for a later live call.
            if row and row.result["status"] != "blocked" and (dry_run or not row.dry_run):
                return self._with_purpose(row.result)
            reason, slot = self._evaluate(req, now, dry_run)
            if reason:
                return self._block(req, request_id, dry_run, reason, now)
            result = self._result(request_id, "queued", dry_run, purpose=self._purpose(req))
            self._event(result, "queued", f"call at {iso(slot)}", now)
            self.store.save(result, restaurant_id=str(req["restaurant_id"]), guest_ref=str(req["guest_ref"]),
                            slot_at=slot.timestamp(), state="queued", request=self._payload(req))
        if slot <= now:
            return self._dispatch(request_id)
        if simulated_clock:
            # simulate.now: the simulated clock jumps to the slot, so the caller gets the final result at once
            # instead of a call queued on the real clock.
            self._local.now = slot
            return self._dispatch(request_id)
        return result

    def status(self, request_id: str) -> dict:
        row = self.store.get(request_id)
        if row:
            return self._with_purpose(row.result)
        return self._result(request_id, "failed", True, reason="unknown_request")

    @staticmethod
    def _with_purpose(result: dict) -> dict:
        result.setdefault("purpose", "offer")  # rows saved before contract v1.2
        return result

    # ================================================================ queue, opt-out, events

    def run_due(self) -> list[dict]:
        """Place queued calls whose time has come. The service calls this periodically."""
        now = self._now()
        return [self._dispatch(request_id) for request_id in self.store.due(now.timestamp())]

    def opt_out(self, guest_ref: str, restaurant_id: str | None = None, *, dry_run: bool = False,
                source: str = "api") -> int:
        """Never call this guest again (dry_run=True: only blocks further simulated calls).
        Returns how many queued calls were cancelled."""
        now = self._now()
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
        now = self._now()
        with self._lock:
            result = row.result
            if _RANK[status] > _RANK.get(result["status"], -1):
                result["status"] = status
                result["reason"] = scrub(str(payload.get("reason") or "")) or None
            outcome = payload.get("outcome")
            if outcome in OUTCOMES:
                result["outcome"] = outcome
                if outcome == "opt_out":
                    self.store.opt_out(row.guest_ref, restaurant_id=row.restaurant_id, dry_run=row.dry_run,
                                       at=iso(now), source="call")
            seconds = payload.get("duration_sec")
            if isinstance(seconds, (int, float)) and seconds > 0:
                result["cost_uzs"] = self.call_cost(seconds)
            self._event(result, status, scrub(str(payload.get("detail") or "")), now)
            state = "done" if result["status"] in _FINAL else row.state
            finished_interview = (state == "done" and row.state != "done"
                                  and self._purpose(row.request) == "interview")
            if finished_interview and row.transcript and result.get("insight") is None:
                result["insight"] = self._extract_insight(row, row.transcript, simulated=False)
            self.store.save(result, restaurant_id=row.restaurant_id, guest_ref=row.guest_ref, slot_at=row.slot_at,
                            state=state)
        if finished_interview and not row.dry_run:
            self._push_result(row)
        return {"ok": True, "status": result["status"]}

    def transcript(self, request_id: str) -> list[dict] | None:
        row = self.store.get(request_id)
        return row.transcript if row else None

    # ================================================================ voice demo (browser, no phone line)

    def open_call(self, req: dict, *, ignore_hours: bool = False) -> tuple[dict, CallScript | InterviewScript | None]:
        """Start a call where a real person talks through the browser. Always a dry run: no phone is dialed.
        Same rules as send(); ignore_hours lets a rehearsal run outside 09:00-18:00 (marked in the events)."""
        with self._clock_for(req):
            return self._open_call(req, ignore_hours)

    def _open_call(self, req: dict, ignore_hours: bool) -> tuple[dict, CallScript | InterviewScript | None]:
        request_id = str(req.get("request_id") or "")
        now = self._now()
        with self._lock:
            reason, _ = self._evaluate(req, now, True, ignore_hours=ignore_hours)
            if reason:
                return self._block(req, request_id, True, reason, now), None
            result = self._result(request_id, "sent", True, purpose=self._purpose(req))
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

    def close_call(self, request_id: str, script: CallScript | InterviewScript, talk_seconds: float) -> dict:
        """End a call with a real person on the line (voice demo; a live media stream would call this too).
        Interview calls get their insight here and are pushed to Refill (CALL_RESULT_WEBHOOK_URL)."""
        row = self.store.get(request_id)
        if row is None:
            return self.status(request_id)
        interview = self._purpose(row.request) == "interview"
        # The insight may take a few seconds (Claude): computed before taking the lock.
        insight = self._extract_insight(row, script.transcript, simulated=False) if interview else None
        now = self._now()
        with self._lock:
            row.result["outcome"] = script.outcome
            row.result["cost_uzs"] = self.call_cost(talk_seconds)
            if interview:
                row.result["insight"] = insight
            simulated = " simulated cost" if row.result["dry_run"] else ""
            detail = f"outcome={script.outcome}, {talk_seconds:.0f} s talk,{simulated}".rstrip(",")
            row.transcript = script.transcript
            result = self._finish(row, "completed", None, now, detail=detail)
        if interview:
            self._push_result(row)
        return result

    # ================================================================ interview insight and push to Refill

    @property
    def insight(self):
        if self._insight is None:
            from .dialog.insight_llm import make_insight_extractor

            self._insight = make_insight_extractor(self.settings)
        return self._insight

    @property
    def webhook(self):
        if self._webhook is None:
            from .webhook import ResultWebhook

            self._webhook = ResultWebhook(self.settings.result_webhook_url, self.settings.refill_token)
        return self._webhook

    def _extract_insight(self, row: Row, transcript: list[dict], *, simulated: bool) -> dict | None:
        try:
            return self.insight.extract(transcript, language=row.request.get("language") or "uz_latn",
                                        now=self._now(), simulated=simulated)
        except Exception as error:  # an insight must never break the call bookkeeping
            log.error("insight extraction failed: %s", type(error).__name__)
            return grounded_keyword_insight(transcript, language=row.request.get("language") or "uz_latn",
                                            now=self._now())

    def _push_result(self, row: Row) -> None:
        """POST the Result (no transcript) + guest_ref, restaurant_id, campaign_id to Refill, in the background."""
        payload = {**row.result, "guest_ref": row.guest_ref, "restaurant_id": row.restaurant_id,
                   "campaign_id": row.request.get("campaign_id")}
        self.webhook.post(payload)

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

    @staticmethod
    def _purpose(req: dict) -> str:
        """'offer' (default, also for requests from before contract v1.2) or 'interview'."""
        purpose = req.get("purpose")
        return "offer" if purpose in (None, "") else str(purpose)

    def _offer_of(self, req: dict) -> object:
        """Interview calls ignore the offer completely (no discount is ever mentioned)."""
        return None if self._purpose(req) == "interview" else req.get("offer")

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
        if req.get("language", "uz_latn") not in LANGUAGES or self._purpose(req) not in PURPOSES:
            return "invalid_request", None
        name = req.get("restaurant_name")
        if name is not None and not isinstance(name, str):
            return "invalid_request", None
        sim = req.get("simulate")
        if dry_run and isinstance(sim, dict) and sim.get("now") and self._simulated_now(req) is None:
            return "invalid_request", None
        try:
            send_at = parse_time(req.get("send_at")) or now
            offer = self._offer_of(req)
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
        now = self._now()
        if self.store.is_opted_out(row.guest_ref, include_dry_run=row.dry_run):
            return self._finish(row, "blocked", "opted_out", now)
        offer = self._offer_of(row.request)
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
        now = self._now()
        phone = self._contact(row, self.dry_resolver)
        masked = mask_phone(phone)
        simulate = row.request.get("simulate") if isinstance(row.request.get("simulate"), dict) else {}
        interview = self._purpose(row.request) == "interview"
        if interview:
            answer = pick_answer(row.request_id, simulate.get("answer"))
            guest = InterviewGuest.from_simulate(row.request_id, simulate, row.request.get("language") or "uz_latn",
                                                 answer)
            persona = f"interview: {guest.reason}" if answer == "answers" else f"interview: {answer}"
        else:
            persona = pick_persona(row.request_id, simulate.get("persona"))
        self._event(row.result, "sent", f"dry run, nothing dialed: would call {masked}", now)
        log.info("dry run call request_id=%s to=%s persona=%s", row.request_id, masked, persona)
        if persona in ("no_answer", "interview: no_answer"):
            return self._finish(row, "no_answer", None, now, detail="simulated: no answer")
        self._event(row.result, "answered", f"simulated guest ({persona})", now)
        req = {**row.request, "request_id": row.request_id, "restaurant_id": row.restaurant_id,
               "guest_ref": row.guest_ref}
        script = self._script(req, now, self.sim_nlu, dry_run=True, source="simulated_call")
        if not interview:
            guest = SimulatedGuest(persona, script.ctx.lang)
        turn = script.start()
        while not turn.done:
            turn = script.hear(guest.reply(script.state, turn.keys) if interview else guest.reply(script.state))
        seconds = simulated_talk_seconds(script.transcript)
        row.result["outcome"] = script.outcome
        row.result["cost_uzs"] = self.call_cost(seconds)
        row.transcript = script.transcript
        if interview:
            row.result["insight"] = self._extract_insight(row, script.transcript, simulated=True)
        return self._finish(row, "completed", None, now,
                            detail=f"outcome={script.outcome}, ~{seconds:.0f} s talk, simulated cost")

    def _dial(self, row: Row) -> dict:
        now = self._now()
        try:
            telephony = self._live_telephony()
            resolver = self._live_resolver()
        except ValueError as error:
            log.error("live calling is not configured: %s", error)
            return self._finish(row, "failed", "not_configured", now, detail=str(error))
        phone = self._contact(row, resolver)
        if not phone:
            return self._finish(row, "failed", "no_contact", now)
        now = self._now()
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

    def restaurant_name(self, req: dict) -> str:
        """The request's restaurant_name (contract v1.2), else the CALL_RESTAURANT_NAMES lookup."""
        name = req.get("restaurant_name")
        if isinstance(name, str) and name.strip():
            return name.strip()
        return self.settings.restaurant_name(str(req.get("restaurant_id") or ""))

    def _script(self, req: dict, now: datetime, nlu, *, dry_run: bool, source: str) -> CallScript | InterviewScript:
        interview = self._purpose(req) == "interview"
        ctx = CallContext(
            request_id=str(req["request_id"]),
            language=req.get("language") or "uz_latn",
            restaurant=self.restaurant_name(req),
            offer=self._offer_of(req),
            now=now,
        )
        guest_ref, restaurant_id = str(req["guest_ref"]), str(req["restaurant_id"])

        def on_opt_out() -> None:
            self.opt_out(guest_ref, restaurant_id, dry_run=dry_run, source=source)

        if interview:  # keywords only, never the Claude NLU (see dialog/interview.py)
            return InterviewScript(ctx, self.sim_nlu, on_opt_out=on_opt_out)
        return CallScript(ctx, nlu, on_opt_out=on_opt_out)

    # ================================================================ bookkeeping

    def _block(self, req: dict, request_id: str, dry_run: bool, reason: str, now: datetime) -> dict:
        result = self._result(request_id, "blocked", dry_run, reason=reason, purpose=self._purpose(req))
        self._event(result, "blocked", reason, now)
        if request_id and reason != "invalid_request":
            self.store.save(result, restaurant_id=str(req["restaurant_id"]), guest_ref=str(req["guest_ref"]),
                            slot_at=now.timestamp(), state="done")
        return result

    @staticmethod
    def _payload(req: dict) -> dict:
        keep = ("campaign_id", "variant", "language", "message", "offer", "send_at", "simulate", "purpose",
                "restaurant_name")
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
        now = self._now()
        for row in self.store.in_progress():
            # It may or may not have rung: do not call again.
            self._finish(row, "failed", "interrupted", now)

    @staticmethod
    def _result(request_id: str, status: str, dry_run: bool, *, reason: str | None = None,
                purpose: str = "offer") -> dict:
        result = {
            "request_id": request_id,
            "channel": "call",
            "status": status,
            "reason": reason,
            "cost_uzs": 0,
            "provider_ref": None,
            "outcome": None,
            "events": [],
            "dry_run": dry_run,
            "purpose": purpose,
        }
        if purpose == "interview":
            result["insight"] = None  # set when the call ends and a reason was heard
        return result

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
