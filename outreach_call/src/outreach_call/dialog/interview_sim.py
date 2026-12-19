"""Simulated guest for dry-run interview calls ("why did you stop ordering?").

Request: `simulate = {"persona": "interview", "reason": ..., "detail": {"dish", "branch", "approx_date"},
"wants_callback": bool, "answer": "answers" | "no_answer" | "declined" | "opt_out"}`. Missing values are picked
deterministically from request_id. Uzbek lines are written in Latin; uz_cyrl calls get them via lat_to_cyr.
Some variants are deliberately vague or mixed, so keyword extraction is not trivially perfect.
"""

from __future__ import annotations

import hashlib
from datetime import date

from .insight import BRANCH_RU, DISH_RU, REASONS
from .interview import ASK_CALLBACK, ASK_WHY, GREET, PROBE
from .speech import lat_to_cyr, ru_month, uz_month

ANSWERS = ("answers", "no_answer", "declined", "opt_out")
_ANSWER_WEIGHTS = [("answers", 80), ("no_answer", 15), ("declined", 3), ("opt_out", 2)]
_REASON_WEIGHTS = [("late_delivery", 18), ("food_quality", 16), ("price", 14), ("switched_competitor", 12),
                   ("wrong_or_missing_items", 9), ("moved_or_away", 8), ("ordering_problem", 7),
                   ("courier_behaviour", 6), ("health_diet", 5), ("other", 5)]
_DEFAULT_DISH = {"food_quality": "Osh", "wrong_or_missing_items": "Lag'mon", "late_delivery": "Osh",
                 "courier_behaviour": "Shashlik", "price": "Osh"}
_DEFAULT_BRANCH = "Chilonzor"

# reason -> language -> answers to "why did you stop ordering?" ({dish}, {Dish}, {branch} are filled in)
WHY: dict[str, dict[str, list[str]]] = {
    "food_quality": {
        "uz": ["Oxirgi marta {dish} juda mazasiz edi, oldingidek emas.",
               "Ovqatlaringizning sifati ancha tushib ketgan, {dish} juda sho'r edi.",
               "{Dish} xom keldi, go'shti pishmagan edi.",
               "Oxirgi paytlarda boshqacha bo'lib qoldi, avvalgi ta'm yo'q."],  # vague on purpose
        "ru": ["В последний раз {dish} был совсем невкусный, раньше было лучше.",
               "Качество еды сильно упало, {dish} был пересоленный.",
               "{Dish} привезли сырой, мясо недожаренное.",
               "Не знаю, как-то всё стало не то."],  # vague on purpose ("не то" also means "wrong item")
    },
    "wrong_or_missing_items": {
        "uz": ["Buyurtmamni adashtirib yuborishdi, {dish} o'rniga boshqa ovqat keldi.",
               "Ikki marta salat kelmadi, solishmagan ekan.",
               "{Dish} buyurtma qilgandim, yarmi kelmadi."],
        "ru": ["Перепутали заказ, вместо {dish} привезли что-то другое.",
               "Два раза забыли положить салат.",
               "Заказывал {dish}, а половины заказа не было."],
    },
    "late_delivery": {
        "uz": ["Oxirgi safar buyurtma bir yarim soatda keldi, ovqat ham sovib qolgan edi.",
               "Yetkazib berish juda sekin, {dish} sovuq keldi.",
               "Har safar bir soatdan ko'p kutaman, kech olib kelishadi.",
               "Kuryer bir yarim soat kechikdi, {dish} ham sovuq edi."],  # mixed: courier + late
        "ru": ["В последний раз заказ везли полтора часа, всё остыло.",
               "Доставка очень медленная, {dish} приехал холодный.",
               "Каждый раз жду больше часа, постоянно опаздывают.",
               "Курьер опоздал на полтора часа, {dish} был холодный."],  # mixed: courier + late
    },
    "courier_behaviour": {
        "uz": ["Kuryeringiz juda qo'pol gapirdi, menga baqirdi.",
               "Kuryer hurmatsiz edi, eshik oldida uzoq kuttirdi va qo'pollik qildi.",
               "Yetkazib beruvchi odobsiz muomala qildi."],
        "ru": ["Курьер нагрубил мне и разговаривал очень грубо.",
               "Ваш курьер вёл себя по-хамски, кричал на меня.",
               "Доставщик был невежливый, даже не поздоровался."],
    },
    "price": {
        "uz": ["Narxlaringiz juda qimmat bo'lib ketdi.",
               "Hozir pulni tejayapman, sizlarda {dish} qimmat.",
               "Yetkazib berish puli ham qo'shilsa, juda qimmatga tushyapti."],
        "ru": ["У вас стало слишком дорого.",
               "Сейчас экономлю, а {dish} у вас дороговат.",
               "Цены подняли, плюс платная доставка, выходит дорого."],
    },
    "moved_or_away": {
        "uz": ["Men boshqa shaharga ko'chib ketdim.",
               "Ikki oy safarda edim, Toshkentda yo'q edim.",
               "{Branch} tumanidan ko'chib o'tdik, endi uzoqda yashaymiz."],
        "ru": ["Я переехал в другой город.",
               "Два месяца был в командировке, меня не было в Ташкенте.",
               "Мы переехали из района «{branch}», теперь живём далеко."],
    },
    "switched_competitor": {
        "uz": ["Hozir Yandex Eats orqali boshqa restorandan buyurtma qilyapman.",
               "Uyimiz yonida yangi kafe ochildi, o'shandan olamiz.",
               "Uzum Tezkorda chegirmalar ko'p, o'shandan buyurtma beraman."],
        "ru": ["Сейчас заказываю через Яндекс Еду в другом ресторане.",
               "Рядом с домом открылось новое кафе, теперь берём там.",
               "В Uzum Tezkor больше скидок, заказываю там."],
    },
    "ordering_problem": {
        "uz": ["Ilovangiz ishlamay qoldi, buyurtma bera olmadim.",
               "Operatorlar telefonni ko'tarishmadi, bir necha marta urinib ko'rdim.",
               "Saytda to'lov o'tmadi, umuman buyurtma berolmadim."],
        "ru": ["Ваше приложение постоянно зависает, не смог оформить заказ.",
               "Не дозвонился до оператора, никто не берёт трубку.",
               "На сайте не прошла оплата, так и не получилось заказать."],
    },
    "health_diet": {
        "uz": ["Shifokor yog'li ovqatni man qildi, parhezdaman.",
               "Hozir ozish uchun parhez tutyapman.",
               "Qandli diabet chiqdi, endi ehtiyot bo'lyapman."],
        "ru": ["Врач запретил жирное, я на диете.",
               "Сейчас худею, слежу за питанием.",
               "У меня диабет, приходится следить за сахаром."],
    },
    "other": {
        "uz": ["Shunchaki uyda o'zimiz ovqat qilyapmiz.",
               "Hech qanday maxsus sabab yo'q, o'zim ham bilmayman.",
               "Hammasi joyida edi, shunchaki buyurtma bermay qo'ydim."],
        "ru": ["Да просто сами дома готовим.",
               "Особой причины нет, как-то само получилось.",
               "Всё было нормально, просто перестал заказывать."],
    },
}

