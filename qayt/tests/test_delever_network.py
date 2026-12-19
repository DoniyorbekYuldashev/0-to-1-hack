"""Simulated network (`qayt delever-sync --fixture network`): shapes, privacy, and the planted clue of each scenario.

The planted groups live only in World.truth (never synced). These tests check that each group's clue is really in
the synced tables and that its decoys lack it, so a detector that finds the group is finding real signal.
"""
import asyncio
import os
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

NOW = datetime(2026, 12, 20, 9, 0)
SCALE = 0.5


@pytest.fixture(scope="module")
def net(tmp_path_factory):
    from qayt.delever import patterns as P
    from qayt.delever import sync
    from qayt.delever.network import World

    cached = os.environ.get("QAYT_TEST_NET_DB")   # local iteration only: reuse a synced file (fixed salts)
    if cached and Path(cached).exists():
        path, out = Path(cached), {"restaurant": "Demo Burger (simulated)", "orders": 10 ** 5, "network_orders": 10 ** 6}
    else:
        path = tmp_path_factory.mktemp("net") / "qayt_delever.duckdb"
        out = asyncio.run(sync.sync_network(path=path, now=NOW, scale=SCALE))
    d = P.load(path)
    w = World(now=NOW, scale=SCALE)
    salt, nsalt = sync._salt(), sync.net_salt()
    truth = pd.DataFrame(w.truth_rows())
    truth["guest_ref"] = [sync.guest_ref(w.client_id("home", p), salt) for p in truth["pid"]]
    truth["net_ref"] = [sync.net_ref("".join(c for c in w.phone(p) if c.isdigit()), nsalt) for p in truth["pid"]]
    return {"out": out, "d": d, "w": w, "truth": truth, "path": path}


def _grp(t, sc, group):
    return t[(t["scenario"] == sc) & (t["group"] == group)]


def test_network_sync_shapes_and_privacy(net):
    from qayt import db

    out, d = net["out"], net["d"]
    assert out["restaurant"] == "Demo Burger (simulated)" and out["network_orders"] > out["orders"] > 30000
    assert d["meta"]["simulated"] and d["meta"]["network"] and d["meta"]["fixture"]
    n = d["net"]
    assert set(n["orders"]["restaurant"]) == {"Demo Burger (simulated)", "Chain B (simulated)", "Chain C (simulated)",
                                              "Chain D (simulated)", "Chain E (simulated)"}
    assert set(n["orders"]["period"]) == {"recent", "year_ago"}
    assert n["orders"]["net_ref"].dropna().str.startswith("net_").all()
    assert all(b.startswith("SIM-") for b in n["branches"]["name"])
    # the restaurant's own tables hold only its own orders
    assert set(d["orders"]["restaurant"]) == {"Demo Burger (simulated)"}
    con = db.connect(net["path"])
    for (t,) in con.execute("SHOW TABLES").fetchall():
        df = con.execute(f"SELECT * FROM {t}").df()
        for c in df.columns:
            if df[c].dtype == object:
                text = " ".join(map(str, df[c].dropna().unique()[:20000]))
                for bad in ("+998", "Guest ", "Simulated street", "Количество персон", "99800"):
                    assert bad not in text, f"{t}.{c} contains personal data ({bad})"


def test_aggregator_only_guests_cannot_be_linked(net):
    o = net["d"]["net"]["orders"]
    agg_only = o.groupby(["restaurant", "guest_ref"])["channel"].agg(lambda s: set(s) == {"aggregator"})
    linked = o.groupby(["restaurant", "guest_ref"])["net_ref"].agg(lambda s: s.notna().any())
    assert not (agg_only & linked).any()       # no phone from an aggregator order ever becomes a network key


def test_s1_price_switch_clue(net):
    d, t = net["d"], net["truth"]
    it, o = d["net"]["items"], d["net"]["orders"]
    home = it.merge(o[["order_id", "business_day"]], on="order_id")
    lav = home[(home["restaurant"] == "Demo Burger (simulated)") & (home["name"] == "Lavash classic")]
    early, late = lav[pd.to_datetime(lav["business_day"]) < pd.Timestamp("2026-10-20")], \
        lav[pd.to_datetime(lav["business_day"]) > pd.Timestamp("2026-11-20")]
    assert early["unit_price"].median() == 36000 and late["unit_price"].median() == 39000
    b = home[(home["restaurant"] == "Chain B (simulated)") & (home["name"] == "Lavash")]
    assert b["unit_price"].min() == 36000
    planted = set(_grp(t, 1, "lavash")["net_ref"])
    at_b = set(o[(o["restaurant"] == "Chain B (simulated)") & o["net_ref"].notna()]["net_ref"])
    seen = len(planted & at_b) / len(planted)
    assert 0.6 < seen < 0.9                    # about 3 in 4 are visible at the rival; the rest order via aggregators
    loyal = _grp(t, 1, "loyal")["guest_ref"]
    last = d["orders"].groupby("guest_ref")["created_at"].max()
    assert (last.reindex(loyal) > pd.Timestamp(NOW) - timedelta(days=21)).mean() > 0.9


