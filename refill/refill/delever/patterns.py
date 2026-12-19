"""Patterns in real Delever data: load by hour, guest rhythm, channel mix, discount dependence, baskets.

Everything reads the anonymized dlv_* tables written by sync.py. Guests are salted hashes; shared aggregator
accounts (one client_id behind many people) are excluded from guest-level analysis.
"""
from __future__ import annotations

from datetime import datetime
from itertools import combinations
from pathlib import Path

import duckdb
import pandas as pd

from .. import db
from .sync import PACKAGING_HINTS, db_path, load_meta

_cache: dict = {}


def load(path: Path | None = None) -> dict:
    """dlv_* tables as DataFrames (cached by file mtime)."""
    p = Path(path or db_path())
    if not p.exists():
        raise FileNotFoundError("no Delever data yet: run `uv run refill delever-sync` (or --fixture)")
    key = (str(p), p.stat().st_mtime)
    if _cache.get("key") == key:
        return _cache["data"]
    # a short read-only connection, so a sync in another process is never blocked by an open dashboard
    shared = db._conns.get(str(p))
    con = shared or duckdb.connect(str(p), read_only=True)
    try:
        with db._lock:
            cur = con.cursor()
            try:
                d = {t: cur.execute(f"SELECT * FROM dlv_{t}").df() for t in ("orders", "items", "branches", "stoplist")}
                d["meta"] = load_meta(cur)
                d["stoplog"] = _optional(cur, "dlv_stoplist_log")
                # network mode (simulated network fixture): Delever's cross-restaurant view
                net = {t: _optional(cur, f"net_{t}") for t in ("orders", "items", "branches", "guests", "menu", "stoplog")}
                d["net"] = net if net["orders"] is not None else None
                for t in ("orders", "items"):
                    after = _optional(cur, f"after_{t}")
                    if after is not None:
                        d.setdefault("after", {})[t] = after
            finally:
                cur.close()
    finally:
        if shared is None:
            con.close()
    o = d["orders"]
    o["created_at"] = pd.to_datetime(o["created_at"])
    d["asof"] = o["created_at"].max() if len(o) else datetime.now()
    if d.get("net") is not None:
        d["net"]["orders"]["created_at"] = pd.to_datetime(d["net"]["orders"]["created_at"])
    if d.get("after"):
        d["after"]["orders"]["created_at"] = pd.to_datetime(d["after"]["orders"]["created_at"])
    if d.get("stoplog") is not None and len(d["stoplog"]):
        d["stoplog"]["seen_at"] = pd.to_datetime(d["stoplog"]["seen_at"])
    _cache.update(key=key, data=d)
    return d


def _optional(cur, table: str):
    try:
        return cur.execute(f"SELECT * FROM {table}").df()
    except duckdb.Error:
        return None


def _done(o: pd.DataFrame) -> pd.DataFrame:
    return o[o["status"] == "finished"]


# ---------------------------------------------------------------- load by hour, quiet windows

def hourly_load(d: dict) -> pd.DataFrame:
    """Average orders per hour of day per active branch (all non-cancelled orders), with share of that branch's peak."""
    o = d["orders"]
    o = o[o["status"] != "cancelled"]
    days = max(1, o["business_day"].nunique())
    g = o.groupby(["branch_id", "hour"]).size().rename("orders").reset_index()
    g["per_hour"] = g["orders"] / days
    peak = g.groupby("branch_id")["per_hour"].transform("max")
    g["pct_of_peak"] = (g["per_hour"] / peak).round(3)
    names = d["branches"].set_index("branch_id")["name"]
    g["branch"] = g["branch_id"].map(names)
    return g


def quiet_windows(d: dict, threshold: float = 0.45, min_hours: int = 2, day_hours: tuple = (10, 22)) -> list[dict]:
    """Contiguous daytime hours where a branch runs below `threshold` of its own peak hour."""
    g = hourly_load(d)
    out = []
    for bid, b in g.groupby("branch_id"):
        peak = b["per_hour"].max()
        by_h = b.set_index("hour")["per_hour"].reindex(range(24)).fillna(0)
        run: list[int] = []
        for h in list(range(day_hours[0], day_hours[1])) + [None]:
            if h is not None and by_h[h] > 0 and by_h[h] < threshold * peak:
                run.append(h)
                continue
            if len(run) >= min_hours:
                load = float(by_h[run].mean())
                out.append({"branch_id": bid, "branch": b["branch"].iat[0], "start": run[0], "end": run[-1] + 1,
                            "avg_per_hour": round(load, 1), "peak_per_hour": round(float(peak), 1),
                            "pct_of_peak": round(float(load / peak), 2),
                            "idle_orders_per_day": round(float((peak * threshold - by_h[run]).clip(lower=0).sum()), 1)})
            run = []
    return sorted(out, key=lambda w: -w["idle_orders_per_day"])


