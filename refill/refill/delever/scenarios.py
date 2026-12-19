"""Seven pitch scenarios on Delever's network view: who, why, money at stake per month, and the personal offer.

Each detector reads the restaurant's own tables (dlv_*) and Delever's cross-restaurant view (net_*, written by
`refill delever-sync --fixture network`) and returns one row per guest:

  1  price_switch  left after a price rise and orders the same dish elsewhere for less: a price ladder
                   (rival price - 1,000; deeper after 7 silent days, inside budget and margin floor; then stop).
                   If the rival is now dearer: a reminder, no discount.
  2  taste_match   orders one dish at two other restaurants, never here, lives nearby, agreed to partner offers:
                   a first-order offer from the restaurant that wants new guests. Donors are never named.
  3  network_gap   one restaurant overdue by the guest's own rhythm while the others stay on rhythm.
  12 moved         silent here, now orders far away (delivery distance and branch locations): free delivery from
                   the nearest branch, no dish discount; out of reach or another city: nothing.
  14 big_table     a big weekend order every few weeks besides small ones, the next one due this week (or a New Year
                   table last year): a pre-order offer before the gathering.
  16 dish_back     a regular's dish was on the stop list at their usual time, again and again, and they left:
                   "it's back" first, a code only second; plus the branch-level loss for the owner.
  21 away          student-like rhythm that paused for last year's winter break: a hold list (no spend while away)
                   and a welcome back when the break ends.

A guest belongs to the first scenario that explains him (PRIORITY). Offers go through offers.plan() with the
manager's budget, a 5% global holdout and a local control per scenario, the margin floor, the frequency cap,
consent, and the 09:00-18:00 send window.
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import VAR_DIR, env
from . import patterns as P
from .network import DELIVERY_PRICE, DELIVERY_RADIUS_KM, RESTAURANTS, break_dates, family, km

SCENARIOS = {
    1: {"goal": "price_switch", "title": "Price switch", "question": "Did he go to a rival?"},
    2: {"goal": "taste_match", "title": "Taste match", "question": "Did he go to a rival?"},
    3: {"goal": "network_gap", "title": "Quiet here, active elsewhere", "question": "Did he go to a rival?"},
    12: {"goal": "moved", "title": "Moved, not left", "question": "Did his life change?"},
    14: {"goal": "big_table", "title": "The big table", "question": "Did his life change?"},
    16: {"goal": "dish_back", "title": "The dish that vanished", "question": "Did the restaurant change something?"},
    21: {"goal": "away", "title": "Away, not gone", "question": "Did his life change?"},
}
ORDER = (1, 2, 3, 12, 16, 14, 21)
GOAL_TO_ID = {v["goal"]: k for k, v in SCENARIOS.items()}
GOALS = tuple(GOAL_TO_ID) + ("scenarios",)
PRIORITY = (21, 12, 16, 1, 14, 3)      # for the home restaurant's guests: the most specific reason wins
QUIET_X = 2.5                          # overdue: more than 2.5x the guest's own gap (and a week past it)
BIG_UZS = 150_000                      # a "big table" order
# how much more a scenario's offer moves a guest than the generic public-test prior (offers.assumptions "lift")
FACTOR = {"price_switch": 2.0, "taste_match": 1.5, "network_gap": 1.5, "moved": 4.0, "big_table": 2.5,
          "dish_back": 4.0}


# ------------------------------------------------------------------------------------------------ prep

def has_network(d: dict) -> bool:
    return d.get("net") is not None and len(d["net"]["orders"]) > 0


def _prep(d: dict) -> dict:
    if "_scen" in d:
        return d["_scen"]
    if not has_network(d):
        raise RuntimeError("no network data: run `refill delever-sync --fixture network` (simulated network)")
    net = d["net"]
    home = d["meta"].get("restaurant")
    o = net["orders"]
    o = o[(o["status"] == "finished") & ~o["guest_pseudo"].astype(bool)].copy()
    o["day"] = pd.to_datetime(o["business_day"])
    it = P.real_items(net["items"]).rename(columns={"restaurant": "rest_i"}).copy()   # rest_i: the line's restaurant
    it["family"] = it["name"].map(family)
    br = net["branches"].set_index("branch_id")
    o["branch_name"] = o["branch_id"].map(br["name"])
    asof = pd.Timestamp(d["asof"])
    recent = o[o["period"] == "recent"]
    g = P.guest_profiles(d).set_index("guest_ref")
    hmap = recent[(recent["restaurant"] == home) & recent["net_ref"].notna()].drop_duplicates("guest_ref")
    s = {"home": home, "o": o, "recent": recent, "items": it, "br": br, "asof": asof, "g": g,
         "net_of_home": hmap.set_index("guest_ref")["net_ref"], "home_of_net": hmap.set_index("net_ref")["guest_ref"],
         "consent": net["guests"].set_index("net_ref")["consent"] if net.get("guests") is not None else pd.Series(dtype=bool),
         "today": (asof - pd.Timedelta(hours=5)).date()}
    d["_scen"] = s
    return s


def _rhythm(o: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    days = o.drop_duplicates(keys + ["day"]).sort_values("created_at").copy()
    days["gap"] = days.groupby(keys)["created_at"].diff().dt.total_seconds() / 86400
    r = days.groupby(keys).agg(n=("day", "size"), first=("created_at", "min"), last=("created_at", "max"),
                               gap=("gap", "median"))
    r = r.join(o.groupby(keys)["total_uzs"].mean().rename("check"))
    return r.reset_index()


def _quiet(n, rec, gap) -> pd.Series:
    gap = gap.fillna(14).clip(lower=2)
    return (n >= 4) & (rec > np.maximum(QUIET_X * gap, gap + 7))


def _active(n, rec, gap) -> pd.Series:
    gap = gap.fillna(14).clip(lower=2)
    return (n >= 3) & (rec <= np.maximum(1.5 * gap, gap + 5))


def _home_rows(s: dict) -> pd.DataFrame:
    """The home restaurant's guests with their home rhythm, reach and network key (cached)."""
    if "home_rows" in s:
        return s["home_rows"]
    h = s["recent"][s["recent"]["restaurant"] == s["home"]]
    r = _rhythm(h, ["guest_ref"]).set_index("guest_ref")
    r["rec"] = (s["asof"] - r["last"]).dt.total_seconds() / 86400
    r["net_ref"] = s["net_of_home"].reindex(r.index)
    g = s["g"]
    for c in ("reach", "home_branch", "fav_hour", "fav_product", "fav_price", "full_price", "discount_hunter",
              "segment", "avg_check"):
        r[c] = g[c].reindex(r.index)
    s["home_rows"] = r
    return r


def _money(gap, check) -> float:
    gap = gap if gap == gap and gap and gap > 0 else 14
    return float(30.0 / max(gap, 2) * check)


def price_levels(d: dict) -> dict[str, float | None]:
    """Each restaurant's menu price against the home menu, over the dish families both sell (None: nothing shared).

    From net_menu (own-channel prices). 0.93 means 7% cheaper than home; 1.10 means 10% dearer.
    """
    s = _prep(d)
    if "levels" in s:
        return s["levels"]
    m = d["net"].get("menu")
    out: dict[str, float | None] = {}
    if m is not None and len(m):
        m = m.assign(family=m["name"].map(family))
        fam = m.dropna(subset=["family"]).groupby(["restaurant", "family"])["price"].median()
        home = fam.get(s["home"])
        for r in m["restaurant"].unique():
            if home is None or r not in fam.index.get_level_values(0):
                out[r] = None
                continue
            mine = fam[r]
            shared = [f for f in mine.index if f in home.index]
            out[r] = round(float(np.mean([mine[f] / home[f] for f in shared])), 3) if shared else None
    s["levels"] = out
    return out


def restaurants(d: dict | None = None) -> list[dict]:
    """One row per restaurant of the network: type, branches, orders (90 days), guests, price level vs home."""
    d = d or P.load()
    s = _prep(d)
    lv = price_levels(d)
    o = s["recent"] if "recent" in s else d["net"]["orders"]
    allo = d["net"]["orders"]
    allo = allo[allo["period"] == "recent"]
    br = d["net"]["branches"]
    rows = []
    for r in allo["restaurant"].unique():
        x = allo[allo["restaurant"] == r]
        fams = set(s["items"].loc[s["items"]["order_id"].isin(set(x["order_id"].head(5000))), "family"].dropna())
        kind = "fast food" if fams & {"lavash", "burger", "shaurma"} else "plov house"
        rows.append({"restaurant": r, "home": r == s["home"], "type": kind,
                     "branches": int((br["restaurant"] == r).sum()), "orders": int(len(x)),
                     "guests": int(x.loc[~x["guest_pseudo"].astype(bool), "guest_ref"].nunique()),
                     "price_vs_home": 1.0 if r == s["home"] else lv.get(r)})
    order = {RESTAURANTS[k]: i for i, k in enumerate(RESTAURANTS)}
    return sorted(rows, key=lambda x: order.get(x["restaurant"], 99))


# ------------------------------------------------------------------------------------------------ detectors