def test_s2_taste_match_clue(net):
    t, o = net["truth"], net["d"]["net"]["orders"]
    g = o[o["period"] == "recent"].groupby(["net_ref", "restaurant"]).size().unstack(fill_value=0)
    match = g.reindex(_grp(t, 2, "match")["net_ref"]).fillna(0)
    assert ((match["Chain C (simulated)"] >= 3) & (match["Chain D (simulated)"] >= 3)).mean() > 0.9
    assert match.get("Chain E (simulated)", pd.Series(0, index=match.index)).sum() == 0
    guests = net["d"]["net"]["guests"].set_index("net_ref")["consent"]
    assert guests.reindex(_grp(t, 2, "match")["net_ref"]).all()
    assert not guests.reindex(_grp(t, 2, "no_consent")["net_ref"]).any()


def test_s3_quiet_elsewhere_clue(net):
    t, o = net["truth"], net["d"]["net"]["orders"]
    last = o[o["period"] == "recent"].groupby(["net_ref", "restaurant"])["created_at"].max().unstack()
    q = last.reindex(_grp(t, 3, "quiet_home")["net_ref"]).dropna(subset=["Demo Burger (simulated)"])
    asof = pd.Timestamp(NOW)
    assert ((asof - q["Demo Burger (simulated)"]).dt.days > 20).mean() > 0.9
    assert ((asof - q["Chain C (simulated)"]).dt.days < 20).mean() > 0.9
    s = last.reindex(_grp(t, 3, "stopped_all")["net_ref"])
    assert ((asof - s.max(axis=1)).dt.days > 20).mean() > 0.9


def test_s12_moved_clue(net):
    d, t = net["d"], net["truth"]
    o = d["orders"]
    far = o.groupby("guest_ref")["distance_km"].max()
    assert (far.reindex(_grp(t, 12, "near_branch")["guest_ref"].iloc[:100]) > 9).mean() > 0.9   # last order 9+ km
    assert (far.reindex(_grp(t, 12, "lapsed")["guest_ref"]) < 5).mean() > 0.95
    n = d["net"]["orders"]
    b = n[(n["restaurant"] == "Chain B (simulated)")].merge(d["net"]["branches"][["branch_id", "name"]], on="branch_id")
    where = b.groupby("net_ref")["name"].agg(lambda s: s.mode().iat[0])
    assert (where.reindex(_grp(t, 12, "near_branch")["net_ref"]) == "SIM-B3 Mirzo Ulugbek").mean() > 0.8
    assert (where.reindex(_grp(t, 12, "other_city")["net_ref"]) == "SIM-B5 Samarkand").mean() > 0.8


def test_s14_big_table_clue(net):
    d, t = net["d"], net["truth"]
    o = d["net"]["orders"]
    big = o[o["total_uzs"] >= 150000]
    n_big = big[big["period"] == "recent"].groupby("net_ref").size()
    assert (n_big.reindex(_grp(t, 14, "two_rhythms")["net_ref"]).fillna(0) >= 2).mean() > 0.9
    assert (n_big.reindex(_grp(t, 14, "one_big")["net_ref"]).fillna(0) <= 1).mean() > 0.9
    ny = big[(big["period"] == "year_ago") & pd.to_datetime(big["business_day"]).dt.month.eq(12)]
    assert _grp(t, 14, "new_year")["net_ref"].isin(set(ny["net_ref"])).mean() > 0.9


def test_s16_stop_list_clue(net):
    d, t = net["d"], net["truth"]
    log = d["stoplog"]
    burger = log[log["name"] == "Burger Max"].merge(d["branches"][["branch_id", "name"]].rename(columns={"name": "branch"}),
                                                    on="branch_id")
    fri = burger[(burger["branch"] == "SIM-03 Yunusobod") & (pd.to_datetime(burger["seen_at"]).dt.day_of_week == 4)]
    assert fri["seen_at"].dt.date.nunique() == 3 and set(fri["seen_at"].dt.hour) == {18, 19, 20, 21}
    last = d["orders"].groupby("guest_ref")["created_at"].max()
    gone = (pd.Timestamp(NOW) - last.reindex(_grp(t, 16, "to_rival")["guest_ref"])).dt.days
    stay = (pd.Timestamp(NOW) - last.reindex(_grp(t, 16, "other_dish")["guest_ref"])).dt.days
    assert (gone > 12).mean() > 0.9 and (stay < 12).mean() > 0.8


def test_s21_away_clue(net):
    d, t = net["d"], net["truth"]
    o = d["net"]["orders"]
    ya = o[(o["period"] == "year_ago") & (o["restaurant"] == "Demo Burger (simulated)")]
    def longest_gap(s):
        days = sorted(pd.to_datetime(s).dt.normalize().unique())
        return max([(b - a).days for a, b in zip(days, days[1:])] or [0])
    gaps = ya.groupby("net_ref")["created_at"].agg(longest_gap)
    assert (gaps.reindex(_grp(t, 21, "left_early")["net_ref"]).dropna() >= 25).mean() > 0.9
    assert (gaps.reindex(_grp(t, 21, "quiet_regular")["net_ref"]).dropna() < 15).mean() > 0.9
    assert _grp(t, 21, "no_history")["net_ref"].isin(set(ya["net_ref"])).sum() == 0
