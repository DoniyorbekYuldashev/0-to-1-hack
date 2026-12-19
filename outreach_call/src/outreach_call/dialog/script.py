"""The call script as a state machine:

    greet (hello + AI disclosure + recording notice + "a minute?")
      -> offer (dish, discount, time window, promo code, "will you order?")
      -> one objection handled -> ask again
      -> confirm (promo code, "repeat it?")
      -> close

Code decides every transition and every factual line. The NLU (keywords or Claude) only says what the guest
meant. An opt-out is honored the moment it is heard.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from ..privacy import scrub
from .nlu import KeywordNLU, Understanding
from .texts import Facts, render

GREET, OFFER, AFTER_OBJECTION, CONFIRM, DONE = "greet", "offer", "after_objection", "confirm", "done"
OUTCOMES = ("interested", "not_interested", "callback", "opt_out")


@dataclass
class CallContext:
    request_id: str
    language: str  # uz_latn | uz_cyrl | ru
    restaurant: str
    offer: dict | None
    now: datetime

    @property
    def lang(self) -> str:
        return "ru" if self.language == "ru" else "uz"

    @property
    def script(self) -> str:
        return "latn" if self.language == "uz_latn" else "cyrl"


@dataclass
class AgentTurn:
    text: str  # what the guest sees in the transcript (their script)
    speech: str  # what the voice says (Uzbek always in Latin, numbers as words)
    lang: str  # "uz" | "ru": which TTS voice
    state: str
    done: bool
    outcome: str | None
    keys: list[str] = field(default_factory=list)
    understanding: Understanding | None = None


class CallScript:
    MAX_TURNS = 10  # guest turns
    MAX_QUESTIONS = 3
    MAX_UNCLEAR = 2  # in a row
    MAX_SILENCE = 2  # in a row

    def __init__(self, ctx: CallContext, nlu=None, on_opt_out: Callable[[], None] | None = None) -> None:
        self.ctx = ctx
        self.nlu = nlu or KeywordNLU()
        self.on_opt_out = on_opt_out
        self.facts = Facts.build(ctx.lang, ctx.restaurant, ctx.offer, ctx.now)
        self.state = GREET
        self.outcome: str | None = None
        self.done = False
        self.objection_handled = False
        self.turns = self.questions = self.unclear = self.silences = 0
        self.last_text = ""
        self.transcript: list[dict] = []

    # ---- public ----

    def start(self) -> AgentTurn:
        return self._say(["greet"], GREET)

    def hear(self, utterance: str) -> AgentTurn:
        if self.done:
            raise RuntimeError("the call is over")
        self.turns += 1
        u = self.nlu.understand(utterance or "", self.state, language=self.ctx.lang, last_agent_line=self.last_text)
        self.transcript.append({
            "role": "guest", "text": scrub(utterance), "state": self.state, "intent": u.intent,
            "objection": u.objection, "question": u.question, "nlu": u.source, "nlu_ms": u.ms,
        })
        self.silences = self.silences + 1 if u.intent == "silence" else 0
        self.unclear = self.unclear + 1 if u.intent == "unclear" else 0

        if u.intent == "opt_out":
            if self.on_opt_out:
                self.on_opt_out()
            return self._close("close_opt_out", "opt_out", u)
        if self.state == CONFIRM:
            return self._confirm(u)
        if u.intent == "silence":
            if self.silences >= self.MAX_SILENCE:
                return self._close("close_no_reply", None, u)
            return self._say(["silence", self._ask_key()], self.state, u)
        if self.turns >= self.MAX_TURNS:
            return self._close("close_inconclusive", None, u)
        if self.state == GREET:
            return self._greet(u)
        return self._offer(u)

    # ---- states ----

    def _greet(self, u: Understanding) -> AgentTurn:
        if u.intent == "no":
            return self._close("close_not_interested", "not_interested", u)
        if u.intent == "busy_later" or (u.intent == "objection" and u.objection == "no_time"):
            return self._close("close_callback", "callback", u)
        if u.intent == "question" and u.question == "who_are_you" and self.questions < self.MAX_QUESTIONS:
            self.questions += 1
            return self._say(["q_who_are_you", "greet_reask"], GREET, u)
        if u.intent == "unclear" and self.unclear < self.MAX_UNCLEAR:
            return self._say(["reprompt"], GREET, u)
        # yes, any other question, an objection, or still unclear: they are on the line, make the offer.
        return self._say(self._offer_keys(), OFFER, u)

    def _offer(self, u: Understanding) -> AgentTurn:
        if u.intent == "yes":
            self.outcome = "interested"
            if self.facts.has_deal:
                return self._say(["confirm"], CONFIRM, u)
            return self._close(["confirm_nodeal", "close_interested"], "interested", u)
        if u.intent == "no":
            return self._close("close_not_interested", "not_interested", u)
        if u.intent == "busy_later":
            return self._close("close_callback", "callback", u)
        if u.intent == "objection":
            if self.objection_handled:  # only one objection is argued with
                return self._close("close_not_interested", "not_interested", u)
            self.objection_handled = True
            return self._say([f"obj_{u.objection or 'other'}", "after_obj_ask"], AFTER_OBJECTION, u, bridge=u.bridge)
        if u.intent == "question":
            self.questions += 1
            if self.questions > self.MAX_QUESTIONS:
                return self._close("close_inconclusive", None, u)
            return self._say([f"q_{u.question or 'other'}", self._ask_key()], self.state, u)
        if self.unclear < self.MAX_UNCLEAR:
            return self._say(["reprompt"], self.state, u)
        return self._close("close_inconclusive", None, u)

    def _confirm(self, u: Understanding) -> AgentTurn:
        wants_repeat = u.intent == "yes" or (u.intent == "question" and u.question in ("promo_code", "offer_details"))
        keys = ["repeat_code", "close_interested"] if wants_repeat else ["close_interested"]
        return self._close(keys, "interested", u)

    # ---- helpers ----

    def _offer_keys(self) -> list[str]:
        if self.facts.has_deal:
            return ["offer_intro", "offer_deal", "offer_ask"]
        return ["offer_intro", "offer_nodeal", "offer_ask"]

    def _ask_key(self) -> str:
        return {GREET: "greet_reask", OFFER: "offer_ask", AFTER_OBJECTION: "after_obj_ask"}.get(self.state, "offer_ask")

    def _close(self, keys: str | list[str], outcome: str | None, u: Understanding | None) -> AgentTurn:
        self.outcome = outcome
        self.done = True
        return self._say([keys] if isinstance(keys, str) else keys, DONE, u)

    def _say(self, keys: list[str], state: str, u: Understanding | None = None, bridge: str | None = None) -> AgentTurn:
        text, speech = render(self.ctx.lang, self.ctx.script, keys, self.facts, bridge)
        self.state = state
        self.last_text = text
        self.transcript.append({"role": "agent", "text": text, "state": state, "keys": keys})
        return AgentTurn(text=text, speech=speech, lang=self.ctx.lang, state=state, done=self.done,
                         outcome=self.outcome if self.done else None, keys=keys, understanding=u)
