"""Outreach contract rules (docs/outreach-contract.md): control, consent, quiet hours, frequency cap, idempotency."""
from datetime import datetime

from refill.config import TZ
from refill.outreach.base import RuleBook
from refill.outreach.channels import PushChannel
from refill.outreach.dispatcher import build_request
from refill.outreach.resolver import FakeResolver, default_resolver, mask_phone

NOON = datetime(2026, 12, 19, 12, 0, tzinfo=TZ)
EVENING = datetime(2026, 12, 19, 20, 0, tzinfo=TZ)


def req(**kw):
    base = {"request_id": "r1", "restaurant_id": "demo", "campaign_id": "c1", "variant": "sms_10", "guest_ref": "g_1",
            "channel": "sms", "language": "uz_latn", "message": "Salom", "offer": None,
            "send_at": "2026-12-19T12:00:00+05:00", "consent": {"sms": True, "call": False}, "dry_run": True}
    base.update(kw)
    return base


def test_control_never_contacted():
    assert RuleBook().check(req(variant="control"), NOON, "sms") == {"allowed": False, "reason": "control_group"}


def test_no_consent_blocks_sms_and_call():
    rb = RuleBook()
    assert rb.check(req(consent={"sms": False, "call": False}), NOON, "sms")["reason"] == "no_consent"
    assert rb.check(req(channel="call"), NOON, "call")["reason"] == "no_consent"


def test_quiet_hours_18_to_09():
    rb = RuleBook()
    assert rb.check(req(send_at="2026-12-19T20:00:00+05:00"), NOON, "sms")["reason"] == "quiet_hours"
    assert rb.check(req(), EVENING, "sms")["reason"] == "quiet_hours"
    assert rb.check(req(send_at="2026-12-19T08:59:00+05:00"), NOON, "sms")["reason"] == "quiet_hours"
    assert rb.check(req(), NOON, "sms")["allowed"]
    # push is not an SMS/call: allowed in the evening
    assert rb.check(req(channel="push"), EVENING, "push")["allowed"]


def test_frequency_cap_one_per_week():
    rb = RuleBook()
    rb.record(req(), "sms", NOON)
    assert rb.check(req(request_id="r2"), NOON, "sms")["reason"] == "frequency_cap"


def test_opt_out():
    rb = RuleBook()
    rb.opt_out("demo", "g_1", "sms")
    assert rb.check(req(), NOON, "sms")["reason"] == "opted_out"


def test_dry_run_send_is_idempotent():
    ch = PushChannel()
    r = req(channel="push", variant="push_10", request_id="idem-1")
    a = ch.send(r)
    b = ch.send(r)
    assert a == b
    assert a["status"] in ("sent", "skipped", "blocked")
    assert a["dry_run"] is True


def test_request_ids_are_deterministic_and_phone_free():
    row = {"guest_ref": "g_1", "variant": "sms_10", "channel": "sms", "discount_pct": 10, "promo_code": "QYT-ABC123",
           "message": "Salom", "consent_sms": True, "consent_call": False}
    r1 = build_request(row, "demo", "c1", "2026-12-19T12:00:00+05:00", True)
    r2 = build_request(row, "demo", "c1", "2026-12-19T12:00:00+05:00", True)
    assert r1["request_id"] == r2["request_id"]
    assert "phone" not in str(r1).lower()
    assert set(r1) >= {"request_id", "restaurant_id", "campaign_id", "variant", "guest_ref", "channel", "language",
                       "message", "offer", "send_at", "consent", "dry_run"}


def test_mask_phone():
    assert mask_phone("+998001234567") == "+998 00 *** ** 67"
    assert mask_phone(None) == "-"


def test_fake_resolver_only_in_dry_run():
    assert isinstance(default_resolver(True), FakeResolver)
    assert not isinstance(default_resolver(False), FakeResolver)
    p = FakeResolver().resolve_contact("demo", "g_1")["phone"]
    assert p.startswith("+99800")  # not a real operator code
