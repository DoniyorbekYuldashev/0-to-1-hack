"""Bring your own data: CSV/Parquet export + a column-mapping file -> Refill's canonical tables + a validation report.

When Delever's export (or anyone's) arrives, only the mapping JSON changes; the analysis code stays the same. The
canonical tables are the ones in data/schema.sql, the same ones the Delever MCP adapter writes.

Mapping file (JSON; example: refill/adapters/byod_mapping.example.json):
{
  "restaurant": {"restaurant_id": "...", "name": "...", "margin_floor_pct": 0.30, "courier_cost_uzs": 0,
                 "default_cost_ratio": 0.35},
  "tables": {
    "orders": {"file": "orders.csv", "columns": {"order_id": "id", "guest_ref": "customer_id",
               "created_at": "created", "total_uzs": "total", ...},
               "defaults": {"branch_id": "main"}, "datetime_format": null, "timezone": null,
               "status_map": {"done": "delivered"}},
    "guests": {...}, "branches": {...}, "campaigns": {...}, "campaign_assignments": {...}
  }
}
`columns` maps OUR column -> THEIR column. Unknown table names are refused. Guest ids that look like phone
numbers are hashed (no phone numbers are stored). Files are read as data only (CSV/Parquet), nothing executed.

  uv run refill import-data --mapping my_mapping.json --check     # report only
  uv run refill import-data --mapping my_mapping.json             # report + write var/refill_csv.duckdb
  then REFILL_SOURCE=csv, `uv run refill train`
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import VAR_DIR
from .base import fill_guests_from_orders, normalize_orders, write_tables
from .delever_mcp import pseudonymize

REQUIRED = {"orders": ["order_id", "guest_ref", "created_at"]}
KNOWN = {
    "orders": ["order_id", "guest_ref", "branch_id", "created_at", "status", "cancel_reason", "subtotal_uzs",
               "discount_uzs", "total_uzs", "cost_uzs", "promo_code", "campaign_id", "delivery_minutes", "source"],
    "guests": ["guest_ref", "home_branch_id", "language", "consent_push", "consent_telegram", "consent_sms",
               "consent_call", "opted_out_sms", "opted_out_call"],
    "branches": ["branch_id", "name", "district", "open_hour", "close_hour"],
    "menu_items": ["item_id", "name", "category", "price_uzs", "cost_uzs"],
    "order_items": ["order_id", "item_id", "qty", "price_uzs", "cost_uzs"],
    "campaigns": ["campaign_id", "name", "source", "start_at", "end_at", "has_control", "status"],
    "campaign_assignments": ["campaign_id", "guest_ref", "variant", "channel", "discount_pct", "promo_code",
                             "assigned_at"],
}
BOOL_COLS = {"consent_push", "consent_telegram", "consent_sms", "consent_call", "opted_out_sms", "opted_out_call",
             "has_control"}
TRUE = {"1", "true", "yes", "y", "ha", "да", "t"}


def read_file(path: Path) -> pd.DataFrame:
    suf = path.suffix.lower()
    if suf == ".parquet":
        return pd.read_parquet(path)
    if suf in (".csv", ".gz", ".txt", ".tsv"):
        sep = "\t" if suf == ".tsv" or path.name.endswith(".tsv.gz") else None
        return pd.read_csv(path, sep=sep, engine="python" if sep is None else "c", dtype=str)
    raise ValueError(f"{path.name}: only .csv/.tsv(.gz) and .parquet are read")


def load_mapping(path: str | Path) -> dict:
    m = json.loads(Path(path).read_text(encoding="utf-8"))
    unknown = set(m.get("tables", {})) - set(KNOWN)
    if unknown:
        raise ValueError(f"unknown tables in mapping: {sorted(unknown)} (known: {sorted(KNOWN)})")
    m["_dir"] = str(Path(path).resolve().parent)
    return m


def _as_bool(s: pd.Series) -> pd.Series:
    return s.map(lambda v: str(v).strip().lower() in TRUE if pd.notna(v) else False)


def apply_table(name: str, spec: dict, base_dir: Path) -> tuple[pd.DataFrame, dict]:
    """Read one file and rename/convert it to canonical columns. Returns (frame, notes)."""
    path = Path(spec["file"])
    path = path if path.is_absolute() else base_dir / path
    raw = read_file(path)
    cols = spec.get("columns", {})
    bad = set(cols) - set(KNOWN[name])
    if bad:
        raise ValueError(f"{name}: unknown canonical columns {sorted(bad)}")
    missing_src = [theirs for ours, theirs in cols.items() if theirs not in raw.columns]
    df = pd.DataFrame({ours: raw[theirs] for ours, theirs in cols.items() if theirs in raw.columns})
    for k, v in (spec.get("defaults") or {}).items():
        if k not in df:
            df[k] = v
        else:
            df[k] = df[k].fillna(v)
    for c in [c for c in df.columns if c in BOOL_COLS]:
        df[c] = _as_bool(df[c])
    for c in ("created_at", "start_at", "end_at", "assigned_at"):
        if c in df:
            ts = pd.to_datetime(df[c], format=spec.get("datetime_format"), errors="coerce", utc=bool(spec.get("timezone")))
            if spec.get("timezone"):
                ts = ts.dt.tz_convert("Asia/Tashkent").dt.tz_localize(None)
            df[c] = ts
    for c in ("subtotal_uzs", "discount_uzs", "total_uzs", "cost_uzs", "price_uzs", "delivery_minutes", "qty",
              "discount_pct", "open_hour", "close_hour"):
        if c in df:
            df[c] = pd.to_numeric(df[c].astype(str).str.replace(r"[\s,]", "", regex=True), errors="coerce")
    if "status" in df and spec.get("status_map"):
        df["status"] = df["status"].map(lambda v: spec["status_map"].get(str(v), v))
    if "guest_ref" in df:
        df["guest_ref"] = df["guest_ref"].map(lambda v: v if pd.isna(v) or str(v).startswith(("g_", "dlv_"))
                                              else pseudonymize(v))
    return df, {"file": path.name, "rows_in_file": int(len(raw)), "mapped_columns": sorted(df.columns),
                "source_columns_not_found": missing_src}


def canonical_report(t: dict[str, pd.DataFrame], notes: dict | None = None) -> dict:
    """What the data contains and which Refill analyses can run on it. Works on any canonical tables
    (BYOD import, Delever MCP sync, simulator)."""
    o = t.get("orders", pd.DataFrame())
    g = t.get("guests", pd.DataFrame())
    ca = t.get("campaign_assignments", pd.DataFrame())
    rep: dict = {"tables": {}, "analyses": [], "warnings": []}
    for name, df in t.items():
        if df is None:
            continue
        rep["tables"][name] = {"rows": int(len(df)),
                               "missing_share": {c: round(float(df[c].isna().mean()), 3) for c in df.columns
                                                 if df[c].isna().any()},
                               **((notes or {}).get(name) or {})}
    req_missing = [c for c in REQUIRED["orders"] if c not in o.columns]
    if o.empty or req_missing:
        rep["analyses"].append({"analysis": "anything", "can_run": False,
                                "why": f"orders need {REQUIRED['orders']}; missing {req_missing}"})
        return rep
    ts = pd.to_datetime(o["created_at"], errors="coerce")
    bad_ts = int(ts.isna().sum())
    span = (ts.max() - ts.min()).days if ts.notna().any() else 0
    per = o.groupby("guest_ref").size()
    days = o.assign(d=ts.dt.date).groupby("guest_ref")["d"].nunique()
    rep["orders"] = {"rows": int(len(o)), "from": str(ts.min()), "to": str(ts.max()), "days": int(span),
                     "guests": int(per.size), "unparsed_timestamps": bad_ts,
                     "duplicate_order_ids": int(o["order_id"].duplicated().sum()),
                     "guests_with_4plus_order_days": int((days >= 4).sum()),
                     "median_orders_per_guest": float(per.median()),
                     "hashed_phone_like_ids": int(o["guest_ref"].astype(str).str.startswith("dlv_h_").sum())}
    if bad_ts:
        rep["warnings"].append(f"{bad_ts} order timestamps could not be parsed (set datetime_format)")
    if rep["orders"]["duplicate_order_ids"]:
        rep["warnings"].append("duplicate order ids: keep one row per order (items go to order_items)")
    has = lambda df, c: c in df.columns and df[c].notna().any()  # noqa: E731

    def add(name, ok, why):
        rep["analyses"].append({"analysis": name, "can_run": bool(ok), "why": why})

    add("lapse detection by each guest's own rhythm", span >= 60 and (days >= 4).sum() >= 50,
        f"{span} days of history, {(days >= 4).sum()} guests with 4+ order days (needs >= 60 days, >= 50 guests)")
    add("rhythm gate (who + when)", span >= 30, "order timestamps per guest")
    add("demand forecast", span >= 56, f"{span} days (needs >= 8 weeks; branch_id optional)")
    money = has(o, "total_uzs") or has(o, "subtotal_uzs")
    add("discount sizing under the margin floor", money,
        "order totals present" + ("" if has(o, "cost_uzs") else "; food cost missing, default cost ratio is used")
        if money else "needs total_uzs or subtotal_uzs")
    sms = has(g, "consent_sms")
    add("win-back SMS wave", sms, "per-guest SMS consent present" if sms else
        "no consent_sms: SMS stays off (advertising SMS needs consent by law)")
    add("interview calls", has(g, "consent_call"), "per-guest call consent" if has(g, "consent_call") else
        "no consent_call: calls stay off")
    add("problems confirmed by order data", has(o, "delivery_minutes") or has(o, "cancel_reason"),
        "delivery_minutes / cancel_reason" if has(o, "delivery_minutes") or has(o, "cancel_reason")
        else "no delivery_minutes or cancel_reason")
    ctrl = has(ca, "variant") and (ca["variant"].astype(str) == "control").any()
    add("own uplift model (randomized campaigns)", ctrl and len(ca) >= 300,
        f"{len(ca)} campaign assignments with a control group" if ctrl else
        "no campaign log with a control group: the simulator-trained model is used as a prior until Refill's first "
        "test with a control group")
    add("policy replay on real data", ctrl and has(ca, "channel") and has(ca, "discount_pct"),
        "needs a send log with control, channel, discount (and the assignment probability)")
    add("proof card (MDE)", True, f"{per.size} guests")
    return rep


def import_data(mapping_path: str | Path, write: bool = True, db_path: str | Path | None = None) -> dict:
    m = load_mapping(mapping_path)
    base_dir = Path(m["_dir"])
    r = m.get("restaurant", {})
    rid = r.get("restaurant_id", "byod_restaurant")
    tables, notes = {}, {}
    for name, spec in m.get("tables", {}).items():
        tables[name], notes[name] = apply_table(name, spec, base_dir)
    if "orders" not in tables:
        raise ValueError("the mapping needs at least an orders table")
    rep = canonical_report(tables, notes)
    if not write or not all(a["can_run"] for a in rep["analyses"] if a["analysis"] == "anything"):
        return {"report": rep, "written": None}
    o = tables["orders"].dropna(subset=["order_id", "guest_ref", "created_at"]).drop_duplicates("order_id")
    if "branch_id" not in o:
        o["branch_id"] = "main"
    o["restaurant_id"] = rid
    o = normalize_orders(o, int(r.get("courier_cost_uzs", 0)), float(r.get("default_cost_ratio", 0.35)))
    o["subtotal_uzs"] = o["subtotal_uzs"].where(o["subtotal_uzs"] > 0, 0)
    guests = fill_guests_from_orders(o, rid, tables.get("guests"))
    br = tables.get("branches")
    if br is None or br.empty:
        br = pd.DataFrame({"branch_id": o["branch_id"].dropna().unique()})
        br["name"] = br["branch_id"]
    br["restaurant_id"] = rid
    out = {"restaurants": pd.DataFrame([{"restaurant_id": rid, "name": r.get("name", rid),
                                         "margin_floor_pct": float(r.get("margin_floor_pct", 0.30)),
                                         "courier_cost_uzs": int(r.get("courier_cost_uzs", 0)), "source": "csv"}]),
           "branches": br, "guests": guests, "orders": o}
    for name in ("menu_items", "order_items", "campaigns", "campaign_assignments"):
        if name in tables:
            f = tables[name]
            if name in ("menu_items", "campaigns"):
                f = f.assign(restaurant_id=rid)
            out[name] = f
    path = db_path or (VAR_DIR / "refill_csv.duckdb")
    counts = write_tables(out, path)
    return {"report": rep, "written": counts, "db": str(path),
            "next": "set REFILL_SOURCE=csv, then `uv run refill train`, `uv run refill winback --no-services`"}


def report_text(rep: dict) -> str:
    lines = []
    o = rep.get("orders")
    if o:
        lines.append(f"orders: {o['rows']:,} rows, {o['guests']:,} guests, {o['from'][:10]} .. {o['to'][:10]} "
                     f"({o['days']} days); {o['guests_with_4plus_order_days']:,} guests with 4+ order days")
    for name, t in rep["tables"].items():
        miss = ", ".join(f"{c} {v:.0%}" for c, v in t.get("missing_share", {}).items())
        nf = t.get("source_columns_not_found")
        lines.append(f"  {name}: {t['rows']:,} rows" + (f"; missing: {miss}" if miss else "")
                     + (f"; source columns not found: {nf}" if nf else ""))
    lines.append("analyses:")
    for a in rep["analyses"]:
        lines.append(f"  [{'ok' if a['can_run'] else '--'}] {a['analysis']}: {a['why']}")
    for w in rep.get("warnings", []):
        lines.append(f"  warning: {w}")
    return "\n".join(lines)


def export_simulator_sample(folder: str | Path, con=None, guests: int = 2000) -> Path:
    """Write a small export from the simulator in a foreign layout (for the demo and tests of the mapping)."""
    from .. import db

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    refs = db.df("SELECT guest_ref FROM guests ORDER BY guest_ref LIMIT ?", [guests], con=con)["guest_ref"].tolist()
    sel = pd.DataFrame({"guest_ref": refs})
    o = db.df("SELECT order_id, guest_ref, branch_id, created_at, status, total_uzs, discount_uzs, delivery_minutes "
              "FROM orders", con=con).merge(sel, on="guest_ref")
    o = o.rename(columns={"order_id": "ID заказа", "guest_ref": "customer_id", "branch_id": "filial",
                          "created_at": "sana", "status": "holat", "total_uzs": "jami", "discount_uzs": "chegirma",
                          "delivery_minutes": "yetkazish_min"})
    o["sana"] = pd.to_datetime(o["sana"]).dt.strftime("%d.%m.%Y %H:%M")
    o["holat"] = o["holat"].map({"delivered": "yetkazildi", "cancelled": "bekor"})
    o.to_csv(folder / "orders.csv", index=False)
    g = db.df("SELECT guest_ref, consent_sms, language FROM guests", con=con).merge(sel, on="guest_ref")
    g.rename(columns={"guest_ref": "customer_id", "consent_sms": "sms_rozi", "language": "til"}) \
        .assign(sms_rozi=lambda d: np.where(d.sms_rozi, "ha", "yo'q")).to_csv(folder / "customers.csv", index=False)
    mapping = {
        "restaurant": {"restaurant_id": "sample_export", "name": "Sample export (from the simulator)",
                       "margin_floor_pct": 0.30, "courier_cost_uzs": 6000, "default_cost_ratio": 0.35},
        "tables": {
            "orders": {"file": "orders.csv", "datetime_format": "%d.%m.%Y %H:%M",
                       "columns": {"order_id": "ID заказа", "guest_ref": "customer_id", "branch_id": "filial",
                                   "created_at": "sana", "status": "holat", "total_uzs": "jami",
                                   "discount_uzs": "chegirma", "delivery_minutes": "yetkazish_min"},
                       "status_map": {"yetkazildi": "delivered", "bekor": "cancelled"}},
            "guests": {"file": "customers.csv",
                       "columns": {"guest_ref": "customer_id", "consent_sms": "sms_rozi", "language": "til"}},
        },
    }
    p = folder / "mapping.json"
    p.write_text(json.dumps(mapping, ensure_ascii=False, indent=1), encoding="utf-8")
    return p
