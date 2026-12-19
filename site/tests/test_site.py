import json
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from refill_site import demo_data
from refill_site.app import create_app, validate_pilot
from refill_site.config import Settings
from refill_site.proxy import rewrite_html, route
from refill_site.ratelimit import Limiter, Slots
from refill_site.store import Store

BROWSER = {"user-agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/140 Safari/537.36"}
PAGE_HTML = '<html><body><a href="/">x</a></body></html>'


def upstream():
    """Fake Refill dashboard + SMS service behind the gateway."""
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.host, req.url.port, req.url.path))
        path = req.url.path
        if path == "/health":
            return httpx.Response(200, json={"dry_run": True})
        if path == "/api/health":
            return httpx.Response(200, json={"ok": True})
        if path == "/api/winback/report":
            return httpx.Response(200, json={"run_id": "wb-1", "funnel": {"lapsed": 10}})
        if path == "/api/quiet":
            return httpx.Response(200, json={"plan": {"plan_id": "q_1"}, "results": None})
        if path in ("/", "/winback", "/quiet", "/proof"):
            return httpx.Response(200, text=PAGE_HTML, headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(404, json={"detail": "not found"})

    return handler, seen


@pytest.fixture
def make(tmp_path):
    def _make(**kw):
        kw.setdefault("campaigns_db", str(tmp_path / "none.sqlite3"))
        s = Settings(db_path=str(tmp_path / "site.sqlite3"), secret="test-secret", **kw)
        app = create_app(s)
        handler, seen = upstream()
        app.state.upstreams.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = TestClient(app, headers=BROWSER)
        client.seen = seen
        return client
    return _make


# ---------------------------------------------------------------- gateway allow-list

@pytest.mark.parametrize("path", ["/internal/resolve_contact", "/internal/outreach_result", "/mcp", "/mcp/",
                                  "/docs", "/openapi.json", "/send", "/events", "/opt_out", "/status/x",
                                  "/calls/x/transcript", "/demo", "/demo/ws", "/demo/static/demo.js",
                                  "/api/../internal/x"])
def test_route_blocks_everything_off_the_list(path):
    assert route(path) is None


def test_route_allows_read_only_pages():
    assert route("/dashboard").path == "/"
    assert route("/winback").upstream == "refill"
    assert route("/quiet").path == "/quiet" and route("/quiet").page == "/quiet"
    assert route("/api/quiet").ttl > 0
    assert route("/api/winback/report").ttl > 0
    assert route("/proof").path == "/proof"
    assert route("/proof/chart.svg").upstream == "refill"


def test_gateway_is_read_only(make):
    c = make()
    for path in ("/api/winback/run", "/api/quiet/run", "/api/approvals/a1/approve", "/api/tools/plan_campaign"):
        r = c.post(path, json={})
        assert r.status_code == 405, path
    assert c.get("/internal/resolve_contact").status_code == 404
    assert c.post("/internal/outreach_result", json={}).status_code in (404, 405)
    assert c.get("/mcp").status_code == 404
    assert c.get("/demo").status_code == 404
    assert not [s for s in c.seen if s[0] != "GET"]  # nothing but GET ever reached a service


def test_gateway_proxies_pages_and_api(make):
    c = make()
    assert c.get("/api/winback/report").json()["run_id"] == "wb-1"
    assert c.get("/api/quiet").json()["plan"]["plan_id"] == "q_1"
    for page in ("/winback", "/quiet", "/proof"):
        html = c.get(page).text
        assert "/assets/embed.js" in html and 'href="/dashboard"' in html, page
    assert c.get("/").headers["x-frame-options"] == "SAMEORIGIN"


def test_rewrite_helpers():
    assert rewrite_html("<p>x</p>", "/").endswith('<script src="/assets/embed.js" defer></script>')
    assert 'href="/dashboard"' in rewrite_html('<a href="/">d</a></body>', "/quiet")


def test_status_reports_dry_run(make):
    st = make().get("/p/status").json()
    assert st["services"]["sms"]["dry_run"] is True and "call" not in st["services"]
    assert "demo_ready" not in st


def test_walkthrough_has_no_call_step(make):
    html = make().get("/").text
    assert 'id="step-5"' in html and 'id="step-6"' not in html
    assert "/demo" not in html and "qo'ng'iroq" not in html
    js = make().get("/assets/i18n.js").text
    assert "REASONS" not in js and "AI qo'ng'iroq" not in js


# ---------------------------------------------------------------- pilot requests

GOOD = {"restaurant": "Lazzat", "city": "Toshkent", "branches": "3", "contact": "@lazzat_owner", "consent": True}


def test_pilot_is_stored(make):
    c = make()
    assert c.post("/p/pilot", json=GOOD).json() == {"ok": True}
    rows = c.app.state.store.pilots()
    assert len(rows) == 1 and rows[0]["contact"] == "@lazzat_owner" and rows[0]["branches"] == 3


@pytest.mark.parametrize("change,field,code", [
    ({"contact": "+998 00 123 45 67"}, "contact", "no_phone"),
    ({"contact": "901234567"}, "contact", "no_phone"),
    ({"contact": "ab"}, "contact", "format"),
    ({"consent": False}, "consent", "required"),
    ({"consent": "true"}, "consent", "required"),
    ({"branches": "0"}, "branches", "range"),
    ({"restaurant": "Call 90 123 45 67"}, "restaurant", "no_phone"),
    ({"city": "T"}, "city", "length"),
])
def test_pilot_validation(change, field, code):
    errors, _ = validate_pilot({**GOOD, **change})
    assert errors.get(field) == code


def test_pilot_accepts_email_and_tme_link():
    assert validate_pilot({**GOOD, "contact": "Owner@Example.com"})[1]["contact"] == "owner@example.com"
    assert validate_pilot({**GOOD, "contact": "https://t.me/lazzat_owner"})[1]["contact"] == "@lazzat_owner"
    assert validate_pilot({**GOOD, "restaurant": "Lazzat 2024"})[0] == {}


def test_pilot_honeypot_and_rate_limit(make):
    c = make(pilot_per_hour=2)
    assert c.post("/p/pilot", json={**GOOD, "website": "http://spam"}).json() == {"ok": True}
    assert c.app.state.store.pilots() == []
    c.post("/p/pilot", json=GOOD)
    assert c.post("/p/pilot", json=GOOD).status_code == 429


# ---------------------------------------------------------------- admin + analytics

def test_admin_disabled_without_token(make):
    assert make().get("/admin").status_code == 404


def test_admin_login_and_counts(make):
    c = make(admin_token="adm-test-token")
    c.get("/")
    c.post("/p/pilot", json=GOOD)
    assert "password" in c.get("/admin").text  # login form
    assert c.get("/admin/pilots.csv").status_code == 401
    r = c.post("/admin/login", data={"token": "nope"}, follow_redirects=False)
    assert r.headers["location"] == "/admin?bad=1"
    c.post("/admin/login", data={"token": "adm-test-token"})
    page = c.get("/admin").text
    assert "Lazzat" in page and "pilot requests" in page
    assert "@lazzat_owner" in c.get("/admin/pilots.csv").text
    bearer = make(admin_token="adm-test-token").get("/admin/stats.json",
                                                     headers={"authorization": "Bearer adm-test-token"})
    assert bearer.status_code == 200


def test_pageviews_and_events(make):
    c = make()
    c.get("/")
    c.get("/", headers={"user-agent": "curl/8.0"})
    c.get("/dashboard")
    assert c.post("/p/event", json={"kind": "step_view", "detail": "step-3"}).json() == {"ok": True}
    assert c.post("/p/event", json={"kind": "drop_table"}).status_code == 400
    st = c.app.state.store.stats()
    assert st["views"] == 2 and st["bot_views"] == 1 and st["events"]["step_view"] == 1
    assert {p["path"] for p in st["paths"]} == {"/", "/dashboard"}
    con = sqlite3.connect(c.app.state.settings.db_path)
    assert "testclient" not in json.dumps(con.execute("SELECT * FROM pageviews").fetchall())  # no raw IPs


def test_visitor_hash_rotates_daily(tmp_path):
    st = Store(str(tmp_path / "s.sqlite3"))
    a = st.visitor("1.2.3.4", "ua", "2026-12-19")
    assert a == st.visitor("1.2.3.4", "ua", "2026-12-19") != st.visitor("1.2.3.4", "ua", "2026-12-20")
    st.visitor("1.2.3.4", "ua", "2026-12-23")
    days = {r[0] for r in st._con.execute("SELECT day FROM salts")}
    assert "2026-12-19" not in days  # old salts are deleted: old hashes cannot be recomputed


def test_public_stats_toggle(make):
    assert make().get("/stats").status_code == 404
    assert make(public_stats=True).get("/stats").json()["pilot_requests"] == 0


# ---------------------------------------------------------------- walkthrough data (campaigns store)

def test_segments():
    assert demo_data.segments("Salom! Lazzat sizni sog'indi.") == (1, "GSM-7")
    assert demo_data.segments("Салом! " * 11) == (2, "UCS-2")
    assert demo_data.segments("a" * 161) == (2, "GSM-7")


def test_scrub_phones_keeps_codes_and_dates():
    text = "kod: QYT-4CS635. 25.12 gacha, tel +998 00 123 45 67"
    out = demo_data.scrub_phones(text)
    assert "QYT-4CS635. 25.12" in out and "123 45 67" not in out


def _fake_campaigns(path):
    """A campaigns store with one quiet-hours and one win-back run (fake guests, fake +998 00 number in a text)."""
    con = sqlite3.connect(path)
    con.executescript("CREATE TABLE runs (run_id TEXT PRIMARY KEY, kind TEXT, created_at TEXT, params TEXT, summary TEXT);"
                      "CREATE TABLE run_guests (run_id TEXT, guest_ref TEXT, arm TEXT, data TEXT);")
    plan = {"day": "2026-12-20", "when": "tomorrow", "branches": [{"branch": "Chilonzor", "slot": "15:00-18:00",
            "util_before": 0.31, "util_after": 0.5, "curve": [{"hour": 15, "before": 4, "after": 6, "capacity": 13,
            "in_slot": True}]}], "expected": {"offers": 3}, "by_channel": {"push": 2, "sms": 1},
            "_assignments": "must not leak"}
    q = {"restaurant": "Lazzat", "simulated": True, "dry_run": True, "sent": 3, "plan": plan,
         "results": {"local": {"uplift_pp": 2.0, "uplift_ci95_pp": [0.5, 3.5], "_var": 1}},
         "truth": {"true_uplift_pp": 1.9, "true_inside_ci": True}}
    w = {"restaurant": "Lazzat", "simulated": True, "dry_run": True, "rates": {"all": {"treated": 2, "control": 1}}}
    con.execute("INSERT INTO runs VALUES ('q1', 'quiet_hours', '2026-12-19T10:00', '{}', ?)", (json.dumps(q),))
    con.execute("INSERT INTO runs VALUES ('w1', 'winback', '2026-12-19T10:01', '{}', ?)", (json.dumps(w),))
    for i, (ch, arm) in enumerate([("push", "treated"), ("sms", "treated"), ("telegram", "treated"), (None, "control")]):
        row = {"guest_ref": f"g_{i}", "branch": "Chilonzor", "channel": ch, "tier": "high", "sens_pp": 4.2,
               "offer": "-15% Osh", "offer_kind": "discount", "promo_code": f"QYT-AAAA{i}", "slot": "15-18",
               "message": None if arm == "control" else f"Lazzat: bugun 15-18 -15%, kod QYT-AAAA{i}. +998 00 123 45 67"}
        con.execute("INSERT INTO run_guests VALUES ('q1', ?, ?, ?)", (row["guest_ref"], arm, json.dumps(row)))
    sms = {"guest_ref": "g_9", "segment": "fading", "language": "ru", "discount_pct": 10, "promo_code": "QYT-BBBB1",
           "message": "Lazzat: -10%, kod QYT-BBBB1", "sms_cost": 175, "sms_status": "dry_run"}
    con.execute("INSERT INTO run_guests VALUES ('w1', 'g_9', 'treated', ?)", (json.dumps(sms),))
    con.execute("INSERT INTO run_guests VALUES ('w1', 'g_8', 'control', ?)", (json.dumps({"guest_ref": "g_8"}),))
    con.commit()
    con.close()


def test_offers_from_campaigns_store(tmp_path):
    db = tmp_path / "campaigns.sqlite3"
    _fake_campaigns(db)
    out = demo_data.offers(str(db))
    q, w = out["quiet"], out["winback"]
    assert out["available"] and q["available"] and w["available"]
    assert q["plan"]["branches"][0]["curve"][0]["capacity"] == 13 and "_assignments" not in q["plan"]
    assert len(q["samples"]) == 3 and {s["channel"] for s in q["samples"]} == {"push", "sms", "telegram"}
    assert all("123 45 67" not in s["text"] and "QYT-AAAA" in s["text"] for s in q["samples"])
    assert [s["segments"] for s in q["samples"] if s["channel"] == "sms"][0] >= 1
    assert "_var" not in q["results"]["local"] and q["truth"]["true_inside_ci"] is True
    assert len(w["samples"]) == 1 and w["samples"][0]["promo_code"] == "QYT-BBBB1"
    assert demo_data.offers(str(tmp_path / "missing.sqlite3"))["available"] is False


def test_offers_endpoint(make, tmp_path):
    db = tmp_path / "campaigns.sqlite3"
    _fake_campaigns(db)
    out = make(campaigns_db=str(db)).get("/p/offers").json()
    assert out["quiet"]["sent"] == 3 and out["winback"]["rates"]["all"]["treated"] == 2


# ---------------------------------------------------------------- limits

def test_limiter_and_slots():
    now = [0.0]
    lim = Limiter(clock=lambda: now[0])
    assert all(lim.allow("k", 3, 60) for _ in range(3)) and not lim.allow("k", 3, 60)
    now[0] = 61
    assert lim.allow("k", 3, 60)
    sl = Slots()
    assert sl.acquire("a", 1, 2) and not sl.acquire("a", 1, 2) and sl.acquire("b", 1, 2) and not sl.acquire("c", 1, 2)
    sl.release("a")
    assert sl.acquire("c", 1, 2)
