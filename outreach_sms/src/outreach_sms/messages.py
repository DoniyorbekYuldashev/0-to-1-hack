"""SMS templates in Uzbek Latin, Uzbek Cyrillic and Russian."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .segments import normalize

TASHKENT = ZoneInfo("Asia/Tashkent")

TEMPLATES: dict[str, dict[str, str]] = {
    "uz_latn": {
        "offer_dish": "{restaurant}: {name}{dish} -{discount}%!{window}{code} {optout}",
        "offer": "{restaurant}: {name}buyurtmangizga -{discount}%!{window}{code} {optout}",
        "miss": "{restaurant}: {name}sizni sog'indik, buyurtmangizni kutamiz! {optout}",
        "code": " Promokod: {promo_code}.",
        "until": "{to} gacha",
        "optout": "Rad etish: {contact}",
    },
    "uz_cyrl": {
        "offer_dish": "{restaurant}: {name}{dish} -{discount}%!{window}{code} {optout}",
        "offer": "{restaurant}: {name}буюртмангизга -{discount}%!{window}{code} {optout}",
        "miss": "{restaurant}: {name}сизни соғиндик, буюртмангизни кутамиз! {optout}",
        "code": " Код {promo_code}.",
        "until": "{to} гача",
        "optout": "Рад этиш: {contact}",
    },
    "ru": {
        "offer_dish": "{restaurant}: {name}{dish} -{discount}%!{window}{code} {optout}",
        "offer": "{restaurant}: {name}скидка {discount}% на ваш заказ!{window}{code} {optout}",
        "miss": "{restaurant}: {name}мы соскучились и ждём ваш заказ! {optout}",
        "code": " Код {promo_code}.",
        "until": "до {to}",
        "optout": "Отказ: {contact}",
    },
}


def parse_time(value: str | datetime | None) -> datetime | None:
    """ISO 8601 -> aware Tashkent time. A value without an offset is taken as Tashkent time."""
    if not value:
        return None
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=TASHKENT)
    return moment.astimezone(TASHKENT)


def _window(texts: dict[str, str], offer: dict) -> str:
    start, end = parse_time(offer.get("valid_from")), parse_time(offer.get("valid_to"))
    if end is None:
        return ""
    day_time = "%d.%m %H:%M"
    if start is None:
        return " " + texts["until"].format(to=end.strftime(day_time)) + "."
    if start.date() == end.date():
        return f" {start:%d.%m %H:%M}-{end:%H:%M}."
    return f" {start.strftime(day_time)} - {end.strftime(day_time)}."


def build_message(
    language: str,
    restaurant: str,
    offer: dict | None = None,
    first_name: str | None = None,
    opt_out_contact: str = "STOP",
) -> str:
    """Final SMS text for a request's `message` field."""
    if language not in TEMPLATES:
        raise ValueError(f"unknown language: {language!r}")
    if not restaurant:
        raise ValueError("restaurant name is required: the guest must know who is writing")
    texts = TEMPLATES[language]
    values = {
        "restaurant": restaurant,
        "name": f"{first_name}, " if first_name else "",
        "optout": texts["optout"].format(contact=opt_out_contact),
    }
    if offer and offer.get("discount_pct"):
        template = texts["offer_dish" if offer.get("dish") else "offer"]
        code = offer.get("promo_code")
        values.update(
            dish=offer.get("dish") or "",
            discount=offer["discount_pct"],
            window=_window(texts, offer),
            code=texts["code"].format(promo_code=code) if code else "",
        )
    else:
        template = texts["miss"]
    return normalize(template.format(**values), language)


def templates_for_moderation(opt_out_contact: str = "STOP") -> dict[str, list[str]]:
    """Template texts with placeholders left in, to submit for provider moderation."""
    result = {}
    for language, texts in TEMPLATES.items():
        placeholders = {
            "restaurant": "{restaurant}",
            "name": "{name}, ",
            "dish": "{dish}",
            "discount": "{discount}",
            "window": " {window}.",
            "code": texts["code"].format(promo_code="{code}"),
            "optout": texts["optout"].format(contact=opt_out_contact),
        }
        result[language] = [texts[key].format(**placeholders) for key in ("offer_dish", "offer", "miss")]
    return result
