"""Phone handling. Numbers live only for the duration of one send and are only logged masked."""

from __future__ import annotations

import re


def normalize_phone(raw: str | None) -> str | None:
    """Uzbek number as 12 digits (998XXXXXXXXX), or None if it is not one."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 9:
        digits = "998" + digits
    return digits if len(digits) == 12 and digits.startswith("998") else None


def mask_phone(phone: str) -> str:
    """998000000067 -> +998 00 *** ** 67"""
    digits = normalize_phone(phone)
    return f"+998 {digits[3:5]} *** ** {digits[-2:]}" if digits else "***"


def scrub(text: str) -> str:
    """Remove anything that looks like a phone number from provider error text."""
    return re.sub(r"\+?998(?:[\s\-()]*\d){9}|\d{9,}", "***", text)


def looks_like_phone(value: str) -> bool:
    return bool(re.fullmatch(r"\+?(998)?[\s\-()]*(\d[\s\-()]*){9}", value.strip()))
