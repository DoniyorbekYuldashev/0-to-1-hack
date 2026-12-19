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
