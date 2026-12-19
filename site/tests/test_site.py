import json
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from qayt_site import demo_data
from qayt_site.app import create_app, validate_pilot
from qayt_site.config import ROOT, Settings
from qayt_site.proxy import rewrite_demo_config, rewrite_html, route
from qayt_site.ratelimit import Limiter, Slots
from qayt_site.store import Store

BROWSER = {"user-agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/140 Safari/537.36"}
DEMO_HTML = '<html><body><a href="/">x</a><a href="http://localhost:8702/demo">d</a></body></html>'


def upstream(call_dry_run=True):
    """Fake Qayt + call + SMS services behind the gateway."""
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.host, req.url.port, req.url.path))
        path = req.url.path
        if path == "/health":
            dry = call_dry_run if req.url.port == 8702 else True
            return httpx.Response(200, json={"dry_run": dry, "telephony": "none", "stt": [], "tts": ["edge"]})
        if path == "/api/health":
            return httpx.Response(200, json={"ok": True})
        if path == "/api/winback/report":
            return httpx.Response(200, json={"run_id": "wb-1", "funnel": {"lapsed": 10}, "live": []})
        if path in ("/", "/winback", "/demo"):
            return httpx.Response(200, text=DEMO_HTML, headers={"content-type": "text/html; charset=utf-8"})
        if path == "/demo/config":
            return httpx.Response(200, json={"samples": {"uz": {"x": 1}, "interview": {"purpose": "interview"}},
                                             "restaurant_names": {"uz": "A", "interview": "Lazzat"}, "stt": []})
        return httpx.Response(404, json={"detail": "not found"})

    return handler, seen


@pytest.fixture
def make(tmp_path):
    def _make(call_dry_run=True, **kw):
        s = Settings(db_path=str(tmp_path / "site.sqlite3"), winback_db=str(tmp_path / "none.sqlite3"),
                     secret="test-secret", **kw)
        app = create_app(s)
        handler, seen = upstream(call_dry_run)
        app.state.upstreams.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = TestClient(app, headers=BROWSER)
        client.seen = seen
        return client
    return _make


# ---------------------------------------------------------------- gateway allow-list

@pytest.mark.parametrize("path", ["/internal/resolve_contact", "/internal/outreach_result", "/mcp", "/mcp/",
                                  "/docs", "/openapi.json", "/send", "/events", "/opt_out", "/status/x",
                                  "/calls/x/transcript", "/demo/static/../api.py", "/api/../internal/x"])
def test_route_blocks_everything_off_the_list(path):
    assert route(path) is None


def test_route_allows_read_only_pages():
    assert route("/dashboard").path == "/"
    assert route("/winback").upstream == "qayt"
    assert route("/api/winback/report").ttl > 0
    assert route("/demo").upstream == "call"
    assert route("/proof").path == "/proof"
    assert route("/proof/chart.svg").upstream == "qayt"
    assert route("/demo/static/demo.js").upstream == "call"


def test_gateway_is_read_only(make):
    c = make()
    for path in ("/api/winback/run", "/api/winback/fix", "/api/approvals/a1/approve", "/api/tools/plan_campaign"):
        r = c.post(path, json={})
        assert r.status_code == 405, path
    assert c.get("/internal/resolve_contact").status_code == 404
    assert c.post("/internal/outreach_result", json={}).status_code in (404, 405)
    assert c.get("/mcp").status_code == 404
    assert not [s for s in c.seen if s[0] != "GET"]  # nothing but GET ever reached a service


def test_gateway_proxies_report_and_rewrites_pages(make):
    c = make()
    assert c.get("/api/winback/report").json()["run_id"] == "wb-1"
    html = c.get("/winback").text
    assert "/assets/embed.js" in html and 'href="/dashboard"' in html and "localhost:8702" not in html
    cfg = c.get("/demo/config").json()
    assert list(cfg["samples"]) == ["interview"] and cfg["restaurant_names"] == {"interview": "Lazzat"}
    assert c.get("/").headers["x-frame-options"] == "SAMEORIGIN"


