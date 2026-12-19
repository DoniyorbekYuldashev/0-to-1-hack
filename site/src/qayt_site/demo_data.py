"""The SMS step: the actual per-guest SMS of the latest win-back run, read-only.

Source of truth is Qayt's win-back store (qayt/var/winback.sqlite3: guest, segment, language, discount, promo code,
SMS status and cost as the SMS service returned them). The SMS service does not keep message bodies, so the text is
rendered again with Qayt's own template module (qayt/outreach/messages.py, stdlib only) from the same inputs the
funnel used; it is byte-identical to what was handed to the SMS service. No phone numbers are read or returned.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sqlite3
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from .config import ROOT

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


@lru_cache(maxsize=4)
def _templates(path: str):
    p = Path(path)
    if not p.is_file():
        return None
    spec = importlib.util.spec_from_file_location("qayt_messages_ro", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def _ro(path: str) -> sqlite3.Connection | None:
    if not Path(path).is_file():
        return None
    con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    return con


def _pick(rows: list[dict], n: int) -> list[dict]:
    """A varied sample: round-robin over (language, segment, discount) so every kind shows up."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r["language"], r["segment"], r["discount_pct"]), []).append(r)
    order = sorted(groups, key=lambda k: (-len(groups[k]), k))
    out: list[dict] = []
    while len(out) < n and any(groups.values()):
        for k in order:
            if groups[k] and len(out) < n:
                out.append(groups[k].pop(0))
    return out


def sms_samples(winback_db: str, messages_py: str | None = None, n: int = 8) -> dict:
    con = _ro(winback_db)
    if con is None:
        return {"available": False, "reason": "no win-back run yet"}
    try:
        run = con.execute("SELECT run_id, summary FROM runs ORDER BY created_at DESC LIMIT 1").fetchone()
        if not run:
            return {"available": False, "reason": "no win-back run yet"}
        summary = json.loads(run["summary"] or "{}")
        rows = [json.loads(r["data"]) for r in con.execute("SELECT data FROM guests WHERE run_id=?", (run["run_id"],))]
    finally:
        con.close()
    sms = [r for r in rows if r.get("arm1") == "sms"]
    control = [r for r in rows if r.get("arm1") == "control"]
    params = summary.get("params") or {}
    brand = summary.get("restaurant") or "Restoran"
    try:
        until = (date.fromisoformat(summary.get("as_of")) + timedelta(days=int(params.get("window_days", 7)) - 1)
                 ).strftime("%d.%m")
    except (TypeError, ValueError):
        until = ""
    mod = _templates(messages_py or str(ROOT / "qayt" / "qayt" / "outreach" / "messages.py"))
    by_lang: dict[str, int] = {}
    for r in sms:
        by_lang[r.get("language") or "?"] = by_lang.get(r.get("language") or "?", 0) + 1
    out = []
    for r in _pick(sms, n):
        text = None
        if mod is not None:
            try:
                text = mod.render("winback", r["language"], brand=brand, dish=r.get("fav_dish") or "Osh",
                                  d=int(r["discount_pct"]), code=r["promo_code"], until=until)
                text = scrub_phones(text)
            except Exception:  # noqa: BLE001 - a template change must not break the page
                text = None
        parts, enc = segments(text) if text else (None, None)
        out.append({
            "guest_ref": r.get("guest_ref"), "segment": r.get("segment"), "language": r.get("language"),
            "discount_pct": r.get("discount_pct"), "promo_code": r.get("promo_code"), "dish": r.get("fav_dish"),
            "branch": r.get("home_branch"), "n_orders": r.get("n_orders"), "median_gap": r.get("median_gap"),
            "recency_days": r.get("recency_days"), "overdue": r.get("overdue"), "text": text, "segments": parts,
            "encoding": enc, "cost_uzs": r.get("sms_cost"), "status": r.get("sms_status"),
            "dry_run": bool(r.get("sms_dry_run", True)),
        })
    w1 = summary.get("wave1") or {}
    return {
        "available": True, "run_id": run["run_id"], "restaurant": brand, "as_of": summary.get("as_of"),
        "simulated": bool(summary.get("simulated", True)), "dry_run": bool(summary.get("dry_run", True)),
        "sms_count": len(sms), "control_count": len(control), "by_language": by_lang,
        "discounts": w1.get("discounts") or {}, "sms_cost_uzs": sum(int(r.get("sms_cost") or 0) for r in sms),
        "planned_spend_uzs": w1.get("planned_spend_uzs"), "budget_uzs": w1.get("budget_uzs"), "samples": out,
    }
