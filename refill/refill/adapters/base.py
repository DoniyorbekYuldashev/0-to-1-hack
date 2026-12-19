"""Common adapter helpers: write normalized tables into the Refill data model."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .. import db

TABLE_ORDER = ["restaurants", "branches", "menu_items", "stop_list", "guests", "orders", "order_items",
               "campaigns", "campaign_assignments", "outreach_events"]


def fill_guests_from_orders(orders: pd.DataFrame, restaurant_id: str, guests: pd.DataFrame | None = None) -> pd.DataFrame:
    """Every guest_ref seen in orders gets a guests row (consent flags default False = never contacted)."""
    first = orders.groupby("guest_ref").agg(first_order_at=("created_at", "min"),
                                            home_branch_id=("branch_id", lambda s: s.mode().iat[0]))
    g = first.reset_index()
    g["restaurant_id"] = restaurant_id
    # Default channels inferred from how the guest orders: ordering through the restaurant's Telegram bot means
    # they started the bot; ordering in the app means push is possible. SMS/call need explicit consent (law).
    if "source" in orders and orders["source"].notna().any():
        src = orders.groupby("guest_ref")["source"].agg(lambda s: set(s.dropna().astype(str).str.lower()))
        g["consent_telegram"] = g["guest_ref"].map(lambda r: "telegram" in src.get(r, set()))
        g["consent_push"] = g["guest_ref"].map(lambda r: "app" in src.get(r, set()))
    if guests is not None and len(guests):
        extra = guests.drop(columns=[c for c in ("first_order_at", "home_branch_id", "restaurant_id") if c in guests])
        g = g.merge(extra, on="guest_ref", how="left", suffixes=("_inferred", ""))
        for c in [c for c in g.columns if c.endswith("_inferred")]:
            base = c.removesuffix("_inferred")
            g[base] = g[base].where(g[base].notna(), g[c])
            g = g.drop(columns=[c])
    for c, default in (("language", "uz_latn"), ("consent_push", False), ("consent_telegram", False),
                       ("consent_sms", False), ("consent_call", False), ("opted_out_sms", False), ("opted_out_call", False)):
        if c not in g:
            g[c] = default
        g[c] = g[c].fillna(default)
    return g


def normalize_orders(orders: pd.DataFrame, courier_cost: int = 0, default_cost_ratio: float = 0.35) -> pd.DataFrame:
    o = orders.copy()
    o["created_at"] = pd.to_datetime(o["created_at"])
    if getattr(o["created_at"].dt, "tz", None) is not None:
        o["created_at"] = o["created_at"].dt.tz_convert("Asia/Tashkent").dt.tz_localize(None)
    for c in ("subtotal_uzs", "discount_uzs", "total_uzs", "cost_uzs"):
        if c not in o:
            o[c] = np.nan
    o["discount_uzs"] = o["discount_uzs"].fillna(0)
    o["subtotal_uzs"] = o["subtotal_uzs"].fillna(o["total_uzs"] + o["discount_uzs"])
    o["total_uzs"] = o["total_uzs"].fillna(o["subtotal_uzs"] - o["discount_uzs"])
    o["cost_uzs"] = o["cost_uzs"].fillna(o["subtotal_uzs"] * default_cost_ratio)
    for c in ("subtotal_uzs", "discount_uzs", "total_uzs", "cost_uzs"):
        o[c] = o[c].round().astype("int64")
    o["status"] = o.get("status", "delivered")
    o["status"] = o["status"].fillna("delivered").astype(str).str.lower().map(
        lambda s: "cancelled" if s.startswith("cancel") or s in ("rejected", "failed") else "delivered")
    for c in ("cancel_reason", "promo_code", "campaign_id", "delivery_minutes", "source"):
        if c not in o:
            o[c] = None
    return o


def write_tables(tables: dict[str, pd.DataFrame], path: Path | str | None = None, drop: bool = True) -> dict[str, int]:
    con = db.connect(path)
    counts = {}
    with db._lock:
        if drop:
            for t in TABLE_ORDER + ["approvals", "sim_truth_uplift", "sim_truth_capacity", "sim_truth_guests",
                                          "sim_truth_assign"]:
                con.execute(f"DROP TABLE IF EXISTS {t}")
        db.init_schema(con)
        for name in TABLE_ORDER:
            frame = tables.get(name)
            if frame is None or not len(frame):
                continue
            cols = [r[0] for r in con.execute(f"DESCRIBE {name}").fetchall()]
            keep = [c for c in frame.columns if c in cols]
            con.register("_tmp", frame[keep])
            con.execute(f"INSERT INTO {name} ({', '.join(keep)}) SELECT {', '.join(keep)} FROM _tmp")
            con.unregister("_tmp")
            counts[name] = len(frame)
    return counts
