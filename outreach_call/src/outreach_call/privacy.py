"""Phone numbers never reach logs, the database or transcripts unmasked."""

from __future__ import annotations

import re

_DIGITS = re.compile(r"\D")
# 7+ digits, possibly split by spaces, dashes, dots or brackets, with an optional leading +.
_PHONE_LIKE = re.compile(r"\+?\d[\d\s\-().]{5,}\d")


def normalize_phone(value: object) -> str | None:
    """'+998 00 123-45-67' -> '+998001234567'. Returns None if it does not look like an Uzbek number."""
    if not isinstance(value, str):
        return None
    digits = _DIGITS.sub("", value)
    if len(digits) == 9:  # local form 00 123 45 67
        digits = "998" + digits
    if len(digits) != 12 or not digits.startswith("998"):
        return None
    return "+" + digits


def mask_phone(phone: str | None) -> str:
    """'+998001234567' -> '+998 00 *** ** 67'."""
    digits = _DIGITS.sub("", phone or "")
    if len(digits) < 6:
        return "***"
    return f"+{digits[:3]} {digits[3:5]} *** ** {digits[-2:]}"


def looks_like_phone(value: str) -> bool:
    return len(_DIGITS.sub("", value)) >= 7 and bool(_PHONE_LIKE.search(value))


def scrub(text: str | None) -> str:
    """Mask anything phone-like in free text (a guest may say a number during the call)."""
    if not text:
        return ""
    return _PHONE_LIKE.sub(lambda m: mask_phone(m.group()) if len(_DIGITS.sub("", m.group())) >= 7 else m.group(), text)
