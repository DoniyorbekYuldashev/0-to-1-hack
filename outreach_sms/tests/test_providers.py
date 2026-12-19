"""Eskiz and PlayMobile against a mocked transport: nothing reaches the network."""

import base64
import json

import httpx
import pytest

from outreach_sms.providers import EskizProvider, PlayMobileProvider
from outreach_sms.providers.playmobile import message_id

PHONE = "998000000001"


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_eskiz_logs_in_once_and_sends():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"data": {"token": "t1"}})
        body = request.content.decode()
        assert request.headers["authorization"] == "Bearer t1"
        assert 'name="mobile_phone"' in body and PHONE in body and 'name="from"' in body
        assert "https://example.test/events/s" in body
        return httpx.Response(200, json={"id": "uuid-1", "status": "waiting"})

    provider = EskizProvider(
        "a@example.test", "pw", "4546", "https://example.test/events/s", client(handler)
    )
    assert provider.send(PHONE, "Salom", "r1").provider_ref == "uuid-1"
    assert provider.send(PHONE, "Salom", "r2").ok
    assert calls == ["/api/auth/login", "/api/message/sms/send", "/api/message/sms/send"]


def test_eskiz_renews_an_expired_token_once():
    tokens = iter(["old", "new"])

    def handler(request):
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"data": {"token": next(tokens)}})
        if request.headers["authorization"] == "Bearer old":
            return httpx.Response(401, json={"message": "Expired"})
        return httpx.Response(200, json={"id": "uuid-2"})

    provider = EskizProvider("a@example.test", "pw", client=client(handler))
    assert provider.send(PHONE, "Salom", "r1").provider_ref == "uuid-2"


def test_eskiz_error_is_a_receipt_without_the_phone():
    def handler(request):
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"data": {"token": "t"}})
        return httpx.Response(400, json={"message": f"bad number {PHONE}"})

    receipt = EskizProvider("a@example.test", "pw", client=client(handler)).send(PHONE, "x", "r1")
    assert not receipt.ok and "400" in receipt.detail and PHONE not in receipt.detail


def test_eskiz_timeout_is_not_retried():
    sends = []

    def handler(request):
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"data": {"token": "t"}})
        sends.append(1)
        raise httpx.ReadTimeout("slow", request=request)

    receipt = EskizProvider("a@example.test", "pw", client=client(handler)).send(PHONE, "x", "r1")
    assert not receipt.ok and len(sends) == 1


def test_playmobile_request_shape():
    def handler(request):
        assert str(request.url) == "https://broker.example.test/broker-api/send"
        assert request.headers["authorization"] == "Basic " + base64.b64encode(b"u:p").decode()
        message = json.loads(request.content)["messages"][0]
        assert message["recipient"] == PHONE
        assert len(message["message-id"]) == 20
        assert message["sms"] == {"originator": "Rayhon", "content": {"text": "Привет"}, "ttl": "600"}
        return httpx.Response(200, text="Request is received")

    provider = PlayMobileProvider(
        "https://broker.example.test/broker-api/", "u", "p", "Rayhon", client(handler)
    )
    receipt = provider.send(PHONE, "Привет", "r1", ttl_seconds=600)
    assert receipt.ok and receipt.provider_ref == message_id("r1")


def test_playmobile_error():
    handler = lambda request: httpx.Response(  # noqa: E731
        400, json={"error_code": "401", "error_description": "Empty originator"}
    )
    provider = PlayMobileProvider("https://broker.example.test", "u", "p", "", client(handler))
    receipt = provider.send(PHONE, "x", "r1")
    assert not receipt.ok and "Empty originator" in receipt.detail


def test_providers_need_keys():
    with pytest.raises(ValueError):
        EskizProvider("", "")
    with pytest.raises(ValueError):
        PlayMobileProvider("", "", "", "")