def detect_network_gap(d: dict) -> pd.DataFrame:
    """3. One restaurant overdue by the guest's own rhythm while the others stay on rhythm (any member)."""
    s = _prep(d)
    o = s["recent"][s["recent"]["net_ref"].notna()]
    r = _rhythm(o, ["net_ref", "restaurant"])
    r["rec"] = (s["asof"] - r["last"]).dt.total_seconds() / 86400
    cv = o.drop_duplicates(["net_ref", "restaurant", "day"]).sort_values("created_at")
    cv = cv.assign(g=cv.groupby(["net_ref", "restaurant"])["created_at"].diff().dt.total_seconds() / 86400)
    st = cv.groupby(["net_ref", "restaurant"])["g"].agg(["count", "mean", "std"])
    cv = pd.Series(np.where((st["count"] >= 2) & (st["mean"] > 0), st["std"] / st["mean"], 9.0), index=st.index)
    r["cv"] = r.set_index(["net_ref", "restaurant"]).index.map(cv)
    # a habit has a rhythm: regular gaps (not a random split between two places), overdue by 2x its own gap
    gap = r["gap"].fillna(14).clip(lower=2)
    r["quiet"] = (r["n"] >= 3) & (r["cv"] <= 0.6) & (r["rec"] > np.maximum(QUIET_X * gap, gap + 7))
    r["active"] = _active(r["n"], r["rec"], r["gap"])
    act = r[r["active"]].groupby("net_ref")["restaurant"].agg(list)
    q = r[r["quiet"] & r["net_ref"].isin(act.index)].copy()
    q["elsewhere"] = [[x for x in act[n] if x != rest] for n, rest in zip(q["net_ref"], q["restaurant"])]
    q = q[q["elsewhere"].map(len) > 0]
    dish = _usual_dish(s, q[["net_ref", "restaurant"]])
    lv = price_levels(d)
    rows = []
    for t in q.itertuples():
        prod, price = dish.get((t.net_ref, t.restaurant), (None, None))
        # where they still eat costs more (a comparable menu, dearer): price is not why they left, so no discount
        dearer = [x for x in t.elsewhere if lv.get(x) is not None and lv.get(x) > 1.0]
        no_cut = t.restaurant == s["home"] and len(dearer) == len(t.elsewhere)
        offer = ({"kind": "reminder", "level": 0.0, "note": "they pay more where they eat now: no discount"} if no_cut
                 else {"kind": "usual_dish", "level": 0.10, "note": "usual dish, an hour before usual time"})
        if prod:
            offer.update(product=prod, product_price=price)
        rows.append({"scenario": 3, "sender": t.restaurant, "net_ref": t.net_ref,
                     "money_30d": _money(t.gap, t.check), "gap_d": t.gap, "rec_d": t.rec, "check": t.check,
                     "reason": f"ordered here every {t.gap:.0f} days; now {t.rec:.0f} days; still orders at "
                               f"{len(t.elsewhere)} other place{'s' if len(t.elsewhere) > 1 else ''} on rhythm",
                     "facts": {"usual_every_d": round(t.gap, 1), "days_since": round(t.rec, 1),
                               "active_elsewhere": len(t.elsewhere), "elsewhere_dearer": no_cut},
                     "offer": offer})
    return pd.DataFrame(rows)


def _usual_dish(s: dict, pairs: pd.DataFrame) -> dict:
    """Most ordered real dish per (net_ref, restaurant) and its median price there, for the given pairs."""
    if pairs.empty:
        return {}
    rec = s["recent"]
    o = rec.loc[rec["net_ref"].isin(set(pairs["net_ref"])), ["order_id", "net_ref", "restaurant"]]
    it = s["items"][["order_id", "name", "family", "qty", "unit_price"]].merge(o, on="order_id")
    if it.empty:
        return {}
    # a main dish (one with a family) beats a drink or a side; then the most money spent on it
    it = it.assign(main=it["family"].notna(), spend=it["qty"] * it["unit_price"])
    top = (it.groupby(["net_ref", "restaurant", "name"]).agg(main=("main", "max"), spend=("spend", "sum"))
           .reset_index().sort_values(["main", "spend"], ascending=False).drop_duplicates(["net_ref", "restaurant"]))
    price = it.groupby(["restaurant", "name"])["unit_price"].median()
    return {(t.net_ref, t.restaurant): (t.name, int(price.get((t.restaurant, t.name), 0)) or None)
            for t in top.itertuples()}


def _home_price(s: dict, product: str) -> tuple[int, int, str | None]:
    """Current list price at home, the earlier price, and the day it changed (from the order lines)."""
    memo = s.setdefault("home_prices", {})
    if product not in memo:
        memo[product] = _home_price_calc(s, product)
    return memo[product]


def _home_price_calc(s: dict, product: str) -> tuple[int, int, str | None]:
    it = s["items"]
    x = it[(it["name"] == product) & (it["line_discount_uzs"] == 0)]
    x = x[x["rest_i"] == s["home"]] if "rest_i" in x else x
    rec = s["recent"]
    x = x.merge(rec.loc[rec["restaurant"] == s["home"], ["order_id", "day"]], on="order_id")
    if x.empty:
        return 0, 0, None
    daily = x.groupby("day")["unit_price"].median().sort_index()
    now, first = int(daily.iloc[-7:].median()), int(daily.iloc[:7].median())
    changed = daily[daily != daily.iloc[0]]
    return now, first, (str(changed.index[0].date()) if len(changed) and now != first else None)


def detect_price_switch(d: dict, max_level: float = 0.20) -> pd.DataFrame:
    """1. Quiet here, the same dish family elsewhere since then; the offer is priced against what he pays there."""
    s = _prep(d)
    hr = _home_rows(s)
    hr = hr[_quiet(hr["n"], hr["rec"], hr["gap"]) & hr["net_ref"].notna()]
    it, o = s["items"], s["recent"]
    home_ids = o.loc[(o["restaurant"] == s["home"]) & o["guest_ref"].isin(hr.index), ["order_id", "guest_ref"]]
    home_oi = it.merge(home_ids, on="order_id")
    fam = (home_oi.dropna(subset=["family"]).groupby(["guest_ref", "family", "name"])["order_id"].nunique()
           .reset_index().sort_values("order_id", ascending=False).drop_duplicates("guest_ref").set_index("guest_ref"))
    n_orders = home_oi.groupby("guest_ref")["order_id"].nunique()
    fam = fam[fam["order_id"] / n_orders.reindex(fam.index).clip(lower=1) >= 0.5]
    cand = (hr[["net_ref", "last", "gap", "rec", "check"]].join(fam[["family", "name"]].rename(columns={"name": "prod"}),
                                                                 how="inner").reset_index(names="guest_ref"))
    away_o = o.loc[(o["restaurant"] != s["home"]) & o["net_ref"].isin(set(cand["net_ref"])),
                   ["order_id", "net_ref", "created_at"]]
    el = it[["order_id", "family", "unit_price"]].merge(away_o, on="order_id")
    el = el.merge(cand[["guest_ref", "net_ref", "family", "last"]], on=["net_ref", "family"])
    el = el[el["created_at"] > el["last"]].sort_values("created_at")
    agg = el.groupby("guest_ref").agg(n_el=("order_id", "nunique"), rival_then=("unit_price", "first"),
                                      rival_now=("unit_price", "last"))
    cand = cand.merge(agg[agg["n_el"] >= 2], left_on="guest_ref", right_index=True)
    fc = float(d["meta"].get("food_cost_ratio") or 0.35)
    floor = float(env("REFILL_MARGIN_FLOOR", "0.30"))
    prices: dict[str, tuple] = {}
    rows = []
    for t in cand.to_dict("records"):
        ref, f, prod = t["guest_ref"], t["family"], t["prod"]
        rival_then, rival_now = int(t["rival_then"]), int(t["rival_now"])
        if prod not in prices:
            prices[prod] = _home_price(s, prod)
        home_now, home_then, changed = prices[prod]
        gap_uzs = home_now - rival_now
        if abs(gap_uzs) < 500:
            continue          # same price: price is not why he left (another scenario may explain him)
        if gap_uzs > 0:
            step1 = rival_now - 1000
            step2 = rival_now - 3000
            lv1 = min(max_level, (home_now - step1) / home_now)
            lv2 = min(max_level, (home_now - step2) / home_now)
            if (1 - fc / (1 - lv2)) < floor:      # margin after the deeper price must stay above the floor
                lv2 = max(lv1, 1 - fc / (1 - floor))
            ladder = [{"step": 1, "when": "now", "price": int(round(home_now * (1 - lv1), -2)), "level": round(lv1, 3)},
                      {"step": 2, "when": "if no order in 7 days", "price": int(round(home_now * (1 - lv2), -2)),
                       "level": round(lv2, 3)},
                      {"step": 3, "when": "if still no order", "action": "stop: no further offers"}]
            offer = {"kind": "price_ladder", "level": round(lv1, 3), "product": prod, "product_price": home_now,
                     "offer_price": ladder[0]["price"], "ladder": ladder}
            why = (f"ordered {prod} here every {t['gap']:.0f} days; stopped {t['rec']:.0f} days ago"
                   + (f" after your price went {home_then:,} -> {home_now:,} ({changed})" if changed else "")
                   + f"; since then orders {f} elsewhere at {rival_now:,}")
        else:
            offer = {"kind": "reminder", "level": 0.0, "product": prod, "product_price": home_now,
                     "offer_price": home_now, "ladder": [{"step": 1, "when": "now", "price": home_now, "level": 0.0},
                                                         {"step": 2, "when": "if still no order", "action": "stop"}],
                     "note": "rival is now dearer: no discount"}
            why = (f"ordered {prod} here every {t['gap']:.0f} days; left for {rival_then:,} elsewhere, but that price is "
                   f"now {rival_now:,}, above yours ({home_now:,}): a reminder, no discount")
        rows.append({"scenario": 1, "sender": s["home"], "guest_ref": ref, "net_ref": t["net_ref"],
                     "money_30d": _money(t["gap"], t["check"]), "gap_d": t["gap"], "rec_d": t["rec"],
                     "check": t["check"], "reason": why,
                     "facts": {"dish": prod, "family": f, "home_price": home_now, "home_price_before": home_then,
                               "price_changed": changed, "rival_price_then": rival_then, "rival_price_now": rival_now,
                               "gap_uzs": gap_uzs, "orders_elsewhere": int(t["n_el"])},
                     "offer": offer})
    return pd.DataFrame(rows)


