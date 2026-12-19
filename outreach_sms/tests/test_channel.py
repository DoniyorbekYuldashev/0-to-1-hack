import logging
import sqlite3
import threading

import pytest
from conftest import FAKE_PHONE, at

from outreach_sms.config import Settings
from outreach_sms.providers import FakeProvider
from outreach_sms.store import Store

RESULT_KEYS = {
    "request_id", "channel", "status", "reason", "cost_uzs", "provider_ref", "outcome", "events", "dry_run"
}


def test_dry_run_result_shape_and_cost(channel, request_):
    result = channel.send(request_(message="ш" * 71, language="ru"))
    assert set(result) == RESULT_KEYS
    assert (result["status"], result["dry_run"], result["cost_uzs"]) == ("sent", True, 350)
    assert channel.status("r1") == result


def test_estimate_uses_configured_price(make_channel, request_):
    channel = make_channel(price_uzs_per_segment=95)
    assert channel.estimate_cost(request_(message="a" * 161)) == 190


# ---- control group, consent --------------------------------------------


def test_control_group_is_never_sent(live, request_):
    result = live.send(request_(variant="control", dry_run=False))
    assert (result["status"], result["reason"], result["cost_uzs"]) == ("blocked", "control_group", 0)
    assert live.stub.sent == []
    assert live.estimate_cost(request_(variant="control")) == 0


@pytest.mark.parametrize("consent", [None, {}, {"sms": False, "call": True}, {"sms": "yes"}])
def test_consent_is_required(channel, request_, consent):
    assert channel.check(request_(consent=consent)) == {"allowed": False, "reason": "no_consent"}


@pytest.mark.parametrize(
    "changes",
    [
        {"request_id": ""},
        {"guest_ref": "+998 00 000 00 01"},
        {"message": "  "},
        {"channel": "call"},
        {"send_at": "tomorrow"},
    ],
)
def test_invalid_requests_are_blocked_not_raised(channel, request_, changes):
    result = channel.send(request_(**changes))
    assert (result["status"], result["reason"]) == ("blocked", "invalid_request")


# ---- quiet hours ---------------------------------------------------------


@pytest.mark.parametrize(
    "send_at, allowed",
    [
        ("2026-12-20T08:59:59+05:00", False),
        ("2026-12-20T09:00:00+05:00", True),
        ("2026-12-19T17:59:59+05:00", True),
        ("2026-12-19T18:00:00+05:00", False),
        ("2026-12-19T23:00:00+05:00", False),
        ("2026-12-19T12:30:00Z", True),  # 17:30 in Tashkent
        ("2026-12-19T14:00:00Z", False),  # 19:00 in Tashkent
        ("2026-12-19T17:00:00", True),  # no offset means Tashkent
    ],
)
def test_send_at_must_be_in_the_window(channel, request_, send_at, allowed):
    verdict = channel.check(request_(send_at=send_at))
    assert verdict["allowed"] is allowed
    assert verdict["reason"] == (None if allowed else "quiet_hours")


def test_late_submission_waits_for_next_morning(live, clock, request_):
    clock.now = at("18:30")
    result = live.send(request_(dry_run=False))
    assert result["status"] == "queued" and "2026-12-20T09:00" in result["events"][-1]["detail"]
    clock.now = at("08:59", day=20)
    assert live.run_due() == []
    clock.now = at("09:00", day=20)
    assert [r["status"] for r in live.run_due()] == ["sent"]


def test_late_submission_can_be_dropped(make_channel, clock, request_):
    channel = make_channel(late_policy="drop")
    clock.now = at("18:30")
    assert channel.send(request_())["reason"] == "quiet_hours"


@pytest.mark.parametrize("policy, status", [("defer", "queued"), ("drop", "blocked")])
def test_queued_message_is_never_sent_late(make_channel, clock, request_, policy, status):
    channel = make_channel(late_policy=policy)
    channel.send(request_(send_at="2026-12-19T17:30:00+05:00"))
    clock.now = at("18:05")  # the scheduler was down at 17:30
    assert [r["status"] for r in channel.run_due()] == [status]
    assert channel.dry_provider.sent == []


def test_slow_resolver_cannot_push_a_send_past_18(make_channel, clock, request_):
    provider = FakeProvider()

    def slow(restaurant_id, guest_ref):
        clock.now = at("18:00")
        return {"phone": FAKE_PHONE}

    channel = make_channel(provider=provider, resolver=slow, dry_run=False)
    clock.now = at("17:59")
    result = channel.send(request_(dry_run=False, send_at="2026-12-19T17:59:00+05:00"))
    assert result["status"] == "queued" and provider.sent == []


