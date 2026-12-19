"""Routines: the places a guest keeps coming back to, each with its own rhythm, and the ones that went quiet.

A place is anything a guest returns to:
  occasion    weekday lunch, weekday evening, weekend, late night
  dish        a dish they put in most orders
  channel     the restaurant's own bot / app / website (vs an aggregator, where the restaurant pays commission)
  restaurant  network mode: when the data holds several restaurants, each restaurant is a place
              ("orders from A every week and B every 10 days; C used to be monthly and is now 2 months late").

A routine goes quiet when the time since the guest last used that place is well past its own rhythm.
  gap     the guest still orders, just not there: they lost one habit, not the restaurant (easiest to win back)
  lapsed  the guest stopped everywhere: classic win-back
The engine is the same for one restaurant today and many tomorrow: only the place kinds change.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import env
from . import patterns as P

KINDS = ("occasion", "dish", "channel", "restaurant")
OCCASION = {
    "weekday_lunch": {"label": "weekday lunch", "days": "Mon-Fri", "hours": (11, 15), "uz": "ish kunlari tushlikda",
                      "ru": "в будни в обед", "send_hour": 10},
    "weekday_evening": {"label": "weekday evening", "days": "Mon-Fri", "hours": (17, 23), "uz": "ish kunlari kechqurun",
                        "ru": "в будни вечером", "send_hour": 16},
    "weekend": {"label": "weekend", "days": "Sat-Sun", "hours": (10, 23), "uz": "dam olish kunlari",
                "ru": "в выходные", "send_hour": 11},
    "late_night": {"label": "late night", "days": "every day", "hours": (23, 3), "uz": "kechasi", "ru": "ночью",
                   "send_hour": 17},
}
MIN_VISITS = 3       # a routine needs at least 3 visits to have a rhythm
MIN_SHARE = {"occasion": 0.25, "channel": 0.25, "restaurant": 0.15, "dish": 0.5}  # share of the guest's order days


def occasion_of(ts: pd.Series) -> pd.Series:
    h, wd = ts.dt.hour, ts.dt.day_of_week
    out = pd.Series(None, index=ts.index, dtype=object)
    out[(wd < 5) & (h >= 17) & (h < 23)] = "weekday_evening"
    out[(wd < 5) & (h >= 10) & (h < 15)] = "weekday_lunch"
    out[(wd >= 5) & (h >= 10) & (h < 23)] = "weekend"
    out[(h >= 23) | (h < 4)] = "late_night"
    return out


def _visits(d: dict) -> pd.DataFrame:
    """One row per (guest, place, order): guest_ref, kind, place, label, order_id, t, day, value."""
    o = P._done(d["orders"])
    o = o[~o["guest_pseudo"] & o["guest_ref"].notna()].copy()
    o["day"] = pd.to_datetime(o["business_day"])
    cols = ["guest_ref", "kind", "place", "label", "order_id", "created_at", "day", "value"]
    parts = []
    occ = occasion_of(o["created_at"])
    parts.append(o.assign(kind="occasion", place=occ, label=occ.map(lambda k: OCCASION.get(k, {}).get("label")),
                          value=o["total_uzs"]).dropna(subset=["place"])[cols])
    own = o[o["channel"] != "aggregator"]
    parts.append(own.assign(kind="channel", place="own", label="own bot / app / website", value=own["total_uzs"])[cols])
    if "restaurant" in o.columns and o["restaurant"].nunique() > 1:
        parts.append(o.assign(kind="restaurant", place=o["restaurant"], label=o["restaurant"], value=o["total_uzs"])[cols])
    it = P.real_items(d["items"])
    if len(it):
        it = it.merge(o[["order_id", "guest_ref", "created_at", "day"]], on="order_id")
        it = (it.groupby(["guest_ref", "order_id", "product_id"], as_index=False)
              .agg(name=("name", "last"), created_at=("created_at", "first"), day=("day", "first"),
                   value=("line_total", "sum")))
        parts.append(it.assign(kind="dish", place=it["product_id"], label=it["name"])[cols])
    return pd.concat(parts, ignore_index=True).rename(columns={"created_at": "t"})


def routines(d: dict) -> pd.DataFrame:
    """Every routine of every real guest with its rhythm and status (active / gap / lapsed). Cached on d."""
    if "routines" in d:
        return d["routines"]
    v = _visits(d)
    asof = pd.Timestamp(d["asof"])
    g = P.guest_profiles(d).set_index("guest_ref")
    keys = ["guest_ref", "kind", "place"]
    days = v.drop_duplicates(keys + ["day"]).sort_values("t").copy()
    days["gap"] = days.groupby(keys)["t"].diff().dt.total_seconds() / 86400
    r = days.groupby(keys).agg(label=("label", "last"), visits=("day", "size"), first=("t", "min"), last=("t", "max"),
                               gap_d=("gap", "median")).reset_index()
    r = r.merge(v.groupby(keys)["value"].mean().rename("value_per_visit").reset_index(), on=keys)
    guest_days = v.groupby("guest_ref")["day"].nunique()
    r["share"] = r["visits"] / r["guest_ref"].map(guest_days).clip(lower=1)
    r["recency_d"] = (asof - r["last"]).dt.total_seconds() / 86400
    gap = r["gap_d"].fillna(14).clip(lower=2)
    r["late_x"] = r["recency_d"] / gap
    g_last = r["guest_ref"].map(g["last"])
    g_rec = r["guest_ref"].map(g["recency_d"])
    g_gap = r["guest_ref"].map(g["gap_d"]).fillna(14).clip(lower=2)
    quiet = (r["visits"] >= MIN_VISITS) & (r["share"] >= r["kind"].map(MIN_SHARE)) & (r["recency_d"] > np.maximum(2 * gap, gap + 7))
    still = (g_last > r["last"] + pd.Timedelta(days=1)) & (g_rec <= np.maximum(2 * g_gap, 10))
    r["status"] = np.where(~quiet, "active", np.where(still, "gap", "lapsed"))
    r["missed_visits"] = ((r["recency_d"] - gap) / gap).clip(lower=0).round(1)
    per_month = 30 / gap
    r["lost_30d"] = per_month * r["value_per_visit"]
    com = float(env("REFILL_AGGREGATOR_COMMISSION", "0.20"))
    r.loc[r["kind"] == "channel", "lost_30d"] *= com   # they still order, via an aggregator: the loss is commission
    r["reach"] = r["guest_ref"].map(g["reach"])
    d["routines"] = r
    return r


def quiet_routines(d: dict, status: str = "gap") -> pd.DataFrame:
    """The quiet routine that costs the most per guest (one row per guest)."""
    r = routines(d)
    q = r[r["status"] == status].sort_values("lost_30d", ascending=False)
    return q.drop_duplicates("guest_ref").reset_index(drop=True)


def summary(d: dict) -> dict:
    """What the routines say about this restaurant: quiet habits per kind, how many guests, what it costs."""
    r = routines(d)
    gap = r[r["status"] == "gap"]
    kinds = {}
    for k, x in gap.groupby("kind"):
        top = (x.groupby("label").agg(guests=("guest_ref", "nunique"), lost_30d=("lost_30d", "sum"))
               .sort_values("lost_30d", ascending=False).head(4).reset_index())
        kinds[k] = {"guests": int(x["guest_ref"].nunique()), "reachable": int(x.loc[x["reach"].notna(), "guest_ref"].nunique()),
                    "usual_every_d": round(float(x["gap_d"].median()), 1), "now_d": round(float(x["recency_d"].median()), 1),
                    "lost_30d": round(float(x["lost_30d"].sum()), -3),
                    "top": [{"label": t.label, "guests": int(t.guests), "lost_30d": round(float(t.lost_30d), -3)}
                            for t in top.itertuples()]}
    active = r[r["status"] == "active"]
    return {"guests_with_routines": int(r.loc[r["visits"] >= MIN_VISITS, "guest_ref"].nunique()),
            "routines": int((r["visits"] >= MIN_VISITS).sum()),
            "habits_per_guest": round(float(active[active["visits"] >= MIN_VISITS].groupby("guest_ref").size().mean() or 0), 1),
            "gap_guests": int(gap["guest_ref"].nunique()),
            "gap_lost_30d": round(float(quiet_routines(d)["lost_30d"].sum()), -3) if len(gap) else 0.0,
            "kinds": kinds, "network_mode": bool((r["kind"] == "restaurant").any())}


def guest_routines(d: dict, guest_ref: str) -> list[dict]:
    r = routines(d)
    x = r[(r["guest_ref"] == guest_ref) & (r["visits"] >= MIN_VISITS)].sort_values("visits", ascending=False)
    return [{"kind": t.kind, "place": t.label, "visits": int(t.visits), "usual_every_d": round(float(t.gap_d or 0), 1),
             "last_d_ago": round(float(t.recency_d), 1), "status": t.status} for t in x.itertuples()]
