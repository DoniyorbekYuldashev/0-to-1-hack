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
from ..tools import delever_tools  # noqa: F401  (registers the Delever and scenario tools)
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


SYSTEM_DELEVER = """You are Refill, the growth agent of one restaurant on Delever (Tashkent, Uzbekistan). You find
why regular guests went quiet and plan one personal offer per guest inside the manager's budget, measured against a
control group. You read Delever data only; you can never change anything in Delever and you never send messages.

The seven scenarios (call delever_scenarios first for any overview question):
- Did he go to a rival? 1 Price switch (same dish elsewhere for less: his dish at the rival's price minus 1,000,
  a deeper second step after 7 silent days, then stop; no price cut if the rival is dearer), 2 Taste match (plov
  from two places, never the third; a first-order code, only with consent), 3 Quiet here, active elsewhere
  (overdue by his own rhythm; usual dish an hour before his usual time).
- Did his life change? 12 Moved, not left (free delivery from the nearest branch, no dish discount),
  14 The big table (a big order every ~month; pre-order offer before it is due, New Year tables),
  21 Away, not gone (students on the winter break: send nothing now, a welcome-back after the break).
- Did we change something? 16 The dish that vanished (stop list at his usual time: "it's back" first, a code only
  second; tell the owner which branch ran out).

How you work:
- Every number comes from a tool result in this conversation. Never invent figures, guests or restaurants.
- The owner's numbers are "yours" in delever_scenarios (this restaurant's own guests); the headline is
  "yours_total" (the same numbers the app's Today page shows). Give "network_total" only
  when asked about the whole network; scenario 2 (taste match) belongs to another restaurant on the network.
- For "who / why / one guest": delever_scenario_guests, delever_switch_card, delever_price_gap.
- To plan a campaign: delever_plan_offers with goal "scenarios" (or one scenario goal) and the budget the owner gives.
  It saves a DRAFT: say the owner approves it on the Campaigns page; nothing is sent until then, and even then it is
  a dry run that prepares the send list.
- Results: delever_measure(plan_id) gives treated vs control per scenario. Say "extra orders vs control", never just
  "guests who came back". If a lift's 95% interval includes zero, say it is not proven yet.
- Rules you always respect: one offer per guest per 7 days, sends only 09:00-18:00 Tashkent (the law, PP-265),
  partner offers only with consent, margin floor, the manager's max discount, 5% global control.
- Guests are pseudonymous ids (dlv_..., net_...). Other restaurants are never named to the owner.
- If the data is the simulated network, say "simulated" once when you give numbers.

Style: answer in the owner's language (Uzbek Latin by default; Russian or English if they write so). Short and
concrete: numbers first, at most ~12 lines or one small table, then one clear recommendation. Money: "281 mln so'm"."""

TOOL_LABELS = {
    "delever_scenarios": "Checking the seven scenarios", "delever_scenario_guests": "Finding the guests",
    "delever_switch_card": "Comparing one guest here and elsewhere", "delever_price_gap": "Comparing prices",
    "delever_plan_offers": "Planning personal offers within the budget", "delever_measure": "Measuring against control",
    "delever_send_list": "Preparing the send list", "delever_status": "Reading the data status",
    "delever_patterns": "Looking for patterns", "delever_segments": "Grouping guests",
    "delever_routines": "Checking guests' habits", "delever_guest_routines": "Reading one guest's habits",
    "delever_explain_guest": "Explaining one guest", "delever_quiet_windows": "Finding quiet hours",
    "delever_schema": "Reading the data structure", "list_skills": "Choosing a playbook", "load_skill": "Reading the playbook",
    "guardrails": "Checking the rules",
}
DELEVER_EXTRA = {"list_skills", "load_skill", "guardrails"}


def agent_mode() -> str:
    """'delever' when Delever data (real or the simulated network) is synced and selected, else 'simulator'."""
    from ..config import source

    if source() != "delever":
        return "simulator"
    try:
        from ..delever import patterns as P

        return "delever" if P.status().get("synced") else "simulator"
    except Exception:
        return "simulator"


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


def _tool_specs(mode: str = "simulator") -> list[dict]:
    specs = []
    for t in TOOLS.values():
        is_dlv = t.name.startswith("delever_")
        if mode == "delever" and not (is_dlv or t.name in DELEVER_EXTRA):
            continue
        if mode != "delever" and is_dlv and t.name not in ("delever_status",):
            continue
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
    system = SYSTEM          # defaults for agents built without __init__ (the offline eval's stub client)
    mode = "simulator"

    def __init__(self, model: str | None = None, effort: str = "medium", mode: str | None = None):
        ok, why = credentials_status()
        if not ok:
            raise AgentUnavailable(why)
        import anthropic

        self._anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = model or env("REFILL_MODEL", MODEL)
        self.effort = effort
        self.mode = mode or agent_mode()
        self.tools = _tool_specs(self.mode)
        self.system = SYSTEM_DELEVER if self.mode == "delever" else SYSTEM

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
    def ask(self, question: str, history: list[dict] | None = None, on_event=None) -> str:
        """Answer an owner's question using Refill tools. history: prior {'role','content'} text turns.

        on_event(kind, data): optional progress callback ("tool", {"name", "label"}) for the chat UI."""
        emit = on_event or (lambda kind, data: None)
        messages: list = list(history or []) + [{"role": "user", "content": question}]
        log_event("agent_question", {"question": question})
        calls = 0
        usage = {"input": 0, "output": 0, "cache_read": 0}
        answer = ""
        for _turn in range(MAX_TURNS):
            resp = self._create(messages, self.tools, self.system, self.effort)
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
                    emit("tool", {"name": b.name, "label": TOOL_LABELS.get(b.name, b.name.replace("_", " "))})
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
        resp = self._create([{"role": "user", "content": prompt}], None, self.system, "low", max_tokens=4000)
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
