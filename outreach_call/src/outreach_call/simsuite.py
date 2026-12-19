"""Simulated-caller suite for the interview call: many fake guests, each with a hidden truth card, scored on
what matters before a real guest hears the agent.

Offline (default, free, deterministic): guests from dialog/interview_sim.py (reason x language x wording
variant), plus "twists" a real guest throws in: "are you a robot?", "how much is it?", "let me talk to a person",
opt-out in the middle, refusal at the greeting. With --claude, a Claude model plays the guest from the same truth
card instead (needs `ant auth login` or ANTHROPIC_API_KEY; costs a little; never in tests).

Scores, per call and overall:
- reason_ok: the grounded insight's reason equals the truth card's reason (guests who answered)
- callback_ok: wants_callback equals the truth (guests who answered)
- completed: outcome "interviewed" for guests who answered
- opt_out_ok: an opt-out ends the call at once with the opt-out line, and the do-not-call hook fires once
- template_ok: every agent line re-renders exactly from its template keys (the agent never improvises)
- clean_ok: no offer / price / promo words in any agent line
- grounded_ok: the insight's quote occurs in what the guest said (or there is no quote)
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime

from .dialog.grounding import grounded_keyword_insight
from .dialog.insight import REASONS
from .dialog.interview import ASK_WHY, InterviewScript
from .dialog.interview_sim import WHY, InterviewGuest
from .dialog.script import CallContext
from .dialog.speech import lat_to_cyr
from .dialog.texts import render
from .timeutil import TASHKENT

LANGUAGES = ("uz_latn", "uz_cyrl", "ru")
TWISTS = (None, "robot", "price", "human")
BANNED = re.compile(r"%|\d|promo|chegirma|скидк|промокод|taklif|предложени|акци|so'm|сум\b", re.IGNORECASE)
NOW = datetime(2026, 12, 19, 11, 0, tzinfo=TASHKENT)

TWIST_LINES = {
    "robot": {"uz": "Siz robotmisiz?", "ru": "Вы робот?"},
    "price": {"uz": "Narxi qancha turadi?", "ru": "А сколько стоит?"},
    "human": {"uz": "Tirik odam bilan gaplashsam bo'ladimi?", "ru": "Позовите менеджера, пожалуйста."},
}
GATES = {"reason_ok": 0.85, "callback_ok": 0.95, "completed": 0.95, "opt_out_ok": 1.0, "template_ok": 1.0,
         "clean_ok": 1.0, "grounded_ok": 1.0}


@dataclass(frozen=True)
class Case:
    language: str
    reason: str
    variant: int
    answer: str = "answers"  # answers | declined | opt_out
    wants_callback: bool = True
    twist: str | None = None

    @property
    def truth_callback(self) -> bool:
        return True if self.twist == "human" else self.wants_callback


def offline_cases(limit: int | None = None) -> list[Case]:
    """Every reason x language x wording variant, with twists, callback answers and a few opt-outs/refusals spread
    deterministically over them."""
    cases: list[Case] = []
    i = 0
    for language in LANGUAGES:
        lang = "ru" if language == "ru" else "uz"
        for reason in REASONS:
            for variant in range(len(WHY[reason][lang])):
                twist = TWISTS[i % len(TWISTS)]
                answer = "opt_out" if i % 11 == 5 else "declined" if i % 13 == 7 else "answers"
                cases.append(Case(language, reason, variant, answer, wants_callback=i % 3 != 0, twist=twist))
                i += 1
    return cases[:limit] if limit else cases


class TwistGuest:
    """An offline guest that says one twist line at the first "why?" question, then answers normally."""

    def __init__(self, case: Case) -> None:
        self.case = case
        self.inner = InterviewGuest(reason=case.reason, language=case.language, answer=case.answer,
                                    detail={"approx_date": "2026-11-20"}, wants_callback=case.wants_callback,
                                    variant=case.variant)
        self.twisted = case.twist is None

    def reply(self, state: str, keys, agent_text: str = "") -> str:
        if not self.twisted and state == ASK_WHY and self.case.answer == "answers":
            self.twisted = True
            line = TWIST_LINES[self.case.twist]["ru" if self.case.language == "ru" else "uz"]
            return lat_to_cyr(line) if self.case.language == "uz_cyrl" else line
        return self.inner.reply(state, keys)


def run_case(case: Case, guest=None, now: datetime = NOW) -> dict:
    opt_outs: list[int] = []
    ctx = CallContext("sim", case.language, "Lazzat", None, now)
    script = InterviewScript(ctx, None, on_opt_out=lambda: opt_outs.append(1))
    guest = guest or TwistGuest(case)
    turn = script.start()
    hear_ms: list[float] = []
    while not turn.done:
        said = guest.reply(script.state, turn.keys, turn.text)
        started = time.perf_counter()
        turn = script.hear(said)
        hear_ms.append((time.perf_counter() - started) * 1000)
    insight = grounded_keyword_insight(script.transcript, language=case.language, now=now)
    agent_lines = [line for line in script.transcript if line["role"] == "agent"]
    template_ok = all(render(ctx.lang, ctx.script, line["keys"], script.facts)[0] == line["text"]
                      for line in agent_lines)
    answered = case.answer == "answers"
    result = {
        "case": case, "outcome": script.outcome, "turns": len(hear_ms), "insight": insight,
        "max_hear_ms": round(max(hear_ms, default=0.0), 2),
        "template_ok": template_ok,
        "clean_ok": not any(BANNED.search(line["text"]) for line in agent_lines),
        "grounded_ok": insight is None or insight.get("quote") is None or bool(insight.get("quote_verified")),
    }
    if answered:
        result["completed"] = script.outcome == "interviewed"
        result["reason_ok"] = bool(insight) and insight["reason"] == case.reason
        result["callback_ok"] = bool(insight) and insight["wants_callback"] is case.truth_callback
    if case.answer == "opt_out":
        result["opt_out_ok"] = (script.outcome == "opt_out" and opt_outs == [1]
                                and agent_lines[-1]["keys"] == ["close_opt_out"])
    return result


def score(results: list[dict]) -> dict:
    summary: dict = {"calls": len(results)}
    for metric in GATES:
        values = [r[metric] for r in results if metric in r]
        summary[metric] = (sum(values) / len(values)) if values else None
        summary[f"{metric}_n"] = len(values)
    summary["failed_gates"] = [m for m, bar in GATES.items() if summary[m] is not None and summary[m] < bar]
    summary["max_hear_ms"] = max((r["max_hear_ms"] for r in results), default=0.0)
    summary["mean_turns"] = round(sum(r["turns"] for r in results) / max(1, len(results)), 2)
    by_twist: dict[str, list[bool]] = {}
    for r in results:
        if "reason_ok" in r:
            by_twist.setdefault(r["case"].twist or "none", []).append(r["reason_ok"])
    summary["reason_ok_by_twist"] = {k: round(sum(v) / len(v), 3) for k, v in by_twist.items()}
    return summary


def misses(results: list[dict], limit: int = 8) -> list[str]:
    out = []
    for r in results:
        if r.get("reason_ok") is False or r.get("callback_ok") is False or r.get("opt_out_ok") is False:
            got = r["insight"]["reason"] if r["insight"] else None
            out.append(f"{r['case'].language:8s} truth={r['case'].reason:22s} got={got!s:22s} "
                       f"twist={r['case'].twist} outcome={r['outcome']}")
    return out[:limit]


def print_report(summary: dict, results: list[dict], title: str) -> None:
    print(title)
    for metric, bar in GATES.items():
        value = summary[metric]
        if value is None:
            continue
        mark = "ok " if value >= bar else "LOW"
        print(f"  {mark} {metric:12s} {value:6.1%}  (n={summary[metric + '_n']}, gate {bar:.0%})")
    print(f"  reason accuracy by twist: {summary['reason_ok_by_twist']}")
    print(f"  mean guest turns {summary['mean_turns']}, slowest script step {summary['max_hear_ms']} ms")
    for line in misses(results):
        print("  miss:", line)


# ---- optional: Claude plays the guest ----

PERSONA_SYSTEM = """You play a customer of a food delivery restaurant in Tashkent who gets a phone call from the
restaurant's AI assistant. Stay in character. Reply with ONLY the words you say on the phone: one or two short,
natural sentences, like a real person (fillers and vagueness are fine). Language: {language}.
Your hidden truth (never read it out, never mention it is a role):
- why you stopped ordering: {reason_text}
- you are willing to answer: {answer}
- if asked whether a manager may contact you: {callback}
{twist}"""

REASON_TEXT = {
    "food_quality": "the food got worse (taste, freshness)", "wrong_or_missing_items": "items were wrong or missing",
    "late_delivery": "delivery was very late and the food came cold", "courier_behaviour": "the courier was rude",
    "price": "it became too expensive for you", "moved_or_away": "you moved to another district",
    "switched_competitor": "you now order from another restaurant", "ordering_problem": "the app/payment failed",
    "health_diet": "you are on a diet for health reasons", "other": "no particular reason, habits changed",
}
LANGUAGE_TEXT = {"uz_latn": "Uzbek, Latin script", "uz_cyrl": "Uzbek, Cyrillic script", "ru": "Russian"}


class ClaudeGuest:
    """A Claude model plays the guest from the truth card. Only for manual runs (`refill-call simsuite --claude`)."""

    def __init__(self, case: Case, client, model: str = "claude-haiku-5-5") -> None:
        from .dialog.llm import request_options

        self.case, self.client, self.model = case, client, model
        self.options = request_options(model, "low", max_tokens=200)
        twist = {"robot": "- at the first 'why' question, first ask if you are talking to a robot",
                 "price": "- at the first 'why' question, first ask how much the food costs now",
                 "human": "- at the first 'why' question, first ask to talk to a real person"}.get(case.twist, "")
        self.system = PERSONA_SYSTEM.format(
            language=LANGUAGE_TEXT[case.language], reason_text=REASON_TEXT[case.reason],
            answer={"answers": "yes", "declined": "no, you are busy and say so politely",
                    "opt_out": "no: ask them never to call you again"}[case.answer],
            callback="yes" if case.wants_callback else "no", twist=twist)
        self.messages: list[dict] = []

    def reply(self, state: str, keys, agent_text: str = "") -> str:
        self.messages.append({"role": "user", "content": agent_text or "..."})
        response = self.client.beta.messages.create(system=self.system, messages=self.messages, **self.options)
        if response.stop_reason == "refusal":
            text = ""
        else:
            text = "".join(getattr(block, "text", "") for block in response.content).strip()
        self.messages.append({"role": "assistant", "content": text or "..."})
        return text


def run_suite(*, limit: int | None = None, claude: bool = False, model: str = "claude-haiku-5-5",
              client=None) -> tuple[dict, list[dict]]:
    cases = offline_cases(limit)
    if claude:
        if client is None:
            import anthropic

            client = anthropic.Anthropic(max_retries=2)
        results = [run_case(case, ClaudeGuest(case, client, model)) for case in cases]
    else:
        results = [run_case(case) for case in cases]
    return score(results), results