def detect_moved(d: dict) -> pd.DataFrame:
    """12. Silent here; the delivery distance and the branches he now orders from say he moved."""
    s = _prep(d)
    hr = _home_rows(s)
    hr = hr[_quiet(hr["n"], hr["rec"], hr["gap"]) & hr["net_ref"].notna()]
    o, br = s["recent"], s["br"]
    home_br = br[br["restaurant"] == s["home"]]
    h = o[(o["restaurant"] == s["home"]) & o["guest_ref"].isin(hr.index)].sort_values("created_at")
    if h.empty:
        return pd.DataFrame()
    hb = (h.groupby(["guest_ref", "branch_id"]).size().rename("k").reset_index().sort_values("k", ascending=False)
          .drop_duplicates("guest_ref").set_index("guest_ref")["branch_id"])
    hd = h.dropna(subset=["distance_km"])
    from_end = hd.groupby("guest_ref").cumcount(ascending=False)
    g = pd.DataFrame({"net_ref": hr["net_ref"], "gap": hr["gap"], "rec": hr["rec"], "check": hr["check"],
                      "fav_product": hr["fav_product"], "fav_price": hr["fav_price"], "hb": hb})
    g["nd"] = hd.groupby("guest_ref").size()
    g["last_km"] = hd[from_end == 0].set_index("guest_ref")["distance_km"]
    g["usual"] = hd[from_end > 0].groupby("guest_ref")["distance_km"].median()
    rk = h.groupby("guest_ref").cumcount(ascending=False)
    g["t_last"] = h[rk == 0].set_index("guest_ref")["created_at"]
    g["t_prev"] = h[rk == 1].set_index("guest_ref")["created_at"]
    g = g.dropna(subset=["hb", "t_last"])
    g["nd"] = g["nd"].fillna(0)
    g["jump"] = (g["nd"] > 2) & (g["last_km"] >= np.maximum(6.0, 2.5 * g["usual"]))
    g["cut"] = g["t_prev"].where(g["jump"] & g["t_prev"].notna(), g["t_last"])
    away = o.loc[(o["restaurant"] != s["home"]) & o["net_ref"].isin(set(g["net_ref"])),
                 ["order_id", "net_ref", "created_at", "branch_id", "distance_km"]]
    el = away.merge(g[["net_ref", "cut"]].reset_index(names="guest_ref"), on="net_ref")
    el = el[el["created_at"] > el["cut"]]
    cnt = el.groupby("guest_ref")["order_id"].nunique()
    xb = (el.groupby(["guest_ref", "branch_id"]).size().rename("k").reset_index().sort_values("k", ascending=False)
          .drop_duplicates("guest_ref").set_index("guest_ref")["branch_id"])
    there = el.merge(xb.rename("xb"), left_on="guest_ref", right_index=True)
    there = there[there["branch_id"] == there["xb"]].groupby("guest_ref")["distance_km"].median()
    g = g.join(cnt.rename("n_el")).join(xb.rename("x")).join(there.rename("there"))
    g = g[g["n_el"] >= 2]
    rows = []
    for ref, t in zip(g.index, g.to_dict("records")):
        hb, x, jump = t["hb"], t["x"], bool(t["jump"])
        usual, last = float(t["usual"]) if t["usual"] == t["usual"] else float("nan"), float(t["last_km"])
        xloc = (br.loc[x, "lat"], br.loc[x, "lon"])
        hloc = (br.loc[hb, "lat"], br.loc[hb, "lon"])
        there = t["there"]
        moved_km = km(xloc, hloc) - (there if there == there else 0)
        if moved_km < 5:
            continue
        n_el = int(t["n_el"])
        near = sorted(((km(xloc, (b.lat, b.lon)), b.name) for b in home_br.itertuples()))[0]
        kind = "near_branch" if near[0] <= DELIVERY_RADIUS_KM else "out_of_reach" if near[0] <= 50 else "other_city"
        money = _money(t["gap"], t["check"])
        if kind == "near_branch":
            offer = {"kind": "free_delivery", "level": 0.0, "gift_uzs": DELIVERY_PRICE, "branch": near[1],
                     "product": t["fav_product"], "product_price": t["fav_price"], "note": "no dish discount"}
        else:
            offer = {"kind": "none", "level": 0.0, "note": "out of reach: nothing sent" if kind == "out_of_reach"
                     else "another city: nothing sent"}
        why = (f"ordered every {t['gap']:.0f} days from {br.loc[hb, 'name']} about {usual:.0f} km away; "
               + (f"the last order travelled {last:.0f} km; " if jump else "")
               + f"now orders {n_el} times near {br.loc[x, 'name'].split(' ', 1)[-1]}, "
               + (f"{near[0]:.1f} km from your {near[1]}" if kind == "near_branch" else
                  f"{near[0]:.0f} km from your nearest branch"))
        rows.append({"scenario": 12, "sender": s["home"], "guest_ref": ref, "net_ref": t["net_ref"],
                     "money_30d": money if kind == "near_branch" else 0.0, "money_lost_30d": money,
                     "gap_d": t["gap"], "rec_d": t["rec"], "check": t["check"], "reason": why, "group": kind,
                     "facts": {"old_branch": br.loc[hb, "name"], "usual_km": round(usual, 1), "last_km": round(last, 1),
                               "distance_jump": bool(jump), "new_area_near": br.loc[x, "name"],
                               "nearest_branch": near[1], "nearest_km": round(near[0], 1), "class": kind},
                     "offer": offer})
    return pd.DataFrame(rows)


def stop_intervals(d: dict) -> pd.DataFrame:
    """Stop-list snapshots (dlv_stoplist_log) turned into intervals: branch, dish, from, to."""
    log = d.get("stoplog")
    if log is None or not len(log):
        return pd.DataFrame(columns=["branch_id", "name", "start", "end", "hours"])
    log = log.sort_values(["branch_id", "name", "seen_at"]).copy()
    new = log.groupby(["branch_id", "name"])["seen_at"].diff().dt.total_seconds().fillna(1e9) > 1.5 * 3600
    log["k"] = new.cumsum()
    iv = log.groupby("k").agg(branch_id=("branch_id", "first"), name=("name", "first"), start=("seen_at", "min"),
                              end=("seen_at", "max")).reset_index(drop=True)
    iv["end"] = iv["end"] + pd.Timedelta(hours=1)
    iv["hours"] = (iv["end"] - iv["start"]).dt.total_seconds() / 3600
    return iv


def detect_dish_back(d: dict) -> pd.DataFrame:
    """16. The guest's usual dish was on the stop list at their usual time, two or more times, and they left."""
    s = _prep(d)
    iv = stop_intervals(d)
    iv = iv[iv["start"] < s["asof"] - pd.Timedelta(days=7)]
    if iv.empty:
        return pd.DataFrame()
    o = d["orders"]
    o = o[o["status"] == "finished"][["order_id", "guest_ref", "branch_id", "created_at"]]
    it = d["items"].merge(o, on="order_id")
    hr = _home_rows(s)
    away = s["recent"][s["recent"]["restaurant"] != s["home"]]
    away_items = s["items"].merge(away[["order_id", "net_ref", "created_at"]], on="order_id")
    hits: dict[str, list] = {}
    for t in iv.itertuples():
        wd, h0, h1 = t.start.weekday(), t.start.hour, t.end.hour + (24 if t.end.hour < t.start.hour else 0)
        x = it[(it["branch_id"] == t.branch_id) & (it["name"] == t.name) & (it["created_at"] < t.start)
               & (it["created_at"] > t.start - pd.Timedelta(days=56))]
        slot = x[(x["created_at"].dt.day_of_week == wd) & x["created_at"].dt.hour.between(h0 - 1, h1)]
        regulars = slot.assign(dd=slot["created_at"].dt.normalize()).groupby("guest_ref")["dd"].nunique()
        regulars = regulars[regulars >= 3].index
        came = set(o[(o["created_at"] >= t.start) & (o["created_at"] < t.end + pd.Timedelta(hours=3))]["guest_ref"])
        for ref in regulars:
            if ref not in came:
                hits.setdefault(ref, []).append(t)
    rows = []
    fam_of = family
    hit_refs = [r for r, v in hits.items() if len(v) >= 2 and r in hr.index]
    hit_nets = set(hr.loc[hit_refs, "net_ref"].dropna())
    away_by = dict(tuple(away_items[away_items["net_ref"].isin(hit_nets)].groupby("net_ref")))
    o_by = dict(tuple(o[o["guest_ref"].isin(set(hit_refs))].groupby("guest_ref")))
    for ref, ivs in hits.items():
        if len(ivs) < 2 or ref not in hr.index:
            continue
        t = hr.loc[ref]
        last_miss = max(i.start for i in ivs)
        mine = o_by.get(ref, o.iloc[:0])
        after = mine[mine["created_at"] > last_miss + pd.Timedelta(hours=12)]
        if len(after) > 1:
            continue
        net = t["net_ref"]
        went = 0
        if isinstance(net, str) and net in away_by:
            ai = away_by[net]
            ai = ai[ai["family"] == fam_of(ivs[0].name)]
            went = sum(int(((ai["created_at"] >= i.start) & (ai["created_at"] < i.start + pd.Timedelta(hours=4))).any())
                       for i in ivs)
            since = int((ai["created_at"] > last_miss + pd.Timedelta(hours=12)).sum())
        else:
            since = 0
        rival_price = float(ai["unit_price"].median()) if isinstance(net, str) and net in away_by and len(ai) else None
        home_price = float(_home_price(s, ivs[0].name)[0]) or None
        dearer = bool(rival_price and home_price and rival_price > home_price)
        step2 = ({"step": 2, "when": "if no order in 7 days", "action": "stop: they pay more there, a code is wasted",
                  "level": 0.0} if dearer else
                 {"step": 2, "when": "if no order in 7 days", "action": "10% on that dish", "level": 0.10})
        bname = s["br"].loc[ivs[0].branch_id, "name"]
        days = ", ".join(i.start.strftime("%d %b") for i in sorted(ivs, key=lambda i: i.start))
        rows.append({"scenario": 16, "sender": s["home"], "guest_ref": ref, "net_ref": net,
                     "money_30d": _money(t["gap"], t["check"]), "gap_d": t["gap"], "rec_d": t["rec"],
                     "check": t["check"], "group": "to_rival" if since else "silent",
                     "reason": f"orders {ivs[0].name} at {bname} on {ivs[0].start.strftime('%A')} evenings; it was on the "
                               f"stop list then on {days}; silent here since"
                               + (f"; ordered the same dish elsewhere those evenings ({went}x)" if went else ""),
                     "facts": {"dish": ivs[0].name, "branch": bname, "misses": len(ivs), "dates": days,
                               "same_evening_elsewhere": went, "orders_elsewhere_since": since,
                               "weekday": ivs[0].start.strftime("%A"), "usual_hour": int(ivs[0].start.hour) + 1,
                               "dates_iso": [str(i.start.date()) for i in sorted(ivs, key=lambda i: i.start)],
                               "rival_price": rival_price, "home_price": home_price, "rival_dearer": dearer},
                     "offer": {"kind": "its_back", "level": 0.0, "product": ivs[0].name,
                               "product_price": t["fav_price"],
                               "ladder": [{"step": 1, "when": f"next {ivs[0].start.strftime('%A')} 11:00",
                                           "action": "it's back (no code)", "level": 0.0},
                                          step2] + ([] if dearer else [{"step": 3, "when": "if still no order",
                                                                         "action": "stop"}])}})
    return pd.DataFrame(rows)


