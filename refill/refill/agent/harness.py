"""Refill agent: Claude + Refill tools in a manual tool loop.

- Read tools run freely. Write tools only create approval requests (the owner decides).
- The harness adds its own guardrails on top of the tools (budget cap, call limits, unknown tools).
- Every question, tool call and answer goes to var/agent_log.jsonl.
- Analytics never depend on this module: without credentials everything else still works.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from ..config import MODEL, Guardrails, env
from ..tools import core  # noqa: F401  (registers the tools)
from ..tools.registry import TOOLS, call, to_json
from .log import log_event

FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TURNS = 10
MAX_TOOL_CALLS = 16
MAX_RESULT_CHARS = 12_000
BUDGET_ARGS = {"plan_campaign", "debate_plan", "morning_brief", "quiet_hours_plan"}

SYSTEM = """You are Refill, the growth agent of one restaurant that sells through Delever (Tashkent, Uzbekistan).
You help the owner bring guests back and fill quiet hours without wasting discounts.

How you work:
- Every number you state comes from a tool result in this conversation. Never invent figures.
- Money is in so'm (UZS), whole numbers; write "1,2 mln so'm" style for millions. Time zone is Asia/Tashkent.
- Before a multi-step task that matches a playbook (morning brief, quiet hours, win-back, bring back N
  guests, VIP at risk, campaign review, why, peak shaving, delever offers), call list_skills, then load_skill, and follow it.
- You can only *request* actions that touch guests, money or Delever data (request_* tools). They create a
  pending approval; nothing is sent until the owner approves. Say so plainly; never claim a message was sent.
- Respect the guardrails tool: margin floor, max discount, daily budget cap, one promo contact per guest per
  7 days (at most 2 messages, 1 SMS), SMS only 09:00-18:00 and only with consent, a control group in every
  campaign plus the 5% global control. No calls.
- Prefer honest causal numbers: "extra returns vs control", not "guests who came back".
- Guests are pseudonymous ids. You never see or ask for phone numbers.
- Real data: if delever_status says Delever is synced, answer from the delever_* tools (the restaurant's real
  orders); say which numbers are measured on its history and which are assumptions or priors. Delever is
  read-only for you: you can never change anything in Delever.

