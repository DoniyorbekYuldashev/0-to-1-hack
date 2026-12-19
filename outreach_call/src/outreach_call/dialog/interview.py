"""The interview call ("why did you stop ordering?") as a state machine, same public interface as CallScript:

    greet (hello + AI disclosure + recording notice + "a minute?")
      -> ask_why ("we noticed you stopped ordering from {restaurant}, why?")
      -> probe (exactly one follow-up, chosen by a keyword guess of the answer)
      -> ask_callback ("may a manager contact you about this?")
      -> close

No offer, discount, price or promo code is ever said. Turns are understood by keywords only (fast, offline):
KeywordNLU for opt-out / yes / no / busy / silence, plus refusal and busy phrases below. An opt-out is honored
the moment it is heard, in any state.

Side questions get a fixed answer and the current question again: "are you a robot?" (yes, AI), "how much is
it?" (a manager will tell; the interview never names a price). "Let me talk to a person" is a callback request:
the manager will call, and the script asks once more why (for the manager), then closes without asking about the
callback again. "Everything was fine" with no complaint gets the "one thing you would change" question.

Guest lines in the transcript carry a `tag` (reason / detail / refused / callback_yes / callback_no) that the
insight extractors read (dialog/insight.py).
"""

from __future__ import annotations

import re
from collections.abc import Callable

from ..privacy import scrub
from .insight import TAG_CALLBACK_NO, TAG_CALLBACK_YES, TAG_DETAIL, TAG_REASON, TAG_REFUSED, guess_reason
from .nlu import KeywordNLU, Understanding, normalize
from .script import AgentTurn, CallContext
from .texts import Facts, render

GREET, ASK_WHY, PROBE, ASK_CALLBACK, DONE = "greet", "ask_why", "probe", "ask_callback", "done"
INTERVIEW_STATES = (GREET, ASK_WHY, PROBE, ASK_CALLBACK)
INTERVIEW_OUTCOMES = ("interviewed", "declined", "opt_out")

_PROBE_FOR = {
    "food_quality": "iv_probe_food", "wrong_or_missing_items": "iv_probe_food",
    "late_delivery": "iv_probe_delivery", "courier_behaviour": "iv_probe_delivery",
    "price": "iv_probe_pull",  # "where do you order now?" (what pulled them away), never "what price is fair?"
    "switched_competitor": "iv_probe_switch",
}
_SORRY_FOR = {"food_quality", "wrong_or_missing_items", "late_delivery", "courier_behaviour", "ordering_problem"}

# The guest will not say why.
_REFUSAL_UZ = re.compile(
    r"(?<![\w'])(?:ayt(?:may|mo'q?chi emas)man|aytgim (?:yo'?q|kelmay\w*)|aytishni (?:xohla|ista)mayman|"
    r"gapirgim kelmay\w*|gapirishni (?:xohla|ista)mayman|javob bermayman|bu (?:mening )?shaxsiy|"
    r"sizga (?:nima|farqi)|bu sizni qiziqtirmasin)", re.IGNORECASE)
_REFUSAL_RU = re.compile(
    r"(?<!\w)(?:не (?:хочу|буду) (?:об этом )?(?:говорить|рассказывать|отвечать)|не скажу|это личное|"
    r"не ваше дело|без комментариев|не хочу объяснять)", re.IGNORECASE)
# The guest cannot talk now (only short replies: long answers often contain "later"/"потом" as part of a reason).
_BUSY_UZ = re.compile(r"(?<![\w'])(?:hozir (?:gaplasha olmayman|gaplasholmayman|bandman|vaqtim yo'?q)|"
                      r"keyinroq gaplash\w*|keyin qo'?ng'?iroq qiling)", re.IGNORECASE)
_BUSY_RU = re.compile(r"(?<!\w)(?:сейчас не могу|не могу (?:сейчас )?говорить|я (?:сейчас )?занят\w*|"
                      r"перезвоните|некогда)", re.IGNORECASE)


# Side questions and requests (interview only; the offer call has its own NLU questions).
_ROBOT_UZ = re.compile(r"(?<![\w'])(?:robot\w*|bot(?:misiz)?\b|avtomat\w*|(?:tirik )?odammisiz|"
                       r"sun'iy intellekt(?:misiz)?\b)", re.IGNORECASE)