def branch_losses(d: dict, rows: pd.DataFrame | None = None) -> list[dict]:
    """16, for the owner: each stop-list problem with the guests it cost and the money per month."""
    rows = detect_dish_back(d) if rows is None else rows
    if rows is None or rows.empty:
        return []
    iv = stop_intervals(d)
    out = []
    f = pd.DataFrame([r["facts"] for r in rows.to_dict("records")]).assign(money=rows["money_30d"].values)
    for (branch, dish), x in f.groupby(["branch", "dish"]):
        bid = d["branches"].set_index("name")["branch_id"].get(branch)
        hit = iv[(iv["branch_id"] == bid) & (iv["name"] == dish)]
        out.append({"branch": branch, "dish": dish, "evenings": int(x["misses"].max()),
                    "hours_off": round(float(hit["hours"].sum()), 1), "guests_lost": int(len(x)),
                    "now_at_rival": int((x["orders_elsewhere_since"] > 0).sum()),
                    "money_lost_30d": round(float(x["money"].sum()), -3),
                    "text": f"{dish} at {branch}: on the stop list {int(x['misses'].max())} {x['weekday'].iat[0]} "
                            f"evenings; {len(x)} regulars stopped ordering, "
                            f"{int((x['orders_elsewhere_since'] > 0).sum())} now order it elsewhere: "
                            f"{float(x['money'].sum()) / 1e6:.1f} mln so'm a month"})
    return sorted(out, key=lambda r: -r["money_lost_30d"])


def detect_big_table(d: dict) -> pd.DataFrame:
    """14. Two rhythms (small orders and a big weekend order every few weeks), next big one due; or a New Year table."""
    s = _prep(d)
    o = s["o"][s["o"]["net_ref"].notna()].copy()
    o["big"] = o["subtotal_uzs"].where(o["subtotal_uzs"] > 0, o["total_uzs"]) >= BIG_UZS
    hr = _home_rows(s)
    hr = hr[hr["net_ref"].notna() & (hr["rec"] <= 30)]
    today = s["today"]
    ny0 = date(today.year - (0 if today.month == 1 else 1), 12, 28)
    rows = []
    rec = o[o["period"] == "recent"]
    big_r = rec[rec["big"]].sort_values("created_at")
    by_net = dict(tuple(big_r.groupby("net_ref")))
    ny = o[(o["period"] == "year_ago") & o["big"] & o["day"].between(pd.Timestamp(ny0), pd.Timestamp(ny0) + pd.Timedelta(days=4))]
    ny_net = set(ny["net_ref"])
    n_small = rec[~rec["big"]].groupby("net_ref").size()
    pre_order_by = date(ny0.year + 1, 12, 29)
    hr = hr[hr["net_ref"].isin(set(by_net) | ny_net)]
    for ref, t in hr.iterrows():
        b = by_net.get(t["net_ref"])
        reasons, money, due, where, gap = [], 0.0, None, None, None
        if b is not None and len(b) >= 2:
            days = b["created_at"].dt.normalize().drop_duplicates()
            gaps = days.diff().dt.days.dropna()
            gap = float(gaps.median())
            weekend = (b["created_at"].dt.day_of_week >= 5).mean() >= 0.5
            if 21 <= gap <= 45 and weekend and n_small.get(t["net_ref"], 0) >= 3:
                due = (days.iloc[-1] + pd.Timedelta(days=gap)).date()
                lead = (due - today).days
                if not -4 <= lead <= 12:
                    due = None
                else:
                    home_share = (b["restaurant"] == s["home"]).mean()
                    where = "here" if home_share >= 0.5 else "elsewhere"
                    money = 30.0 / gap * float(b["total_uzs"].mean())
                    reasons.append(f"a big order ({b['total_uzs'].mean() / 1000:.0f}k) every {gap:.0f} days on a weekend, "
                                   f"besides small ones; the next is due around {due.strftime('%d %b')}"
                                   + ("; the big ones go to another restaurant" if where == "elsewhere" else ""))
        if t["net_ref"] in ny_net:
            v = float(ny.loc[ny["net_ref"] == t["net_ref"], "total_uzs"].max())
            money = max(money, v)
            reasons.append(f"ordered a New Year table last year ({v / 1000:.0f}k)")
        if not reasons:
            continue
        group = ("big_elsewhere" if where == "elsewhere" else "two_rhythms") if due else "new_year"
        rows.append({"scenario": 14, "sender": s["home"], "guest_ref": ref, "net_ref": t["net_ref"],
                     "money_30d": money, "gap_d": t["gap"], "rec_d": t["rec"], "check": t["check"], "group": group,
                     "reason": "; ".join(reasons),
                     "facts": {"big_every_d": round(gap, 0) if gap else None, "next_due": str(due) if due else None,
                               "big_orders_where": where, "new_year_last_year": t["net_ref"] in ny_net,
                               "pre_order_by": str(pre_order_by)},
                     "offer": {"kind": "pre_order", "level": 0.0, "gift_uzs": 15000, "min_order": BIG_UZS,
                               "product": "Maxi Box", "product_price": 58000,
                               "note": f"15,000 off orders from 150,000, ordered two days ahead; New Year table: "
                                       f"pre-order by {pre_order_by.strftime('%d %b')}"}})
    return pd.DataFrame(rows)


def detect_away(d: dict) -> pd.DataFrame:
    """21. Last winter this guest paused for exactly the school break; hold spend now, welcome back when it ends."""
    s = _prep(d)
    today = s["today"]
    b0, b1 = break_dates(today)
    l0, l1 = b0 - timedelta(days=365), b1 - timedelta(days=365)
    ya = s["o"][(s["o"]["period"] == "year_ago") & (s["o"]["restaurant"] == s["home"])]
    hr = _home_rows(s)
    rows = []
    for ref, x in ya.groupby("guest_ref"):
        if ref not in hr.index:
            continue
        days = sorted(x["day"].dt.date.unique())
        if len(days) < 4:
            continue
        gaps = [(a, b) for a, b in zip(days, days[1:])]
        a, b = max(gaps, key=lambda ab: (ab[1] - ab[0]).days)
        if (b - a).days < 20 or not (l0 - timedelta(days=7) <= a <= l0 + timedelta(days=3)) \
                or not (l1 - timedelta(days=3) <= b <= l1 + timedelta(days=7)) or days.index(a) < 2:
            continue
        t = hr.loc[ref]
        if t["rec"] > 21:
            continue
        back = max(b + timedelta(days=365), b1 + timedelta(days=1))   # never before this year's break ends
        left = t["rec"] > max(0.75 * (t["gap"] if t["gap"] == t["gap"] else 4), 2.5)
        rows.append({"scenario": 21, "sender": s["home"], "guest_ref": ref, "net_ref": t["net_ref"],
                     "money_30d": _money(t["gap"], t["check"]), "gap_d": t["gap"], "rec_d": t["rec"],
                     "check": t["check"], "group": "left_early" if left else "still_here",
                     "reason": f"orders every {t['gap']:.0f} days; last winter paused {a.strftime('%d %b')} - "
                               f"{b.strftime('%d %b')} (the school break), then came back"
                               + (f"; quiet {t['rec']:.0f} days now: away, not gone" if left else
                                  "; still ordering, the break starts 21 Dec"),
                     "facts": {"paused_last_year": f"{a} .. {b}", "break_this_year": f"{b0} .. {b1}",
                               "welcome_back": str(back), "quiet_now": bool(left)},
                     "offer": {"kind": "hold", "level": 0.0, "hold": True, "hold_until": str(b1),
                               "welcome_back": str(back), "product": t["fav_product"], "product_price": t["fav_price"],
                               "ladder": [{"step": 1, "when": f"{b0} .. {b1}", "action": "hold: no spend while away"},
                                          {"step": 2, "when": f"{back} 10:00", "action": "welcome back, free delivery",
                                           "gift_uzs": DELIVERY_PRICE}]}})
    return pd.DataFrame(rows)


