"""SMS encoding and segment counting (GSM 03.38 GSM-7 vs UCS-2)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

GSM7_BASIC = frozenset(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
# Each of these costs two septets (escape + character).
GSM7_EXTENDED = frozenset("\f^{}\\[~]|€")

# Uzbek Latin is typed with many apostrophe look-alikes; only ASCII ' is in GSM-7.
APOSTROPHES = "ʻʼ‘’‛′`´ʹʽˈ＇"
_TRANSLATION = str.maketrans(
    {
        **{c: "'" for c in APOSTROPHES},
        **{c: '"' for c in "“”„«»"},
        **{c: "-" for c in "–—−"},
        **{c: " " for c in "\u00a0\u2009\u202f"},
        "…": "...",
    }
)
_APOSTROPHES_ONLY = str.maketrans({c: "'" for c in APOSTROPHES})


@dataclass(frozen=True)
class SegmentInfo:
    encoding: str  # "gsm7" | "ucs2"
    chars: int
    units: int  # septets for GSM-7, UTF-16 code units for UCS-2
    segments: int
    non_gsm7: str  # characters that forced UCS-2


def is_gsm7(text: str) -> bool:
    return all(c in GSM7_BASIC or c in GSM7_EXTENDED for c in text)


def normalize(text: str, language: str | None = None) -> str:
    """Replace look-alike characters so the text stays in GSM-7 when possible.

    Uzbek Latin apostrophes always become ASCII '. Other languages are only touched
    when the replacement makes the whole message GSM-7.
    """
    candidate = text.translate(_TRANSLATION)
    if is_gsm7(candidate):
        return candidate
    if language == "uz_latn":
        return text.translate(_APOSTROPHES_ONLY)
    return text


def _parts(sizes: Iterable[int], single: int, multi: int) -> int:
    sizes = list(sizes)
    total = sum(sizes)
    if total == 0:
        return 0
    if total <= single:
        return 1
    # A two-unit character is never split across segments.
    parts, used = 1, 0
    for size in sizes:
        if used + size > multi:
            parts, used = parts + 1, 0
        used += size
    return parts


def count_segments(text: str) -> SegmentInfo:
    if is_gsm7(text):
        sizes = [2 if c in GSM7_EXTENDED else 1 for c in text]
        return SegmentInfo("gsm7", len(text), sum(sizes), _parts(sizes, 160, 153), "")
    sizes = [2 if ord(c) > 0xFFFF else 1 for c in text]
    bad = "".join(dict.fromkeys(c for c in text if c not in GSM7_BASIC and c not in GSM7_EXTENDED))
    return SegmentInfo("ucs2", len(text), sum(sizes), _parts(sizes, 70, 67), bad)