Style: answer in the owner's language (Uzbek Latin by default; Russian if they write in Russian; English if
they write in English). Short, concrete, Telegram-sized: at most ~12 lines, numbers first, one clear
recommendation at the end."""


class AgentUnavailable(RuntimeError):
    pass


def credentials_status() -> tuple[bool, str]:
    """Best-effort check without a network call. The SDK resolves the credential itself."""
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_FEDERATION_RULE_ID"):
        if os.environ.get(var):
            return True, f"{var} is set"
    cfg = Path(os.environ.get("ANTHROPIC_CONFIG_DIR", Path.home() / ".config" / "anthropic"))
    if cfg.exists() and any(cfg.rglob("*")):
        return True, "ant auth profile found"
    return False, NO_CREDS


NO_CREDS = ("Claude is not configured. Run `ant auth login` in your own terminal (browser sign-in to the Claude "
            "Console), or put ANTHROPIC_API_KEY in refill/.env yourself. Everything else works without it.")


def _tool_specs() -> list[dict]:
    specs = []
    for t in TOOLS.values():
        s = t.anthropic_spec()
        if t.kind == "write":
            s["description"] += " Approval-gated: only creates a pending request for the owner."
        specs.append(s)
    return specs


def _check_args(name: str, args: dict) -> str | None:
    t = TOOLS.get(name)
    if t is None:
        return f"unknown tool {name}"
    schema = t.input_schema
    missing = [k for k in schema.get("required", []) if k not in args]
    if missing:
        return f"missing required arguments: {missing}"
    types = {"string": str, "integer": int, "boolean": bool, "number": (int, float), "array": list}
    for k, v in args.items():
        spec = schema.get("properties", {}).get(k)
        if spec is None:
            return f"unknown argument {k}"
        want = spec.get("type")
        if isinstance(want, str) and want in types and v is not None:
            if want == "integer" and isinstance(v, bool):
                return f"{k} must be an integer"
            if not isinstance(v, types[want]):
                return f"{k} must be {want}"
        if "enum" in spec and v not in spec["enum"]:
            return f"{k} must be one of {spec['enum']}"
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if "minimum" in spec and v < spec["minimum"]:
                return f"{k} must be >= {spec['minimum']}"
            if "maximum" in spec and v > spec["maximum"]:
                return f"{k} must be <= {spec['maximum']}"
    g = Guardrails()
    for k in ("max_discount_pct", "discount_pct"):
        v = args.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > g.max_discount_pct:
            return f"{k} exceeds the owner's max discount of {g.max_discount_pct}%"
    if name in BUDGET_ARGS and args.get("budget_uzs") and args["budget_uzs"] > Guardrails().daily_budget_cap_uzs:
        return f"budget_uzs exceeds the owner's daily cap of {Guardrails().daily_budget_cap_uzs} so'm"
    return None


def _run_tool(name: str, args: dict) -> tuple[str, bool]:
    err = _check_args(name, args)
    t0 = time.perf_counter()
    if err:
        log_event("tool_blocked", {"tool": name, "args": args, "reason": err})
        return json.dumps({"error": err}), True
    try:
        out = call(name, args)
        text = to_json(out)
        ok = not (isinstance(out, dict) and "error" in out)
    except Exception as e:  # report to the model, keep going
        text, ok = json.dumps({"error": f"{type(e).__name__}: {e}"}), False
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + ' …"(truncated)"'
    log_event("tool_call", {"tool": name, "args": args, "ok": ok, "ms": int((time.perf_counter() - t0) * 1000),
                            "kind": TOOLS[name].kind})
    return text, not ok


def _text(content) -> str:
    return "\n".join(b.text for b in content if getattr(b, "type", None) == "text").strip()


class Agent:
    def __init__(self, model: str | None = None, effort: str = "medium"):
        ok, why = credentials_status()
        if not ok:
            raise AgentUnavailable(why)
        import anthropic

        self._anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = model or env("REFILL_MODEL", MODEL)
        self.effort = effort
        self.tools = _tool_specs()

    # ---------------------------------------------------------------- low level
    def _create(self, messages: list, tools: list | None, system: str, effort: str, max_tokens: int = 16000):
        kw: dict[str, Any] = dict(
            model=self.model, max_tokens=max_tokens, system=system, messages=messages,
            thinking={"type": "adaptive"}, output_config={"effort": effort},
            betas=[FALLBACK_BETA], fallbacks="default", cache_control={"type": "ephemeral"},
        )
        if tools:
            kw["tools"] = tools
        a = self._anthropic
        try:
            return self.client.beta.messages.create(**kw)
        except (a.AuthenticationError, a.PermissionDeniedError) as e:
            raise AgentUnavailable(f"Claude rejected the credentials ({type(e).__name__}). " + NO_CREDS) from e
        except a.APIConnectionError as e:
            raise AgentUnavailable("Claude API is not reachable (network).") from e
        except a.APIStatusError as e:
            raise AgentUnavailable(f"Claude API error {e.status_code}: {getattr(e, 'message', e)}") from e
        except TypeError as e:  # SDK: could not resolve an authentication method
            if "auth" in str(e).lower():
                raise AgentUnavailable(NO_CREDS) from e
            raise

    # ---------------------------------------------------------------- public
    def ask(self, question: str, history: list[dict] | None = None) -> str:
        """Answer an owner's question using Refill tools. history: prior {'role','content'} text turns."""
        messages: list = list(history or []) + [{"role": "user", "content": question}]
        log_event("agent_question", {"question": question})
        calls = 0
        usage = {"input": 0, "output": 0, "cache_read": 0}
        answer = ""
        for _turn in range(MAX_TURNS):
            resp = self._create(messages, self.tools, SYSTEM, self.effort)
            u = resp.usage
            usage["input"] += u.input_tokens or 0
            usage["output"] += u.output_tokens or 0
            usage["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
            if resp.stop_reason == "refusal":
                answer = "Bu so'rovga javob bera olmayman."
                break
            if resp.stop_reason == "pause_turn":
                messages.append({"role": "assistant", "content": resp.content})
                continue
            if resp.stop_reason == "max_tokens":
                answer = (_text(resp.content) + "\n(javob qisqartirildi)").strip()
                break
            uses = [b for b in resp.content if b.type == "tool_use"]
            if resp.stop_reason != "tool_use" or not uses:
                answer = _text(resp.content)
                break
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for b in uses:
                calls += 1
                if calls > MAX_TOOL_CALLS:
                    text, is_err = json.dumps({"error": "tool call limit reached; answer with what you have"}), True
                else:
                    text, is_err = _run_tool(b.name, dict(b.input or {}))
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": text, "is_error": is_err})
            messages.append({"role": "user", "content": results})
        else:
            answer = answer or "Juda ko'p qadam kerak bo'ldi — savolni aniqroq bering."
        log_event("agent_answer", {"answer": answer, "tool_calls": calls, "usage": usage, "model": self.model})
        return answer

    def brief_commentary(self, base: dict, growth: dict, deb: dict) -> str:
        """2-3 sentences in Uzbek: the Growth vs CFO verdict on today's plan. No tools, low effort."""
        facts = {
            "plan": {k: base.get(k) for k in ("goal", "budget_uzs", "contacted", "control", "candidates")}
                    | {"expected": base.get("expected"), "sweet_spot": base.get("sweet_spot"),
                       "by_channel": base.get("by_channel"), "by_discount": base.get("by_discount")},
            "growth_plan": {"expected": growth.get("expected"), "contacted": growth.get("contacted")},
            "growth_points": deb.get("growth", {}).get("points"),
            "cfo_checks": deb.get("cfo", {}).get("checks"),
            "final": deb.get("final"),
        }
        prompt = ("Bugungi kampaniya rejasi bo'yicha Growth va CFO fikrlari (JSON). Restoran egasiga o'zbek tilida"
                  " (lotin) 2-3 jumlada xulosa yozing: kim nimani taklif qiladi, qaysi raqam muhim, va bitta tavsiya."
                  " Faqat JSONdagi raqamlardan foydalaning.\n\n" + to_json(facts))
        resp = self._create([{"role": "user", "content": prompt}], None, SYSTEM, "low", max_tokens=4000)
        if resp.stop_reason == "refusal":
            return ""
        text = _text(resp.content)
        log_event("brief_commentary", {"text": text})
        return text


def ask_or_fallback(question: str, history: list[dict] | None = None) -> str:
    """Used by the bot and the CLI: the agent when available, a plain-language hint otherwise."""
    try:
        return Agent().ask(question, history)
    except AgentUnavailable as e:
        return fallback_answer(question, str(e))


def fallback_answer(question: str, why: str) -> str:
    q = question.lower()
    from ..bot.brief import mln, n

    try:
        if any(w in q for w in ("topib", "earned", "заработ", "foyda")):
            e = call("refill_earned")
            return f"💰 Refill topib berdi: {mln(e['earned_uzs'])} so'm (nazorat guruhiga nisbatan).\n\n({why})"
        if any(w in q for w in ("bo'sh", "quiet", "тих", "tig'iz", "peak")):
            s = call("forecast_quiet_slots", {"days": 1})
            q_ = "; ".join(f"{x['branch_id']} {x['from']}–{x['to']}" for x in s.get("quiet_slots", [])[:4])
            p_ = "; ".join(f"{x['branch_id']} {x['from']}–{x['to']}" for x in s.get("peak_slots", [])[:4])
            return f"🟢 Bo'sh: {q_ or '—'}\n🔴 Tig'iz: {p_ or '—'}\n\n({why})"
        if any(w in q for w in ("segment", "uxla", "sleep", "спя")):
            s = call("guest_segments")
            return "\n".join(f"{x['segment']}: {n(x['guests'])}" for x in s.get("segments", [])) + f"\n\n({why})"
    except Exception:
        pass
    return ("Savollarga LLM orqali javob beraman, lekin u hozir sozlanmagan. Buyruqlar: /brief — ertalabki brif,"
            " /earned — Refill topib bergan pul, /slots — bo'sh va tig'iz soatlar.\n\n(" + why + ")")