# ---------------------------------------------------------------- guests

def guest_profiles(d: dict) -> pd.DataFrame:
    """One row per real guest (shared aggregator accounts excluded), from finished orders."""
    if "guests" in d:
        return d["guests"]
    o = _done(d["orders"])
    o = o[~o["guest_pseudo"] & o["guest_ref"].notna()].sort_values("created_at").copy()
    asof = d["asof"]
    o["is_agg"] = (o["channel"] == "aggregator").astype(float)
    o["disc"] = o["has_discount"].astype(float)
    o["gap"] = o.groupby("guest_ref")["created_at"].diff().dt.total_seconds() / 86400
    grp = o.groupby("guest_ref")
    g = grp.agg(n=("order_id", "size"), first=("created_at", "min"), last=("created_at", "max"),
                avg_check=("total_uzs", "mean"), total=("total_uzs", "sum"), agg_share=("is_agg", "mean"),
                disc_share=("disc", "mean"), gap_d=("gap", "median"))
    g["fav_hour"] = _mode(o, "hour")
    g["home_branch"] = _mode(o, "branch_id")
    g["recency_d"] = (asof - g["last"]).dt.total_seconds() / 86400
    g["own_share"] = 1 - g["agg_share"]
    tg = set(o.loc[o["own_channel"] == "telegram", "guest_ref"])
    app = set(o.loc[o["own_channel"] == "app", "guest_ref"])
    g["reach"] = [("telegram" if r in tg else "app" if r in app else None) for r in g.index]
    # favourite real dish (packaging and sauces excluded)
    it = real_items(d["items"]).merge(o[["order_id", "guest_ref"]], on="order_id")
    # ranked by money spent, so a 35,000 burger beats the 8,000 cola that rides along with it
    it = it.assign(spend=it["qty"] * it["unit_price"])
    fav = (it.groupby(["guest_ref", "product_id", "name"])["spend"].sum().reset_index()
           .sort_values(["guest_ref", "spend"], ascending=[True, False]))
    price = it.groupby("product_id")["unit_price"].median()
    top = fav.groupby("guest_ref").head(2).copy()
    top["rank"] = top.groupby("guest_ref").cumcount()
    for k, suffix in ((0, ""), (1, "_2")):
        t = top[top["rank"] == k].set_index("guest_ref")
        g["fav_product_id" + suffix] = t["product_id"].reindex(g.index)
        g["fav_product" + suffix] = t["name"].reindex(g.index)
        g["fav_price" + suffix] = t["product_id"].map(price).reindex(g.index)
    g["segment"] = [_segment(n, r, gp) for n, r, gp in zip(g["n"], g["recency_d"], g["gap_d"])]
    g["discount_hunter"] = (g["disc_share"] >= 0.6) & (g["n"] >= 2)
    g["full_price"] = (g["disc_share"] == 0) & (g["n"] >= 3)
    g["mixed_channel"] = (g["agg_share"] > 0) & (g["agg_share"] < 1)
    g = g.reset_index()
    d["guests"] = g
    return g


def _mode(o: pd.DataFrame, col: str) -> pd.Series:
    k = o.groupby(["guest_ref", col]).size().reset_index(name="k").sort_values(["guest_ref", "k"], ascending=[True, False])
    return k.drop_duplicates("guest_ref").set_index("guest_ref")[col]


def real_items(it: pd.DataFrame) -> pd.DataFrame:
    """Order lines without packaging, sauces and cutlery."""
    if it.empty:
        return it
    name = it["name"].fillna("").str.lower()
    pack = (it["unit_price"] <= 5000) | name.str.contains("|".join(PACKAGING_HINTS), regex=True)
    return it[~pack]


def _segment(n: int, rec: float, gap: float) -> str:
    if n == 1:
        return "new" if rec <= 14 else "one_time"
    gap = gap if gap and gap > 0 else 14
    if rec <= 1.5 * gap:
        return "regular"
    if rec <= 4 * gap:
        return "drifting"
    return "lapsed"


