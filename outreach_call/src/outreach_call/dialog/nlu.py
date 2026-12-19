"""Understanding a guest's reply: intents + a keyword matcher for Uzbek (Latin/Cyrillic) and Russian.

The keyword matcher runs on every turn: it is the offline fallback, the source of truth for opt-outs (an opt-out
is never missed because an LLM call failed), and it answers clear short replies in hybrid mode without an LLM.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from .speech import cyr_to_lat, normalize_apostrophes

INTENTS = ("yes", "no", "busy_later", "opt_out", "objection", "question", "unclear", "silence")
OBJECTIONS = ("price", "no_time", "not_hungry", "bad_experience", "other")
QUESTIONS = ("who_are_you", "offer_details", "validity", "promo_code", "how_to_order", "other")


@dataclass
class Understanding:
    intent: str
    objection: str | None = None
    question: str | None = None
    bridge: str | None = None  # optional short, fact-free sentence from the LLM (validated)
    source: str = "keywords"
    ms: int = 0
    confident: bool = False
    matched: list[str] = field(default_factory=list)


def _rx(patterns: list[str]) -> re.Pattern:
    # In Uzbek patterns an apostrophe is optional: STT often drops it ("yoq" for "yo'q").
    body = "|".join(p.replace("'", "'?") for p in patterns)
    return re.compile(rf"(?<![\w'])(?:{body})", re.IGNORECASE)


# Uzbek, matched on Latin text (Cyrillic input is transliterated first).
_UZ = {
    # "qilma(?!d|g)": "qo'ng'iroq qilmang/qilmasin" is an opt-out, "kuryer qo'ng'iroq qilmadi/qilmagan" is not.
    "opt_out": [r"qo'ng'iroq qilma(?!d|g)", r"telefon qilma(?!d|g)", r"bezovta qilma", r"raqam\w*ni o'chir",
                r"ro'yxatdan o'chir", r"stop\b", r"to'xtating", r"qo'ng'iroq qilib yurma", r"boshqa chiqarma"],
    "busy_later": [r"keyinroq", r"keyin (?:qo'ng'iroq|telefon|gaplash|tel)", r"boshqa (?:payt|vaqt|safar|kun)",
                   r"ertaga", r"kechroq", r"hozir emas", r"hozir gaplasha olmayman", r"hozir gaplasholmayman",
                   r"qayta qo'ng'iroq", r"keyin\b"],
    "obj_no_time": [r"band\w*", r"vaqtim yo'q", r"vaqt yo'q", r"ulgurma\w*", r"shoshyapman", r"ishdaman",
                    r"rulda\w*", r"majlis\w*"],
    "obj_price": [r"qimmat\w*", r"pulim yo'q", r"pul yo'q", r"arzon emas", r"narx\w*"],
    "obj_not_hungry": [r"to'qman", r"ovqatlandim", r"yedim", r"och emasman", r"ishtaham yo'q",
                       r"tushlik qildim", r"parhez\w*"],
    "obj_bad_experience": [r"o'tgan (?:safar|gal|safargi|haftada)", r"mazasiz", r"sovuq (?:keldi|edi)", r"kechik\w*",
                           r"yoqmadi", r"yomon (?:edi|bo'ldi|keldi)", r"shikoyat\w*"],
    "q_who_are_you": [r"kim\b", r"kimsiz", r"robot\w*", r"sun'iy", r"qayerdan", r"qaysi restoran"],
    "q_validity": [r"qachongacha", r"qachon\b", r"nechagacha", r"soat nech\w*", r"muddat\w*", r"amal qiladimi"],
    "q_promo_code": [r"promo\w*", r"kod\w*", r"takrorla\w*"],
    "q_offer_details": [r"qanaqa (?:taom|ovqat|chegirma)", r"qaysi (?:taom|ovqat)", r"nima (?:taklif|chegirma)",
                        r"chegirma qancha", r"necha foiz", r"nima dedingiz"],
    "q_how_to_order": [r"qanday buyurtma", r"qayerdan buyurtma", r"yetkazib", r"dostavka", r"qanday qilib"],
    "no": [r"yo'q", r"kerak emas", r"kerakmas", r"shart emas", r"qiziq emas", r"qiziqmayman", r"xohlamayman",
           r"istamayman", r"hojati yo'q", r"rad etaman"],
    "yes": [r"ha\b", r"xa\b", r"haa+\b", r"albatta", r"mayli", r"bo'ladi", r"xo'p", r"ok\b", r"okey", r"aytavering",
            r"gapiring", r"eshitaman", r"eshityapman", r"buyurtma (?:beraman|qilaman)", r"olaman", r"zo'r",
            r"qiziq\b", r"sinab ko'raman", r"yaxshi", r"roziman", r"kelishdik", r"qani\b", r"bemalol"],
}

# Russian, matched on the lowercased original.
_RU = {
    # "не звоните/не звони мне" is an opt-out, "курьер не звонил" is not.
    "opt_out": [r"не звони(?:те|ть)?\b", r"больше не звон", r"не беспоко", r"удалите (?:мой )?номер", r"уберите (?:мой )?номер",
                r"отпиш", r"стоп\b", r"хватит звонить"],
    "busy_later": [r"позже", r"перезвон", r"потом\b", r"в другой раз", r"завтра", r"не сейчас",
                   r"сейчас не могу", r"не ?удобно"],
    "obj_no_time": [r"занят", r"некогда", r"нет времени", r"за рул", r"на работе", r"совещани"],
    "obj_price": [r"дорог", r"нет денег", r"денег нет", r"цена", r"цены"],
    "obj_not_hungry": [r"не голод", r"сыт", r"уже поел", r"уже ел", r"на диете", r"не хочу есть"],
    "obj_bad_experience": [r"в прошлый раз", r"невкусн", r"холодн", r"опоздал", r"не понравил", r"плохо было",
                           r"жалоб"],
    "q_who_are_you": [r"кто это", r"кто вы", r"робот", r"бот\b", r"откуда", r"какой ресторан", r"искусствен"],
    "q_validity": [r"до скольки", r"до какого", r"когда", r"сколько действ", r"срок"],
    "q_promo_code": [r"промокод", r"код\b", r"кода\b", r"повтори"],
    "q_offer_details": [r"какая скидка", r"сколько процент", r"что за (?:блюдо|скидк|акци)", r"какое блюдо",
                        r"что вы сказали"],
    "q_how_to_order": [r"как заказать", r"где заказать", r"доставк", r"как оформить"],
    "no": [r"нет\b", r"не надо", r"не нужно", r"не интерес", r"неинтерес", r"не хочу", r"откаж"],
    "yes": [r"да\b", r"конечно", r"давай", r"хорошо", r"ладно", r"можно", r"ага\b", r"угу\b", r"закаж\w*",
            r"интересно", r"попробую", r"слушаю", r"говорите", r"удобно", r"ок\b", r"окей", r"отлично",
            r"соглас"],
}

_UZ_RX = {k: _rx(v) for k, v in _UZ.items()}
_RU_RX = {k: re.compile(rf"(?<!\w)(?:{'|'.join(v)})", re.IGNORECASE) for k, v in _RU.items()}

# Highest priority first: an opt-out always wins; a reason ("expensive") beats a bare "no".
_PRIORITY = ["opt_out", "busy_later", "obj_no_time", "obj_price", "obj_not_hungry", "obj_bad_experience",
             "q_who_are_you", "q_validity", "q_promo_code", "q_offer_details", "q_how_to_order", "no", "yes"]


def normalize(text: str) -> tuple[str, str]:
    """-> (latin text for Uzbek patterns, lowercase text for Russian patterns)."""
    base = normalize_apostrophes(text or "").strip()
    return cyr_to_lat(base).lower(), base.lower().replace("ё", "е")


class KeywordNLU:
    name = "keywords"

    def understand(self, utterance: str, state: str = "", **_: object) -> Understanding:
        started = time.perf_counter()
        if not (utterance or "").strip():
            return Understanding("silence", confident=True)
        latin, russian = normalize(utterance)
        matched = [key for key in _PRIORITY if _UZ_RX[key].search(latin) or _RU_RX[key].search(russian)]
        result = self._resolve(matched)
        words = len(re.findall(r"\w+", latin))
        # Clear and short: hybrid mode can trust it without asking the LLM.
        result.confident = result.intent == "opt_out" or (
            result.intent in ("yes", "no", "busy_later") and words <= 4 and len(matched) == 1
        )
        result.matched = matched
        result.ms = int((time.perf_counter() - started) * 1000)
        return result

    @staticmethod
    def _resolve(matched: list[str]) -> Understanding:
        if not matched:
            return Understanding("unclear")
        top = matched[0]
        if top.startswith("obj_"):
            return Understanding("objection", objection=top[4:])
        if top.startswith("q_"):
            return Understanding("question", question=top[2:])
        return Understanding(top)
