"""Real-data pipeline on the fake Delever: strict read-only guard, no personal data at rest, patterns, offers."""
import asyncio
import os

import pytest

from refill.delever import guard

# every write/delete tool the real mcp.delever.uz exposes (names only, from its tool list)
REAL_WRITE_TOOLS = [
    "activate_product", "deactivate_product", "create_kiosk", "delete_kiosk", "delete_kiosks", "update_bot_settings",
    "update_branch", "update_branch_delivery_time", "update_branch_working_time", "update_category",
    "update_crm_menu", "update_delivery_zone", "update_kiosk", "update_kiosk_password", "update_kiosks",
    "update_kiosks_status", "update_menu_product", "update_min_order", "update_product", "update_product_price",
    "update_shipper_user_password", "update_tg_bot", "update_website_settings", "upsert_menu_products",
]
SENSITIVE_READS = ["get_tg_bot", "get_bot_settings", "get_kiosk", "get_kiosks", "get_website_settings",
                   "search_shipper_users", "search_clients", "get_client"]


@pytest.mark.parametrize("name", REAL_WRITE_TOOLS + SENSITIVE_READS + ["frobnicate", "delete_order"])
def test_guard_refuses_everything_off_the_allowlist(name):
    with pytest.raises(PermissionError):
        guard.check(name)
    assert guard.kind(name) == "refused"


def test_allowlist_is_reads_only():
    for name in guard.READ_ALLOW:
        assert name.startswith(("get_", "search_")), name
        assert name not in REAL_WRITE_TOOLS and name not in guard.NEVER_READ
        guard.check(name)


def test_reader_refuses_before_any_network_call():
    from refill.delever.client import Reader

    class Spy:
        calls = []

        async def call_tool(self, name, args):
            self.calls.append(name)

    spy = Spy()
    with pytest.raises(PermissionError):
        asyncio.run(Reader(spy).call("update_product_price", {"price": 1}))
    assert spy.calls == []


def test_old_adapter_and_approval_cannot_write(monkeypatch):
    from refill.adapters import delever_mcp as d
    from refill.agent import approval

    monkeypatch.setattr(d, "_known_tools", lambda: [])
    with pytest.raises(PermissionError):
        d.call_tool_sync("update_product_price", {"price": 1}, allow_write=True)
    with pytest.raises(PermissionError):
        d.call_tool_sync("activate_product", {}, allow_write=True)
    with pytest.raises(PermissionError):
        approval._execute("delever_write", {"tool": "update_branch", "arguments": {}}, "owner")


@pytest.fixture(scope="module")
def synced(tmp_path_factory):
    from refill.delever import patterns as P
    from refill.delever import sync

    path = tmp_path_factory.mktemp("dlv") / "refill_delever.duckdb"
    out = asyncio.run(sync.sync(days=35, fixture=True, path=path))
    d = P.load(path)
    return out, d, path


def test_sync_reads_everything_and_stores_no_personal_data(synced):
    out, d, path = synced
    assert out["orders"] > 3000 and out["calls"] > 50
    from refill import db

    con = db.connect(path)
    tables = [r[0] for r in con.execute("SHOW TABLES").fetchall()]
    assert {"dlv_orders", "dlv_items", "orders", "guests"} <= set(tables)
    for t in tables:
        df = con.execute(f"SELECT * FROM {t}").df()
        for c in df.columns:
            if df[c].dtype == object:
                text = " ".join(map(str, df[c].dropna().unique()[:5000]))
                for bad in ("+998", "Guest ", "Fake street", "Количество персон"):
                    assert bad not in text, f"{t}.{c} contains personal data ({bad})"
    assert d["orders"]["guest_ref"].dropna().str.startswith("dlv_").all()
    assert d["orders"]["guest_pseudo"].any()  # the shared aggregator account is flagged, not treated as a guest


def test_patterns_find_the_planted_structure(synced):
    from refill.delever import patterns as P

    _, d, _ = synced
    r = P.patterns(d)
    ids = {p["id"] for p in r["patterns"]}
    assert {"channel_mix", "quiet_hours", "drifting", "discounts", "promo_spike", "stop_list"} <= ids
    w = P.quiet_windows(d)
    assert any(x["start"] >= 14 and x["end"] <= 19 for x in w)  # the planted mid-afternoon dip
    assert r["guests"] == len(P.guest_profiles(d))