def segments(d: dict) -> dict:
    g = guest_profiles(d)
    by = g.groupby("segment").agg(guests=("guest_ref", "size"), avg_check=("avg_check", "mean"),
                                  reachable=("reach", lambda s: int(s.notna().sum())))
    by["avg_check"] = by["avg_check"].round(-2)
    return {"segments": by.reset_index().to_dict("records"),
            "flags": {"discount_hunters": int(g["discount_hunter"].sum()), "full_price_regulars": int(g["full_price"].sum()),
                      "mixed_channel": int(g["mixed_channel"].sum()),
                      "aggregator_only": int((g["agg_share"] == 1).sum()),
                      "reachable_own_channel": int(g["reach"].notna().sum())},
            "guests": int(len(g))}


# ---------------------------------------------------------------- baskets

def basket_pairs(d: dict, top: int = 5, min_orders: int = 30) -> list[dict]:
    it = real_items(d["items"])
    baskets = it.groupby("order_id")["name"].agg(lambda s: sorted(set(s)))
    n = len(baskets)
    if n == 0:
        return []
    single = baskets.explode().value_counts()
    pairs: dict = {}
    for b in baskets:
        for a, c in combinations(b, 2):
            pairs[(a, c)] = pairs.get((a, c), 0) + 1
    rows = []
    for (a, c), k in pairs.items():
        if k < min_orders:
            continue
        lift = (k / n) / ((single[a] / n) * (single[c] / n))
        if lift < 1.1:
            continue
        rows.append({"a": a, "b": c, "orders": k, "lift": round(float(lift), 2),
                     "pct_of_a": round(k / single[a], 2)})
    return sorted(rows, key=lambda r: -r["lift"])[:top]


# ---------------------------------------------------------------- headline patterns for the agent and dashboard

