"""check() rules, idempotency, queueing, opt-out and privacy of the call channel."""

from __future__ import annotations

import sqlite3

import pytest

from outreach_call.telephony import Dialed


def blocked(channel, request, reason):
    assert channel.check(request) == {"allowed": False, "reason": reason}


# ---------------------------------------------------------------- the five contract rules


def test_allowed_request(channel, req):
    assert channel.check(req()) == {"allowed": True, "reason": None}


def test_control_group_is_never_called(channel, req):
    blocked(channel, req(variant="control"), "control_group")
    result = channel.send(req(variant="control"))
    assert result["status"] == "blocked" and result["reason"] == "control_group"
    assert channel.transcript("r-1") == []


@pytest.mark.parametrize("consent", [{"sms": True, "call": False}, {"sms": True}, None, {"call": "yes"}])
def test_call_needs_explicit_consent(channel, req, consent):
    blocked(channel, req(consent=consent), "no_consent")


@pytest.mark.parametrize("send_at", ["2026-12-19T08:59:00+05:00", "2026-12-19T18:00:00+05:00",
                                     "2026-12-19T17:58:00+05:00", "2026-12-19T22:00:00+05:00",
                                     "2026-12-19T04:30:00+00:00"])
def test_quiet_hours_on_send_at(channel, req, send_at):
    if send_at.endswith("+00:00"):  # 04:30 UTC is 09:30 in Tashkent: allowed
        assert channel.check(req(send_at=send_at))["allowed"]
    else:
        blocked(channel, req(send_at=send_at), "quiet_hours")


def test_window_edges_leave_room_for_the_whole_call(channel, req, clock):
    # max_call_seconds=180: the last call may start at 17:57 so it ends by 18:00.
    clock.set("2026-12-19T09:00:00+05:00")
    assert channel.check(req(send_at="2026-12-19T09:00:00+05:00"))["allowed"]
    clock.set("2026-12-19T16:00:00+05:00")
    assert channel.check(req(send_at="2026-12-19T17:57:00+05:00", offer=None))["allowed"]
    blocked(channel, req(send_at="2026-12-19T17:57:01+05:00", offer=None), "quiet_hours")


def test_actual_send_time_is_checked_too(make_channel, req, clock):
    # send_at was fine, but we are already past the window: drop policy blocks.
    channel = make_channel(late_policy="drop")
    clock.set("2026-12-19T18:20:00+05:00")
    blocked(channel, req(offer=None), "quiet_hours")


def test_late_call_is_deferred_to_next_morning(channel, req, clock):
    clock.set("2026-12-19T18:20:00+05:00")
    result = channel.send(req(offer=None))
    assert result["status"] == "queued"
    assert "2026-12-20T09:00:00+05:00" in result["events"][-1]["detail"]
    clock.set("2026-12-20T09:00:30+05:00")
    assert channel.run_due()[0]["status"] in ("completed", "no_answer")


def test_offer_that_expires_before_the_call_is_not_pitched(channel, req, clock):
    clock.set("2026-12-19T18:20:00+05:00")  # deferred to tomorrow 09:00, offer ended today 17:00
    blocked(channel, req(), "offer_expired")


def test_frequency_cap_one_call_per_guest_per_week_per_restaurant(channel, req, clock):
    first = channel.send(req(simulate={"persona": "not_interested"}))
    assert first["status"] == "completed"
    blocked(channel, req(request_id="r-2"), "frequency_cap")
    assert channel.check(req(request_id="r-3", restaurant_id="other-restaurant"))["allowed"]
    clock.set("2026-12-26T14:31:00+05:00")  # 7 days later
    assert channel.check(req(request_id="r-4", offer=None, send_at="2026-12-26T14:31:00+05:00"))["allowed"]


def test_unanswered_call_also_counts_for_the_cap(channel, req):
    assert channel.send(req(simulate={"persona": "no_answer"}))["status"] == "no_answer"
    blocked(channel, req(request_id="r-2"), "frequency_cap")


def test_frequency_cap_is_configurable(make_channel, req):
    channel = make_channel(frequency_cap=2)
    channel.send(req(simulate={"persona": "callback"}))
    assert channel.check(req(request_id="r-2"))["allowed"]


def test_dry_runs_never_block_real_calls(make_channel, req):
    channel = make_channel(dry_run=False)
    channel.send(req(simulate={"persona": "opt_out"}))  # dry run: simulated guest opts out
    blocked(channel, req(request_id="r-2"), "opted_out")  # further dry runs are blocked...
    assert channel.check(req(request_id="r-3", dry_run=False))["allowed"]  # ...a real call is not


def test_opt_out_is_honored_forever(channel, req, clock):
    result = channel.send(req(simulate={"persona": "opt_out"}))
    assert result["outcome"] == "opt_out"
    clock.set("2027-03-01T12:00:00+05:00")  # long after the frequency cap window
    blocked(channel, req(request_id="r-9", offer=None, send_at="2027-03-01T12:00:00+05:00"), "opted_out")


def test_opt_out_event_blocks_live_calls_and_cancels_queued(make_channel, req):
    channel = make_channel(dry_run=False)
    queued = channel.send(req(request_id="later", dry_run=False, send_at="2026-12-19T16:00:00+05:00", offer=None))
    assert queued["status"] == "queued"
    assert channel.handle_event({"event": "opt_out", "guest_ref": "g-1", "restaurant_id": "demo-restaurant"}) == {
        "ok": True, "cancelled": 1}
    assert channel.status("later")["reason"] == "opted_out"
    blocked(channel, req(request_id="r-2", dry_run=False), "opted_out")


