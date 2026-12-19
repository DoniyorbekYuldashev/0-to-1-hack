"""Walkthrough data from Refill's campaigns store (refill/var/campaigns.sqlite3), read-only.

- Quiet hours: the latest run's plan (per-branch forecast before/after vs kitchen capacity, the quiet slot, discount
  sensitivity tiers, expected orders and margin) and the offers exactly as they were handed to the channels
  (push / Telegram / SMS text, dry-run), plus the results vs the local and the 5% global control (incremental orders,
  margin after discounts, cannibalization, the margin guardrail) and, on the simulator, the hidden truth.
- Win-back: the latest SMS run with its control groups.

Texts are stored with each run (rendered by Refill's own template module); phone-like digit runs are masked anyway.
No phone numbers are read or returned.
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

_PHONE = re.compile(r"\+?\d[\d\s\-().]{7,}\d")


def scrub_phones(text: str) -> str:
    """Mask phone numbers (9+ digits in one run), leave promo codes, dates and prices alone."""
    return _PHONE.sub(lambda m: "***" if sum(c.isdigit() for c in m.group()) >= 9 else m.group(), text)


GSM7 = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§"
           "¿abcdefghijklmnopqrstuvwxyzäöñüà^{}\\[~]|€")


def segments(text: str) -> tuple[int, str]:
    """SMS parts and encoding: GSM-7 160/153 chars, otherwise UCS-2 70/67 (Cyrillic, ʻ, ’)."""
    if all(ch in GSM7 for ch in text):
        n = sum(2 if ch in "^{}\\[~]|€" else 1 for ch in text)
        return (1 if n <= 160 else -(-n // 153)), "GSM-7"
    n = len(text.encode("utf-16-le")) // 2
    return (1 if n <= 70 else -(-n // 67)), "UCS-2"


def _ro(path: str) -> sqlite3.Connection | None:
    if not Path(path).is_file():
        return None
    con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    return con


def _pick(rows: list[dict], n: int, key) -> list[dict]:
    """A varied sample: round-robin over key(row) so every kind shows up."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault(key(r), []).append(r)
    order = sorted(groups, key=lambda k: (-len(groups[k]), str(k)))
    out: list[dict] = []
    while len(out) < n and any(groups.values()):
        for k in order:
            if groups[k] and len(out) < n:
                out.append(groups[k].pop(0))
    return out


def _clean(x):
    """Drop private helper fields (variances) and keep JSON small."""
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items() if not str(k).startswith("_")}
    if isinstance(x, list):
        return [_clean(v) for v in x]
    return x


def _latest(con: sqlite3.Connection, kind: str) -> tuple[dict | None, list[dict]]:
    run = con.execute("SELECT run_id, summary FROM runs WHERE kind = ? ORDER BY created_at DESC LIMIT 1",
                      (kind,)).fetchone()
    if not run:
        return None, []
    rows = [json.loads(r["data"]) for r in
            con.execute("SELECT data FROM run_guests WHERE run_id = ? AND arm = 'treated'", (run["run_id"],))]
    return {"run_id": run["run_id"], **json.loads(run["summary"] or "{}")}, rows


def _text(t: str | None) -> tuple[str | None, int | None, str | None]:
    if not t:
        return None, None, None
    t = scrub_phones(t)
    parts, enc = segments(t)
    return t, parts, enc


def quiet(con: sqlite3.Connection, n: int = 8) -> dict:
    s, rows = _latest(con, "quiet_hours")
    if not s:
        return {"available": False, "reason": "no quiet-hours run yet"}
    p = s.get("plan") or {}
    keep_plan = ("day", "when", "as_of", "restaurant", "budget_uzs", "margin_floor_pct", "max_discount_pct", "branches",
                 "blocked_branches", "expected", "candidates", "excluded", "by_tier", "offers_by_tier", "by_channel",
                 "by_offer", "by_discount", "not_offered", "margin_saved_uzs", "would_order_anyway", "control",
                 "frequency_cap", "sensitivity_tiers", "assumptions")
    samples = []
    for r in _pick(rows, n, lambda r: (r.get("branch"), r.get("channel"), r.get("tier"), r.get("offer_kind"))):
        text, parts, enc = _text(r.get("message"))
        samples.append({"guest_ref": r.get("guest_ref"), "branch": r.get("branch"), "channel": r.get("channel"),
                        "tier": r.get("tier"), "sens_pp": r.get("sens_pp"), "segment": r.get("segment"),
                        "language": r.get("language"), "offer": r.get("offer"), "offer_kind": r.get("offer_kind"),
                        "discount_pct": r.get("discount_pct"), "promo_code": r.get("promo_code"), "slot": r.get("slot"),
                        "send_at": r.get("send_at"), "status": r.get("send_status"), "fit": r.get("fit"),
                        "text": text, "segments": parts if r.get("channel") == "sms" else None,
                        "encoding": enc if r.get("channel") == "sms" else None})
    return _clean({"available": True, "run_id": s["run_id"], "restaurant": s.get("restaurant"),
                   "simulated": bool(s.get("simulated", True)), "dry_run": bool(s.get("dry_run", True)),
                   "sent": s.get("sent"), "sends": s.get("sends"), "plan": {k: p.get(k) for k in keep_plan},
                   "results": s.get("results"), "truth": s.get("truth"), "samples": samples})


def winback(con: sqlite3.Connection, n: int = 6) -> dict:
    s, rows = _latest(con, "winback")
    if not s:
        return {"available": False, "reason": "no win-back run yet"}
    samples = []
    for r in _pick(rows, n, lambda r: (r.get("language"), r.get("segment"), r.get("discount_pct"))):
        text, parts, enc = _text(r.get("message"))
        samples.append({"guest_ref": r.get("guest_ref"), "segment": r.get("segment"), "language": r.get("language"),
                        "discount_pct": r.get("discount_pct"), "promo_code": r.get("promo_code"),
                        "n_orders": r.get("n_orders"), "median_gap": r.get("median_gap"),
                        "recency_days": r.get("recency_days"), "overdue": r.get("overdue"), "text": text,
                        "segments": parts, "encoding": enc, "cost_uzs": r.get("sms_cost"), "status": r.get("sms_status")})
    return _clean({"available": True, "run_id": s["run_id"], "restaurant": s.get("restaurant"), "as_of": s.get("as_of"),
                   "simulated": bool(s.get("simulated", True)), "dry_run": bool(s.get("dry_run", True)),
                   "lapsed": s.get("lapsed"), "control": s.get("control"), "rates": s.get("rates"),
                   "results": s.get("results"), "truth": s.get("truth"), "discounts": s.get("discounts"),
                   "budget_uzs": s.get("budget_uzs"), "planned_spend_uzs": s.get("planned_spend_uzs"),
                   "window_days": s.get("window_days"), "samples": samples})


def offers(campaigns_db: str) -> dict:
    """Everything the walkthrough's analysis / offers / results steps show, in one read-only call."""
    con = _ro(campaigns_db)
    if con is None:
        return {"available": False, "reason": "no campaign run yet"}
    try:
        q, w = quiet(con), winback(con)
    finally:
        con.close()
    return {"available": bool(q.get("available") or w.get("available")), "quiet": q, "winback": w}
