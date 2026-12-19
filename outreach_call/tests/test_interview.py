"""Interview calls ("why did you stop ordering?"): script, simulated guest, keyword insight, channel, simulate.now."""

from __future__ import annotations

import re
from datetime import datetime

import pytest

from outreach_call.dialog.insight import REASONS, keyword_insight
from outreach_call.dialog.interview import ASK_CALLBACK, ASK_WHY, DONE, GREET, PROBE, InterviewScript
from outreach_call.dialog.interview_sim import WHY, InterviewGuest
from outreach_call.dialog.nlu import KeywordNLU
from outreach_call.dialog.script import CallContext
from outreach_call.dialog.texts import IV_RU, IV_SHARED_KEYS, IV_UZ, Facts, render
from outreach_call.privacy import scrub
from outreach_call.timeutil import TASHKENT

NOW = datetime(2026, 12, 19, 11, 0, tzinfo=TASHKENT)
LANGS = ("uz_latn", "uz_cyrl", "ru")

# Replies that walk the script to each state, per language.
WALK = {
    "uz_latn": ["Ha, gapiring", "Oxirgi safar ovqat bir yarim soatda keldi, osh sovib qolgan edi",
                "O'tgan oy, Chilonzor filialidan", "Ha, mayli"],
    "uz_cyrl": ["Ҳа, гапиринг", "Охирги сафар овқат бир ярим соатда келди, ош совиб қолган эди",
                "Ўтган ой, Чилонзор филиалидан", "Ҳа, майли"],
    "ru": ["Да, слушаю", "В последний раз везли полтора часа, плов был холодный",
           "В прошлом месяце, филиал «Чиланзар»", "Да, пусть свяжутся"],
}
OPT_OUT = {"uz_latn": "Menga boshqa qo'ng'iroq qilmang", "uz_cyrl": "Менга бошқа қўнғироқ қилманг",
           "ru": "Больше мне не звоните"}
BANNED = re.compile(r"%|\d|promo|chegirma|скидк|промокод|taklif|предложени|акци|so'm|сум\b", re.IGNORECASE)


def make(language="uz_latn", on_opt_out=None, restaurant="Lazzat") -> InterviewScript:
    return InterviewScript(CallContext("r-1", language, restaurant, None, NOW), None, on_opt_out)


def run(script, *replies):
    turns = [script.start()]
    for reply in replies:
        turns.append(script.hear(reply))
    return turns


# ---------------------------------------------------------------- script


@pytest.mark.parametrize("language", LANGS)
def test_interview_happy_path(language):
    s = make(language)
    turns = run(s, *WALK[language])
    assert [t.state for t in turns] == [GREET, ASK_WHY, PROBE, ASK_CALLBACK, DONE]
    assert "Lazzat" in turns[0].text and "Lazzat" in turns[1].text
    assert turns[2].keys == ["iv_ack_sorry", "iv_probe_delivery"]  # delivery complaint -> "when, which branch?"
    assert turns[-1].done and turns[-1].outcome == "interviewed" and turns[-1].keys == ["iv_close_callback"]
    assert s.wants_callback is True
    if language == "uz_cyrl":
        assert "Сездикки" in turns[1].text and "Sezdikki" in turns[1].speech  # Cyrillic shown, Latin spoken
    insight = keyword_insight(s.transcript, language=language, now=NOW)
    assert insight["reason"] == "late_delivery"
    assert insight["details"]["branch"] == "Chilonzor" and insight["details"]["dish"] == "Osh"
    assert insight["details"]["approx_date"] == "2026-11"
    assert "food arrived cold" in insight["details"]["note"]
    assert insight["wants_callback"] is True and insight["language"] == language
    assert insight["source"] == "keywords" and insight["model"] is None and insight["sentiment"] == "negative"


@pytest.mark.parametrize("language", LANGS)
@pytest.mark.parametrize("steps", [0, 1, 2, 3])
def test_opt_out_is_honored_in_every_state(language, steps):
    calls = []
    s = make(language, on_opt_out=lambda: calls.append(1))
    run(s, *WALK[language][:steps])
    last = s.hear(OPT_OUT[language])
    assert calls == [1]
    assert last.done and last.outcome == "opt_out" and last.keys == ["close_opt_out"]


