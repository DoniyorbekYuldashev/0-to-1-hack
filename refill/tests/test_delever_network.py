"""Simulated network (`refill delever-sync --fixture network`): shapes, privacy, and the planted clue of each scenario.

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
SCALE = 0.25    # base group sizes (the demo runs at 1.0: 4x the groups, about 420,000 orders)


@pytest.fixture(scope="module")
def net(tmp_path_factory):
    from refill.delever import patterns as P
    from refill.delever import sync
    from refill.delever.network import World

    cached = os.environ.get("REFILL_TEST_NET_DB")   # local iteration only: reuse a synced file (fixed salts)
    if cached and Path(cached).exists():
        path, out = Path(cached), {"restaurant": "Demo Burger (simulated)", "orders": 10 ** 5, "network_orders": 10 ** 6}
    else:
        path = tmp_path_factory.mktemp("net") / "refill_delever.duckdb"
        out = asyncio.run(sync.sync_network(path=path, now=NOW, scale=SCALE, demo=True))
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
    from refill import db

    out, d = net["out"], net["d"]
    assert out["restaurant"] == "Demo Burger (simulated)" and out["network_orders"] > out["orders"] > 30000
    assert d["meta"]["simulated"] and d["meta"]["network"] and d["meta"]["fixture"]
    n = d["net"]
    names = {"Demo Burger (simulated)", "Chain B (simulated)", "Chain F (simulated)", "Chain C (simulated)",
             "Chain D (simulated)", "Chain E (simulated)"}
    assert set(n["orders"]["restaurant"]) == names
    # every rival is a full tenant: branches with locations, a menu with aggregator prices, a stop-list history
    assert set(n["branches"]["restaurant"]) == names and n["branches"][["lat", "lon"]].notna().all().all()
    assert set(n["menu"]["restaurant"]) == names and set(n["stoplog"]["restaurant"]) == names
    fast = n["menu"][n["menu"]["restaurant"].isin(["Chain B (simulated)", "Chain F (simulated)"])]
    assert fast["agg_price"].notna().all() and (fast["agg_price"] >= fast["price"]).all()
    assert n["orders"].groupby("restaurant")["distance_km"].apply(lambda x: x.notna().mean()).min() > 0.3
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
    b = n[n["restaurant"].isin(["Chain B (simulated)", "Chain F (simulated)"])].merge(
        d["net"]["branches"][["branch_id", "name"]], on="branch_id")
    where = b.groupby("net_ref")["name"].agg(lambda s: s.mode().iat[0])
    near = where.reindex(_grp(t, 12, "near_branch")["net_ref"])
    assert near.isin(["SIM-B3 Mirzo Ulugbek", "SIM-F4 Mirzo Ulugbek"]).mean() > 0.8    # a third went to Chain F
    assert 0.2 < (near == "SIM-F4 Mirzo Ulugbek").mean() < 0.5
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


# ------------------------------------------------------------------ phase 2: detectors, offers, the simulated week

@pytest.fixture(scope="module")
def found(net):
    from refill.delever import scenarios as SC

    al = SC.detect_all(net["d"])
    s = SC._prep(net["d"])
    t = net["truth"].copy()
    hr = SC._home_rows(s)
    linked_home = set(hr.index[hr["net_ref"].notna()])
    linked_net = set(net["d"]["net"]["guests"]["net_ref"])
    t["linkable"] = t["guest_ref"].isin(linked_home) | (t["scenario"].isin([2, 3]) & t["net_ref"].isin(linked_net))
    keys = {}
    for sc, df in al["rows"].items():
        g = set(df["guest_ref"].dropna()) if len(df) and "guest_ref" in df else set()
        keys[sc] = g | (set(df["net_ref"].dropna()) if len(df) else set())
    t["found"] = [r.guest_ref in keys.get(r.scenario, ()) or r.net_ref in keys.get(r.scenario, ())
                  for r in t.itertuples()]
    return {"al": al, "rows": al["rows"], "t": t, "SC": SC}


# planted group -> least share of its linkable guests the detector must find
RECALL = {(1, "lavash"): 0.6, (1, "shaurma_dearer"): 0.5, (1, "lavash_to_F"): 0.5, (2, "match"): 0.85, (3, "quiet_home"): 0.7,
          (3, "quiet_D"): 0.8, (12, "near_branch"): 0.75, (12, "out_of_reach"): 0.6, (12, "other_city"): 0.6,
          (14, "two_rhythms"): 0.85, (14, "big_elsewhere"): 0.6, (14, "new_year"): 0.75, (16, "to_rival"): 0.9,
          (16, "silent"): 0.9, (21, "left_early"): 0.8, (21, "still_here"): 0.8}


def test_detectors_find_planted_and_skip_decoys(found):
    t = found["t"]
    for (sc, g), need in RECALL.items():
        x = t[(t["scenario"] == sc) & (t["group"] == g) & t["linkable"]]
        assert len(x) >= 10, (sc, g)
        assert x["found"].mean() >= need, (sc, g, round(x["found"].mean(), 2))
    dec = t[t["role"] == "decoy"]
    assert dec["found"].mean() <= 0.03, dec.groupby(["scenario", "group"])["found"].mean()
    for sc, df in found["rows"].items():
        planted = (t["scenario"] == sc).sum() - (t[(t["scenario"] == sc) & (t["role"] == "decoy")]).shape[0]
        assert 0 < len(df) <= 1.3 * planted, (sc, len(df), planted)


def test_one_scenario_per_home_guest(found):
    rows = found["rows"]
    seen = []
    for sc, df in rows.items():
        if len(df) and sc != 2:
            seen += list(df.loc[df["sender"] == "Demo Burger (simulated)", "guest_ref"].dropna())
    assert len(seen) == len(set(seen))


def test_s1_price_ladder_and_dearer_rival(found):
    df = found["rows"][1]
    lad = df[df["offer"].map(lambda o: o["kind"] == "price_ladder")]
    rem = df[df["offer"].map(lambda o: o["kind"] == "reminder")]
    assert len(lad) > 50 and len(rem) > 10
    for o, f in zip(lad["offer"], lad["facts"]):
        s1, s2, s3 = o["ladder"]
        assert s1["price"] <= f["rival_price_now"] - 1000 + 100 and s1["level"] <= 0.20
        assert s2["level"] >= s1["level"] and s2["level"] <= 0.20 and "stop" in s3["action"]
        assert 1 - 0.35 / (1 - s2["level"]) >= 0.30            # margin floor holds at the deepest step
    assert all(o["level"] == 0 for o in rem["offer"])           # rival now dearer: no discount
    assert (rem["facts"].map(lambda f: f["rival_price_now"] > f["home_price"])).all()


def test_s2_consent_and_donors_never_named(found):
    df, st = found["rows"][2], found["al"]["taste_stats"]
    assert st["blocked_no_consent"] > 0 and st["outside_area"] > 0
    assert df["facts"].map(lambda f: f["consent"] and not f["donors_named"]).all()
    assert not df["reason"].str.contains("Chain|Demo Burger").any()
    assert set(df["sender"]) == {"Chain E (simulated)"}


def test_s12_offer_by_distance(found):
    df = found["rows"][12]
    near = df[df["group"] == "near_branch"]
    assert near["offer"].map(lambda o: o["kind"] == "free_delivery" and o["level"] == 0).all()
    assert df[df["group"] != "near_branch"]["offer"].map(lambda o: o["kind"] == "none").all()
    assert near["facts"].map(lambda f: f["nearest_km"] <= 7).all()


def test_s16_its_back_first_and_branch_loss(found):
    SC, df = found["SC"], found["rows"][16]
    dearer = df["facts"].map(lambda f: f["rival_dearer"])
    assert df["offer"].map(lambda o: o["ladder"][0]["level"] == 0).all()
    assert df.loc[~dearer, "offer"].map(lambda o: o["ladder"][1]["level"] > 0).all()        # a code only second
    assert df.loc[dearer, "offer"].map(lambda o: max(x["level"] for x in o["ladder"]) == 0).all()   # never a cut
    assert 0.1 < dearer.mean() < 0.5
    assert df["facts"].map(lambda f: f["dish"] == "Burger Max" and f["branch"].startswith("SIM-03")).mean() > 0.9


def test_s14_and_s21_timing(found):
    df14, df21 = found["rows"][14], found["rows"][21]
    assert {"two_rhythms", "big_elsewhere", "new_year"} <= set(df14["group"])
    due = pd.to_datetime(df14["facts"].map(lambda f: f["next_due"]).dropna())
    today = pd.Timestamp(NOW.date())
    assert due.between(today - pd.Timedelta(days=4), today + pd.Timedelta(days=12)).all()
    back = pd.to_datetime(df21["offer"].map(lambda o: o["welcome_back"]))
    assert df21["offer"].map(lambda o: o["hold"]).all() and back.between("2027-01-18", "2027-01-26").all()


def test_scenario_plan_controls_caps_and_texts(net, found):
    from refill.delever import offers as OF
    from refill.delever import outreach as O

    SC = found["SC"]
    p = OF.plan(budget=2_000_000, goal="scenarios", d=net["d"], save=True)
    assert p["kind"] == "scenarios" and p["treated"] > 100 and p["local_control"] > 50 and p["hold"] > 50
    saved = O.load_plan(p["plan_id"])
    a = pd.DataFrame(saved["assignments"])
    assert not any(OF._hash01(g + ":global") < 0.05 for g in a["guest_ref"])     # global holdout never offered
    assert a["guest_ref"].is_unique                                              # one scenario per guest
    for sc, x in a[~a["hold"]].groupby("scenario"):
        assert x["control"].sum() >= 1 and (~x["control"]).sum() >= 1, sc        # a local control in each scenario
    spend = a[~a["control"]].groupby("sender")["exp_spend"].sum()
    assert (spend <= 2_000_000).all()
    rows = O.send_list(p["plan_id"])
    assert rows and all(9 <= int(r["send_at"][11:13]) <= 18 for r in rows)
    from refill.delever.network import RESTAURANTS

    names = [n.replace(" (simulated)", "") for n in RESTAURANTS.values()]
    for r in rows:   # a message carries its sender's own name, never another restaurant's
        own = r["sender"].replace(" (simulated)", "")
        assert r["text_uz"].startswith(own) and "simulated" not in r["text_uz"]
        assert not any(n in r["text_uz"] + r["text_ru"] for n in names if n != own)
    assert all(r["code"] is None for r in rows if r["offer_kind"] in ("its_back", "reminder", "hold"))
    assert all(r["code"] and r["code"].startswith("RF") for r in rows if r["offer_kind"] == "price_ladder")
    # frequency cap: a second plan straight after skips everyone just treated, once the first one went out
    went = {net["d"]["meta"].get("week_after_plan")}
    mine = {a["guest_ref"] for a in O.load_plan(p["plan_id"])["assignments"] if not a["control"] and not a["hold"]}
    before = SC.recently_contacted(sent=went)
    O.approve(p["plan_id"])
    after = SC.recently_contacted(sent=went)
    assert mine <= after and (after - before) <= mine and after - before   # a draft contacts nobody; approved does
    p2 = SC.plan(budget=2_000_000, goal="scenarios", d=net["d"], save=False)
    assert p2["frequency_capped"] >= p["treated"] - 5


def test_week_after_measures_lift_per_scenario(net, found):
    from refill.delever import patterns as P

    SC = found["SC"]
    d = P.load(net["path"])
    res = SC.results(d)
    if res is None or res.get("status") != "measured":         # cached local DB: run the week here
        p = SC.plan(budget=2_000_000, goal="scenarios", d=d, now=NOW, respect_cap=False)
        asyncio.run(SC.week_after(p["plan_id"], net["path"], net["w"]))
        d = P.load(net["path"])
        res = SC.results(d)
    by = res["by_scenario"]
    lifts = [r["lift_pp"] for k, r in by.items() if "lift_pp" in r]
    assert len(lifts) >= 6 and sum(x > 0 for x in lifts) >= 5
    assert sum(bool(r.get("proven")) for r in by.values()) >= 3
    held = by.get(21) or by.get("21")
    assert held["held"] > 30 and held["ordered_while_held"] < 0.1
    summ = SC.summary(d)
    assert summ["banner"].startswith("Simulated network") and len(summ["scenarios"]) == 7
    assert len(summ["restaurants"]) == 6
    first = SC.summary_cached(net["path"])
    assert SC.summary_cached(net["path"])["scenarios"][0]["guests"] == first["scenarios"][0]["guests"]
    assert all(c["example"] and c["example"]["timeline"] for c in summ["scenarios"])
    assert all(c.get("result") for c in summ["scenarios"])


def test_price_levels_and_restaurant_rows(net, found):
    SC = found["SC"]
    lv = SC.price_levels(net["d"])
    assert 0.85 < lv["Chain B (simulated)"] < 1.0 < lv["Chain F (simulated)"] < 1.2   # B cheaper, F dearer
    assert lv["Chain C (simulated)"] is None                                          # plov: not comparable
    rows = {r["restaurant"]: r for r in SC.restaurants(net["d"])}
    assert len(rows) == 6 and rows["Demo Burger (simulated)"]["orders"] > rows["Chain B (simulated)"]["orders"]
    assert rows["Chain F (simulated)"]["type"] == "fast food" and rows["Chain D (simulated)"]["type"] == "plov house"


def test_no_price_offer_to_guests_who_moved_to_the_dearer_chain(net, found):
    """Who left for Chain F (dearer on every item) did not leave over price: never a price cut, at any step.

    Only for guests the network can link (an own-channel phone at home): one who orders here only via aggregators
    looks silent, and gets "it's back" first and a code only second, as any silent regular."""
    from refill.delever import outreach as O

    w, t = net["w"], found["t"]
    to_f = {v[1] for v in w.visits["F"]}
    switch = t[t["role"].eq("planted") & t["scenario"].isin([1, 12, 16]) & t["pid"].isin(to_f) & t["linkable"]]
    assert len(switch) > 30
    refs = set(switch["guest_ref"])
    hit = 0
    for sc, df in found["rows"].items():
        if not len(df) or "guest_ref" not in df:
            continue
        for r in df[df["guest_ref"].isin(refs)].to_dict("records"):
            hit += 1
            levels = [r["offer"].get("level") or 0] + [x.get("level") or 0 for x in r["offer"].get("ladder") or []]
            assert max(levels) == 0, (sc, r["offer"])
    assert hit >= 0.6 * len(switch)
    p = found["SC"].plan(budget=2_000_000, goal="scenarios", d=net["d"], save=True, respect_cap=False)
    a = [x for x in O.load_plan(p["plan_id"])["assignments"] if x["guest_ref"] in refs]
    assert a and all((x.get("level") or 0) == 0 for x in a)


def test_app_api_on_the_network(net, found, monkeypatch):
    """The manager's app API (/api/app/*): home numbers, plan -> approve (dry run), the 7-day cap, the chat stream."""
    import json as _json

    from fastapi.testclient import TestClient

    from refill.agent import chat as CH
    from refill.agent.harness import AgentUnavailable
    from refill.delever import patterns as P
    from refill.delever import sync
    from refill.web.app import app

    monkeypatch.setattr(sync, "db_path", lambda: net["path"])
    monkeypatch.setattr(P, "db_path", lambda: net["path"])
    monkeypatch.setenv("REFILL_SOURCE", "delever")
    c = TestClient(app)

    me = c.get("/api/app/me").json()
    assert me["simulated"] and me["network"] and me["dry_run"] and not me["delever_connected"]
    sc = c.get("/api/app/scenarios").json()
    cards = {x["id"]: x for x in sc["scenarios"]}
    assert set(cards) == {1, 2, 3, 12, 14, 16, 21} and set(sc["i18n"]["title"]) == {"uz", "ru", "en"}
    assert cards[2]["home"]["guests"] == 0                       # taste match belongs to another restaurant
    assert cards[3]["home"]["guests"] <= cards[3]["guests"]
    t = c.get("/api/app/today?lang=uz").json()
    assert 1 <= len(t["actions"]) <= 3 and all(a["scenario"] not in (2, 21) for a in t["actions"])
    stake = next(k["value"] for k in t["kpis"] if k["id"] == "at_stake")
    assert stake == sum(v["home"]["money_30d"] for k, v in cards.items() if k not in (2, 21))
    g = c.get("/api/app/scenarios/1/guests?limit=3").json()
    assert len(g["rows"]) <= 3 and all(r["guest_ref"].startswith(("dlv_", "net_")) for r in g["rows"])
    assert "+998" not in _json.dumps(g)

    s = c.post("/api/app/settings", json={"budget_month_uzs": 5_000_000, "max_discount": 0.9}).json()
    assert s["budget_month_uzs"] == 5_000_000 and s["max_discount"] == 0.5 and s["send_window"] == [9, 18]
    p = c.post("/api/app/campaigns/plan", json={"budget_uzs": 2_000_000, "scenarios": [1, 16]}).json()
    assert p["status"] == "draft" and set(p["scenarios"]) <= {1, 16} and p["treated"] > 0
    assert all(o["scenario"] in (1, 16) for o in p["offers"])
    again = c.post("/api/app/campaigns/plan", json={"budget_uzs": 2_000_000, "scenarios": [1, 16]}).json()
    assert again["frequency_capped"] == p["frequency_capped"]   # a draft contacts nobody
    ok = c.post(f"/api/app/campaigns/{p['plan_id']}/approve").json()
    assert ok["status"] == "approved" and ok["dry_run"]
    after = c.post("/api/app/campaigns/plan", json={"budget_uzs": 2_000_000, "scenarios": [1, 16]}).json()
    assert after.get("error") or after["frequency_capped"] >= p["frequency_capped"] + p["treated"] - 5
    lst = c.get("/api/app/campaigns").json()["campaigns"]
    assert any(x["plan_id"] == p["plan_id"] and x["status"] == "approved" for x in lst)
    assert c.get("/api/app/campaigns/bad..id").json().get("error")      # plan ids are checked

    assert c.post("/api/app/pilot-request", json={"restaurant": "Test", "phone": "1"}).json()["ok"] is False

    def no_ai():
        raise AgentUnavailable("no key in tests")

    monkeypatch.setattr(CH, "Agent", no_ai)
    with c.stream("POST", "/api/app/chat", json={"message": "salom", "lang": "uz"}) as r:
        evs = [_json.loads(x[6:]) for x in r.iter_lines() if x.startswith("data: ")]
    assert [e["type"] for e in evs][0] == "status" and evs[-1]["type"] == "done"
    ans = next(e for e in evs if e["type"] == "answer")
    assert ans["used_ai"] is False and ans["text"]