@pytest.mark.parametrize("change", [
    {"guest_ref": "+998 00 123 45 67"},
    {"guest_ref": ""},
    {"channel": "sms"},
    {"language": "en"},
    {"send_at": "tomorrow"},
    {"offer": "15%"},
])
def test_invalid_requests(channel, req, change):
    blocked(channel, req(**change), "invalid_request")


# ---------------------------------------------------------------- send(), idempotency, queue


def test_send_is_idempotent_by_request_id(channel, req):
    first = channel.send(req(simulate={"persona": "interested"}))
    events = len(first["events"])
    second = channel.send(req(simulate={"persona": "opt_out"}))
    assert second == first and len(second["events"]) == events
    assert second["outcome"] == "interested"


def test_blocked_request_can_be_sent_again_once_allowed(channel, req, clock):
    clock.set("2026-12-19T07:00:00+05:00")
    assert channel.send(req(send_at="2026-12-19T07:00:00+05:00"))["reason"] == "quiet_hours"
    clock.set("2026-12-19T14:30:00+05:00")
    assert channel.send(req())["status"] == "completed"


def test_future_send_at_is_queued_and_placed_on_time(channel, req, clock):
    result = channel.send(req(send_at="2026-12-19T16:00:00+05:00", simulate={"persona": "interested"}))
    assert result["status"] == "queued"
    assert channel.run_due() == []
    clock.set("2026-12-19T16:00:05+05:00")
    done = channel.run_due()
    assert done[0]["status"] == "completed" and done[0]["outcome"] == "interested"


def test_dry_run_result_shape(channel, req):
    result = channel.send(req(simulate={"persona": "objection_then_yes"}))
    assert set(result) == {"request_id", "channel", "status", "reason", "cost_uzs", "provider_ref", "outcome",
                           "events", "dry_run", "purpose"}  # purpose: contract v1.2
    assert result["channel"] == "call" and result["dry_run"] is True
    assert result["status"] == "completed" and result["outcome"] == "interested"
    assert result["cost_uzs"] > 0
    assert [e["status"] for e in result["events"]] == ["queued", "sent", "answered", "completed"]


def test_live_send_without_telephony_fails_cleanly(make_channel, req):
    channel = make_channel(dry_run=False)
    result = channel.send(req(dry_run=False))
    assert result["status"] == "failed" and result["reason"] == "not_configured"
    assert result["dry_run"] is False


def test_master_switch_keeps_dry_run(channel, req):
    # Settings.dry_run=True (default): a request asking for a live call is still simulated.
    assert channel.send(req(dry_run=False))["dry_run"] is True


def test_live_call_dials_with_resolved_number_and_never_raises(make_channel, req):
    class FakeCarrier:
        name = "fake"

        def __init__(self):
            self.dialed = []

        def dial(self, phone, request_id, *, max_seconds):
            self.dialed.append(phone)
            return Dialed(ok=True, provider_ref="call-123")

    class BrokenCarrier:
        name = "broken"

        def dial(self, phone, request_id, *, max_seconds):
            raise ConnectionError("carrier down")

    carrier = FakeCarrier()
    channel = make_channel(dry_run=False)
    channel._telephony = carrier
    channel._resolver = lambda restaurant_id, guest_ref: {"phone": "+998 00 123 45 67"}
    result = channel.send(req(dry_run=False))
    assert result["status"] == "sent" and result["provider_ref"] == "call-123"
    assert carrier.dialed == ["+998001234567"]
    assert "+998 00 *** ** 67" in result["events"][-1]["detail"]
    # carrier reports the end of the call
    channel.handle_event({"provider_ref": "call-123", "status": "completed", "outcome": "callback", "duration_sec": 65})
    final = channel.status("r-1")
    assert final["status"] == "completed" and final["outcome"] == "callback" and final["cost_uzs"] > 0

    channel2 = make_channel(dry_run=False)
    channel2._telephony = BrokenCarrier()
    channel2._resolver = lambda r, g: {"phone": "+998001234567"}
    assert channel2.send(req(dry_run=False))["reason"] == "provider_error"


def test_no_phone_number_is_stored(channel, req, tmp_path, make_channel):
    from outreach_call.config import Settings
    from outreach_call.channel import CallChannel
    from outreach_call.store import Store

    db = tmp_path / "call.sqlite3"
    ch = CallChannel(Settings(llm_mode="off", db_path=str(db)), store=Store(str(db)), clock=channel.clock)
    for i, persona in enumerate(["interested", "opt_out", "no_answer"]):
        ch.send(req(request_id=f"p-{i}", guest_ref=f"g-{i}", simulate={"persona": persona}))
    con = sqlite3.connect(db)
    dump = "\n".join(con.iterdump())
    assert "+998000" not in dump and "998000" not in dump
    assert "+998 00 *** **" in dump  # only the masked form appears


def test_estimate_cost_from_config(make_channel, req):
    channel = make_channel(price_uzs_per_min=300, ai_price_uzs_per_min=120, expected_call_seconds=90,
                           billing_increment_sec=60)
    # telephony: 90 s -> 2 billed minutes * 300 = 600; AI: 1.5 min * 120 = 180
    assert channel.estimate_cost(req()) == 780
    assert channel.estimate_cost(req(variant="control")) == 0