def patterns(d: dict | None = None) -> dict:
    d = d or load()
    o = d["orders"]
    done = _done(o)
    g = guest_profiles(d)
    out = []
    days = max(1, o["business_day"].nunique())

    agg = done["channel"] == "aggregator"
    mixed = g[g["mixed_channel"] & g["reach"].notna()]
    mixed_agg_orders = int(done[done["guest_ref"].isin(set(mixed["guest_ref"])) & agg].shape[0])
    out.append({"id": "channel_mix", "title": "Most orders go through aggregators",
                "finding": f"{agg.mean():.0%} of finished orders and {done.loc[agg, 'total_uzs'].sum() / max(1, done['total_uzs'].sum()):.0%} "
                           f"of revenue come through aggregators. {len(mixed)} guests already order both ways and can be "
                           f"reached in your own bot/app; they placed {mixed_agg_orders} aggregator orders in {days} days.",
                "numbers": {"aggregator_order_share": round(float(agg.mean()), 3), "mixed_reachable_guests": int(len(mixed)),
                            "their_aggregator_orders": mixed_agg_orders, "days": days},
                "action": "Offer these guests a reason to order direct (own channel, no commission)."})

    q = quiet_windows(d)
    if q:
        top3 = q[:3]
        out.append({"id": "quiet_hours", "title": "Branches sit idle at the same hours every day",
                    "finding": "; ".join(f"{w['branch']} {w['start']:02d}-{w['end']:02d}h runs at {w['pct_of_peak']:.0%} of its peak"
                                         for w in top3),
                    "numbers": {"windows": top3, "all_windows": len(q)},
                    "action": "Time-limited personal offers valid only in each branch's quiet window."})

    drift = g[g["segment"] == "drifting"]
    out.append({"id": "drifting", "title": "Regulars drifting past their own rhythm",
                "finding": f"{len(drift)} guests are late by their own usual gap (median gap {drift['gap_d'].median():.0f} days, "
                           f"now {drift['recency_d'].median():.0f} days since last order); "
                           f"{int(drift['reach'].notna().sum())} of them are reachable in your own channels.",
                "numbers": {"guests": int(len(drift)), "reachable": int(drift["reach"].notna().sum()),
                            "avg_check": round(float(drift["avg_check"].mean() or 0), -2)},
                "action": "Remind them at their usual hour with their usual dish; discount only if they need one."})

    from . import routines as R  # noqa: PLC0415 (routines builds on this module)

    rs = R.summary(d)
    texts = {
        "occasion": ("Guests who dropped one habit but still order",
                     "stopped their {top} (usually every {every:.0f} days, now {now:.0f}) but still order at other times",
                     "Bring back that habit: an offer valid only at that time, on what they used to order then."),
        "dish": ("Regulars who stopped adding a dish they always ordered",
                 "still order but stopped adding a dish that was in most of their orders (top: {top})",
                 "Offer that dish on their next order instead of a discount on everything."),
        "channel": ("Regulars who moved from your own bot or app to aggregators",
                    "ordered in your own channels every {every:.0f} days and now order only via aggregators",
                    "Give them a reason to come back to your own channel: you keep the commission."),
    }
    for k, (title, line, action) in texts.items():
        x = rs["kinds"].get(k)
        if not x or x["guests"] < 3:
            continue
        top = ", ".join(t["label"] for t in x["top"][:2])
        out.append({"id": f"routine_{k}", "title": title,
                    "finding": f"{x['guests']} guests " + line.format(top=top, every=x["usual_every_d"], now=x["now_d"])
                               + f"; {x['reachable']} reachable in your own channels. At their old rhythm that is "
                               f"{x['lost_30d'] / 1e6:.1f} mln so'm a month" + (" in commission." if k == "channel" else "."),
                    "numbers": x, "action": action})

    hunters, full = int(g["discount_hunter"].sum()), int(g["full_price"].sum())
    out.append({"id": "discounts", "title": "Who needs a discount and who does not",
                "finding": f"{done['has_discount'].mean():.0%} of orders carry a discount. {hunters} guests order mostly with a "
                           f"discount; {full} regulars never use one: a discount for them is margin given away.",
                "numbers": {"discounted_order_share": round(float(done["has_discount"].mean()), 3),
                            "discount_hunters": hunters, "full_price_regulars": full},
                "action": "Give discounts only where they change behaviour; plain reminders for full-price regulars."})

    daily = o.groupby("business_day").size()
    if len(daily) >= 7:
        med = float(daily.median())
        spike_day, spike = str(pd.Timestamp(daily.idxmax()).date()), float(daily.max())
        if spike > 1.3 * med:
            sd = done[pd.to_datetime(done["business_day"]).dt.date.astype(str) == spike_day]
            out.append({"id": "promo_spike", "title": "Discount days move the aggregator crowd",
                        "finding": f"{spike_day}: {int(spike)} orders vs a median day of {int(med)} (+{spike / med - 1:.0%}); "
                                   f"{sd['has_discount'].mean():.0%} of that day's orders were discounted, "
                                   f"{(sd['channel'] == 'aggregator').mean():.0%} came via aggregators.",
                        "numbers": {"day": spike_day, "orders": int(spike), "median_day": int(med)},
                        "action": "Price sensitivity is real for part of the base: target it, do not blanket it."})

    pairs = basket_pairs(d, top=3)
    if pairs:
        out.append({"id": "baskets", "title": "Dishes that sell together",
                    "finding": "; ".join(f"{p['a']} + {p['b']} (lift {p['lift']})" for p in pairs),
                    "numbers": {"pairs": pairs}, "action": "Use the pair in the offer: 'your usual + its partner'."})

    stop = d["stoplist"]
    if len(stop) and "product_id" in stop:
        blocked = g.merge(stop, left_on=["home_branch", "fav_product_id"], right_on=["branch_id", "product_id"])
        out.append({"id": "stop_list", "title": "Favourites on the stop list right now",
                    "finding": f"{len(blocked)} guests' favourite dish is stopped at their home branch today: "
                               f"offers switch them to their second favourite.",
                    "numbers": {"guests": int(len(blocked)), "stopped_items": int(len(stop))},
                    "action": "Never advertise a dish that cannot be cooked."})
    meta = d["meta"]
    return {"restaurant": meta.get("restaurant"), "period": f"{meta.get('first_day')} .. {meta.get('last_day')}",
            "orders": int(len(o)), "finished": int(len(done)), "guests": int(len(g)),
            "fixture": bool(meta.get("fixture")), "patterns": out}


def status() -> dict:
    p = db_path()
    if not p.exists():
        return {"synced": False, "hint": "run `uv run refill delever-login` then `uv run refill delever-sync`"}
    d = load()
    m = d["meta"]
    return {"synced": True, "restaurant": m.get("restaurant"), "fixture": bool(m.get("fixture")),
            "synced_at": m.get("synced_at"), "days": m.get("days"), "orders": int(len(d["orders"])),
            "branches_active": m.get("branches_active"), "pseudo_guests": m.get("pseudo_guests"),
            "food_cost_ratio": m.get("food_cost_ratio"), "read_calls": m.get("calls"),
            "simulated": bool(m.get("simulated")), "network": bool(m.get("network"))}