def detect_taste_match(d: dict, target: str | None = None, dish_family: str = "plov",
                       area_km: float = 3.0) -> tuple[pd.DataFrame, dict]:
    """2. Guests who buy one dish at two or more other restaurants, never at the target, and live near it."""
    s = _prep(d)
    target = target or RESTAURANTS["E"]
    o, it, br = s["recent"], s["items"], s["br"]
    tb = br[br["restaurant"] == target]
    if tb.empty:
        return pd.DataFrame(), {}
    oi = it[it["family"] == dish_family].merge(o[["order_id", "net_ref", "restaurant", "branch_id", "distance_km",
                                                  "total_uzs"]], on="order_id")
    oi = oi[oi["net_ref"].notna()]
    ever = set(s["o"].loc[s["o"]["restaurant"] == target, "net_ref"].dropna())
    per = oi.groupby(["net_ref", "restaurant"])["order_id"].nunique().unstack(fill_value=0)
    per = per.drop(columns=[target], errors="ignore")
    two = per[(per >= 3).sum(axis=1) >= 2]
    one = per[((per >= 6).sum(axis=1) == 1) & ((per >= 1).sum(axis=1) == 1)]
    tprod = it[(it["family"] == dish_family) & it["order_id"].isin(set(o.loc[o["restaurant"] == target, "order_id"]))]
    tname = tprod["name"].mode().iat[0] if len(tprod) else dish_family
    tprice = int(tprod["unit_price"].median()) if len(tprod) else 0

    oi_by = dict(tuple(oi.groupby("net_ref")))
    to_target = {bid: min(km((b.lat, b.lon), (t.lat, t.lon)) for t in tb.itertuples()) for bid, b in br.iterrows()}
    nb = oi.groupby(["net_ref", "branch_id"])["distance_km"].median().fillna(0).reset_index()
    nb["k"] = nb["branch_id"].map(to_target) + 0.5 * nb["distance_km"]
    near_km = nb.groupby("net_ref")["k"].min()

    def near(ref):
        return float(near_km.get(ref, 99.0))

    rows, blocked, outside = [], 0, 0
    for ref in two.index:
        if ref in ever:
            continue
        dist = near(ref)
        if dist > area_km:
            outside += 1
            continue
        if not bool(s["consent"].get(ref, False)):
            blocked += 1
            continue
        x = oi_by[ref]
        n = x["order_id"].nunique()
        chk = float(x.drop_duplicates("order_id")["total_uzs"].mean())
        rows.append({"scenario": 2, "sender": target, "guest_ref": None, "net_ref": ref, "money_30d": n / 90 * 30 * chk,
                     "gap_d": 90 / max(n, 1), "rec_d": 0.0, "check": chk, "group": "match",
                     "reason": f"orders {dish_family} at {int((per.loc[ref] >= 3).sum())} other places ({n} times in 90 "
                               f"days), never here; lives {dist:.1f} km from a branch; agreed to partner offers",
                     "facts": {"places": int((per.loc[ref] >= 3).sum()), "orders": int(n), "km_to_branch": round(dist, 1),
                               "consent": True, "donors_named": False},
                     "offer": {"kind": "first_order", "level": 0.15, "product": tname, "product_price": tprice,
                               "offer_price": int(round(tprice * 0.85, -2)), "note": "first order only; donors never named"}})
    stats = {"eligible": len(rows), "blocked_no_consent": blocked, "outside_area": outside,
             "loyal_to_one_place": int(len(one)), "target": target, "dish": tname}
    return pd.DataFrame(rows), stats


# ------------------------------------------------------------------------------------------------ all together

def detect_all(d: dict) -> dict:
    """Every detector, with the priority rule applied to the home restaurant's guests. Cached on d."""
    if "_scen_all" in d:
        return d["_scen_all"]
    s = _prep(d)
    raw = {1: detect_price_switch(d), 3: detect_network_gap(d), 12: detect_moved(d), 14: detect_big_table(d),
           16: detect_dish_back(d), 21: detect_away(d)}
    tm, tm_stats = detect_taste_match(d)
    raw[2] = tm
    taken: set = set()
    out = {}
    for sc in PRIORITY:
        df = raw[sc]
        if df is None or df.empty:
            out[sc] = pd.DataFrame()
            continue
        if sc == 3:
            df = df.copy()
            df["guest_ref"] = [s["home_of_net"].get(n) if r == s["home"] else None
                               for n, r in zip(df["net_ref"], df["sender"])]
        home = df["sender"] == s["home"]
        keep = ~home | ~df["guest_ref"].isin(taken)
        df = df[keep].copy()
        taken |= set(df.loc[df["sender"] == s["home"], "guest_ref"].dropna())
        out[sc] = df
    out[2] = tm
    for sc, df in out.items():
        if len(df):
            df["reach"] = [_reach(s, r) for r in df.to_dict("records")]
    d["_scen_all"] = {"rows": out, "taste_stats": tm_stats}
    return d["_scen_all"]


def _reach(s: dict, r: dict) -> str | None:
    if r["sender"] == s["home"]:
        g = r.get("guest_ref")
        return s["g"]["reach"].get(g) if g in s["g"].index else None
    if r["scenario"] == 2:
        return "network" if bool(s["consent"].get(r["net_ref"], False)) else None
    # another member's own guest (scenario 3 for Chain D): reachable if they ordered there in its own channel
    if "own_pairs" not in s:
        o = s["recent"]
        x = o[(o["channel"] == "own") & o["net_ref"].notna()]
        s["own_pairs"] = set(zip(x["net_ref"], x["restaurant"]))
    return "telegram" if (r["net_ref"], r["sender"]) in s["own_pairs"] else None


def timeline(d: dict, net_ref: str | None, sender: str, guest_ref: str | None = None, year_ago: bool = False) -> list[dict]:
    """One guest's orders as dots: here (the sender) or elsewhere. Other restaurants are never named."""
    s = _prep(d)
    o = s["o"]
    if net_ref:
        x = o[o["net_ref"] == net_ref]
    else:
        x = o[(o["guest_ref"] == guest_ref) & (o["restaurant"] == sender)]
    if not year_ago:
        x = x[x["period"] == "recent"]
    it = s["items"]
    names = it[it["order_id"].isin(set(x["order_id"]))].sort_values("unit_price", ascending=False) \
        .drop_duplicates("order_id").set_index("order_id")["name"]
    return [{"t": r.created_at.isoformat(timespec="minutes"), "where": "here" if r.restaurant == sender else "elsewhere",
             "uzs": int(r.total_uzs), "dish": names.get(r.order_id) if r.restaurant == sender else family(names.get(r.order_id, "")),
             "period": r.period, "big": bool(r.total_uzs >= BIG_UZS)} for r in x.sort_values("created_at").itertuples()]