def test_expired_offer_is_not_sent(channel, clock, request_):
    offer = {"discount_pct": 10, "valid_to": "2026-12-19T17:00:00+05:00"}
    clock.now = at("18:30")
    assert channel.send(request_(offer=offer))["reason"] == "offer_expired"


def test_window_cannot_be_widened():
    settings = Settings.from_env({"SMS_WINDOW_START": "07:00", "SMS_WINDOW_END": "23:00"})
    assert (settings.window_start.hour, settings.window_end.hour) == (9, 18)


def test_provider_ttl_ends_with_the_window(channel, request_):
    channel.send(request_())
    assert channel.dry_provider.sent[0]["ttl_seconds"] == 4 * 3600


# ---- idempotency ----------------------------------------------------------


def test_same_request_id_sends_once(live, request_):
    first = live.send(request_(dry_run=False))
    second = live.send(request_(dry_run=False))
    assert first == second and len(live.stub.sent) == 1


def test_same_request_id_sends_once_under_concurrency(live, request_):
    threads = [threading.Thread(target=live.send, args=(request_(dry_run=False),)) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(live.stub.sent) == 1


def test_idempotency_survives_restart(make_channel, request_, tmp_path):
    path = str(tmp_path / "sms.sqlite3")
    provider = FakeProvider()
    resolver = lambda restaurant_id, guest_ref: {"phone": FAKE_PHONE}  # noqa: E731
    for _ in range(2):
        store = Store(path)
        channel = make_channel(store=store, provider=provider, resolver=resolver, dry_run=False)
        channel.send(request_(dry_run=False))
        store.close()
    assert len(provider.sent) == 1


def test_interrupted_send_is_not_repeated(make_channel, clock, request_, tmp_path):
    path = str(tmp_path / "sms.sqlite3")
    store = Store(path)
    make_channel(store=store).send(request_(send_at="2026-12-19T15:00:00+05:00"))
    assert store.claim("r1")  # the process dies while sending
    store.close()
    clock.now = at("15:01")
    restarted = make_channel(store=Store(path))
    assert restarted.status("r1")["reason"] == "interrupted"
    assert restarted.run_due() == []


def test_dry_run_does_not_use_up_the_request_id(live, request_):
    assert live.send(request_())["dry_run"] is True
    assert live.stub.sent == []
    assert live.send(request_(dry_run=False))["dry_run"] is False
    assert len(live.stub.sent) == 1


# ---- opt-out, frequency cap ------------------------------------------------


def test_opted_out_guest_is_never_contacted_again(channel, clock, request_):
    channel.handle_event({"event": "opt_out", "restaurant_id": "rest-1", "guest_ref": "g1"})
    clock.now = at("10:00", day=29)
    result = channel.send(request_(send_at=None, restaurant_id="rest-2"))
    assert (result["status"], result["reason"]) == ("blocked", "opted_out")


def test_opt_out_by_request_id_cancels_queued_messages(channel, clock, request_):
    channel.send(request_(send_at="2026-12-19T16:00:00+05:00"))
    assert channel.handle_event({"event": "opt_out", "request_id": "r1"}) == {"ok": True, "cancelled": 1}
    clock.now = at("16:00")
    assert channel.run_due() == []
    assert channel.status("r1")["reason"] == "opted_out"


def test_one_sms_per_guest_per_week(channel, clock, request_):
    assert channel.send(request_("r1"))["status"] == "sent"
    assert channel.send(request_("r2"))["reason"] == "frequency_cap"
    assert channel.send(request_("r3", guest_ref="g2"))["status"] == "sent"
    assert channel.send(request_("r4", restaurant_id="rest-2"))["status"] == "sent"
    clock.now = at("14:00", day=26)
    assert channel.send(request_("r5", send_at=None))["status"] == "sent"


def test_queued_message_counts_towards_the_cap(channel, request_):
    channel.send(request_("r1", send_at="2026-12-19T16:00:00+05:00"))
    assert channel.send(request_("r2"))["reason"] == "frequency_cap"


def test_dry_run_does_not_use_up_the_live_cap(live, request_):
    live.send(request_("r1"))
    assert live.send(request_("r2", dry_run=False))["status"] == "sent"


# ---- dry run, errors, privacy -------------------------------------------------


def test_master_switch_beats_the_request(make_channel, request_):
    provider = FakeProvider()
    channel = make_channel(provider=provider, resolver=lambda *_: {"phone": FAKE_PHONE})
    result = channel.send(request_(dry_run=False))
    assert result["dry_run"] is True and provider.sent == []


def test_request_without_dry_run_is_a_dry_run(live, request_):
    req = request_()
    del req["dry_run"]
    assert live.send(req)["dry_run"] is True and live.stub.sent == []


def test_master_switch_covers_messages_queued_before(make_channel, clock, request_):
    store, provider = Store(), FakeProvider()
    resolver = lambda *_: {"phone": FAKE_PHONE}  # noqa: E731
    live = make_channel(store=store, provider=provider, resolver=resolver, dry_run=False)
    live.send(request_(dry_run=False, send_at="2026-12-19T16:00:00+05:00"))
    clock.now = at("16:00")
    switched_off = make_channel(store=store, provider=provider, resolver=resolver)
    assert switched_off.run_due()[0]["dry_run"] is True
    assert provider.sent == []


@pytest.mark.parametrize(
    "resolver, reason",
    [
        (lambda *_: None, "no_contact"),
        (lambda *_: {"phone": "+7 000"}, "no_contact"),
        (lambda *_: 1 / 0, "contact_error"),
    ],
)
def test_resolver_problems_give_a_failed_result(make_channel, request_, resolver, reason):
    channel = make_channel(provider=FakeProvider(), resolver=resolver, dry_run=False)
    result = channel.send(request_(dry_run=False))
    assert (result["status"], result["reason"], result["cost_uzs"]) == ("failed", reason, 0)


def test_provider_exception_never_escapes(make_channel, request_):
    class Broken(FakeProvider):
        def send(self, phone, *args, **kwargs):
            raise RuntimeError(f"boom {phone}")

    channel = make_channel(provider=Broken(), resolver=lambda *_: {"phone": FAKE_PHONE}, dry_run=False)
    result = channel.send(request_(dry_run=False))
    assert (result["status"], result["reason"]) == ("failed", "provider_error")
    assert FAKE_PHONE[1:] not in str(result)


def test_live_without_keys_fails_cleanly(make_channel, request_):
    result = make_channel(dry_run=False).send(request_(dry_run=False))
    assert (result["status"], result["reason"]) == ("failed", "not_configured")


def test_phone_is_never_stored_or_logged(make_channel, request_, tmp_path, caplog):
    path = tmp_path / "sms.sqlite3"
    provider = FakeProvider(fail_with=f"number {FAKE_PHONE} is blacklisted")
    channel = make_channel(
        store=Store(str(path)), provider=provider, resolver=lambda *_: {"phone": FAKE_PHONE}, dry_run=False
    )
    with caplog.at_level(logging.DEBUG):
        result = channel.send(request_(dry_run=False))
        ok = make_channel(store=channel.store, resolver=lambda *_: {"phone": FAKE_PHONE})
        ok.send(request_("r2", guest_ref="g2"))
    dump = "\n".join(sqlite3.connect(path).iterdump())
    for text in (str(result), dump, caplog.text):
        assert FAKE_PHONE[1:] not in text
    assert "+998 00 *** ** 77" in caplog.text


# ---- delivery callbacks ------------------------------------------------------


def test_delivery_callback_updates_status_and_cost(live, request_):
    ref = live.send(request_(dry_run=False))["provider_ref"]
    callback = {"request_id": ref, "status": "DELIVRD", "sms_count": "2", "phone_number": FAKE_PHONE[1:]}
    assert live.handle_event(callback) == {"ok": True, "updated": 1, "unknown": 0}
    result = live.status("r1")
    assert (result["status"], result["cost_uzs"]) == ("delivered", 350)
    assert FAKE_PHONE[1:] not in str(result)
    # A late "accepted" does not undo the delivery.
    live.handle_event({"request_id": ref, "status": "ACCEPTED"})
    assert live.status("r1")["status"] == "delivered"


def test_failed_delivery(live, request_):
    ref = live.send(request_(dry_run=False))["provider_ref"]
    live.handle_event({"messages": [{"message-id": ref, "status": "NotDelivered"}]})
    assert (live.status("r1")["status"], live.status("r1")["reason"]) == ("failed", "delivery_failed")


def test_unknown_callback_and_status(channel):
    assert channel.handle_event({"request_id": "nope", "status": "DELIVRD"})["unknown"] == 1
    assert channel.status("nope")["reason"] == "unknown_request"