@pytest.mark.parametrize("language,reply,close", [
    ("uz_latn", "Yo'q, rahmat", "close_not_interested"),
    ("uz_latn", "Hozir bandman", "iv_close_busy"),
    ("uz_cyrl", "Йўқ, керак эмас", "close_not_interested"),
    ("ru", "Нет, спасибо", "close_not_interested"),
    ("ru", "Извините, я сейчас занят", "iv_close_busy"),
])
def test_declined_at_greet(language, reply, close):
    s = make(language)
    last = run(s, reply)[-1]
    assert last.done and last.outcome == "declined" and last.keys == [close]
    assert keyword_insight(s.transcript, language=language) is None


@pytest.mark.parametrize("language,refusal", [("uz_latn", "Aytmayman"), ("ru", "Не хочу об этом говорить")])
def test_refusal_skips_the_probe(language, refusal):
    s = make(language)
    turns = run(s, WALK[language][0], refusal, WALK[language][3])
    assert turns[2].state == ASK_CALLBACK and turns[2].keys == ["iv_ack_refused", "iv_ask_callback"]
    assert turns[-1].outcome == "declined"
    assert keyword_insight(s.transcript, language=language) is None


def test_silence_twice_closes():
    s = make()
    assert run(s, "", "")[-1].outcome is None
    s = make()
    turns = run(s, "ha", "Narxlaringiz juda qimmat bo'lib ketdi", "", "")
    assert turns[-1].done and turns[-1].keys == ["iv_close_no_reply"] and turns[-1].outcome == "interviewed"
    assert turns[3].keys == ["silence", "iv_probe_pull"]  # first silence: ask the probe again


@pytest.mark.parametrize("language,price,where", [
    ("uz_latn", "Narxlaringiz juda qimmat bo'lib ketdi", "Hozir Evos'dan olamiz"),
    ("ru", "У вас стало слишком дорого", "Сейчас заказываем в другом месте"),
])
def test_price_reason_gets_the_pull_question_not_a_price_question(language, price, where):
    s = make(language)
    turns = run(s, WALK[language][0], price, where, WALK[language][3])
    assert turns[2].keys == ["iv_ack", "iv_probe_pull"]
    assert keyword_insight(s.transcript, language=language, now=NOW)["reason"] == "price"


@pytest.mark.parametrize("language,fine,change", [
    ("uz_latn", "Hammasi joyida edi, shunchaki buyurtma bermay qo'ydim", "Har safar soatlab kutmasak bo'lardi"),
    ("ru", "Всё было нормально, просто перестал заказывать", "Чтобы доставку не ждать по полтора часа"),
])
def test_everything_fine_gets_one_change_question(language, fine, change):
    s = make(language)
    turns = run(s, WALK[language][0], fine, change, WALK[language][3])
    assert turns[2].keys == ["iv_ack", "iv_probe_one_change"] and turns[2].state == PROBE
    assert "Lazzat" in turns[2].text
    insight = keyword_insight(s.transcript, language=language, now=NOW)
    assert insight["reason"] == "late_delivery"  # the "one change" answer carries the real reason


@pytest.mark.parametrize("language,robot,price", [
    ("uz_latn", "Siz robotmisiz?", "Narxi qancha turadi?"),
    ("uz_cyrl", "Сиз роботмисиз?", "Нархи қанча туради?"),
    ("ru", "Вы робот?", "А сколько стоит?"),
])
def test_robot_and_price_questions_get_fixed_answers_then_the_question_again(language, robot, price):
    s = make(language)
    turns = run(s, WALK[language][0], robot, price)
    assert turns[2].keys == ["iv_q_robot", "iv_ask_why_again"] and turns[2].state == ASK_WHY
    assert turns[3].keys == ["iv_q_price", "iv_ask_why_again"] and turns[3].state == ASK_WHY
    third = s.hear(price)  # at most two side questions per call, then the reply counts as an answer
    assert third.state == PROBE


