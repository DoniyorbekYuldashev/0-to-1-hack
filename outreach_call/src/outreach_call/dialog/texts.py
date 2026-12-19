"""Fixed call script lines (Uzbek Latin and Russian) and the facts that fill them.

Every number, price, discount, time and promo code the agent says comes from the request's `offer` through
`Facts`. The LLM never writes these lines; at most it adds a short, fact-free bridge sentence (see llm.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..timeutil import parse_time
from .speech import lat_to_cyr, ru_month, spell_code, to_latin, uz_month, uz_number, uz_ordinal

UZ: dict[str, str] = {
    "greet": "Assalomu alaykum! Men sun'iy intellekt yordamchisiman, {restaurant} nomidan qo'ng'iroq qilyapman. "
             "Suhbat yozib olinadi. Bir daqiqa gaplasha olamizmi?",
    "greet_reask": "Bir daqiqa gaplasha olamizmi?",
    "offer_intro": "Sizni sog'indik!",
    "offer_deal": "{Day_from_to}{dish_for} {pct} chegirma bor. Promo-kod: {code}.",
    "offer_ask": "Buyurtma berasizmi?",
    "offer_nodeal": "Yana buyurtma bersangiz, juda xursand bo'lamiz.",
    "offer_ask_nodeal": "Shu hafta buyurtma berasizmi?",
    "obj_price": "Tushunaman. Aynan shuning uchun sizga {pct} chegirma tayyorladik.",
    "obj_price_nodeal": "Tushunaman.",
    "obj_no_time": "Tushunaman. Taklif {day_until} amal qiladi, qulay paytda buyurtma berishingiz mumkin.",
    "obj_no_time_nodeal": "Tushunaman, qulay paytda buyurtma berishingiz mumkin.",
    "obj_not_hungry": "Muammo yo'q. Taklif {day_until} amal qiladi.",
    "obj_not_hungry_nodeal": "Muammo yo'q, qulay paytda buyurtma berishingiz mumkin.",
    "obj_bad_experience": "Kechirasiz, bunday bo'lganidan afsusdamiz. Fikringizni restoranga yetkazaman.",
    "obj_other": "Tushunaman.",
    "after_obj_ask": "Promo-kod bilan sinab ko'rasizmi?",
    "after_obj_ask_nodeal": "Yana bir bor buyurtma berib ko'rasizmi?",
    "confirm": "Ajoyib! Promo-kodingiz: {code}. Buyurtma berishda kiriting. Kodni takrorlaymi?",
    "confirm_nodeal": "Ajoyib, sizni kutamiz!",
    "repeat_code": "Takrorlayman: {code}.",
    "close_interested": "Yoqimli ishtaha! Xayr!",
    "close_not_interested": "Tushunarli, vaqtingiz uchun rahmat. Xayr!",
    "close_callback": "Tushunarli, boshqa vaqt bog'lanamiz. Rahmat, xayr!",
    "close_opt_out": "Tushunarli, sizga boshqa qo'ng'iroq qilmaymiz. Bezovta qilganim uchun uzr. Xayr!",
    "close_no_reply": "Aloqa yomon shekilli. Keyinroq bog'lanamiz. Xayr!",
    "close_inconclusive": "Vaqtingiz uchun rahmat. Xayr!",
    "reprompt": "Kechirasiz, yaxshi eshitmadim. Takrorlay olasizmi?",
    "silence": "Allo, eshityapsizmi?",
    "q_who_are_you": "Men sun'iy intellekt yordamchisiman, {restaurant} nomidan qo'ng'iroq qilyapman.",
    "q_validity": "Taklif {day_from_to} amal qiladi.",
    "q_validity_nodeal": "Taklif muddati haqida aniq ma'lumotim yo'q.",
    "q_offer_details": "{Dish_for} {pct} chegirma.",
    "q_offer_details_nodeal": "Bu safar maxsus chegirma yo'q, shunchaki sizni sog'indik.",
    "q_promo_code": "Promo-kod: {code}.",
    "q_promo_code_nodeal": "Bu safar promo-kod yo'q.",
    "q_how_to_order": "Odatdagidek buyurtma bering va promo-kodni kiriting.",
    "q_how_to_order_nodeal": "Odatdagidek buyurtma berishingiz mumkin.",
    "q_other": "Bu savolga aniq javob bera olmayman, restoran operatori yordam beradi.",
}

RU: dict[str, str] = {
    "greet": "Здравствуйте! Я ИИ-ассистент, звоню от имени «{restaurant}». Разговор записывается. "
             "Удобно говорить минутку?",
    "greet_reask": "Удобно говорить минутку?",
    "offer_intro": "Мы по вам соскучились!",
    "offer_deal": "{Day_from_to}{dish_for} скидка {pct}. Промокод: {code}.",
    "offer_ask": "Хотите заказать?",
    "offer_nodeal": "Будем очень рады вашему заказу.",
    "offer_ask_nodeal": "Закажете на этой неделе?",
    "obj_price": "Понимаю. Именно поэтому мы подготовили для вас скидку {pct}.",
    "obj_price_nodeal": "Понимаю.",
    "obj_no_time": "Понимаю. Предложение действует {day_until}, закажите, когда будет удобно.",
    "obj_no_time_nodeal": "Понимаю, закажите, когда будет удобно.",
    "obj_not_hungry": "Ничего страшного. Предложение действует {day_until}.",
    "obj_not_hungry_nodeal": "Ничего страшного, закажите, когда будет удобно.",
    "obj_bad_experience": "Простите, нам очень жаль. Я передам ваш отзыв ресторану.",
    "obj_other": "Понимаю.",
    "after_obj_ask": "Попробуете по промокоду?",
    "after_obj_ask_nodeal": "Попробуете заказать ещё раз?",
    "confirm": "Отлично! Ваш промокод: {code}. Укажите его при заказе. Повторить код?",
    "confirm_nodeal": "Отлично, будем ждать!",
    "repeat_code": "Повторяю: {code}.",
    "close_interested": "Приятного аппетита! До свидания!",
    "close_not_interested": "Хорошо, спасибо за ваше время. До свидания!",
    "close_callback": "Хорошо, свяжемся в другой раз. Спасибо, до свидания!",
    "close_opt_out": "Хорошо, мы больше не будем вам звонить. Извините за беспокойство. До свидания!",
    "close_no_reply": "Кажется, плохая связь. Свяжемся позже. До свидания!",
    "close_inconclusive": "Спасибо за ваше время. До свидания!",
    "reprompt": "Извините, вас плохо слышно. Повторите, пожалуйста?",
    "silence": "Алло, вы меня слышите?",
    "q_who_are_you": "Я ИИ-ассистент, звоню от имени «{restaurant}».",
    "q_validity": "Предложение действует {day_from_to}.",
    "q_validity_nodeal": "Точного срока у меня нет.",
    "q_offer_details": "{Dish_for} скидка {pct}.",
    "q_offer_details_nodeal": "В этот раз без скидки, мы просто по вам соскучились.",
    "q_promo_code": "Промокод: {code}.",
    "q_promo_code_nodeal": "В этот раз промокода нет.",
    "q_how_to_order": "Закажите как обычно и укажите промокод.",
    "q_how_to_order_nodeal": "Закажите как обычно.",
    "q_other": "На этот вопрос я точно не отвечу, с ним поможет оператор ресторана.",
}


# Interview call ("why did you stop ordering?"): no offer, no discount, no price, no promo code is ever said.
# Uses greet, greet_reask, silence, q_who_are_you, close_not_interested and close_opt_out from above as well.
IV_UZ: dict[str, str] = {
    "iv_ask_why": "Sezdikki, siz ancha vaqtdan beri {restaurant} orqali buyurtma bermayapsiz. "
                  "Buning sababini aytib bera olasizmi? Ochiq aytavering, tanqid ham biz uchun foydali.",
    "iv_ask_why_again": "Buyurtma bermay qo'yganingizga nima sabab bo'ldi?",
    "iv_listening": "Eshitaman.",
    "iv_ack_sorry": "Kechirasiz, bunday bo'lganidan afsusdamiz.",
    "iv_ack": "Tushunarli, rahmat.",
    "iv_ack_refused": "Tushunaman, muammo yo'q.",
    "iv_probe_food": "Qaysi taom edi, eslay olasizmi?",
    "iv_probe_delivery": "Bu taxminan qachon bo'lgan va qaysi filialdan buyurtma bergan edingiz?",
    "iv_probe_pull": "Hozir qayerdan buyurtma beryapsiz?",
    "iv_probe_switch": "U yerda sizga nimasi ko'proq yoqyapti?",
    "iv_probe_one_change": "Agar {restaurant}da bitta narsani o'zgartira olsangiz, nimani o'zgartirardingiz?",
    "iv_probe_other": "Biroz batafsilroq aytib bera olasizmi?",
    "iv_thanks": "Rahmat, buni albatta restoranga yetkazaman.",
    "iv_ask_callback": "Shu masala bo'yicha menejer siz bilan bog'lansa maylimi?",
    "iv_ask_callback_again": "Menejer siz bilan bog'lansinmi, ha yoki yo'q?",
    "iv_close_callback": "Rahmat! Menejer siz bilan bog'lanadi. Xayr!",
    "iv_close_thanks": "Fikringiz uchun katta rahmat, bu biz uchun juda muhim. Xayr!",
    "iv_close_busy": "Tushunarli, sizni bezovta qilmaymiz. Rahmat, xayr!",
    "iv_close_no_reply": "Aloqa yomon shekilli. Vaqtingiz uchun rahmat, xayr!",
    "iv_q_robot": "Ha, men sun'iy intellekt yordamchisiman. Javoblaringizni restoran jamoasi o'qiydi.",
    "iv_q_price": "Narxlar bo'yicha menejer aniq aytib beradi. Men faqat fikringizni bilish uchun qo'ng'iroq qildim.",
    "iv_human_ok": "Albatta, menejerga aytaman, u siz bilan bog'lanadi.",
    "iv_human_ask": "Unga nimani yetkazay: nega buyurtma bermay qo'ydingiz?",
    "iv_close_human": "Rahmat, buni restoranga yetkazaman, menejer siz bilan bog'lanadi. Xayr!",
    "iv_close_short": "Fikringiz uchun rahmat, xayr!",
}

IV_RU: dict[str, str] = {
    "iv_ask_why": "Мы заметили, что вы давно не заказывали в «{restaurant}». Подскажите, пожалуйста, почему? "
                  "Говорите как есть, критика нам тоже очень помогает.",
    "iv_ask_why_again": "Почему вы перестали у нас заказывать?",
    "iv_listening": "Слушаю вас.",
    "iv_ack_sorry": "Простите, нам очень жаль, что так вышло.",
    "iv_ack": "Понятно, спасибо.",
    "iv_ack_refused": "Понимаю, ничего страшного.",
    "iv_probe_food": "Подскажите, какое это было блюдо?",
    "iv_probe_delivery": "Примерно когда это было и из какого филиала?",
    "iv_probe_pull": "А где вы сейчас заказываете?",
    "iv_probe_switch": "А что вам там нравится больше?",
    "iv_probe_one_change": "А если бы вы могли изменить в «{restaurant}» одну вещь, что бы это было?",
    "iv_probe_other": "Можете рассказать чуть подробнее?",
    "iv_thanks": "Спасибо, я обязательно передам это ресторану.",
    "iv_ask_callback": "Можно, чтобы менеджер связался с вами по этому поводу?",
    "iv_ask_callback_again": "Менеджеру связаться с вами, да или нет?",
    "iv_close_callback": "Спасибо! Менеджер с вами свяжется. До свидания!",
    "iv_close_thanks": "Большое спасибо за ваш отзыв, это очень важно для нас. До свидания!",
    "iv_close_busy": "Понимаю, не будем вас беспокоить. Спасибо, до свидания!",
    "iv_close_no_reply": "Кажется, плохая связь. Спасибо за ваше время, до свидания!",
    "iv_q_robot": "Да, я ИИ-ассистент. Ваши ответы прочитает команда ресторана.",
    "iv_q_price": "По ценам точно подскажет менеджер. Я звоню только узнать ваше мнение.",
    "iv_human_ok": "Конечно, я передам менеджеру, он с вами свяжется.",
    "iv_human_ask": "Что ему передать: почему вы перестали заказывать?",
    "iv_close_human": "Спасибо, я передам это ресторану, и менеджер с вами свяжется. До свидания!",
    "iv_close_short": "Спасибо за ваш отзыв, до свидания!",
}

# Lines the interview script may say (shared ones included), for tests and the TTS cache.
IV_SHARED_KEYS = ("greet", "greet_reask", "silence", "q_who_are_you", "close_not_interested", "close_opt_out")
UZ.update(IV_UZ)
RU.update(IV_RU)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


@dataclass
class Facts:
    """Slot values, in two forms: `display` (transcript) and `spoken` (what the TTS voice reads)."""

    has_deal: bool
    display: dict[str, str]
    spoken: dict[str, str]

    @classmethod
    def build(cls, lang: str, restaurant: str, offer: dict | None, now: datetime) -> "Facts":
        offer = offer if isinstance(offer, dict) else None
        pct = offer.get("discount_pct") if offer else None
        code = str(offer.get("promo_code") or "") if offer else ""
        has_deal = bool(offer) and isinstance(pct, (int, float)) and pct > 0
        dish = str(offer.get("dish") or "") if offer else ""
        start = parse_time(offer.get("valid_from")) if offer else None
        end = parse_time(offer.get("valid_to")) if offer else None
        d: dict[str, str] = {"restaurant": restaurant}
        s: dict[str, str] = {"restaurant": to_latin(restaurant) if lang == "uz" else restaurant}
        if has_deal:
            pct_i = int(pct)
            d["pct"] = f"{pct_i}%"
            s["pct"] = f"{uz_number(pct_i)} foiz" if lang == "uz" else f"{pct_i} процентов"
            d["code"] = code or "-"
            s["code"] = spell_code(code, lang) if code else ""
        d_day, s_day = _day(lang, start or end, now)
        d_range, s_range = _range(lang, start, end)
        d_until, s_until = _until(lang, end)
        for target, day, rng, until in ((d, d_day, d_range, d_until), (s, s_day, s_range, s_until)):
            day_from_to = " ".join(x for x in (day, rng) if x)
            target["day_from_to"] = day_from_to
            target["Day_from_to"] = _cap(day_from_to) + " " if day_from_to else ""
            target["day_until"] = " ".join(x for x in (day, until) if x) or ("shu kunlarda" if lang == "uz" else "в ближайшие дни")
        for target, name in ((d, dish), (s, to_latin(dish) if lang == "uz" else dish)):
            if lang == "uz":
                target["dish_for"] = f"{name} uchun" if name else "sizga"
            else:
                target["dish_for"] = f"на {name}" if name else "для вас"
            target["Dish_for"] = _cap(target["dish_for"])
        return cls(has_deal=has_deal, display=d, spoken=s)


def _day(lang: str, moment: datetime | None, now: datetime) -> tuple[str, str]:
    if moment is None:
        return "", ""
    delta = (moment.date() - now.date()).days
    if lang == "uz":
        if delta == 0:
            return "bugun", "bugun"
        if delta == 1:
            return "ertaga", "ertaga"
        return f"{moment.day}-{uz_month(moment.month)}", f"{uz_ordinal(moment.day)} {uz_month(moment.month)}"
    if delta == 0:
        return "сегодня", "сегодня"
    if delta == 1:
        return "завтра", "завтра"
    text = f"{moment.day} {ru_month(moment.month)}"
    return text, text


def _uz_clock(moment: datetime) -> str:
    words = uz_number(moment.hour)
    return words + (f" {uz_number(moment.minute)}" if moment.minute else "")


def _range(lang: str, start: datetime | None, end: datetime | None) -> tuple[str, str]:
    if lang == "uz":
        if start and end:
            return (f"soat {start:%H:%M} dan {end:%H:%M} gacha",
                    f"soat {_uz_clock(start)}dan {_uz_clock(end)}gacha")
        if end:
            return f"soat {end:%H:%M} gacha", f"soat {_uz_clock(end)}gacha"
        return "", ""
    if start and end:
        if start.minute == 0 and end.minute == 0:
            text = f"с {start.hour} до {end.hour} часов"
        else:
            text = f"с {start:%H:%M} до {end:%H:%M}"
        return text, text
    if end:
        text = f"до {end:%H:%M}"
        return text, text
    return "", ""


def _until(lang: str, end: datetime | None) -> tuple[str, str]:
    if end is None:
        return "", ""
    if lang == "uz":
        return f"soat {end:%H:%M} gacha", f"soat {_uz_clock(end)}gacha"
    text = f"до {end.hour} часов" if end.minute == 0 else f"до {end:%H:%M}"
    return text, text


def template(lang: str, key: str, has_deal: bool) -> str:
    table = UZ if lang == "uz" else RU
    if not has_deal and f"{key}_nodeal" in table:
        return table[f"{key}_nodeal"]
    return table[key]


def render(lang: str, script: str, keys: list[str], facts: Facts, bridge: str | None = None) -> tuple[str, str]:
    """Join template lines -> (display text in the guest's script, speech text for TTS)."""
    templates = [template(lang, key, facts.has_deal) for key in keys]
    speech = " ".join(t.format(**facts.spoken) for t in templates)
    if lang == "uz" and script == "cyrl":
        cyr_slots = {k: (lat_to_cyr(v) if k not in ("restaurant", "code", "dish_for", "Dish_for") else v)
                     for k, v in facts.display.items()}
        for k in ("dish_for", "Dish_for"):
            cyr_slots[k] = _cyr_dish_for(facts.display[k])
        display = " ".join(lat_to_cyr(t).format(**cyr_slots) for t in templates)
    else:
        display = " ".join(t.format(**facts.display) for t in templates)
    if bridge:
        display, speech = f"{bridge} {display}", f"{to_latin(bridge) if lang == 'uz' else bridge} {speech}"
    return display, speech


def _cyr_dish_for(value: str) -> str:
    """'Plov uchun' -> 'Plov учун': the dish name stays as given, only the Uzbek word is converted."""
    for word in ("uchun", "Uchun"):
        if value.endswith(word):
            return value[: -len(word)] + lat_to_cyr(word)
    return lat_to_cyr(value) if value in ("sizga", "Sizga") else value
