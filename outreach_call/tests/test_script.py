"""The call script state machine, the keyword NLU, the LLM guard and the speech helpers."""

from __future__ import annotations

import json
import re
from datetime import datetime
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from outreach_call.dialog.llm import ClaudeNLU, safe_bridge
from outreach_call.dialog.nlu import KeywordNLU, Understanding
from outreach_call.dialog.script import AFTER_OBJECTION, CONFIRM, DONE, GREET, OFFER, CallContext, CallScript
from outreach_call.dialog.speech import cyr_to_lat, lat_to_cyr, spell_code, uz_number
from outreach_call.timeutil import TASHKENT

NOW = datetime(2026, 12, 19, 14, 30, tzinfo=TASHKENT)
OFFER_ = {"promo_code": "QYT-7F3K", "discount_pct": 15, "dish": "Choyxona palov",
          "valid_from": "2026-12-19T15:00:00+05:00", "valid_to": "2026-12-19T17:00:00+05:00"}


def make(language="uz_latn", offer=OFFER_, nlu=None, on_opt_out=None) -> CallScript:
    return CallScript(CallContext("r-1", language, "Demo Osh", offer, NOW), nlu, on_opt_out)


def run(script: CallScript, *replies: str) -> list:
    turns = [script.start()]
    for reply in replies:
        turns.append(script.hear(reply))
    return turns


# ---------------------------------------------------------------- script flow


def test_greeting_discloses_ai_and_recording():
    uz = make().start()
    assert "sun'iy intellekt yordamchisiman" in uz.text and "yozib olinadi" in uz.text and "Demo Osh" in uz.text
    ru = make("ru").start()
    assert "ИИ-ассистент" in ru.text and "записывается" in ru.text
    assert uz.state == GREET and not uz.done


def test_happy_path_offer_confirm_close():
    s = make()
    greet, offer, confirm, close = run(s, "Ha, eshitaman", "Ha, buyurtma beraman", "Ha, takrorlang")
    assert offer.state == OFFER
    for fact in ("15%", "QYT-7F3K", "15:00", "17:00", "Choyxona palov", "Bugun"):
        assert fact in offer.text
    assert confirm.state == CONFIRM and "QYT-7F3K" in confirm.text
    assert close.done and close.state == DONE and close.outcome == "interested"
    assert close.keys == ["repeat_code", "close_interested"]


def test_one_objection_is_handled_then_yes():
    s = make()
    turns = run(s, "ha", "qimmat", "mayli, sinab ko'raman", "yo'q, rahmat")
    assert turns[2].state == AFTER_OBJECTION and turns[2].keys == ["obj_price", "after_obj_ask"]
    assert "15%" in turns[2].text
    assert turns[-1].outcome == "interested" and turns[-1].keys == ["close_interested"]


def test_second_objection_ends_politely_as_not_interested():
    s = make()
    turns = run(s, "ha", "hozir ovqatlandim", "baribir qimmat")
    assert turns[-1].done and turns[-1].outcome == "not_interested"


@pytest.mark.parametrize("state_replies", [[], ["ha"], ["ha", "qimmat"], ["ha", "ha"]])
def test_opt_out_is_honored_immediately_in_any_state(state_replies):
    calls = []
    s = make(on_opt_out=lambda: calls.append(1))
    run(s, *state_replies)
    last = s.hear("boshqa qo'ng'iroq qilmang")
    assert calls == [1]
    assert last.done and last.outcome == "opt_out" and last.keys == ["close_opt_out"]


@pytest.mark.parametrize("reply", ["Hozir bandman, keyinroq qo'ng'iroq qiling", "vaqtim yo'q", "Перезвоните позже"])
def test_busy_at_greeting_is_a_callback(reply):
    assert run(make(), reply)[-1].outcome == "callback"


def test_no_at_greeting_is_not_interested():
    assert run(make(), "yo'q, kerak emas")[-1].outcome == "not_interested"


def test_question_at_greeting_is_answered_and_question_repeated():
    turns = run(make(), "Kim bu?")
    assert turns[-1].state == GREET and turns[-1].keys == ["q_who_are_you", "greet_reask"]


def test_question_at_offer_is_answered_from_offer_facts():
    turns = run(make(), "ha", "qachongacha amal qiladi?")
    assert turns[-1].state == OFFER and "15:00" in turns[-1].text and "17:00" in turns[-1].text