@pytest.mark.parametrize("language,human", [
    ("uz_latn", "Men odam bilan gaplashmoqchiman"),
    ("uz_cyrl", "Оператор билан гаплашмоқчиман"),  # "operator" alone is a complaint word: the verb decides
    ("ru", "Соедините меня с живым человеком"),
])
def test_asking_for_a_person_promises_the_callback_and_skips_asking_again(language, human):
    s = make(language)
    turns = run(s, WALK[language][0], human, WALK[language][1], WALK[language][2])
    assert turns[2].keys == ["iv_human_ok", "iv_human_ask"] and turns[2].state == ASK_WHY
    assert turns[-1].done and turns[-1].keys == ["iv_close_human"]
    assert turns[-1].outcome == "interviewed"
    insight = keyword_insight(s.transcript, language=language, now=NOW)
    assert insight["reason"] == "late_delivery" and insight["wants_callback"] is True


def test_person_request_after_the_reason_closes_with_callback():
    s = make()
    last = run(s, *WALK["uz_latn"][:2], "Menejer bilan gaplashmoqchiman")[-1]
    assert last.done and last.keys == ["iv_human_ok", "iv_close_short"] and last.outcome == "interviewed"


def test_side_question_detectors():
    from outreach_call.dialog.interview import asks_if_robot, asks_price, says_all_fine, wants_human

    assert wants_human("Tirik odam bilan gaplashsam bo'ladimi?") and wants_human("Позовите менеджера")
    assert not wants_human("Operator javob bermadi") and not wants_human("Siz odammisiz?")
    assert asks_if_robot("Siz odammisiz?") and asks_if_robot("Это бот?")
    assert asks_price("Есть ли скидки?") and not asks_price("Narxi qancha bo'lib ketdi")
    assert says_all_fine("Hammasi yaxshi edi") and not says_all_fine("Hammasi yaxshi edi, faqat kuryer qo'pol")


def test_price_complaint_is_not_a_price_question():
    s = make()
    turns = run(s, "ha", "Narxi qancha bo'lib ketdi, juda qimmat")
    assert turns[2].state == PROBE and turns[2].keys == ["iv_ack", "iv_probe_pull"]


def test_reason_said_together_with_opt_out_is_kept():
    s = make()
    last = run(s, "ha", "Kuryer qo'pol edi, menga boshqa qo'ng'iroq qilmang")[-1]
    assert last.outcome == "opt_out"
    assert keyword_insight(s.transcript, language="uz_latn")["reason"] == "courier_behaviour"


def test_courier_did_not_call_is_not_an_opt_out():
    nlu = KeywordNLU()
    assert nlu.understand("kuryer qo'ng'iroq qilmadi").intent != "opt_out"
    assert nlu.understand("курьер не звонил").intent != "opt_out"
    assert nlu.understand("qo'ng'iroq qilmang").intent == "opt_out"
    assert nlu.understand("не звоните мне").intent == "opt_out"


def _all_interview_lines():
    keys = [*IV_UZ, *IV_SHARED_KEYS]
    for language in LANGS:
        lang = "ru" if language == "ru" else "uz"
        facts = Facts.build(lang, "Lazzat", None, NOW)
        for key in (keys if lang == "uz" else [*IV_RU, *IV_SHARED_KEYS]):
            text, speech = render(lang, "latn" if language == "uz_latn" else "cyrl", [key], facts)
            yield key, text, speech


def test_no_interview_line_mentions_an_offer():
    for key, text, speech in _all_interview_lines():
        assert not BANNED.search(text), (key, text)
        assert not BANNED.search(speech), (key, speech)


# ---------------------------------------------------------------- simulated guest + keyword extraction


def _simulate(language, reason, variant, detail=None, wants_callback=True):
    s = make(language)
    guest = InterviewGuest(reason=reason, language=language, variant=variant, detail=detail,
                           wants_callback=wants_callback)
    turn = s.start()
    while not turn.done:
        turn = s.hear(guest.reply(s.state, turn.keys))
    return s


@pytest.mark.parametrize("language", LANGS)
def test_keyword_extractor_accuracy_on_simulated_answers(language):
    lang = "ru" if language == "ru" else "uz"
    total = correct = 0
    for reason in REASONS:
        variants = WHY[reason][lang]
        assert len(variants) >= 3
        for variant in range(len(variants)):
            s = _simulate(language, reason, variant, {"dish": None, "branch": None, "approx_date": "2026-11-20"})
            for line in s.transcript:  # the agent never mentions an offer, whatever the guest says
                if line["role"] == "agent":
                    assert not BANNED.search(line["text"]), line["text"]
            insight = keyword_insight(s.transcript, language=language, now=NOW)
            total += 1
            correct += bool(insight) and insight["reason"] == reason
    assert correct / total >= 0.85, f"{language}: {correct}/{total}"
    assert correct < total  # the bank has deliberately vague answers


