"""The Android gateway provider and the send-test command, without any real network or phone."""

import base64
import json

import httpx
import pytest

from outreach_sms import cli
from outreach_sms.config import Settings
from outreach_sms.providers import AndroidGatewayProvider, FakeProvider, make_provider

PHONE = "998000000001"


@pytest.fixture(autouse=True)
def no_env_file(monkeypatch):
    """Never pick up the developer's real .env keys in tests."""
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls, env=None: Settings()))


def gateway(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return AndroidGatewayProvider("192.0.2.1:8080", "u", "p", client)


def answers(*replies):
    queue = iter(replies)
    return lambda prompt: next(queue)


def test_android_request_shape_and_state():
    def handler(request):
        assert request.headers["authorization"] == "Basic " + base64.b64encode(b"u:p").decode()
        if request.method == "GET":
            assert request.url.path == f"/message/{ref}"
            return httpx.Response(200, json={"state": "Delivered"})
        assert str(request.url) == "http://192.0.2.1:8080/message"
        body = json.loads(request.content)
        assert body == {
            "id": body["id"], "textMessage": {"text": "Salom"}, "phoneNumbers": [f"+{PHONE}"], "ttl": 60
        }
        return httpx.Response(202, json={"id": body["id"], "state": "Pending"})

    provider = gateway(handler)
    receipt = provider.send(PHONE, "Salom", "r1", ttl_seconds=60)
    ref = receipt.provider_ref
    assert receipt.ok and len(ref) == 20
    assert provider.state(ref) == "Delivered"


def test_android_errors_hide_the_phone():
    provider = gateway(lambda request: httpx.Response(400, text=f"bad +{PHONE}"))
    receipt = provider.send(PHONE, "x", "r1")
    assert not receipt.ok and "400" in receipt.detail and PHONE not in receipt.detail
    assert provider.state("nope") is None


def test_android_is_selectable_and_needs_credentials():
    settings = Settings(provider="android", android_url="h:8080", android_user="u", android_password="p")
    assert make_provider(settings).name == "android"
    with pytest.raises(ValueError):
        make_provider(Settings(provider="android"))


def test_send_test_sends_once_after_yes(capsys):
    provider = FakeProvider()
    code = cli.send_test("ru", None, provider=provider, ask=answers("+998 00 000 00 01", "yes"))
    assert code == 0 and len(provider.sent) == 1
    assert "Demo Osh" in provider.sent[0]["text"] and "QYT-TEST" in provider.sent[0]["text"]
    assert PHONE not in capsys.readouterr().out


@pytest.mark.parametrize("replies", [("+998 00 000 00 01", "no"), ("+998 00 000 00 01", ""), ("123",)])
def test_send_test_sends_nothing_without_a_yes_and_a_valid_number(replies):
    provider = FakeProvider()
    cli.send_test("uz_latn", "Salom", provider=provider, ask=answers(*replies))
    assert provider.sent == []


def test_send_test_without_a_terminal_sends_nothing():
    def closed(prompt):
        raise EOFError

    provider = FakeProvider()
    assert cli.send_test("uz_latn", "Salom", provider=provider, ask=closed) == 1
    assert provider.sent == []


def test_send_test_explains_missing_keys(capsys):
    assert cli.send_test("uz_latn", None) == 1
    assert "ESKIZ_EMAIL" in capsys.readouterr().out
