"""Text helpers for speaking Uzbek and Russian: number words, promo-code spelling, Latin <-> Cyrillic Uzbek."""

from __future__ import annotations

import re

# ---------------------------------------------------------------- Uzbek numbers

_UZ_UNITS = ["nol", "bir", "ikki", "uch", "to'rt", "besh", "olti", "yetti", "sakkiz", "to'qqiz"]
_UZ_TENS = ["", "o'n", "yigirma", "o'ttiz", "qirq", "ellik", "oltmish", "yetmish", "sakson", "to'qson"]


def uz_number(n: int) -> str:
    """0..999 as Uzbek words: 15 -> "o'n besh"."""
    if n < 0 or n > 999:
        return str(n)
    if n < 10:
        return _UZ_UNITS[n]
    if n < 100:
        tens, units = divmod(n, 10)
        return _UZ_TENS[tens] + (f" {_UZ_UNITS[units]}" if units else "")
    hundreds, rest = divmod(n, 100)
    head = "yuz" if hundreds == 1 else f"{_UZ_UNITS[hundreds]} yuz"
    return head + (f" {uz_number(rest)}" if rest else "")


def uz_ordinal(n: int) -> str:
    """21 -> "yigirma birinchi"."""
    word = uz_number(n)
    return word + ("nchi" if word[-1] in "aeiou" else "inchi")


_UZ_MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr",
              "noyabr", "dekabr"]
_RU_MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
              "ноября", "декабря"]


def uz_month(month: int) -> str:
    return _UZ_MONTHS[month - 1]


def ru_month(month: int) -> str:
    return _RU_MONTHS[month - 1]


# ---------------------------------------------------------------- promo codes

_RU_DIGITS = ["ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]


def spell_code(code: str, lang: str) -> str:
    """'QYT-7F3K' -> 'Q, Y, T, yetti, F, uch, K' so a voice reads it slowly, one symbol at a time."""
    parts: list[str] = []
    for ch in code:
        if ch.isdigit():
            parts.append(_UZ_UNITS[int(ch)] if lang == "uz" else _RU_DIGITS[int(ch)])
        elif ch.isalpha():
            parts.append(ch.upper())
    return ", ".join(parts)


# ---------------------------------------------------------------- Uzbek Latin <-> Cyrillic

_APOSTROPHES = str.maketrans({"ʻ": "'", "ʼ": "'", "’": "'", "‘": "'", "`": "'", "´": "'"})

_LAT2CYR_PAIRS = [
    ("o'", "ў"), ("g'", "ғ"), ("sh", "ш"), ("ch", "ч"), ("yo", "ё"), ("yu", "ю"), ("ya", "я"),
]
_LAT2CYR_SINGLE = {
    "a": "а", "b": "б", "d": "д", "e": "е", "f": "ф", "g": "г", "h": "ҳ", "i": "и", "j": "ж", "k": "к",
    "l": "л", "m": "м", "n": "н", "o": "о", "p": "п", "q": "қ", "r": "р", "s": "с", "t": "т", "u": "у",
    "v": "в", "x": "х", "y": "й", "z": "з", "'": "ъ", "c": "с", "w": "в",
}


def normalize_apostrophes(text: str) -> str:
    return text.translate(_APOSTROPHES)


def _lat2cyr_word(word: str) -> str:
    out: list[str] = []
    i = 0
    lower = word.lower()
    while i < len(word):
        upper = word[i].isupper()
        piece = None
        if lower.startswith("yo'", i):  # yo'q -> йўқ: y + o', not yo + '
            piece, i = "й", i + 1
        for lat, cyr in ([] if piece else _LAT2CYR_PAIRS):
            if lower.startswith(lat, i):
                piece, i = cyr, i + len(lat)
                break
        if piece is None:
            ch = lower[i]
            if ch == "e" and i == 0:
                piece = "э"
            elif ch == "y" and lower.startswith("ye", i):
                piece, i = "е", i + 1
            else:
                piece = _LAT2CYR_SINGLE.get(ch, word[i])
            i += 1
        out.append(piece.upper() if upper else piece)
    return "".join(out)


def lat_to_cyr(text: str) -> str:
    """Uzbek Latin -> Cyrillic. Text inside {braces} (template slots) is left alone."""
    text = normalize_apostrophes(text)
    parts = re.split(r"(\{[^}]*\}|[A-Za-z']+)", text)
    return "".join(_lat2cyr_word(p) if re.fullmatch(r"[A-Za-z']+", p or "") else p for p in parts)


_CYR2LAT = {
    "ў": "o'", "ғ": "g'", "ш": "sh", "ч": "ch", "ё": "yo", "ю": "yu", "я": "ya", "қ": "q", "ҳ": "h",
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "j", "з": "z", "и": "i", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "x", "ц": "ts", "щ": "sh", "ъ": "'", "ь": "", "ы": "i", "э": "e",
}


def cyr_to_lat(text: str) -> str:
    """Uzbek Cyrillic -> Latin (also turns Russian into rough Latin; used for matching and Uzbek TTS)."""
    out: list[str] = []
    for i, ch in enumerate(text):
        low = ch.lower()
        if low == "е" and (i == 0 or not text[i - 1].isalpha()):
            piece = "ye"
        else:
            piece = _CYR2LAT.get(low, ch)
        out.append(piece.capitalize() if ch.isupper() and piece else piece)
    return "".join(out)


def has_cyrillic(text: str) -> bool:
    return bool(re.search(r"[\u0400-\u04FF]", text or ""))


def to_latin(text: str) -> str:
    return cyr_to_lat(text) if has_cyrillic(text) else text