# probe key -> language -> answers ({dish}, {branch}, {when} are filled in)
PROBE_ANSWERS: dict[str, dict[str, list[str]]] = {
    "iv_probe_food": {
        "uz": ["{Dish} edi, {branch} filialidan olgandim.", "{Dish} buyurtma qilgandim, {when}.",
               "Aniq esimda, {dish} edi."],
        "ru": ["Это был {dish}, брал в филиале «{branch}».", "Заказывал {dish}, это было {when}.",
               "Точно помню, {dish}."],
    },
    "iv_probe_delivery": {
        "uz": ["Taxminan {when} edi, {branch} filialidan.", "{When} bo'lgan, {branch}dagi filialdan buyurtma bergandim.",
               "{Branch} filiali edi, {when}."],
        "ru": ["Примерно {when}, филиал «{branch}».", "Это было {when}, заказывал в филиале «{branch}».",
               "Филиал «{branch}», где-то {when}."],
    },
    "iv_probe_pull": {
        "uz": ["Hozir boshqa joydan, u yer arzonroq.", "Ko'pincha uyda ovqat qilamiz, ba'zan boshqa kafedan olamiz.",
               "Hozircha hech qayerdan, pulni tejayapman."],
        "ru": ["Сейчас в другом месте, там дешевле.", "Чаще готовим дома, иногда берём в другом кафе.",
               "Пока нигде, экономлю."],
    },
    "iv_probe_switch": {
        "uz": ["U yerda porsiyalar kattaroq.", "Ilovasi qulayroq, tez buyurtma qilsa bo'ladi.",
               "Menyusi kengroq, tanlash oson."],
        "ru": ["Там порции больше.", "У них приложение удобнее, быстро заказать.", "Меню шире, есть из чего выбрать."],
    },
    "iv_probe_one_change": {
        "uz": ["Bilmadim, aslida hammasi yaxshi edi.", "Hech narsa, shunchaki odat o'zgardi.",
               "O'ylab ko'rmagandim, hech narsa."],
        "ru": ["Не знаю, вообще всё было хорошо.", "Ничего, просто привычки поменялись.", "Даже не думал, ничего."],
    },
    "iv_probe_other": {
        "uz": ["Boshqa aytadigan gapim yo'q, rahmat.", "Oxirgi marta {when} buyurtma bergandim, {branch} filialidan.",
               "Hammasi shu, boshqa gap yo'q."],
        "ru": ["Больше нечего добавить, спасибо.", "Последний раз заказывал {when}, в филиале «{branch}».",
               "Да, в общем-то, это всё."],
    },
}

GREET_YES = {"uz": ["Ha, gapiring.", "Ha, eshitaman.", "Ha, bir daqiqa bor."],
             "ru": ["Да, слушаю.", "Да, говорите.", "Да, минутка есть."]}
DECLINE = {"uz": ["Yo'q, rahmat, qiziq emas.", "Hozir bandman, kechirasiz.", "Yo'q, gaplashmoqchi emasman."],
           "ru": ["Нет, спасибо, неинтересно.", "Извините, я сейчас занят.", "Нет, не хочу разговаривать."]}