def test_offers_respect_budget_controls_and_stop_list(synced):
    from refill.delever import offers as O
    from refill.delever import patterns as P

    _, d, _ = synced
    budget = 300_000
    p = O.plan(budget, "best", d=d, save=False)
    f = p["forecast"]
    assert 0 <= f["chance_pays_off"] <= 1
    assert f["spend_expected"] <= budget * 1.25  # Monte Carlo spend around the planned (<= budget) amount
    assert sum(x["exp_spend"] for x in p["by_offer"]) <= budget
    assert p["local_control"] > 0 and p["treated"] > 0
    assert p["vs_send_everyone_15pct"]["net_expected"] < f["net_expected"]
    bm = p["base_model"]
    assert bm["kind"] == "logistic" and 0.5 < bm["auc"] <= 1
    c = O._candidates(d, O.assumptions(d), "best")
    held = set(P.guest_profiles(d).loc[lambda g: g["guest_ref"].map(lambda r: O._hash01(r + ":global") < 0.05), "guest_ref"])
    assert held and not (held & set(c["guest_ref"]))  # the 5% global holdout is never offered anything
    stop = set(zip(d["stoplist"]["branch_id"], d["stoplist"]["name"]))
    assert not any((r.home_branch, r.product) in stop for r in c.itertuples())
    full = c[c["full_price"]]
    assert (full["level"] == 0).mean() > 0.7  # full-price regulars mostly get reminders, not discounts


def test_agent_tools_registered(synced, monkeypatch):
    from refill.tools import registry

    registry.ensure_loaded()
    for name in ("delever_status", "delever_schema", "delever_patterns", "delever_segments",
                 "delever_quiet_windows", "delever_plan_offers", "delever_explain_guest"):
        assert name in registry.TOOLS and registry.TOOLS[name].kind == "read"
    s = registry.call("delever_schema")
    assert "get_branch_orders_with_products" in s["tools"]
    assert "client_phone_number" in s["tools"]["search_orders"]["pii_dropped"]


def test_explain_guest(synced):
    from refill.delever import offers as O

    _, d, _ = synced
    p = O.plan(500_000, "best", d=d, save=False)
    ref = p["top_offers"][0]["guest_ref"]
    e = O.explain_guest(ref, d)
    assert e["offer"]["guest_ref"] == ref and 0 < e["p0_next_7d"] < 1
    assert os.environ["REFILL_VAR_DIR"]  # tests never touch the real var/


# ---------------------------------------------------------------- routines: habits that went quiet

def test_routines_find_the_planted_dropped_habits(synced):
    from refill.delever import routines as R

    _, d, _ = synced
    s = R.summary(d)
    occ = {t["label"]: t["guests"] for t in s["kinds"]["occasion"]["top"]}
    assert occ.get("weekday lunch", 0) >= 40          # 60 planted lunch droppers
    assert s["kinds"]["channel"]["guests"] >= 30       # 45 planted bot -> aggregator movers
    assert s["kinds"]["dish"]["guests"] >= 30          # 45 planted dish droppers
    r = R.routines(d)
    gap = r[r["status"] == "gap"]
    g = d["guests"].set_index("guest_ref")
    assert (gap["guest_ref"].map(g["last"]) > gap["last"]).all()   # a gap means they still order elsewhere
    assert not s["network_mode"]
    ids = {p["id"] for p in __import__("refill.delever.patterns", fromlist=["x"]).patterns(d)["patterns"]}
    assert {"routine_occasion", "routine_dish", "routine_channel"} <= ids


def test_network_mode_treats_each_restaurant_as_a_habit(synced):
    from refill.delever import routines as R

    _, d, _ = synced
    o = d["orders"].copy()
    names = {b: f"R{i}" for i, b in enumerate(sorted(o["branch_id"].unique()))}
    o["restaurant"] = o["branch_id"].map(names)
    d2 = {k: v for k, v in d.items() if k not in ("guests", "routines")} | {"orders": o}
    r = R.routines(d2)
    assert "restaurant" in set(r["kind"]) and R.summary(d2)["network_mode"]


