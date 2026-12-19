"""Grounding: a quote must appear word for word in what the guest said; dish/branch must have been said."""

from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

from outreach_call.dialog.grounding import (DISH_NOT_SAID, QUOTE_NOT_IN_TRANSCRIPT, REASON_DIFFERS, check_quote,
                                            ground, grounded_keyword_insight, match_form, quote_fragments)
from outreach_call.dialog.insight_llm import ClaudeInsight
from outreach_call.dialog.interview import InterviewScript
from outreach_call.dialog.script import CallContext
from outreach_call.timeutil import TASHKENT

NOW = datetime(2026, 12, 19, 11, 0, tzinfo=TASHKENT)


def lines(*guest: str) -> list[dict]:
    out = [{"role": "agent", "text": "Assalomu alaykum! Nima sabab bo'ldi?"}]
    for text in guest:
        out += [{"role": "guest", "text": text}, {"role": "agent", "text": "Tushunarli."}]
    return out


def base(**changes) -> dict:
    insight = {"reason": "late_delivery", "details": {"dish": None, "branch": None, "approx_date": None, "note": None},
               "sentiment": "negative", "summary": "s", "quote": None, "wants_callback": None, "language": "uz_latn",
               "source": "claude", "model": "claude-opus-5-5", "confidence": 0.9}
    insight.update(changes)
    return insight


def test_match_form_ignores_case_apostrophes_script_and_punctuation():
    assert match_form("Yo‘q, OSH sovuq edi!") == match_form("yoq osh sovuq edi") == "yoq osh sovuq edi"
    assert match_form("Ош совуқ эди") == match_form("Osh sovuq edi")


def test_verbatim_quote_passes_with_evidence_line():
    t = lines("ha", "Osh sovib qolgan edi, bir soat kutdim")
    ok, used = check_quote("osh sovib qolgan edi, bir soat kutdim.", t)
    assert ok and used == [3]


def test_cyrillic_line_and_latin_quote_match():
    t = lines("Ош совиб қолган эди")
    assert check_quote("Osh sovib qolgan edi", t)[0]


def test_clauses_may_skip_words_between_them_but_not_inside():
    t = lines("Osh sovib qolgan edi, mening raqamim yo'q")
    assert check_quote("Osh sovib qolgan edi, raqamim yo'q", t)[0]
    assert not check_quote("Osh sovib qolgan edi raqamim yo'q", t)[0]  # words dropped inside one clause


def test_truncated_quote_drops_the_partial_last_word():
    assert quote_fragments("Osh sovib qolgan edi, bir soat kut…") == ["osh sovib qolgan edi", "bir soat"]
    assert check_quote("Osh sovib qolgan edi, bir soat kut…", lines("Osh sovib qolgan edi, bir soat kutdim"))[0]


def test_invented_quote_is_replaced_and_flagged():
    t = lines("Osh sovib qolgan edi")
    out = ground(base(quote="Kuryer juda qo'pol edi"), t, keyword_reason="late_delivery",
                 fallback_quote="Osh sovib qolgan edi")
    assert out["quote"] == "Osh sovib qolgan edi" and out["quote_verified"] is False
    assert out["needs_check"] is True and QUOTE_NOT_IN_TRANSCRIPT in out["checks"]
    assert out["evidence_lines"] == [1]


def test_invented_quote_without_a_grounded_fallback_is_dropped():
    out = ground(base(quote="Kuryer juda qo'pol edi"), lines("Osh sovib qolgan edi"), keyword_reason=None,
                 fallback_quote="something else")
    assert out["quote"] is None and out["quote_verified"] is False and out["needs_check"] is True


def test_dish_and_branch_must_have_been_said():
    t = lines("Плов был холодный, из Чиланзара")
    out = ground(base(quote="Плов был холодный",
                      details={"dish": "Osh", "branch": "Yunusobod", "approx_date": None, "note": None}),
                 t, keyword_reason="late_delivery")
    assert out["details"]["dish"] == "Osh"  # "плов" is Osh in the dish table
    assert out["details"]["branch"] is None  # the guest said Chilonzor, not Yunusobod
    assert out["quote_verified"] is True and out["needs_check"] is False
    t2 = lines("Osh sovuq edi")
    out2 = ground(base(quote="Osh sovuq edi", details={"dish": "Manti", "branch": None, "approx_date": None,
                                                      "note": None}), t2, keyword_reason="late_delivery")
    assert out2["details"]["dish"] is None and DISH_NOT_SAID in out2["checks"] and out2["needs_check"] is False


def test_reason_disagreement_is_flagged_but_other_is_not():
    t = lines("Osh sovuq edi")
    assert REASON_DIFFERS in ground(base(quote="Osh sovuq edi", reason="price"), t, keyword_reason="late_delivery")["checks"]
    assert ground(base(quote="Osh sovuq edi", reason="price"), t, keyword_reason="other")["needs_check"] is False


def interview(reason_line: str) -> list[dict]:
    s = InterviewScript(CallContext("r-1", "uz_latn", "Lazzat", None, NOW))
    s.start()
    for reply in ("ha", reason_line, "O'tgan oy, Chilonzor filialidan", "ha"):
        s.hear(reply)
    return s.transcript


def test_keyword_insight_is_grounded():
    insight = grounded_keyword_insight(interview("Osh sovib qolgan edi, bir soat kutdim"), language="uz_latn", now=NOW)
    assert insight["quote_verified"] is True and insight["needs_check"] is False
    assert insight["keyword_reason"] == insight["reason"] and insight["evidence_lines"]


class Fake:
    def __init__(self, payload):
        self.payload = payload

    def create(self, **kwargs):
        return SimpleNamespace(stop_reason="end_turn", model="claude-opus-5-5",
                               content=[SimpleNamespace(type="text", text=json.dumps(self.payload))])


def test_claude_quote_that_is_not_in_the_transcript_is_caught():
    payload = {"reason": "late_delivery", "dish": "Manti", "branch": "Chilonzor", "approx_date": "", "note": "",
               "sentiment": "negative", "summary": "x", "quote": "Ovqat ikki soat kechikdi va kuryer baqirdi",
               "wants_callback": "yes", "confidence": 0.9}
    client = SimpleNamespace(beta=SimpleNamespace(messages=Fake(payload)))
    insight = ClaudeInsight(client=client).extract(interview("Osh sovib qolgan edi, bir soat kutdim"),
                                                   language="uz_latn", now=NOW)
    assert insight["source"] == "claude" and insight["needs_check"] is True
    assert insight["quote_verified"] is False and "kuryer" not in insight["quote"].lower()
    assert insight["details"]["dish"] is None and insight["details"]["branch"] == "Chilonzor"
