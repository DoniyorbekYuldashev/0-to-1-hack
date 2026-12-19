"""Guest-facing message templates (uz_latn / uz_cyrl / ru). No names, no phone numbers."""
from __future__ import annotations

TEMPLATES = {
    "offer": {
        "uz_latn": "Salom! Sizni sog'indik. {dish} uchun -{d}% sovg'a: {code}. Har kuni {h_from}-{h_to}, {until} gacha. {brand}",
        "uz_cyrl": "Салом! Сизни соғиндик. {dish} учун -{d}% совға: {code}. Ҳар куни {h_from}-{h_to}, {until} гача. {brand}",
        "ru": "Здравствуйте! Мы скучали. -{d}% на {dish} по коду {code}, каждый день {h_from}-{h_to} до {until}. {brand}",
    },
    "apology_offer": {
        "uz_latn": "Salom! Oxirgi buyurtmangizdagi noqulaylik uchun uzr so'raymiz. {dish} uchun -{d}%: {code}. Har kuni {h_from}-{h_to}, {until} gacha. {brand}",
        "uz_cyrl": "Салом! Охирги буюртмангиздаги ноқулайлик учун узр сўраймиз. {dish} учун -{d}%: {code}. Ҳар куни {h_from}-{h_to}, {until} гача. {brand}",
        "ru": "Здравствуйте! Простите за неудобства с прошлым заказом. -{d}% на {dish} по коду {code}, каждый день {h_from}-{h_to} до {until}. {brand}",
    },
    "apology_nudge": {
        "uz_latn": "Salom! Oxirgi buyurtmangizdagi noqulaylik uchun uzr so'raymiz. {h_from}-{h_to} da {dish}ni tez yetkazamiz. {brand}",
        "uz_cyrl": "Салом! Охирги буюртмангиздаги ноқулайлик учун узр сўраймиз. {h_from}-{h_to} да {dish}ни тез етказамиз. {brand}",
        "ru": "Здравствуйте! Простите за неудобства с прошлым заказом. {h_from}-{h_to} привезём {dish} быстро. {brand}",
    },
    "nudge": {
        "uz_latn": "Salom! Sizni sog'indik. Bugun {dish} ayniqsa mazali chiqdi, {h_from}-{h_to} da tez yetkazamiz. {brand}",
        "uz_cyrl": "Салом! Сизни соғиндик. Бугун {dish} айниқса мазали чиқди, {h_from}-{h_to} да тез етказамиз. {brand}",
        "ru": "Здравствуйте! Мы скучали. Сегодня {dish} особенно удался, {h_from}-{h_to} доставим быстро. {brand}",
    },
    "preorder": {
        "uz_latn": "Kechki ovqatni oldindan buyurtma qiling: {h_from} ga yetkazamiz, -{d}% kod {code}. {brand}",
        "uz_cyrl": "Кечки овқатни олдиндан буюртма қилинг: {h_from} га етказамиз, -{d}% код {code}. {brand}",
        "ru": "Закажите ужин заранее: привезём к {h_from}, -{d}% по коду {code}. {brand}",
    },
    "winback": {
        "uz_latn": "Salom! {brand} sizni sog'indi. {dish} uchun -{d}% sovg'a, kod: {code}. {until} gacha amal qiladi.",
        "uz_cyrl": "Салом! {brand} сизни соғинди. {dish} учун -{d}% совға, код: {code}. {until} гача амал қилади.",
        "ru": "Здравствуйте! {brand} скучает по вам. -{d}% на {dish} по коду {code}, действует до {until}.",
    },
    "interview_goal": {
        "uz_latn": "Intervyu: mehmon nega buyurtma bermay qo'yganini so'rash. Chegirma taklif qilinmaydi.",
        "uz_cyrl": "Интервью: меҳмон нега буюртма бермай қўйганини сўраш. Чегирма таклиф қилинмайди.",
        "ru": "Интервью: узнать, почему гость перестал заказывать. Без скидок и предложений.",
    },
    "call_goal": {
        "uz_latn": "Mehmonni qaytarish: {dish} uchun -{d}% taklif qiling (kod {code}, {h_from}-{h_to}).",
        "uz_cyrl": "Меҳмонни қайтариш: {dish} учун -{d}% таклиф қилинг (код {code}, {h_from}-{h_to}).",
        "ru": "Вернуть гостя: предложить -{d}% на {dish} (код {code}, {h_from}-{h_to}).",
    },
}


def render(kind: str, language: str, **kw) -> str:
    t = TEMPLATES[kind].get(language) or TEMPLATES[kind]["uz_latn"]
    return t.format(**kw)


def guest_message(channel: str, language: str, discount: int, apology: bool = False, **kw) -> str:
    if channel == "call":
        goal = render("call_goal", language, d=discount, **kw)
        if apology:
            goal = {"uz_cyrl": "Аввал охирги буюртмадаги ноқулайлик учун узр сўранг. ",
                    "ru": "Сначала извиниться за неудобства с прошлым заказом. "}.get(
                language, "Avval oxirgi buyurtmadagi noqulaylik uchun uzr so'rang. ") + goal
        return goal
    pre = "apology_" if apology else ""
    if discount == 0:
        return render(pre + "nudge", language, **kw)
    return render(pre + "offer", language, d=discount, **kw)