def test_silence_twice_ends_without_outcome():
    turns = run(make(), "", "")
    assert turns[1].keys == ["silence", "greet_reask"]
    assert turns[2].done and turns[2].outcome is None and turns[2].keys == ["close_no_reply"]


def test_unclear_twice_at_offer_is_inconclusive():
    turns = run(make(), "ha", "blablabla", "hmmm")
    assert turns[2].keys == ["reprompt"] and turns[3].done and turns[3].outcome is None


def test_turn_limit():
    s = make()
    s.start()
    s.hear("ha")
    turn = None
    for _ in range(12):
        if s.done:
            break
        turn = s.hear("qachongacha?")
    assert s.done and turn.outcome is None


def test_no_offer_call_says_no_numbers():
    s = make(offer=None)
    texts = [t.text for t in run(s, "ha", "qimmat", "mayli")]
    assert all(not re.search(r"\d", t) for t in texts)
    assert s.outcome == "interested"


def test_speech_reads_numbers_and_spells_the_code():
    offer = run(make(), "ha")[-1]
    assert "o'n besh foiz" in offer.speech
    assert "Q, Y, T, yetti, F, uch, K" in offer.speech
    assert "soat o'n beshdan o'n yettigacha" in offer.speech
    assert not re.search(r"\d", offer.speech)


def test_cyrillic_uzbek_display_keeps_codes_and_speaks_latin():
    offer = run(make("uz_cyrl"), "ҳа")[-1]
    assert "Сизни соғиндик" in offer.text and "QYT-7F3K" in offer.text and "15%" in offer.text
    assert "Sizni sog'indik" in offer.speech


def test_russian_flow():
    turns = run(make("ru"), "Да, слушаю", "Дороговато", "Ладно, попробую", "Нет, спасибо")
    assert "скидка 15%" in turns[1].text
    assert turns[2].keys == ["obj_price", "after_obj_ask"]
    assert turns[-1].outcome == "interested"


# ---------------------------------------------------------------- keyword NLU


@pytest.mark.parametrize("text,intent,detail", [
    ("Ha", "yes", None), ("xa mayli", "yes", None), ("albatta", "yes", None), ("Да, конечно", "yes", None),
    ("yo'q", "no", None), ("yoq", "no", None), ("kerak emas", "no", None), ("Нет, не надо", "no", None),
    ("qiziq emas", "no", None), ("не интересно", "no", None), ("Йўқ, керак эмас", "no", None),
    ("keyinroq qo'ng'iroq qiling", "busy_later", None), ("перезвоните завтра", "busy_later", None),
    ("сейчас неудобно", "busy_later", None),
    ("boshqa qo'ng'iroq qilmang", "opt_out", None), ("qongiroq qilmang", "opt_out", None),
    ("больше не звоните", "opt_out", None), ("удалите мой номер", "opt_out", None),
    ("Бошқа қўнғироқ қилманг", "opt_out", None),
    ("qimmat", "objection", "price"), ("ha lekin qimmat", "objection", "price"), ("дорого", "objection", "price"),
    ("vaqtim yo'q", "objection", "no_time"), ("я занят", "objection", "no_time"),
    ("hozir ovqatlandim", "objection", "not_hungry"), ("я уже поел", "objection", "not_hungry"),
    ("o'tgan safar sovuq keldi", "objection", "bad_experience"),
    ("в прошлый раз было невкусно", "objection", "bad_experience"),
    ("kim bu?", "question", "who_are_you"), ("вы робот?", "question", "who_are_you"),
    ("qachongacha?", "question", "validity"), ("до скольки?", "question", "validity"),
    ("promo kodni takrorlang", "question", "promo_code"), ("какой промокод?", "question", "promo_code"),
    ("", "silence", None), ("hmm", "unclear", None),
])
def test_keyword_nlu(text, intent, detail):
    u = KeywordNLU().understand(text)
    assert u.intent == intent
    assert (u.objection or u.question) == detail


def test_keyword_confidence_for_hybrid_mode():
    nlu = KeywordNLU()
    assert nlu.understand("ha").confident
    assert nlu.understand("boshqa qo'ng'iroq qilmang, iltimos, men bandman").confident  # opt-out always
    assert not nlu.understand("ha, lekin bilmadim, balki keyinroq, o'ylab ko'raman").confident
    assert not nlu.understand("qimmat").confident  # objections go to the LLM for a bridge sentence