def test_routine_offers_target_the_dropped_habit(synced):
    from refill.delever import offers as O

    _, d, _ = synced
    p = O.plan(2_000_000, "routine", d=d, save=False)
    assert p["treated"] > 0 and {x["goal"] for x in p["top_offers"]} == {"routine"}
    assert all(0 <= x["p0"] < 0.5 for x in p["top_offers"])       # chance the habit comes back by itself
    for x in p["top_offers"]:
        if x["routine_kind"] == "dish":
            assert x["product"] == x["routine_label"]
        if x["routine_kind"] == "occasion" and x["level"]:
            assert x["valid_hours"]


def test_codes_messages_and_send_times():
    from datetime import datetime

    from refill.delever import outreach as OUT

    c = {OUT.code_for("dlv_x", f"dlv_{i}") for i in range(2000)}
    assert len(c) == 2000 and all(len(x) == 8 and x.startswith("RF") and set(x[2:]) <= set(OUT.ALPHABET) for x in c)
    assert OUT.code_for("p", "g") == OUT.code_for("p", "g")
    fri_evening = datetime(2026, 12, 18, 19, 30)
    lunch = {"routine_kind": "occasion", "routine_place": "weekday_lunch", "goal": "routine", "level": 0.15,
             "product": "Lavash", "reach": "telegram"}
    t = OUT.send_at(lunch, fri_evening)
    assert t.weekday() < 5 and t.hour == 10 and t > fri_evening        # next weekday 10:00, before lunch
    assert 9 <= OUT.send_at({"fav_hour": 23}, fri_evening).hour < 18    # never outside 09:00-18:00
    assert 9 <= OUT.send_at({"fav_hour": 3}, fri_evening).hour < 18
    m = OUT.message(lunch, "Demo Burger (fixture)", "RFABCDEF", "25.12")
    assert "RFABCDEF" in m["uz"] and "RFABCDEF" in m["ru"] and "-15%" in m["uz"] and "/stop" in m["uz"]
    assert "fixture" not in m["uz"]
    r = OUT.message({"goal": "winback", "level": 0, "product": "Lavash"}, "X", None, "25.12")
    assert "Promokod" not in r["uz"] and "STOP" in r["uz"]


def test_send_list_and_measurement(synced):
    import pandas as pd

    from refill.delever import offers as O
    from refill.delever import outreach as OUT

    _, d, _ = synced
    p = O.plan(2_000_000, "best", d=d, save=True)
    rows = OUT.send_list(p["plan_id"])
    assert len(rows) == p["treated"]
    plan = OUT.load_plan(p["plan_id"])
    control = {a["guest_ref"] for a in plan["assignments"] if a["control"]}
    assert control and not control & {r["guest_ref"] for r in rows}
    csv_text = OUT.send_list_csv(p["plan_id"])
    assert csv_text.splitlines()[0].startswith("guest_ref,reach,send_at,code")
    assert "+998" not in csv_text and "Guest " not in csv_text
    assert all(r["code"] for r in rows if r["level"]) and not any(r["code"] for r in rows if not r["level"])
    assert OUT.measure(p["plan_id"], d)["status"] == "waiting"
    # pretend the offers went out: in the week after, every 2nd treated guest orders, every 4th control guest
    start = pd.Timestamp(plan["created_at"])
    treated = [r["guest_ref"] for r in rows][::2]
    ctrl = sorted(control)[::4]
    new = pd.DataFrame([{"order_id": f"after_{i}", "guest_ref": g, "created_at": start + pd.Timedelta(days=2),
                         "status": "finished", "total_uzs": 50000.0, "subtotal_uzs": 50000.0, "discount_uzs": 0.0,
                         "guest_pseudo": False, "channel": "own"} for i, g in enumerate(treated + ctrl)])
    d2 = {k: v for k, v in d.items() if k not in ("guests", "routines")}
    d2["orders"] = pd.concat([d["orders"], new], ignore_index=True)
    d2["asof"] = start + pd.Timedelta(days=8)
    m = OUT.measure(p["plan_id"], d2)
    assert m["status"] == "measured" and m["ordered_treated"] > m["ordered_control"] and m["extra_orders"] > 0
    with pytest.raises(ValueError):
        OUT.load_plan("../secrets")


def test_routine_tools_registered(synced):
    from refill.tools import registry

    registry.ensure_loaded()
    for name in ("delever_routines", "delever_guest_routines", "delever_send_list", "delever_measure"):
        assert name in registry.TOOLS and registry.TOOLS[name].kind == "read"