def _example(d: dict, sc: int, df: pd.DataFrame) -> dict | None:
    if df is None or df.empty:
        return None
    x = df[df["reach"].notna()] if df["reach"].notna().any() else df
    if sc == 12:
        x = x[x["group"] == "near_branch"] if (x["group"] == "near_branch").any() else x
    if sc == 16:
        x = x[x["group"] == "to_rival"] if (x["group"] == "to_rival").any() else x
    if sc == 1:
        x = x[x["offer"].map(lambda o: o["kind"] == "price_ladder")] if len(x) else x
    if sc == 14 and "facts" in x:
        y = x[x["facts"].map(lambda f: bool(f.get("next_due")) and f.get("big_orders_where") == "here")]
        x = y if len(y) else x
    if sc == 3:
        s = _prep(d)
        y = x[x["sender"] == s["home"]]
        x = y if len(y) else x
    r = x.sort_values(["money_30d", "net_ref"], ascending=[False, True]).iloc[len(x) // 7]
    rec = {k: _clean(v) for k, v in r.to_dict().items()}
    rec.update(_example_message(d, r))
    rec["timeline"] = timeline(d, r.get("net_ref") if isinstance(r.get("net_ref"), str) else None, r["sender"],
                               r.get("guest_ref"), year_ago=sc in (14, 21))
    return rec


def _example_message(d: dict, r: pd.Series) -> dict:
    """The example guest's message as the restaurant would send it (dry-run), with its code and send time."""
    from . import outreach as O

    s = _prep(d)
    off = r["offer"]
    key = r.get("guest_ref") if r["sender"] == s["home"] else r["net_ref"]
    g = s["g"].loc[key] if isinstance(key, str) and key in s["g"].index else None
    row = {"sender": r["sender"], "scenario": int(r["scenario"]), "offer_kind": off["kind"],
           "offer_json": json.dumps(_clean(off), ensure_ascii=False), "product": off.get("product"),
           "level": off.get("level") or 0, "gift_uzs": off.get("gift_uzs") or 0,
           "facts_json": json.dumps(_clean(r.get("facts") or {}), ensure_ascii=False, default=str),
           "fav_hour": int(g["fav_hour"]) if g is not None and g["fav_hour"] == g["fav_hour"] else 13}
    if off["kind"] == "none":
        return {"text_uz": None, "text_ru": None, "send_at": None, "code": None}
    now = (s["asof"] - pd.Timedelta(hours=5)).to_pydatetime().replace(hour=9, minute=0)
    when = send_time(row, now)
    paid = row["level"] > 0 or row["gift_uzs"] > 0
    code = O.code_for("example", key) if paid else None
    m = message(row, code, (when + timedelta(days=O.VALID_DAYS)).strftime("%d.%m"))
    return {"text_uz": m["uz"], "text_ru": m["ru"], "send_at": when.strftime("%Y-%m-%d %H:%M"), "code": code,
            "offer_label": _offer_label(row)}


def summary(d: dict | None = None, examples: bool = True) -> dict:
    """Headline per scenario: guests found, reachable, money at stake per month, example guest, offer."""
    d = d or P.load()
    if not has_network(d):
        return {"network": False, "hint": "run `refill delever-sync --fixture network` (simulated network)"}
    s = _prep(d)
    al = detect_all(d)
    cards = []
    for sc in ORDER:
        df = al["rows"].get(sc, pd.DataFrame())
        meta = SCENARIOS[sc]
        card = {"id": sc, "goal": meta["goal"], "title": meta["title"], "question": meta["question"],
                "guests": int(len(df)), "reachable": int(df["reach"].notna().sum()) if len(df) else 0,
                "money_30d": round(float(df["money_30d"].sum()), -3) if len(df) else 0.0}
        if len(df) and "sender" in df:   # the home restaurant's own share (the dashboard of one manager)
            h = df[df["sender"] == s["home"]]
            card["home"] = {"guests": int(len(h)), "reachable": int(h["reach"].notna().sum()),
                            "money_30d": round(float(h["money_30d"].sum()), -3)}
        if len(df) and "group" in df:
            card["groups"] = {str(k): int(v) for k, v in df["group"].fillna("all").value_counts().items()}
        if sc == 1 and len(df):
            kinds = df["offer"].map(lambda o: o["kind"])
            card["groups"] = {"price_ladder": int((kinds == "price_ladder").sum()),
                              "rival_dearer_reminder": int((kinds == "reminder").sum())}
            hr = _home_rows(s)
            q = hr[_quiet(hr["n"], hr["rec"], hr["gap"])]
            explained = set().union(*[set(x.loc[x["sender"] == s["home"], "guest_ref"].dropna())
                                      for x in al["rows"].values() if len(x) and "guest_ref" in x])
            left = q[~q.index.isin(explained)]
            card["coverage"] = {"quiet_regulars": int(len(q)), "seen_elsewhere": int(len(df)),
                                "explained_any": int(q.index.isin(explained).sum()), "unexplained": int(len(left)),
                                "unlinkable": int(left["net_ref"].isna().sum()),
                                "note": "a guest who orders only via aggregators stays invisible: no phone, no link"}
        if sc in (3, 16) and len(df):
            dear = df["facts"].map(lambda f: bool(f.get("elsewhere_dearer") or f.get("rival_dearer")))
            card["rival_dearer"] = int(dear.sum())          # they pay more where they eat now: no discount at all
        if sc == 2:
            card.update(al["taste_stats"])
            card["sender"] = al["taste_stats"].get("target")
        if sc == 3 and len(df):
            card["by_restaurant"] = {str(k): int(v) for k, v in df["sender"].value_counts().items()}
        if sc == 12 and len(df):
            card["money_lost_30d"] = round(float(df["money_lost_30d"].sum()), -3)
        if sc == 16:
            card["branch_losses"] = branch_losses(d, df)
        if sc == 21 and len(df):
            quiet = df[df["group"] == "left_early"]
            card["spend_saved"] = round(float(len(quiet) * 0.15 * quiet["check"].mean()), -3) if len(quiet) else 0.0
            card["welcome_back"] = str(df["offer"].map(lambda o: o["welcome_back"]).mode().iat[0])
            card["money_30d"] = round(float(df["money_30d"].sum()), -3)
        if examples:
            card["example"] = _example(d, sc, df)
        cards.append(card)
    res = results(d)
    if res and res.get("status") == "measured":
        for card in cards:
            card["result"] = res["by_scenario"].get(card["id"]) or res["by_scenario"].get(str(card["id"]))
    return {"network": True, "simulated": bool(d["meta"].get("simulated")), "restaurant": s["home"],
            "as_of": str(s["asof"]), "scenarios": cards, "restaurants": restaurants(d), "plan": res and {k: res[k] for k in ("plan_id", "sent")},
            "banner": "Simulated network: invented restaurants, guests and numbers."}


def summary_cached(path=None) -> dict:
    """summary(), saved next to the database and reused while the database file is unchanged (the first detection
    on the full simulated network takes about 20 s; the demo sync computes it once at the end)."""
    from .sync import db_path

    dbf = Path(path) if path else db_path()
    if not dbf.exists():
        return {"network": False}
    key = f"{dbf.stat().st_mtime_ns}:{dbf.stat().st_size}"
    cf = VAR_DIR / "delever_scenarios_summary.json"
    if cf.exists():
        try:
            c = json.loads(cf.read_text(encoding="utf-8"))
            if c.get("_key") == key and c.get("_db") == str(dbf):
                return c["summary"]
        except Exception:
            pass
    out = summary(P.load(dbf) if path else P.load())
    cf.parent.mkdir(parents=True, exist_ok=True)
    cf.write_text(json.dumps({"_key": key, "_db": str(dbf), "summary": _clean(out)}, ensure_ascii=False, default=str),
                  encoding="utf-8")
    return out


def guests(d: dict | None, scenario: int | str, limit: int = 20) -> dict:
    d = d or P.load()
    sc = GOAL_TO_ID.get(scenario, scenario) if isinstance(scenario, str) and not str(scenario).isdigit() else int(scenario)
    df = detect_all(d)["rows"].get(sc, pd.DataFrame())
    cols = [c for c in ("guest_ref", "net_ref", "sender", "group", "reach", "money_30d", "reason", "facts", "offer")
            if c in df]
    rows = df.sort_values("money_30d", ascending=False)[cols].head(limit) if len(df) else df
    return {"scenario": sc, "title": SCENARIOS[sc]["title"], "guests": int(len(df)),
            "rows": [{k: _clean(v) for k, v in r.items()} for r in rows.to_dict("records")]}


def switch_card(d: dict | None, guest_ref: str) -> dict:
    """One guest: here against elsewhere (orders, price, distance, rhythm), the scenario that explains him, the offer."""
    d = d or P.load()
    s = _prep(d)
    al = detect_all(d)["rows"]
    found = None
    for sc in PRIORITY + (2,):
        df = al.get(sc, pd.DataFrame())
        if len(df) and ((df.get("guest_ref") == guest_ref).any() or (df.get("net_ref") == guest_ref).any()):
            m = df[(df.get("guest_ref") == guest_ref) | (df.get("net_ref") == guest_ref)].iloc[0]
            found = {k: _clean(v) for k, v in m.to_dict().items()}
            break
    net = s["net_of_home"].get(guest_ref, guest_ref if str(guest_ref).startswith("net_") else None)
    o = s["recent"]
    x = o[o["net_ref"] == net] if net else o[(o["guest_ref"] == guest_ref) & (o["restaurant"] == s["home"])]
    side = {}
    for where, y in (("here", x[x["restaurant"] == s["home"]]), ("elsewhere", x[x["restaurant"] != s["home"]])):
        side[where] = {"orders": int(len(y)), "last": str(y["created_at"].max()) if len(y) else None,
                       "avg_check": round(float(y["total_uzs"].mean()), -2) if len(y) else None,
                       "avg_km": round(float(y["distance_km"].mean()), 1) if len(y) and y["distance_km"].notna().any() else None,
                       "discounted_share": round(float(y["has_discount"].mean()), 2) if len(y) else None}
    return {"guest_ref": guest_ref, "linked_in_network": bool(net), "here_vs_elsewhere": side,
            "scenario": found and {"id": found["scenario"], "title": SCENARIOS[found["scenario"]]["title"],
                                   "reason": found["reason"], "offer": found["offer"], "facts": found.get("facts"),
                                   "money_30d": found["money_30d"]},
            "timeline": timeline(d, net, s["home"], guest_ref),
            "note": None if found else "no scenario explains this guest (or a shared aggregator account)"}


def price_gap(d: dict | None = None) -> list[dict]:
    """Home price per dish family against what guests pay elsewhere (median of the last 14 days), with own changes."""
    d = d or P.load()
    s = _prep(d)
    it = s["items"].merge(s["recent"][["order_id", "restaurant", "day", "channel"]], on="order_id")
    it = it[it["family"].notna() & (it["line_discount_uzs"] == 0)]
    last = it[it["day"] >= s["asof"].normalize() - pd.Timedelta(days=14)]
    out = []
    for fam_, x in last.groupby("family"):
        h = x[x["restaurant"] == s["home"]]
        if h.empty:
            continue
        top = h["name"].mode().iat[0]
        hp, before, changed = _home_price(s, top)
        el = x[(x["restaurant"] != s["home"]) & (x["channel"] == "own")]
        if el.empty:
            continue
        cheapest = el.groupby("restaurant")["unit_price"].median().min()
        out.append({"family": fam_, "home_dish": top, "home_price": hp, "home_price_before": before,
                    "home_price_changed": changed, "cheapest_elsewhere": int(cheapest), "gap_uzs": int(hp - cheapest),
                    "gap_pct": round((hp - cheapest) / hp, 3) if hp else None, "rivals_named": False})
    return sorted(out, key=lambda r: -r["gap_uzs"])


# ------------------------------------------------------------------------------------------------ offers

def candidates(d: dict, a: dict, goal: str, max_level: float = 0.20, only: list[int] | None = None) -> pd.DataFrame:
    """Offer rows in offers.plan()'s shape: value = extra chance x the guest's old monthly margin - what it costs."""
    from .offers import _hash01, p0_now

    s = _prep(d)
    al = detect_all(d)["rows"]
    want = ORDER if goal == "scenarios" else (GOAL_TO_ID[goal],)
    if only:   # a subset chosen by the manager
        want = tuple(k for k in ORDER if k in {int(x) for x in only})
    p0 = p0_now(d)
    fc = a["food_cost_ratio"]
    rows = []
    for sc in want:
        df = al.get(sc, pd.DataFrame())
        if df is None or df.empty:
            continue
        gl = SCENARIOS[sc]["goal"]
        for r in df.to_dict("records"):
            key = r.get("guest_ref") if r["sender"] == s["home"] else r["net_ref"]
            if not isinstance(key, str):
                continue
            off = r["offer"]
            hold = bool(off.get("hold"))
            if off["kind"] == "none" or (r.get("reach") is None and not hold):
                continue
            if _hash01(key + ":global") < a["global_holdout"]:
                continue
            lv = min(float(off.get("level") or 0), max_level)
            gift = float(off.get("gift_uzs") or 0)
            price = float(off.get("product_price") or 0) or float(r["check"]) * 0.5
            base = float(p0.get(key, 0.05)) if r["sender"] == s["home"] else 0.01
            prior = a["lift"].get(lv, a["lift"][0.10]) if lv else (a["lift"][0.10] if gift else a["lift"][0.0])
            up = 0.0 if hold else min(prior * FACTOR.get(gl, 1.0), 0.5 * (1 - base))
            disc = lv * price
            redeem = a["redeem_rate"] * (base + up)
            spend = 0.0 if hold else redeem * (disc + gift) + a["send_cost"].get(r.get("reach") or "", 0)
            margin30 = float(r["money_30d"] or 0) * (1 - fc)
            gain = 0.0 if hold else up * margin30 - spend - a["fatigue_cost"]
            g = s["g"].loc[key] if key in s["g"].index else None
            rows.append({
                "guest_ref": key, "scenario": sc, "goal": gl, "sender": r["sender"], "segment": g["segment"] if g is not None else "network",
                "reach": r.get("reach") or "hold", "home_branch": g["home_branch"] if g is not None else None,
                "avg_check": float(r["check"]), "p0": base, "n_orders": int(g["n"]) if g is not None else 0,
                "gap_d": r.get("gap_d"), "recency_d": r.get("rec_d"), "fav_hour": g["fav_hour"] if g is not None else 13,
                "discount_hunter": bool(g["discount_hunter"]) if g is not None else False,
                "full_price": bool(g["full_price"]) if g is not None else False, "window": None,
                "routine_kind": None, "routine_place": None, "routine_label": None, "routine_every_d": None,
                "routine_last_d": None, "level": lv, "gift_uzs": gift, "uplift": up, "exp_spend": spend, "exp_gain": gain,
                "shift": 0.0, "disc_value": disc + gift, "product": off.get("product"), "product_price": price,
                "margin": margin30, "p0_own": base, "p0_agg": 0.0, "p0_target": base, "hold": hold,
                "money_30d": float(r["money_30d"] or 0), "why": r["reason"], "offer_kind": off["kind"],
                "offer_json": json.dumps(_clean_obj(off), ensure_ascii=False), "group": r.get("group"),
                "facts_json": json.dumps(_clean_obj(r.get("facts") or {}), ensure_ascii=False, default=str)})
    return pd.DataFrame(rows)


def recently_contacted(days: int = 7, sent: set | None = None) -> set:
    """Frequency cap: guests treated by a scenario plan that went out (approved, or the plan of the simulated week:
    `sent`) in the last 7 days get nothing new. Drafts contact nobody, so they do not count."""
    from . import outreach as O

    pdir = VAR_DIR / "delever_plans"
    out: set = set()
    if not pdir.exists():
        return out
    went = set(O.approvals()) | {x for x in (sent or set()) if x}
    cut = datetime.now() - timedelta(days=days)
    for f in pdir.glob("dlv_*.json"):
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if p.get("kind") != "scenarios" or p.get("plan_id") not in went or datetime.fromisoformat(p["created_at"]) < cut:
            continue
        out |= {x["guest_ref"] for x in p.get("assignments", []) if not x.get("control") and not x.get("hold")}
    return out


def plan(budget: int = 2_000_000, goal: str = "scenarios", d: dict | None = None, save: bool = True,
         max_level: float = 0.20, commission: float | None = None, now: datetime | None = None,
         respect_cap: bool = True, only: list[int] | None = None, sender: str | None = None) -> dict:
    """Scenario offers within the manager's budget (each sending restaurant has its own), with controls."""
    from . import offers as OF
    from . import outreach as O

    d = d or P.load()
    a = OF.assumptions(d, aggregator_commission=commission)
    c = candidates(d, a, goal, max_level, only)
    if sender and not c.empty:   # one manager plans only his own restaurant's guests
        c = c[c["sender"] == sender]
    if c.empty:
        return {"error": "no guests for this scenario", "goal": goal}
    now = now or datetime.now()
    plan_id = "dlv_" + now.strftime("%Y%m%d_%H%M%S") + "_sc"
    capped = recently_contacted(sent={d["meta"].get("week_after_plan")}) if respect_cap else set()
    n_capped = int(c["guest_ref"].isin(capped).sum())
    c = c[~c["guest_ref"].isin(capped)]
    # one message per person across the whole network: the strongest reason wins (a hold beats any offer)
    c = c.sort_values(["hold", "exp_gain"], ascending=[False, False]).drop_duplicates("guest_ref")
    hold = c[c["hold"]]
    pos = c[~c["hold"] & (c["exp_gain"] > 0)].copy()
    pos["ratio"] = pos["exp_gain"] / pos["exp_spend"].clip(lower=1.0)
    pos = pos.sort_values(["ratio", "exp_gain"], ascending=False)
    pos = pos[pos.groupby("sender")["exp_spend"].cumsum() <= budget]
    sizes = pos.groupby("scenario").size()
    share = pos["scenario"].map(lambda k: 0.5 if sizes[k] < 400 else 0.10)
    pos["control"] = [OF._hash01(f"{g}:{plan_id}:{k}") < sh for g, k, sh in zip(pos["guest_ref"], pos["scenario"], share)]
    treat = pos[~pos["control"]]
    sim = OF._simulate(treat, a) if len(treat) else {}
    rest = d["meta"].get("restaurant") or ""
    rows = OF._round_records(treat.sort_values("exp_gain", ascending=False))
    top = decorate(rows[:40], plan_id, now)
    by = (pos.groupby(["scenario", "goal", "control"]).agg(guests=("guest_ref", "size"), exp_spend=("exp_spend", "sum"),
                                                          exp_gain=("exp_gain", "sum"), money_30d=("money_30d", "sum"))
          .reset_index())
    out = {"plan_id": plan_id, "kind": "scenarios", "created_at": now.isoformat(timespec="seconds"),
           "as_of": str(d["asof"]), "restaurant": rest, "fixture": bool(d["meta"].get("fixture")),
           "simulated": bool(d["meta"].get("simulated")), "budget": int(budget), "budget_note": "per sending restaurant",
           "goal": goal, "scenarios": sorted({int(x) for x in pos["scenario"]} | {int(x) for x in hold["scenario"]}), "guests_considered": int(len(c)), "selected": int(len(pos)), "treated": int(len(treat)),
           "local_control": int(pos["control"].sum()), "hold": int(len(hold)), "frequency_capped": n_capped,
           "global_holdout": a["global_holdout"], "forecast": sim, "by_offer": OF._round_records(by),
           "top_offers": top, "assumptions": OF._public_a(a),
           "measurement": "per scenario: half of each group under 400 guests (else 10%) gets nothing (local control); "
                          f"{a['global_holdout']:.0%} of all guests are held out for good. Result = treated minus control.",
           "rules": {"send_window": f"{O.SEND_HOURS[0]:02d}:00-{O.SEND_HOURS[1]:02d}:00 Tashkent",
                     "consent": "partner offers (taste match) only to guests who agreed; others only in own channels",
                     "frequency_cap": "one scenario per guest; nothing new within 7 days of the last offer",
                     "margin_floor": env("REFILL_MARGIN_FLOOR", "0.30"), "dry_run": True}}
    if save:
        pdir = VAR_DIR / "delever_plans"
        pdir.mkdir(parents=True, exist_ok=True)
        keep = ["guest_ref", "scenario", "goal", "sender", "reach", "level", "gift_uzs", "product", "product_price",
                "fav_hour", "control", "hold", "p0", "uplift", "exp_gain", "exp_spend", "money_30d", "why",
                "offer_kind", "offer_json", "group"]
        assign = pd.concat([pos[keep], hold.assign(control=False)[keep]], ignore_index=True)
        (pdir / f"{plan_id}.json").write_text(json.dumps({**out, "assignments": OF._round_records(assign)},
                                                         ensure_ascii=False, default=str), encoding="utf-8")
    return out


# ------------------------------------------------------------------------------------------------ outreach

def send_time(r: dict, now: datetime) -> datetime:
    from . import outreach as O

    off = json.loads(r.get("offer_json") or "{}")
    k = r.get("offer_kind")
    if k == "hold":
        return datetime.fromisoformat(off["welcome_back"]) + timedelta(hours=10)
    t = now.replace(minute=0, second=0, microsecond=0)
    if k == "its_back":           # the morning of their usual weekday
        wd = {"Monday": 0, "Tuesday": 1, "Wednesday": 2, "Thursday": 3, "Friday": 4, "Saturday": 5, "Sunday": 6}
        want = wd.get(json.loads(r.get("facts_json") or "{}").get("weekday") or "Friday", 4)
        t = t.replace(hour=11) + timedelta(days=1)
        while t.weekday() != want:
            t += timedelta(days=1)
        return t
    if k == "pre_order":          # Thursday 11:00 before the weekend
        t = t.replace(hour=11) + timedelta(days=1)
        while t.weekday() != 3:
            t += timedelta(days=1)
        return t
    return O.send_at({"fav_hour": r.get("fav_hour")}, now)


def message(r: dict, code: str | None, until: str) -> dict:
    """Short text in Uzbek (Latin) and Russian. No names (Refill has none) and never another restaurant's name."""
    rest = (r.get("sender") or "Restoran").replace(" (simulated)", "")
    off = json.loads(r.get("offer_json") or "{}")
    k = r.get("offer_kind")
    prod = r.get("product") or "sevimli taomingiz"
    stop_uz, stop_ru = "Rad etish: /stop", "Отписаться: /stop"
    tail_uz = f"Promokod: {code}, {until} gacha. {stop_uz}" if code else stop_uz
    tail_ru = f"Промокод: {code}, до {until}. {stop_ru}" if code else stop_ru
    if k == "price_ladder":
        p = f"{off['offer_price']:,}".replace(",", " ")
        return {"uz": f"{rest}: {prod} siz uchun {p} so'm. {tail_uz}",
                "ru": f"{rest}: {prod} для вас за {p} сум. {tail_ru}"}
    if k == "reminder":
        p = f"{int(off.get('offer_price') or 0):,}".replace(",", " ")
        return {"uz": f"{rest}: {prod} hamon {p} so'm. Buyurtma botimizda. {stop_uz}",
                "ru": f"{rest}: {prod} всё так же {p} сум. Закажите в нашем боте. {stop_ru}"}
    if k == "free_delivery":
        b = (off.get("branch") or "").split(" ", 1)[-1]
        return {"uz": f"{rest}: yangi manzilingizga {b} filialimizdan yetkazamiz. Birinchi yetkazib berish bepul. {tail_uz}",
                "ru": f"{rest}: доставляем на ваш новый адрес из филиала {b}. Первая доставка бесплатно. {tail_ru}"}
    if k == "its_back":
        return {"uz": f"{rest}: {prod} yana bor. Juma kechqurun ham. Buyurtma botimizda. {stop_uz}",
                "ru": f"{rest}: {prod} снова в меню, и в пятницу вечером тоже. Закажите в нашем боте. {stop_ru}"}
    if k == "pre_order":
        return {"uz": f"{rest}: katta dasturxon? 150 000 so'mdan buyurtmaga 15 000 so'm chegirma, ikki kun oldin "
                      f"buyurtma bering. Yangi yil dasturxoni: 29-dekabrgacha. {tail_uz}",
                "ru": f"{rest}: большой стол? Скидка 15 000 сум на заказ от 150 000 при заказе за два дня. "
                      f"Новогодний стол: предзаказ до 29 декабря. {tail_ru}"}
    if k == "first_order":
        p = f"{off['offer_price']:,}".replace(",", " ")
        return {"uz": f"{rest}: yaqiningizda {prod}. Birinchi buyurtmangiz {p} so'm. {tail_uz}",
                "ru": f"{rest}: {prod} рядом с вами. Первый заказ за {p} сум. {tail_ru}"}
    if k == "hold":
        return {"uz": f"{rest}: Toshkentga xush kelibsiz! {prod} va bepul yetkazib berish. {tail_uz}",
                "ru": f"{rest}: с возвращением в Ташкент! {prod} и бесплатная доставка. {tail_ru}"}
    pct = int(round((r.get("level") or 0) * 100))
    if pct:
        return {"uz": f"{rest}: {prod} -{pct}%, faqat siz uchun. {tail_uz}",
                "ru": f"{rest}: {prod} −{pct}%, только для вас. {tail_ru}"}
    return {"uz": f"{rest}: {prod} sizni kutmoqda. Buyurtma botimizda. {stop_uz}",
            "ru": f"{rest}: {prod} ждёт вас. Закажите в нашем боте. {stop_ru}"}


def decorate(rows: list[dict], plan_id: str, now: datetime) -> list[dict]:
    from . import outreach as O

    out = []
    for r in rows:
        when = send_time(r, now)
        until = (when + timedelta(days=O.VALID_DAYS)).strftime("%d.%m")
        paid = (r.get("level") or 0) > 0 or (r.get("gift_uzs") or 0) > 0
        code = O.code_for(plan_id, r["guest_ref"]) if paid else None
        m = message(r, code, until)
        out.append({**r, "code": code, "send_at": when.strftime("%Y-%m-%d %H:%M"), "valid_until": until,
                    "offer": SCENARIOS[r["scenario"]]["title"] + ": " + _offer_label(r), "text_uz": m["uz"],
                    "text_ru": m["ru"]})
    return out


def _offer_label(r: dict) -> str:
    off = json.loads(r.get("offer_json") or "{}")
    k = r.get("offer_kind")
    if k == "price_ladder":
        return f"{r.get('product')} at {off['offer_price']:,} (then {off['ladder'][1]['price']:,} after 7 silent days, then stop)"
    if k == "free_delivery":
        return f"free delivery from {off.get('branch')}"
    if k == "first_order":
        return f"first order {off.get('product')} at {int(off.get('offer_price') or 0):,}"
    if k == "hold":
        return f"hold until {off.get('hold_until')}, welcome back {off.get('welcome_back')}"
    fixed = {"reminder": "reminder, no discount (rival now dearer)",
             "its_back": "it's back (code only if no order in 7 days)", "pre_order": "15,000 off a big pre-order"}
    if k in fixed:
        return fixed[k]
    return f"-{int(round((r.get('level') or 0) * 100))}% on {r.get('product')}" if r.get("level") else "reminder"


def send_list(p: dict) -> list[dict]:
    rows = [r for r in p.get("assignments", []) if not r.get("control")]
    now = datetime.fromisoformat(p["created_at"])
    return decorate(rows, p["plan_id"], now)


# ------------------------------------------------------------------------------------------------ measurement

def _lift(t: pd.Series, c: pd.Series) -> dict:
    nt, nc = len(t), len(c)
    if not nt or not nc:
        return {"treated": nt, "control": nc}
    pt, pc = float(t.mean()), float(c.mean())
    se = math.sqrt(pt * (1 - pt) / nt + pc * (1 - pc) / nc)
    diff = pt - pc
    return {"treated": nt, "control": nc, "ordered_treated": round(pt, 3), "ordered_control": round(pc, 3),
            "lift_pp": round(diff * 100, 1), "lift_ci95_pp": [round((diff - 1.96 * se) * 100, 1),
                                                               round((diff + 1.96 * se) * 100, 1)],
            "extra_orders": round(diff * nt, 1), "proven": bool(diff - 1.96 * se > 0)}


def measure(p: dict, d: dict | None = None, horizon_days: int = 7) -> dict:
    """Per scenario: share of treated vs control guests who ordered at the sending restaurant after the offers."""
    d = d or P.load()
    after = d.get("after")
    start = pd.Timestamp(p["created_at"])
    end = start + pd.Timedelta(days=horizon_days)
    a = pd.DataFrame(p.get("assignments", []))
    base = {"plan_id": p["plan_id"], "sent": p["created_at"], "horizon_days": horizon_days, "simulated": True}
    if a.empty:
        return {**base, "status": "empty"}
    if not after:
        return {**base, "status": "waiting", "note": "no orders after the plan yet: run the simulated week "
                                                     "(`refill delever-week-after`) or a new sync"}
    ao = after["orders"]
    ao = ao[(ao["status"] == "finished") & (ao["created_at"] > start) & (ao["created_at"] <= end)]
    home = p.get("restaurant")
    keys_home = set(ao.loc[ao["restaurant"] == home, "guest_ref"])
    keys_net = {(r, n) for r, n in zip(ao["restaurant"], ao["net_ref"]) if isinstance(n, str)}
    a["ordered"] = [(g in keys_home) if s == home else ((s, g) in keys_net) for g, s in zip(a["guest_ref"], a["sender"])]
    kept = ao.assign(k=ao["total_uzs"] - 0.35 * ao["subtotal_uzs"]).groupby("guest_ref")["k"].sum()
    out = {}
    for sc, x in a.groupby("scenario"):
        sc = int(sc)
        if x["hold"].any():
            h = x[x["hold"]]
            out[sc] = {"title": SCENARIOS[sc]["title"], "held": int(len(h)), "ordered_while_held": round(float(h["ordered"].mean()), 3),
                       "spend_avoided_uzs": round(float(len(h) * 0.15 * (h["product_price"].fillna(30000).mean())), -3),
                       "note": "held guests get nothing during the break; their orders show they are away"}
            continue
        r = _lift(x.loc[~x["control"], "ordered"], x.loc[x["control"], "ordered"])
        r["title"] = SCENARIOS[sc]["title"]
        if r.get("treated") and r.get("control") and sc != 2:
            kt = x.loc[~x["control"], "guest_ref"].map(kept).fillna(0).mean()
            kc = x.loc[x["control"], "guest_ref"].map(kept).fillna(0).mean()
            r["net_kept_uzs"] = round(float(kt - kc) * r["treated"], -3)
        out[sc] = r
    return {**base, "status": "measured", "by_scenario": out}


# ------------------------------------------------------------------------------------------------ simulated week

async def week_after(plan_id: str, path=None, world=None) -> dict:
    """Simulated network only: write the hidden week after a scenario plan (after_orders, after_items).

    The world is rebuilt from the seed in dlv_meta; each assigned guest orders (or not) at the invented rate of their
    planted group and arm (network.RESPONSE). Orders pass through the same read and anonymization as a sync.
    """
    from . import outreach as O
    from . import sync as SY
    from .client import Reader
    from .network import FakeTenant, World

    P._cache.clear()
    d = P.load(path)
    m = d["meta"]
    if not m.get("simulated"):
        raise RuntimeError("the simulated week exists only for the simulated network")
    p = O.load_plan(plan_id)
    w = world or World(seed=int(m["seed"]), now=datetime.fromisoformat(m["now"]), scale=float(m.get("scale", 1.0)))
    salt, nsalt = SY._salt(), SY.net_salt()
    home = m["restaurant"]
    by_home = {SY.guest_ref(w.client_id("home", pid), salt): pid for pid in w.people}
    by_net = {SY.net_ref("".join(ch for ch in w.phone(pid) if ch.isdigit()), nsalt): pid for pid in w.people}
    rkey = {v: k for k, v in RESTAURANTS.items()}
    assign = []
    for a in p.get("assignments", []):
        pid = (by_home if a["sender"] == home else by_net).get(a["guest_ref"])
        if pid is None:
            continue
        paid = (a.get("level") or 0) > 0 or (a.get("gift_uzs") or 0) > 0
        assign.append({"pid": pid, "scenario": int(a["scenario"]), "control": bool(a.get("control")),
                       "hold": bool(a.get("hold")), "sender": rkey.get(a["sender"], "home"), "product": a.get("product"),
                       "level": a.get("level") or 0, "gift_uzs": a.get("gift_uzs") or 0,
                       "code": O.code_for(plan_id, a["guest_ref"]) if paid else None})
    start = datetime.fromisoformat(p["created_at"])
    out = w.respond(assign, start)
    parts = []
    day0 = (start - timedelta(hours=5)).date()
    for rk, vs in out.items():
        if not vs:
            continue
        fr = await SY.pull(Reader(FakeTenant(w, rk, vs), 8), days=10, today=day0 + timedelta(days=9), net_salt=nsalt,
                           with_stoplist=False)
        parts.append(fr)
    orders = pd.concat([f["orders"] for f in parts], ignore_index=True)
    items = pd.concat([f["items"].assign(restaurant=f["meta"]["restaurant"]) for f in parts], ignore_index=True)
    from .. import db
    con = db.connect(path or SY.db_path())
    with db._lock:
        for name, df in (("orders", orders.drop(columns=["discount_names"], errors="ignore")), ("items", items)):
            con.register("_a", df)
            con.execute(f"CREATE OR REPLACE TABLE after_{name} AS SELECT * FROM _a")
            con.unregister("_a")
        con.execute("DELETE FROM dlv_meta WHERE k = 'week_after_plan'")
        con.execute("INSERT INTO dlv_meta VALUES ('week_after_plan', ?)", [json.dumps(plan_id)])
    P._cache.clear()
    return {"plan_id": plan_id, "after_orders": int(len(orders)), "assigned": len(assign), "simulated": True}


def latest_plan() -> dict | None:
    from . import outreach as O

    pdir = VAR_DIR / O.PLANS
    if not pdir.exists():
        return None
    for f in sorted(pdir.glob("dlv_*_sc.json"), reverse=True):
        return json.loads(f.read_text(encoding="utf-8"))
    return None


def results(d: dict | None = None, plan_id: str | None = None) -> dict | None:
    """Measured result per scenario of the plan the simulated week was written for (or the latest scenario plan)."""
    from . import outreach as O

    d = d or P.load()
    pid = plan_id or d["meta"].get("week_after_plan")
    try:   # the week after belongs to one plan: never measure another plan against it
        p = O.load_plan(pid) if pid else latest_plan()
    except (FileNotFoundError, ValueError):
        return None
    if not p:
        return None
    return measure(p, d)


def _clean(v):
    from .offers import _clean as c

    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_clean(x) for x in v]
    if isinstance(v, (pd.Timestamp, date, datetime)):
        return str(v)
    return c(v)


def _clean_obj(v):
    return _clean(v)