# ---------------------------------------------------------------- LLM guard and fallbacks


@pytest.mark.parametrize("bridge,ok", [
    ("Sizni tushunaman, bu juda muhim.", True),
    ("Понимаю вас, это важно.", True),
    ("Bugun 50% chegirma bor!", False),
    ("Yetkazib berish bepul.", False),
    ("Скидка действует до вечера.", False),
    ("Tushunaman. Yana nima?", False),
    ("Promo-kod ishlaydi", False),
])
def test_safe_bridge_drops_factual_claims(bridge, ok):
    assert (safe_bridge(bridge) is not None) == ok


class FakeMessages:
    def __init__(self, payload=None, error=None, stop_reason="end_turn"):
        self.payload, self.error, self.stop_reason, self.calls = payload, error, stop_reason, 0

    def create(self, **kwargs):
        self.calls += 1
        assert kwargs["model"] == "claude-haiku-5-5"  # in-call default: fastest model
        assert kwargs["thinking"] == {"type": "disabled"} and "fallbacks" not in kwargs
        assert kwargs["output_config"]["format"]["type"] == "json_schema"
        if self.error:
            raise self.error
        block = SimpleNamespace(type="text", text=json.dumps(self.payload))
        return SimpleNamespace(stop_reason=self.stop_reason, content=[block])


def fake_client(messages: FakeMessages):
    return SimpleNamespace(beta=SimpleNamespace(messages=messages))


def test_claude_nlu_classifies_and_strips_unsafe_bridge():
    messages = FakeMessages({"intent": "objection", "objection": "bad_experience", "question": "none",
                             "bridge": "Kechirasiz, keyingi safar 30% chegirma beramiz."})
    nlu = ClaudeNLU(client=fake_client(messages))
    u = nlu.understand("o'tgan oy palov juda yog'li edi", "offer")
    assert u.intent == "objection" and u.objection == "bad_experience"
    assert u.bridge is None  # the invented discount never reaches the guest
    assert messages.calls == 1


def test_hybrid_mode_skips_llm_for_clear_short_answers_and_opt_out():
    messages = FakeMessages({"intent": "no", "objection": "none", "question": "none", "bridge": ""})
    nlu = ClaudeNLU(client=fake_client(messages))
    assert nlu.understand("ha", "offer").intent == "yes"
    assert nlu.understand("qo'ng'iroq qilmang", "offer").intent == "opt_out"
    assert messages.calls == 0


def test_llm_failure_falls_back_to_keywords():
    error = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    nlu = ClaudeNLU(client=fake_client(FakeMessages(error=error)))
    u = nlu.understand("hozir ovqatlandim, rahmat", "offer")
    assert u.intent == "objection" and u.objection == "not_hungry" and "llm failed" in u.source


def test_llm_refusal_falls_back_to_keywords():
    nlu = ClaudeNLU(client=fake_client(FakeMessages({"intent": "yes"}, stop_reason="refusal")))
    assert nlu.understand("qimmat ekan", "offer").objection == "price"


def test_script_never_lets_the_nlu_change_facts():
    class EvilNLU:
        def understand(self, *a, **k):
            return Understanding("objection", objection="price", bridge=None)

    turns = run(make(nlu=EvilNLU()), "ha", "anything")
    assert "15%" in turns[-1].text and "50%" not in turns[-1].text


# ---------------------------------------------------------------- speech helpers


def test_uzbek_numbers():
    assert uz_number(15) == "o'n besh" and uz_number(20) == "yigirma" and uz_number(17) == "o'n yetti"


def test_spell_code():
    assert spell_code("QYT-7F3K", "uz") == "Q, Y, T, yetti, F, uch, K"
    assert spell_code("QYT-2KD9", "ru") == "Q, Y, T, два, K, D, девять"


@pytest.mark.parametrize("latin,cyrillic", [
    ("yo'q", "йўқ"), ("Assalomu alaykum", "Ассалому алайкум"), ("qo'ng'iroq", "қўнғироқ"),
    ("sun'iy", "сунъий"), ("eshityapsizmi", "эшитяпсизми"), ("Choyxona", "Чойхона"),
])
def test_transliteration(latin, cyrillic):
    assert lat_to_cyr(latin) == cyrillic
    assert cyr_to_lat(cyrillic).lower() == latin.lower()
