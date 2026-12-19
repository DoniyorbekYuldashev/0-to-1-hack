"""Contract v1.2: simulate.now is the clock of one dry-run request (lets Refill run a simulated campaign at night)."""

from conftest import at


def test_simulated_clock_sends_dry_run_at_night(channel, clock, request_):
    clock.now = at("23:30")  # real clock: quiet hours
    req = request_(send_at="2026-12-19T11:00:00+05:00",
                   simulate={"now": "2026-12-19T11:00:00+05:00"})
    result = channel.send(req)
    assert result["status"] == "sent"
    assert result["events"][0]["at"].startswith("2026-12-19T11:00")


def test_simulated_clock_still_applies_quiet_hours(channel, clock, request_):
    clock.now = at("12:00")
    req = request_(send_at="2026-12-19T19:00:00+05:00", simulate={"now": "2026-12-19T19:00:00+05:00"})
    assert channel.send(req)["reason"] == "quiet_hours"


def test_simulated_clock_is_ignored_for_live_sends(live, clock, request_):
    clock.now = at("23:30")
    req = request_(dry_run=False, send_at="2026-12-19T11:00:00+05:00",
                   simulate={"now": "2026-12-19T11:00:00+05:00"})
    result = live.send(req)
    assert result["status"] == "queued"  # real clock decides: waits for 09:00, nothing sent now
    assert live.stub.sent == []


def test_check_uses_now_from_body(make_channel, clock):
    from fastapi.testclient import TestClient

    from outreach_sms.api import create_app

    clock.now = at("12:00")
    client = TestClient(create_app(make_channel()))
    body = {"request_id": "r9", "restaurant_id": "rest", "guest_ref": "g-9", "channel": "sms", "variant": "A",
            "language": "uz_latn", "message": "Salom", "send_at": "2026-12-19T11:00:00+05:00",
            "offer": {"promo_code": "QYT-1", "discount_pct": 10, "valid_to": "2026-12-20T18:00:00+05:00"},
            "consent": {"sms": True}, "dry_run": True}
    assert client.post("/check", json=body).json()["allowed"] is True
    later = client.post("/check", json={**body, "now": "2026-12-26T12:00:00+05:00"}).json()
    assert later == {"allowed": False, "reason": "offer_expired"}
