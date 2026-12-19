"""Reason codes for "why did the guest stop ordering" (docs/outreach-contract.md v1.2, call insight)."""
from __future__ import annotations

REASONS = (
    "food_quality", "wrong_or_missing_items", "late_delivery", "courier_behaviour", "price",
    "moved_or_away", "switched_competitor", "ordering_problem", "health_diet", "other",
)

LABEL_UZ = {
    "food_quality": "Taom sifati",
    "wrong_or_missing_items": "Noto'g'ri yoki yetishmagan taom",
    "late_delivery": "Kech yetkazish / sovuq keldi",
    "courier_behaviour": "Kuryer muomalasi",
    "price": "Narx",
    "moved_or_away": "Ko'chib ketgan / shaharda yo'q",
    "switched_competitor": "Boshqa joy yoki agregatorga o'tgan",
    "ordering_problem": "Buyurtma berishda muammo (ilova/sayt)",
    "health_diet": "Sog'liq / parhez",
    "other": "Boshqa",
}

LABEL_EN = {
    "food_quality": "Food quality",
    "wrong_or_missing_items": "Wrong or missing items",
    "late_delivery": "Late delivery / arrived cold",
    "courier_behaviour": "Courier behaviour",
    "price": "Price",
    "moved_or_away": "Moved or away",
    "switched_competitor": "Switched to another place / aggregator",
    "ordering_problem": "Ordering / app problem",
    "health_diet": "Health or diet",
    "other": "Other",
}

# Which reasons a coupon can fix (used only by the simulator's hidden truth, never by the measurement).
FIXABLE_BY_PRICE = {"price"}


def label(code: str | None, lang: str = "uz") -> str:
    table = LABEL_UZ if lang == "uz" else LABEL_EN
    return table.get(code or "other", code or "other")

LABEL_UZ_CYRL = {
    "food_quality": "Таом сифати",
    "wrong_or_missing_items": "Нотўғри ёки етишмаган таом",
    "late_delivery": "Кеч етказиш / совуқ келди",
    "courier_behaviour": "Курьер муомаласи",
    "price": "Нарх",
    "moved_or_away": "Кўчиб кетган / шаҳарда йўқ",
    "switched_competitor": "Бошқа жой ёки агрегаторга ўтган",
    "ordering_problem": "Буюртма беришда муаммо (илова/сайт)",
    "health_diet": "Соғлиқ / парҳез",
    "other": "Бошқа",
}

LABEL_RU = {
    "food_quality": "качество блюд",
    "wrong_or_missing_items": "не те или недостающие блюда",
    "late_delivery": "поздняя доставка / холодная еда",
    "courier_behaviour": "поведение курьера",
    "price": "цена",
    "moved_or_away": "переезд",
    "switched_competitor": "переход в другое место",
    "ordering_problem": "проблема с заказом (приложение/сайт)",
    "health_diet": "здоровье / диета",
    "other": "другое",
}

# Problems a manager can act on (ranked) vs context (shown, not ranked). "other" is context too: nobody can fix
# "no particular reason", and with a few vague answers it would otherwise top the ranking (the optional Claude theme
# pass groups those notes instead).
CONTROLLABLE = ("food_quality", "wrong_or_missing_items", "late_delivery", "courier_behaviour", "ordering_problem",
                "price", "switched_competitor")
CONTEXT = ("moved_or_away", "health_diet", "other")
assert set(CONTROLLABLE) | set(CONTEXT) == set(REASONS)