_ROBOT_RU = re.compile(r"(?<!\w)(?:робот\w*|бот\b|автоответчик\w*|вы (?:живой )?человек|вы живой|нейросет\w*)",
                       re.IGNORECASE)
_PRICE_Q_UZ = re.compile(r"(?<![\w'])(?:narx\w* qancha(?! bo'lib)|qancha turadi|necha pul|chegirma\w* (?:bormi|"
                         r"bo'ladimi|berasizmi)|skidka\w* (?:bormi|bo'ladimi|berasizmi)|aksiya\w* bormi)",
                         re.IGNORECASE)
_PRICE_Q_RU = re.compile(r"(?<!\w)(?:сколько стоит|какая (?:у вас )?цена|(?:есть|будет) ли скидк|"
                         r"скидк\w* (?:есть|будет|дадите)|есть скидк|акци\w* (?:есть|какие))", re.IGNORECASE)
# A request verb is required: "operator javob bermadi" is a complaint, "operator bilan gaplashmoqchiman" a request.
_HUMAN_UZ = re.compile(r"(?<![\w'])(?:(?:odam|inson|operator\w*|menejer\w*) bilan gaplash(?:moqchiman|sam|ay|ishim"
                       r"|tiring)\w*|(?:operator|menejer)\w*(?:ga|ni) (?:ula\w*|chaqir\w*|bering)|(?:tirik|jonli) "
                       r"(?:odam|inson)\w*)", re.IGNORECASE)
_HUMAN_RU = re.compile(r"(?<!\w)(?:соедините|позовите|переключите|дайте (?:человека|оператора|менеджера)|"
                       r"(?:хочу|можно|могу) (?:поговорить )?с (?:живым )?(?:человеком|оператором|менеджером)|"
                       r"живого человека|с живым человеком)", re.IGNORECASE)
_PRICE_COMPLAINT = re.compile(r"(?<![\w'])(?:qimmat\w*|arzon emas|pul(?:im)? yo'q|дорог\w*|не по карману|"
                              r"денег нет|нет денег)", re.IGNORECASE)
_ALL_FINE_UZ = re.compile(r"(?<![\w'])(?:hammasi (?:yaxshi|joyida|zo'r|normal|a'lo)|muammo yo'q|shunchaki|"
                          r"(?:maxsus |hech qanday )?sabab(?:i)? yo'q)", re.IGNORECASE)
_ALL_FINE_RU = re.compile(r"(?<!\w)(?:вс[её] (?:было )?(?:нормально|хорошо|отлично|в порядке)|просто так|"
                          r"(?:особой |никакой )?причин\w* нет|без причины|просто перестал)", re.IGNORECASE)


def _either(text: str, uz: re.Pattern, ru: re.Pattern) -> bool:
    latin, russian = normalize(text)
    return bool(uz.search(latin) or ru.search(russian))


def asks_if_robot(text: str) -> bool:
    return _either(text, _ROBOT_UZ, _ROBOT_RU)


def asks_price(text: str) -> bool:
    return _either(text, _PRICE_Q_UZ, _PRICE_Q_RU)


def wants_human(text: str) -> bool:
    return not asks_if_robot(text) and _either(text, _HUMAN_UZ, _HUMAN_RU)


def says_all_fine(text: str) -> bool:
    return guess_reason(text)[0] == "other" and _either(text, _ALL_FINE_UZ, _ALL_FINE_RU)


def is_refusal(text: str) -> bool:
    latin, russian = normalize(text)
    return bool(_REFUSAL_UZ.search(latin) or _REFUSAL_RU.search(russian))


def is_busy(text: str) -> bool:
    latin, russian = normalize(text)
    if len(re.findall(r"\w+", latin)) > 7:
        return False
    return bool(_BUSY_UZ.search(latin) or _BUSY_RU.search(russian))


