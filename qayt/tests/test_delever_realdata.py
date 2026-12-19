"""Real-data pipeline on the fake Delever: strict read-only guard, no personal data at rest, patterns, offers."""
import asyncio
import os

import pytest

from qayt.delever import guard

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
    from qayt.delever.client import Reader

    class Spy:
        calls = []

        async def call_tool(self, name, args):
            self.calls.append(name)

    spy = Spy()
    with pytest.raises(PermissionError):
        asyncio.run(Reader(spy).call("update_product_price", {"price": 1}))
    assert spy.calls == []


def test_old_adapter_and_approval_cannot_write(monkeypatch):
    from qayt.adapters import delever_mcp as d
    from qayt.agent import approval

    monkeypatch.setattr(d, "_known_tools", lambda: [])
    with pytest.raises(PermissionError):
        d.call_tool_sync("update_product_price", {"price": 1}, allow_write=True)
    with pytest.raises(PermissionError):
        d.call_tool_sync("activate_product", {}, allow_write=True)
    with pytest.raises(PermissionError):
        approval._execute("delever_write", {"tool": "update_branch", "arguments": {}}, "owner")


@pytest.fixture(scope="module")
def synced(tmp_path_factory):
    from qayt.delever import patterns as P
    from qayt.delever import sync

    path = tmp_path_factory.mktemp("dlv") / "qayt_delever.duckdb"
    out = asyncio.run(sync.sync(days=35, fixture=True, path=path))
    d = P.load(path)
    return out, d, path


def test_sync_reads_everything_and_stores_no_personal_data(synced):
    out, d, path = synced
    assert out["orders"] > 3000 and out["calls"] > 50
    from qayt import db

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
    from qayt.delever import patterns as P

    _, d, _ = synced
    r = P.patterns(d)
    ids = {p["id"] for p in r["patterns"]}
    assert {"channel_mix", "quiet_hours", "drifting", "discounts", "promo_spike", "stop_list"} <= ids
    w = P.quiet_windows(d)
    assert any(x["start"] >= 14 and x["end"] <= 19 for x in w)  # the planted mid-afternoon dip
    assert r["guests"] == len(P.guest_profiles(d))


def test_offers_respect_budget_controls_and_stop_list(synced):
    from qayt.delever import offers as O
    from qayt.delever import patterns as P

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
    from qayt.tools import registry

    registry.ensure_loaded()
    for name in ("delever_status", "delever_schema", "delever_patterns", "delever_segments",
                 "delever_quiet_windows", "delever_plan_offers", "delever_explain_guest"):
        assert name in registry.TOOLS and registry.TOOLS[name].kind == "read"
    s = registry.call("delever_schema")
    assert "get_branch_orders_with_products" in s["tools"]
    assert "client_phone_number" in s["tools"]["search_orders"]["pii_dropped"]


def test_explain_guest(synced):
    from qayt.delever import offers as O

    _, d, _ = synced
    p = O.plan(500_000, "best", d=d, save=False)
    ref = p["top_offers"][0]["guest_ref"]
    e = O.explain_guest(ref, d)
    assert e["offer"]["guest_ref"] == ref and 0 < e["p0_next_7d"] < 1
    assert os.environ["QAYT_VAR_DIR"]  # tests never touch the real var/