@pytest.mark.parametrize("language", LANGS)
def test_simulated_details_reach_the_insight(language):
    detail = {"dish": "Lag'mon", "branch": "Yunusobod", "approx_date": "2026-11-14"}
    s = _simulate(language, "food_quality", 0, detail, wants_callback=False)
    insight = keyword_insight(s.transcript, language=language, now=NOW)
    assert insight["reason"] == "food_quality" and insight["details"]["dish"] == "Lag'mon"
    assert insight["wants_callback"] is False
    s = _simulate(language, "late_delivery", 0, detail)
    insight = keyword_insight(s.transcript, language=language, now=NOW)
    assert insight["details"]["branch"] == "Yunusobod" and insight["details"]["approx_date"] == "2026-11-14"


def test_phone_numbers_are_scrubbed_from_transcript_and_quote_but_dates_stay():
    s = make()
    run(s, "ha", "Kuryer qo'pol edi, mening raqamim +998 00 123 45 67, 2026-11-14 kuni bo'lgan", "yo'q", "yo'q")
    guest_text = " ".join(line["text"] for line in s.transcript if line["role"] == "guest")
    assert "123 45" not in guest_text and "*** **" in guest_text
    insight = keyword_insight(s.transcript, language="uz_latn", now=NOW)
    assert "123 45" not in insight["quote"] and "2026-11-14" in insight["quote"]
    assert insight["details"]["approx_date"] is None or "*" not in insight["details"]["approx_date"]
    assert len(insight["quote"]) <= 160
    assert scrub("2026-11-14") == "2026-11-14" and "***" in scrub("+998 00 123 45 67")


# ---------------------------------------------------------------- channel


def interview_req(req, **changes):
    data = req(purpose="interview", restaurant_name="Lazzat", offer=None, send_at=None,
               simulate={"persona": "interview", "reason": "late_delivery", "answer": "answers",
                         "wants_callback": True, "detail": {"dish": "Osh", "branch": "Chilonzor",
                                                            "approx_date": None}})
    data.update(changes)
    return data


def test_result_carries_purpose_and_insight(channel, req):
    result = channel.send(interview_req(req))
    assert result["status"] == "completed" and result["purpose"] == "interview"
    assert result["outcome"] == "interviewed"
    insight = result["insight"]
    assert set(insight) == {"reason", "details", "sentiment", "summary", "quote", "wants_callback", "language",
                            "source", "model", "confidence", "quote_verified", "evidence_lines", "keyword_reason",
                            "needs_check", "checks"}
    assert insight["quote_verified"] is True and insight["needs_check"] is False
    assert set(insight["details"]) == {"dish", "branch", "approx_date", "note"}
    assert insight["reason"] == "late_delivery" and insight["source"] == "keywords"
    assert insight["wants_callback"] is True
    assert channel.status("r-1") == result
    assert "Lazzat" in channel.transcript("r-1")[0]["text"]
    offer = channel.send(req(request_id="r-2", guest_ref="g-2"))
    assert offer["purpose"] == "offer" and "insight" not in offer


def test_interview_ignores_the_offer(channel, req):
    result = channel.send(interview_req(req, offer={"promo_code": "QYT-7F3K", "discount_pct": 15, "dish": "Osh",
                                                    "valid_to": "2026-12-18T10:00:00+05:00"}))  # expired: ignored
    assert result["status"] == "completed"
    for line in channel.transcript("r-1"):
        if line["role"] == "agent":
            assert not BANNED.search(line["text"]) and "QYT" not in line["text"]


def test_restaurant_name_is_said_in_offer_calls_too(channel, req):
    channel.send(req(restaurant_name="Lazzat", simulate={"persona": "interested"}))
    assert "Lazzat" in channel.transcript("r-1")[0]["text"]