def test_rewrite_helpers():
    assert rewrite_html("<p>x</p>", "/").endswith('<script src="/assets/embed.js" defer></script>')
    body = json.dumps({"samples": {"uz": {}}}).encode()
    assert json.loads(rewrite_demo_config(body, ["interview"]))["samples"] == {"uz": {}}  # nothing allowed: keep


def test_status_reports_dry_run(make):
    st = make().get("/p/status").json()
    assert st["services"]["call"]["dry_run"] is True and st["demo_ready"] is True
    st = make(call_dry_run=False).get("/p/status").json()
    assert st["demo_ready"] is False


# ---------------------------------------------------------------- voice demo WebSocket

def test_ws_refuses_without_demo_code(make):
    c = make(demo_code="pitch2026")
    with c.websocket_connect("/demo/ws") as ws:
        msg = json.loads(ws.receive_text())
    assert msg["type"] == "check" and msg["result"]["status"] == "blocked"
    assert "code" in msg["result"]["reason"]
    assert c.get("/demo", follow_redirects=False).status_code == 303


def test_ws_refuses_when_call_service_is_live(make):
    c = make(call_dry_run=False)
    with c.websocket_connect("/demo/ws") as ws:
        msg = json.loads(ws.receive_text())
    assert msg["result"]["status"] == "blocked" and "dry-run" in msg["result"]["reason"]


def test_unlock_sets_cookie(make):
    c = make(demo_code="pitch2026")
    assert c.post("/p/unlock", json={"code": "wrong"}).status_code == 403
    r = c.post("/p/unlock", json={"code": "pitch2026"})
    assert r.status_code == 200 and "qdemo" in r.cookies
    assert c.get("/p/status").json()["demo_unlocked"] is True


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


# ---------------------------------------------------------------- SMS step data

def test_segments():
    assert demo_data.segments("Salom! Lazzat sizni sog'indi.") == (1, "GSM-7")
    assert demo_data.segments("Салом! " * 11) == (2, "UCS-2")
    assert demo_data.segments("a" * 161) == (2, "GSM-7")


def test_scrub_phones_keeps_codes_and_dates():
    text = "kod: QYT-4CS635. 25.12 gacha, tel +998 00 123 45 67"
    out = demo_data.scrub_phones(text)
    assert "QYT-4CS635. 25.12" in out and "123 45 67" not in out


def test_sms_samples_from_winback_store(tmp_path):
    db = tmp_path / "winback.sqlite3"
    con = sqlite3.connect(db)
    con.executescript("CREATE TABLE runs (run_id TEXT, created_at TEXT, campaign_id TEXT, params TEXT, summary TEXT);"
                      "CREATE TABLE guests (run_id TEXT, guest_ref TEXT, data TEXT);")
    summary = {"restaurant": "Lazzat", "as_of": "2026-12-19", "params": {"window_days": 7}, "simulated": True,
               "dry_run": True, "wave1": {"discounts": {"10": 2}}}
    con.execute("INSERT INTO runs VALUES ('r1', '2026-12-19T10:00', 'r1', '{}', ?)", (json.dumps(summary),))
    for i, (lang, arm) in enumerate([("uz_latn", "sms"), ("ru", "sms"), ("uz_cyrl", "control")]):
        row = {"guest_ref": f"g_{i}", "segment": "fading", "language": lang, "arm1": arm, "discount_pct": 10,
               "promo_code": f"QYT-AAAA{i}" if arm == "sms" else None, "fav_dish": "Osh", "sms_cost": 175,
               "sms_status": "sent", "sms_dry_run": True}
        con.execute("INSERT INTO guests VALUES ('r1', ?, ?)", (row["guest_ref"], json.dumps(row)))
    con.commit()
    con.close()
    out = demo_data.sms_samples(str(db), str(ROOT / "qayt" / "qayt" / "outreach" / "messages.py"))
    assert out["sms_count"] == 2 and out["control_count"] == 1
    texts = {s["language"]: s["text"] for s in out["samples"]}
    assert "QYT-AAAA0" in texts["uz_latn"] and "25.12" in texts["uz_latn"] and "Lazzat" in texts["ru"]
    assert all(s["dry_run"] for s in out["samples"])
    assert demo_data.sms_samples(str(tmp_path / "missing.sqlite3"))["available"] is False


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