class InterviewScript:
    MAX_TURNS = 8  # guest turns
    MAX_SILENCE = 2  # in a row
    MAX_QUESTIONS = 2

    def __init__(self, ctx: CallContext, nlu=None, on_opt_out: Callable[[], None] | None = None) -> None:
        self.ctx = ctx
        # Keywords only, by design: the interview never waits for an LLM between turns.
        self.nlu = nlu if isinstance(nlu, KeywordNLU) else KeywordNLU()
        self.on_opt_out = on_opt_out
        self.facts = Facts.build(ctx.lang, ctx.restaurant, None, ctx.now)
        self.state = GREET
        self.outcome: str | None = None
        self.done = False
        self.reason_heard = False
        self.refused = False
        self.wants_callback: bool | None = None
        self.probe_key = "iv_probe_other"
        self.human_requested = False  # the guest asked for a person: the callback is already promised
        self.turns = self.silences = self.questions = self.nudges = self.callback_reasks = 0
        self.last_text = ""
        self.last_keys: list[str] = []
        self.transcript: list[dict] = []

    # ---- public (same as CallScript) ----

    def start(self) -> AgentTurn:
        return self._say(["greet"], GREET)

    def hear(self, utterance: str) -> AgentTurn:
        if self.done:
            raise RuntimeError("the call is over")
        self.turns += 1
        text = utterance or ""
        u = self.nlu.understand(text, self.state, language=self.ctx.lang, last_agent_line=self.last_text)
        entry = {"role": "guest", "text": scrub(text), "state": self.state, "intent": u.intent, "objection": None,
                 "question": None, "nlu": u.source, "nlu_ms": u.ms, "tag": None}
        self.transcript.append(entry)
        self.silences = self.silences + 1 if u.intent == "silence" else 0

        if u.intent == "opt_out":
            # "The food came cold, and don't call me again": keep the reason, then honor the opt-out at once.
            if self.state in (ASK_WHY, PROBE) and guess_reason(text)[0] != "other":
                entry["tag"] = TAG_REASON if self.state == ASK_WHY or not self.reason_heard else TAG_DETAIL
                self.reason_heard = True
            if self.on_opt_out:
                self.on_opt_out()
            return self._close("close_opt_out", "opt_out", u)
        if u.intent == "silence":
            if self.silences >= self.MAX_SILENCE:
                return self._close("iv_close_no_reply", self._final_outcome(), u)
            return self._say(["silence", self._reask_key()], self.state, u)
        if self.turns >= self.MAX_TURNS:
            return self._close("iv_close_thanks", self._final_outcome(), u)
        if self.state in (GREET, ASK_WHY, PROBE):
            side = self._side(u, text, entry)
            if side is not None:
                return side
        if self.state == GREET:
            return self._greet(u, text, entry)
        if self.state == ASK_WHY:
            return self._ask_why(u, text, entry)
        if self.state == PROBE:
            return self._probe(u, text, entry)
        return self._ask_callback(u, entry)

    # ---- states ----

    def _side(self, u: Understanding, text: str, entry: dict) -> AgentTurn | None:
        """Requests and questions beside the script; None when the reply is an ordinary answer."""
        reason, score = guess_reason(text)
        answer_inside = score >= 2  # "kuryer qo'pol edi, robotmisiz?": the reason counts, the question waits
        if wants_human(text):  # a request verb is required, so it wins over complaint words ("operator")
            self.wants_callback = True
            self.human_requested = True
            entry["tag"] = TAG_CALLBACK_YES
            if self.reason_heard:
                return self._close(["iv_human_ok", "iv_close_short"], self._final_outcome(), u)
            return self._say(["iv_human_ok", "iv_human_ask"], ASK_WHY, u)
        if self.questions >= self.MAX_QUESTIONS:
            return None
        key = None
        if asks_if_robot(text) and not answer_inside:
            key = "iv_q_robot"
        elif asks_price(text) and not _either(text, _PRICE_COMPLAINT, _PRICE_COMPLAINT) and (
                not answer_inside or reason == "price"):  # "narxi qancha?" asks; "narxi qimmat" complains
            key = "iv_q_price"
        if key is None:
            return None
        self.questions += 1
        return self._say([key, self._reask_key()], self.state, u)

    def _greet(self, u: Understanding, text: str, entry: dict) -> AgentTurn:
        if u.intent == "no":
            return self._close("close_not_interested", "declined", u)
        if u.intent == "busy_later" or (u.intent == "objection" and u.objection == "no_time") or is_busy(text):
            return self._close("iv_close_busy", "declined", u)
        if u.intent == "question" and u.question == "who_are_you" and self.questions < self.MAX_QUESTIONS:
            self.questions += 1
            return self._say(["q_who_are_you", "greet_reask"], GREET, u)
        reason, score = guess_reason(text)
        if score >= 2:  # they went straight to the reason
            return self._heard_reason(u, text, entry, reason)
        return self._say(["iv_ask_why"], ASK_WHY, u)

    def _ask_why(self, u: Understanding, text: str, entry: dict) -> AgentTurn:
        if is_refusal(text) or (u.intent == "no" and u.confident):
            self.refused = True
            entry["tag"] = TAG_REFUSED
            if self.human_requested:
                return self._close(["iv_ack_refused", "iv_close_callback"], self._final_outcome(), u)
            return self._say(["iv_ack_refused", "iv_ask_callback"], ASK_CALLBACK, u)
        if is_busy(text):
            return self._close("iv_close_busy", self._final_outcome() or "declined", u)
        if u.intent == "question" and u.question == "who_are_you" and self.questions < self.MAX_QUESTIONS:
            self.questions += 1
            return self._say(["q_who_are_you", "iv_ask_why_again"], ASK_WHY, u)
        if u.intent == "yes" and u.confident and self.nudges < 1:  # "ha" / "да": they are about to tell
            self.nudges += 1
            return self._say(["iv_listening", "iv_ask_why_again"], ASK_WHY, u)
        if says_all_fine(text) and self.probe_key != "iv_probe_one_change":
            # "Everything was fine, I just stopped": no complaint to dig into, so ask for the one thing to change.
            entry["tag"] = TAG_REASON
            self.reason_heard = True
            self.probe_key = "iv_probe_one_change"
            return self._say(["iv_ack", "iv_probe_one_change"], PROBE, u)
        return self._heard_reason(u, text, entry, guess_reason(text)[0])

    def _heard_reason(self, u: Understanding, text: str, entry: dict, reason: str) -> AgentTurn:
        entry["tag"] = TAG_REASON
        self.reason_heard = True
        self.probe_key = _PROBE_FOR.get(reason, "iv_probe_other")
        ack = "iv_ack_sorry" if reason in _SORRY_FOR else "iv_ack"
        return self._say([ack, self.probe_key], PROBE, u)

    def _probe(self, u: Understanding, text: str, entry: dict) -> AgentTurn:
        refused = is_refusal(text) or (u.intent == "no" and u.confident)
        entry["tag"] = TAG_REFUSED if refused else TAG_DETAIL
        ack = "iv_ack_refused" if refused else "iv_thanks"
        if self.human_requested:  # the callback is already promised: do not ask again
            return self._close("iv_close_human" if not refused else [ack, "iv_close_callback"],
                               self._final_outcome(), u)
        return self._say([ack, "iv_ask_callback"], ASK_CALLBACK, u)

    def _ask_callback(self, u: Understanding, entry: dict) -> AgentTurn:
        if u.intent in ("yes", "busy_later"):  # "ha, keyinroq qo'ng'iroq qilsin" is a yes
            self.wants_callback = True
            entry["tag"] = TAG_CALLBACK_YES
            return self._close("iv_close_callback", self._final_outcome(), u)
        if u.intent == "no":
            self.wants_callback = False
            entry["tag"] = TAG_CALLBACK_NO
            return self._close("iv_close_thanks", self._final_outcome(), u)
        if self.callback_reasks < 1:
            self.callback_reasks += 1
            return self._say(["iv_ask_callback_again"], ASK_CALLBACK, u)
        return self._close("iv_close_thanks", self._final_outcome(), u)

    # ---- helpers ----

    def _final_outcome(self) -> str | None:
        if self.reason_heard:
            return "interviewed"
        return "declined" if self.refused else None

    def _reask_key(self) -> str:
        return {GREET: "greet_reask", ASK_WHY: "iv_ask_why_again", PROBE: self.probe_key,
                ASK_CALLBACK: "iv_ask_callback_again"}.get(self.state, "greet_reask")

    def _close(self, keys: str | list[str], outcome: str | None, u: Understanding | None) -> AgentTurn:
        self.outcome = outcome
        self.done = True
        return self._say([keys] if isinstance(keys, str) else keys, DONE, u)

    def _say(self, keys: list[str], state: str, u: Understanding | None = None) -> AgentTurn:
        text, speech = render(self.ctx.lang, self.ctx.script, keys, self.facts)
        self.state = state
        self.last_text = text
        self.last_keys = keys
        self.transcript.append({"role": "agent", "text": text, "state": state, "keys": keys})
        return AgentTurn(text=text, speech=speech, lang=self.ctx.lang, state=state, done=self.done,
                         outcome=self.outcome if self.done else None, keys=keys, understanding=u)