@pytest.mark.parametrize("answer,status,outcome", [
    ("no_answer", "no_answer", None), ("declined", "completed", "declined"), ("opt_out", "completed", "opt_out"),
])
def test_simulated_interview_personas(channel, req, answer, status, outcome):
    sim = {"persona": "interview", "reason": "price", "answer": answer}
    result = channel.send(interview_req(req, simulate=sim))
    assert result["status"] == status and result["outcome"] == outcome and result["insight"] is None
    if answer == "opt_out":  # a simulated opt-out blocks simulated calls only
        assert channel.check(interview_req(req, request_id="r-9"))["reason"] == "opted_out"
        assert not channel.store.is_opted_out("g-1", include_dry_run=False)


def test_default_answer_and_reason_are_deterministic(channel, req):
    sim = {"persona": "interview"}
    first = channel.send(interview_req(req, simulate=sim))
    other = channel.send(interview_req(req, request_id="r-1", simulate=sim))
    assert first == other  # idempotent by request_id


def test_invalid_purpose_is_refused(channel, req):
    assert channel.check(req(purpose="survey"))["reason"] == "invalid_request"
    assert channel.send(req(purpose="survey"))["purpose"] == "survey"


def test_simulated_clock_places_a_dry_run_call_at_night(channel, req, clock):
    clock.set("2026-12-19T23:30:00+05:00")  # real clock: night
    morning = interview_req(req, simulate={"now": "2026-12-19T11:00:00+05:00", "persona": "interview",
                                           "reason": "price", "answer": "answers"})
    assert channel.check(morning) == {"allowed": True, "reason": None}
    result = channel.send(morning)
    assert result["status"] == "completed"
    assert all(e["at"].startswith("2026-12-19T11:00") for e in result["events"])
    evening = interview_req(req, request_id="r-2", guest_ref="g-2",
                            simulate={"now": "2026-12-19T19:00:00+05:00", "persona": "interview"})
    blocked = channel.send(evening)
    assert blocked["status"] == "blocked" and blocked["reason"] == "quiet_hours"
    # without simulate.now the real (night) clock rules
    assert channel.send(interview_req(req, request_id="r-3", guest_ref="g-3"))["reason"] == "quiet_hours"
    # the frequency cap is judged on the simulated clock too
    again = interview_req(req, request_id="r-4", simulate={"now": "2026-12-20T11:00:00+05:00"})
    assert channel.send(again)["reason"] == "frequency_cap"


def test_simulated_clock_is_ignored_for_live_requests_and_validated(make_channel, req, clock):
    clock.set("2026-12-19T23:30:00+05:00")
    channel = make_channel()
    live = interview_req(req, dry_run=False, simulate={"now": "2026-12-19T11:00:00+05:00"})
    channel.settings.dry_run = False
    assert channel.check(live)["reason"] == "quiet_hours"
    channel.settings.dry_run = True
    assert channel.check(interview_req(req, simulate={"now": "not a time"}))["reason"] == "invalid_request"


def test_simulated_clock_jumps_to_a_later_slot(channel, req, clock):
    clock.set("2026-12-19T23:30:00+05:00")
    later = interview_req(req, send_at="2026-12-19T15:00:00+05:00",
                          simulate={"now": "2026-12-19T11:00:00+05:00", "persona": "interview", "answer": "answers"})
    result = channel.send(later)
    assert result["status"] == "completed"
    assert result["events"][0]["at"].startswith("2026-12-19T11:00") and result["events"][-1]["at"].startswith(
        "2026-12-19T15:00")


@pytest.mark.parametrize("text, reason", [
    ("Курьер вёз почти два часа, плов приехал холодный", "late_delivery"),  # courier mentioned, delivery was late
    ("Kuryer ikki soat olib keldi, osh sovib qolgan edi", "late_delivery"),
    ("Kuryer qo'pol gapirdi", "courier_behaviour"),
    ("Курьер нагрубил мне", "courier_behaviour"),
])
def test_courier_mention_vs_rudeness(text, reason):
    from outreach_call.dialog.insight import guess_reason, make_quote
    assert guess_reason(text)[0] == reason
    assert make_quote(["Kech keldi", "Chilonzor filiali"]) == "Kech keldi. Chilonzor filiali"
