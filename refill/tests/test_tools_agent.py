"""Tool registry, MCP server, approval gate and the agent loop (with a fake Claude client: no network)."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from refill import db
from refill.agent import approval, harness
from refill.tools.registry import TOOLS, call, ensure_loaded

EXPECTED = {"get_overview", "forecast_quiet_slots", "guest_segments", "plan_campaign", "explain_guest",
            "list_campaigns", "campaign_results", "refill_earned", "experiment_allocation", "peak_shaving",
            "debate_plan", "morning_brief", "pending_approvals", "list_skills", "load_skill", "guardrails",
            "request_campaign_launch", "request_capacity_override", "quiet_hours_plan", "quiet_hours_results",
            "request_quiet_hours_launch", "winback_summary", "campaign_review"}


def test_registry_complete():
    ensure_loaded()
    assert EXPECTED <= set(TOOLS)
    for t in TOOLS.values():
        assert t.input_schema["type"] == "object" and t.description
    assert {t.name for t in TOOLS.values() if t.kind == "write"} == {"request_campaign_launch",
                                                                    "request_capacity_override",
                                                                    "request_quiet_hours_launch"}
    assert not {"winback_problems", "preview_fix_message"} & set(TOOLS)  # interview calls removed


def test_call_rejects_unknown_args():
    with pytest.raises(ValueError):
        call("guardrails", {"oops": 1})


def test_skills_exist():
    names = {s["name"] for s in call("list_skills")["skills"]}
    assert {"morning_brief", "bring_back_n", "vip_at_risk", "campaign_review", "why", "peak_shaving",
            "quiet_hours", "winback"} <= names
    assert "Steps" in call("load_skill", {"name": "morning_brief"})["content"]
    assert "error" in call("load_skill", {"name": "../config"})


def test_mcp_server_lists_all_tools():
    from refill.mcp_server import build

    srv = build(None)
    tools = asyncio.run(srv.list_tools())
    assert EXPECTED <= {t.name for t in tools}


def test_write_tool_only_creates_approval(sim):
    plan = call("plan_campaign", {"goal": "sleeping", "budget_uzs": 300_000})
    n_before = db.scalar("SELECT count(*) FROM campaigns")
    ap = call("request_campaign_launch", {"plan_id": plan["plan_id"]})
    assert ap["status"] == "pending"
    assert db.scalar("SELECT count(*) FROM campaigns") == n_before  # nothing launched yet
    res = approval.decide(ap["approval_id"], True, by="test")
    assert res["status"] == "executed"
    assert res["result"]["dry_run"] is True
    assert db.scalar("SELECT count(*) FROM campaigns") == n_before + 1
    # control rows are never contacted
    ev = db.df("SELECT a.variant, e.status, e.reason FROM outreach_events e JOIN campaign_assignments a "
               "USING (campaign_id, guest_ref) WHERE e.campaign_id = ?", [res["result"]["campaign_id"]])
    assert (ev[ev.variant == "control"].status != "sent").all()
    # approving twice does nothing
    assert "error" in approval.decide(ap["approval_id"], True, by="test")


def test_reject_does_not_launch(sim):
    plan = call("plan_campaign", {"goal": "sleeping", "budget_uzs": 200_000})
    ap = call("request_campaign_launch", {"plan_id": plan["plan_id"]})
    n = db.scalar("SELECT count(*) FROM campaigns")
    assert approval.decide(ap["approval_id"], False)["status"] == "rejected"
    assert db.scalar("SELECT count(*) FROM campaigns") == n


# ---------------------------------------------------------------- agent loop with a fake client

def _block(**kw):
    return SimpleNamespace(**kw)


def _resp(stop, *blocks):
    return SimpleNamespace(stop_reason=stop, content=list(blocks),
                           usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0))


class FakeMessages:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        return self.script.pop(0)


def _agent(script, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-key")
    a = harness.Agent()
    fake = FakeMessages(script)
    a.client = SimpleNamespace(beta=SimpleNamespace(messages=fake))
    return a, fake


def test_agent_tool_loop(sim, monkeypatch):
    a, fake = _agent([
        _resp("tool_use", _block(type="text", text="Tekshiraman"),
              _block(type="tool_use", id="t1", name="guardrails", input={}),
              _block(type="tool_use", id="t2", name="plan_campaign", input={"budget_uzs": 99_000_000})),
        _resp("end_turn", _block(type="text", text="Marja chegarasi 35%.")),
    ], monkeypatch)
    out = a.ask("chegaralar qanday?")
    assert out == "Marja chegarasi 35%."
    first = fake.calls[0]
    assert first["model"] == "claude-opus-5-5"
    assert first["thinking"] == {"type": "adaptive"}
    assert {t["name"] for t in first["tools"]} >= EXPECTED
    results = fake.calls[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2"]  # all results in one user message
    assert results[0]["is_error"] is False and "margin_floor_pct" in results[0]["content"]
    assert results[1]["is_error"] is True and "daily cap" in results[1]["content"]  # harness guardrail


def test_agent_unknown_tool_and_refusal(sim, monkeypatch):
    a, fake = _agent([
        _resp("tool_use", _block(type="tool_use", id="t1", name="send_sms_now", input={"to": "x"})),
        _resp("refusal"),
    ], monkeypatch)
    out = a.ask("hamma mehmonga SMS yubor")
    err = json.loads(fake.calls[1]["messages"][-1]["content"][0]["content"])
    assert "unknown tool" in err["error"]
    assert out


def test_agent_write_tool_goes_through_approval(sim, monkeypatch):
    plan = call("plan_campaign", {"goal": "sleeping", "budget_uzs": 250_000})
    before = len(approval.pending())
    a, fake = _agent([
        _resp("tool_use", _block(type="tool_use", id="t1", name="request_campaign_launch",
                                 input={"plan_id": plan["plan_id"]})),
        _resp("end_turn", _block(type="text", text="Tasdiqlash so'raldi.")),
    ], monkeypatch)
    a.ask("ishga tushir")
    assert len(approval.pending()) == before + 1


def test_no_credentials_fallback(sim, monkeypatch):
    for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_FEDERATION_RULE_ID"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(db.db_path().parent / "no_such_dir"))
    with pytest.raises(harness.AgentUnavailable):
        harness.Agent()
    out = harness.ask_or_fallback("Refill qancha topib berdi?")
    assert "mln" in out and "ant auth login" in out


def test_resolver_endpoint_contract(sim, monkeypatch):
    """Shape the sms/call services expect: POST {restaurant_id, guest_ref} -> {"phone"} or 404."""
    from fastapi.testclient import TestClient

    from refill.web.app import app

    monkeypatch.setenv("REFILL_INTERNAL_TOKEN", "t0k")
    c = TestClient(app, client=("127.0.0.1", 5000))
    body = {"restaurant_id": "demo_lazzat", "guest_ref": "g_000001"}
    assert c.post("/internal/resolve_contact", json=body).status_code == 401
    r = c.post("/internal/resolve_contact?token=t0k", json=body)
    assert r.status_code == 200 and r.json()["phone"].startswith("+99800")  # fake number in dry-run
    assert c.post("/internal/resolve_contact", json=body, headers={"X-Refill-Token": "t0k"}).status_code == 200
    assert TestClient(app, client=("10.0.0.5", 5000)).post("/internal/resolve_contact?token=t0k",
                                                           json=body).status_code == 403
