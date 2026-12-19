"""Claude insight extractor (fake client, no network), CALL_INSIGHT_LLM modes, and the result webhook."""

from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

import anthropic
import httpx
import httpx2
import pytest

from outreach_call.config import Settings
from outreach_call.dialog.insight_llm import SCHEMA, ClaudeInsight, KeywordInsight, make_insight_extractor
from outreach_call.dialog.interview import InterviewScript
from outreach_call.dialog.script import CallContext
from outreach_call.timeutil import TASHKENT
from outreach_call.webhook import ResultWebhook

NOW = datetime(2026, 12, 19, 11, 0, tzinfo=TASHKENT)
GOOD = {"reason": "late_delivery", "dish": "Osh", "branch": "Chilonzor", "approx_date": "2026-11-14",
        "note": "food arrived cold", "sentiment": "negative",
        "summary": "Mehmon ovqat sovuq kelgani uchun buyurtma bermay qo'ygan.",
        "quote": "Osh sovib qolgan edi, raqamim +998 00 123 45 67", "wants_callback": "yes", "confidence": 0.92}


class FakeMessages:
    def __init__(self, payload=None, error=None, stop_reason="end_turn", model="claude-opus-5-5"):
        self.payload, self.error, self.stop_reason, self.model = payload, error, stop_reason, model
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        block = SimpleNamespace(type="text", text=self.payload if isinstance(self.payload, str)
                                else json.dumps(self.payload))
        return SimpleNamespace(stop_reason=self.stop_reason, content=[block], model=self.model)


def fake_client(messages: FakeMessages):
    return SimpleNamespace(beta=SimpleNamespace(messages=messages))


def transcript(reason_line="Osh sovib qolgan edi, mening raqamim +998 00 123 45 67", callback="ha"):
    s = InterviewScript(CallContext("r-1", "uz_latn", "Lazzat", None, NOW))
    s.start()
    for reply in ("ha", reason_line, "O'tgan oy, Chilonzor filialidan", callback):
        s.hear(reply)
    return s.transcript


def test_claude_insight_valid_json():
    messages = FakeMessages(GOOD)
    insight = ClaudeInsight(client=fake_client(messages)).extract(transcript(), language="uz_latn", now=NOW)
    assert insight["source"] == "claude" and insight["model"] == "claude-opus-5-5"
    assert insight["reason"] == "late_delivery" and insight["details"]["approx_date"] == "2026-11-14"
    assert insight["details"]["dish"] == "Osh" and insight["wants_callback"] is True
    assert "123 45" not in insight["quote"] and len(insight["quote"]) <= 160
    call = messages.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["fallbacks"] == "default"
    assert call["output_config"]["format"] == {"type": "json_schema", "schema": SCHEMA}
    assert SCHEMA["properties"]["reason"]["enum"][-1] == "other"
    sent = call["messages"][0]["content"]
    assert "123 45" not in sent and "*** **" in sent  # phone numbers scrubbed before sending


@pytest.mark.parametrize("messages", [
    FakeMessages(error=anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))),
    FakeMessages(error=RuntimeError("no credentials")),
    FakeMessages("not json at all"),
    FakeMessages({"something": "else"}),
    FakeMessages(GOOD, stop_reason="refusal"),
])
def test_claude_failure_falls_back_to_keywords(messages):
    insight = ClaudeInsight(client=fake_client(messages)).extract(transcript(), language="uz_latn", now=NOW)
    assert insight["source"] == "keywords" and insight["model"] is None
    assert insight["reason"] == "late_delivery"
    assert len(messages.calls) == 1


def test_bad_values_are_cleaned():
    bad = {**GOOD, "reason": "weather", "approx_date": "last autumn", "sentiment": "angry", "confidence": 7,
           "wants_callback": "not_asked"}
    insight = ClaudeInsight(client=fake_client(FakeMessages(bad))).extract(transcript(), language="uz_latn", now=NOW)
    assert insight["reason"] == "other" and insight["details"]["approx_date"] is None
    assert insight["sentiment"] == "negative" and insight["confidence"] == 1.0
    assert insight["wants_callback"] is True  # from the guest's answer in the transcript


def test_modes_and_no_reason():
    messages = FakeMessages(GOOD)
    hybrid = ClaudeInsight(client=fake_client(messages), mode="hybrid")
    assert hybrid.extract(transcript(), language="uz_latn", now=NOW, simulated=True)["source"] == "keywords"
    assert messages.calls == []  # simulated dry runs never call Claude in hybrid mode
    always = ClaudeInsight(client=fake_client(messages), mode="always")
    assert always.extract(transcript(), language="uz_latn", now=NOW, simulated=True)["source"] == "claude"
    s = InterviewScript(CallContext("r-1", "uz_latn", "Lazzat", None, NOW))
    s.start()
    s.hear("Yo'q, rahmat")
    assert always.extract(s.transcript, language="uz_latn") is None and len(messages.calls) == 1
    assert isinstance(make_insight_extractor(Settings(insight_llm="off")), KeywordInsight)
    with pytest.raises(ValueError):
        Settings(insight_llm="sometimes")


def test_voice_demo_interview_uses_claude_and_pushes_to_refill(make_channel, req):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.headers.get("x-refill-token"), json.loads(request.content)))
        return httpx.Response(200, json={"ok": True})

    webhook = ResultWebhook("http://127.0.0.1:8700/internal/outreach_result", "tok",
                            client=httpx.Client(transport=httpx.MockTransport(handler)))
    channel = make_channel()
    channel._insight = ClaudeInsight(client=fake_client(FakeMessages(GOOD)), mode="hybrid")
    channel._webhook = webhook
    request = req(purpose="interview", restaurant_name="Lazzat", offer=None, campaign_id="wb-demo")
    result, script = channel.open_call(request)
    script.start()
    for reply in ("ha", "Osh sovib qolgan edi", "O'tgan oy, Chilonzor filialidan", "ha, mayli"):
        script.hear(reply)
    final = channel.close_call("r-1", script, 42)
    assert final["insight"]["source"] == "claude" and final["outcome"] == "interviewed"
    assert channel.status("r-1")["insight"] == final["insight"]
    webhook.last_thread.join(5)
    token, body = seen[0]
    assert token == "tok"
    assert body["request_id"] == "r-1" and body["purpose"] == "interview" and body["insight"]["reason"]
    assert body["guest_ref"] == "g-1" and body["restaurant_id"] == "demo-restaurant" and body["campaign_id"] == "wb-demo"
    assert "transcript" not in body


def test_simulated_dry_run_is_not_pushed(make_channel, req):
    posted = []
    channel = make_channel(result_webhook_url="http://127.0.0.1:8700/internal/outreach_result")
    channel._webhook = SimpleNamespace(post=posted.append)
    channel.send(req(purpose="interview", offer=None, simulate={"persona": "interview", "answer": "answers"}))
    assert posted == []


def test_webhook_never_raises_and_logs_no_phone(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused for +998 00 123 45 67")

    webhook = ResultWebhook("http://127.0.0.1:9/x", client=httpx.Client(transport=httpx.MockTransport(handler)))
    webhook.post({"request_id": "r-1", "transcript": ["secret"]}).join(5)
    assert "123 45" not in caplog.text
    assert ResultWebhook("").post({"request_id": "r-1"}) is None  # not configured: nothing sent