OPT_OUT = {"uz": ["Menga boshqa qo'ng'iroq qilmang.", "Raqamimni o'chiring, bezovta qilmang."],
           "ru": ["Больше мне не звоните.", "Удалите мой номер и не беспокойте."]}
CALLBACK_YES = {"uz": ["Ha, mayli, bog'lanishsin.", "Ha, albatta.", "Mayli, bog'lansin."],
                "ru": ["Да, пусть свяжутся.", "Да, конечно.", "Можно."]}
CALLBACK_NO = {"uz": ["Yo'q, shart emas.", "Yo'q, kerak emas, rahmat.", "Shart emas."],
               "ru": ["Нет, не нужно.", "Не надо, спасибо.", "Нет, спасибо."]}


def _bucket(*parts: str) -> int:
    return int(hashlib.sha256(":".join(parts).encode()).hexdigest(), 16)


def _weighted(seed: int, weights: list[tuple[str, int]]) -> str:
    bucket = seed % sum(w for _, w in weights)
    for name, weight in weights:
        if bucket < weight:
            return name
        bucket -= weight
    return weights[0][0]


def pick_answer(request_id: str, requested: str | None = None) -> str:
    if requested in ANSWERS:
        return requested
    return _weighted(_bucket(request_id, "answer"), _ANSWER_WEIGHTS)


def pick_reason(request_id: str, requested: str | None = None) -> str:
    if requested in REASONS:
        return requested
    return _weighted(_bucket(request_id, "reason"), _REASON_WEIGHTS)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


def _when(lang: str, approx_date: str | None) -> str:
    try:
        day = date.fromisoformat(approx_date) if approx_date else None
    except ValueError:
        day = None
    if day is None:
        return "в прошлом месяце" if lang == "ru" else "o'tgan oy"
    return f"{day.day} {ru_month(day.month)}" if lang == "ru" else f"{day.day}-{uz_month(day.month)} kuni"


class InterviewGuest:
    """Replies by script state; the follow-up answer matches the probe the agent actually asked."""

    def __init__(self, *, reason: str, language: str, answer: str = "answers", detail: dict | None = None,
                 wants_callback: bool = True, seed: str = "", variant: int | None = None) -> None:
        self.reason = reason
        self.language = language
        self.lang = "ru" if language == "ru" else "uz"
        self.answer = answer
        self.wants_callback = wants_callback
        self.seed = seed
        self.variant = variant
        detail = detail if isinstance(detail, dict) else {}
        dish = detail.get("dish") or _DEFAULT_DISH.get(reason, "Osh")
        branch = detail.get("branch") or _DEFAULT_BRANCH
        if self.lang == "ru":
            dish, branch = DISH_RU.get(dish, dish), BRANCH_RU.get(branch, branch)
        else:
            dish = dish.lower() if dish in DISH_RU else dish
        when = _when(self.lang, detail.get("approx_date"))
        self.slots = {"dish": dish, "Dish": _cap(dish), "branch": branch, "Branch": _cap(branch), "when": when,
                      "When": _cap(when)}
        self.asked_why = 0

    @classmethod
    def from_simulate(cls, request_id: str, simulate: dict | None, language: str, answer: str) -> "InterviewGuest":
        sim = simulate if isinstance(simulate, dict) else {}
        wants = sim.get("wants_callback")
        if not isinstance(wants, bool):
            wants = _bucket(request_id, "callback") % 100 < 60
        return cls(reason=pick_reason(request_id, sim.get("reason")), language=language, answer=answer,
                   detail=sim.get("detail"), wants_callback=wants, seed=request_id)

    def _pick(self, options: list[str], what: str) -> str:
        index = self.variant if self.variant is not None else _bucket(self.seed, self.reason, what)
        return options[index % len(options)]

    def _say(self, line: str) -> str:
        line = line.format(**self.slots)
        return lat_to_cyr(line) if self.language == "uz_cyrl" else line

    def reply(self, state: str, keys: list[str] | tuple[str, ...] = ()) -> str:
        lang = self.lang
        if state == GREET:
            if self.answer == "declined":
                return self._say(self._pick(DECLINE[lang], "decline"))
            if self.answer == "opt_out" and _bucket(self.seed, "optout_at") % 2 == 0:
                return self._say(self._pick(OPT_OUT[lang], "optout"))
            return self._say(self._pick(GREET_YES[lang], "greet"))
        if state == ASK_WHY:
            if self.answer == "opt_out":
                return self._say(self._pick(OPT_OUT[lang], "optout"))
            self.asked_why += 1
            return self._say(self._pick(WHY[self.reason][lang], "why"))
        if state == PROBE:
            probe = next((k for k in keys if k in PROBE_ANSWERS), "iv_probe_other")
            return self._say(self._pick(PROBE_ANSWERS[probe][lang], "probe"))
        if state == ASK_CALLBACK:
            table = CALLBACK_YES if self.wants_callback else CALLBACK_NO
            return self._say(self._pick(table[lang], "callback"))
        return ""
