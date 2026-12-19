"""Grounding checks for an interview insight: nothing is kept unless the code can point to where it came from.

- quote: every fragment must occur word for word in what the guest said (compared after normalising case,
  apostrophes, script and punctuation; phone numbers masked on both sides). A quote that fails is replaced by the
  keyword quote, which is built from the guest's own lines, and the insight is flagged.
- dish / branch: must be mentioned by the guest (the keyword extractor's dish/branch tables, the restaurant's menu
  words, or the word itself), otherwise dropped.
- reason: compared with the keyword extractor; when both name a specific reason and they differ, the insight is
  flagged for the manager to check.

Fields added to every insight: quote_verified, evidence_lines (transcript indices), keyword_reason, needs_check,
checks (list of short codes).
"""

from __future__ import annotations

import re
import unicodedata

from ..privacy import scrub
from .insight import _BRANCH_RX, _DISH_RX, QUOTE_MAX, keyword_insight, make_quote, normalize
from .speech import cyr_to_lat, normalize_apostrophes

_NOT_WORD = re.compile(r"[^\w\s]+")
# Each clause of a quote must be found on its own: Claude may drop words between clauses, never inside one.
_FRAGMENT_SPLIT = re.compile(r"(\.\.\.|…|[.!?;,:]+(?=\s|$)|\s[–—-]\s)")

QUOTE_NOT_IN_TRANSCRIPT = "quote_not_in_transcript"
REASON_DIFFERS = "reason_differs_from_keywords"
DISH_NOT_SAID = "dish_not_said"
BRANCH_NOT_SAID = "branch_not_said"
FLAGGING = {QUOTE_NOT_IN_TRANSCRIPT, REASON_DIFFERS}  # checks that put the insight in the "needs check" queue


def match_form(text: str | None) -> str:
    """Text as compared for grounding: masked phones, Latin script, lowercase, no apostrophes or punctuation."""
    value = unicodedata.normalize("NFC", scrub(text or ""))
    value = cyr_to_lat(normalize_apostrophes(value)).lower().replace("ё", "е").replace("'", "")
    return " ".join(_NOT_WORD.sub(" ", value).split())


def _contains(haystack: str, needle: str) -> bool:
    return bool(needle) and f" {needle} " in f" {haystack} "


def guest_indices(transcript: list[dict]) -> list[int]:
    return [i for i, line in enumerate(transcript) if line.get("role") == "guest" and (line.get("text") or "").strip()]


def quote_fragments(quote: str) -> list[str]:
    """Split a quote into the pieces that must each be found; the last word before a cut ("…") may be partial."""
    parts = _FRAGMENT_SPLIT.split(quote.strip())  # text, separator, text, separator, ...
    fragments = []
    for i in range(0, len(parts), 2):
        words = match_form(parts[i]).split()
        separator = parts[i + 1] if i + 1 < len(parts) else ""
        if separator in ("…", "...") and len(words) > 1:
            words = words[:-1]
        if words:
            fragments.append(" ".join(words))
    return fragments


def check_quote(quote: str | None, transcript: list[dict]) -> tuple[bool, list[int]]:
    """-> (every fragment found in a guest line or across consecutive guest lines, indices of the lines used)."""
    if not quote or not quote.strip():
        return False, []
    indices = guest_indices(transcript)
    forms = {i: match_form(transcript[i].get("text")) for i in indices}
    joined = " ".join(forms[i] for i in indices)
    used: list[int] = []
    fragments = quote_fragments(quote)
    if not fragments:
        return False, []
    for fragment in fragments:
        hits = [i for i in indices if _contains(forms[i], fragment)]
        if hits:
            used.append(hits[0])
        elif _contains(joined, fragment):  # spans two guest lines
            words = set(fragment.split())
            used.extend(i for i in indices if words & set(forms[i].split()))
        else:
            return False, []
    return True, sorted(set(used))


def _mentioned(table, text: str) -> set[str]:
    latin, russian = normalize(text)
    return {name for name, uz_rx, ru_rx in table if uz_rx.search(latin) or ru_rx.search(russian)}


def grounded_name(value: str | None, table, guest_text: str, menu: list[str] | None = None) -> str | None:
    """Keep a dish/branch only if the guest said it; returns the canonical name when the tables know it."""
    if not value or not value.strip():
        return None
    said = _mentioned(table, guest_text)
    named = _mentioned(table, value)  # "плов" -> {"Osh"}, "Osh" -> {"Osh"}
    if named & said:
        return sorted(named & said)[0]
    form, text_form = match_form(value), match_form(guest_text)
    if _contains(text_form, form):
        return value.strip()
    for item in menu or []:
        if item and match_form(item) == form and _contains(text_form, form):
            return item
    return None


def ground(insight: dict | None, transcript: list[dict], *, keyword_reason: str | None,
           fallback_quote: str | None = None, menu: list[str] | None = None) -> dict | None:
    """Check an insight against the transcript and add the grounding fields. Returns a new dict."""
    if insight is None:
        return None
    out = {**insight, "details": dict(insight.get("details") or {})}
    checks: list[str] = []
    guest_text = " ".join(transcript[i].get("text") or "" for i in guest_indices(transcript))

    verified, lines = check_quote(out.get("quote"), transcript)
    if not verified:
        if out.get("quote"):
            checks.append(QUOTE_NOT_IN_TRANSCRIPT)
        replacement = fallback_quote if fallback_quote and check_quote(fallback_quote, transcript)[0] else None
        out["quote"] = make_quote([replacement])[:QUOTE_MAX] if replacement else None
        verified, lines = check_quote(out["quote"], transcript) if out["quote"] else (False, [])
        verified = False  # the quote shown is ours, not the extractor's

    details = out["details"]
    for key, table, code in (("dish", _DISH_RX, DISH_NOT_SAID), ("branch", _BRANCH_RX, BRANCH_NOT_SAID)):
        if details.get(key):
            kept = grounded_name(details[key], table, guest_text, menu if key == "dish" else None)
            if kept is None:
                checks.append(code)
            details[key] = kept

    if keyword_reason and out.get("reason") and keyword_reason != out["reason"] \
            and "other" not in (keyword_reason, out["reason"]):
        checks.append(REASON_DIFFERS)

    out.update({
        "quote_verified": bool(verified),
        "evidence_lines": lines,
        "keyword_reason": keyword_reason,
        "needs_check": any(code in FLAGGING for code in checks),
        "checks": checks,
    })
    return out


def grounded_keyword_insight(transcript: list[dict], *, language: str, now=None) -> dict | None:
    """The keyword insight with the grounding fields (its quote is built from the guest's own lines)."""
    insight = keyword_insight(transcript, language=language, now=now)
    return ground(insight, transcript, keyword_reason=insight["reason"]) if insight else None
