"""Chat for the web app: the Refill agent as a stream of Server-Sent Events (contract: docs/web-app-api.md).

Events: status, tool (a step chip), answer (markdown), error, done. Without Claude credentials the answer is built
from the data, so the chat never dead-ends.
"""
from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator

from .harness import Agent, AgentUnavailable, agent_mode
from .log import log_event

LANG_NAME = {"uz": "Uzbek (Latin)", "ru": "Russian", "en": "English"}
THINKING = {"uz": "O'ylayapman…", "ru": "Думаю…", "en": "Thinking…"}
NO_AI = {"uz": "AI hozir ulanmagan, shuning uchun ma'lumotdan qisqa javob:",
         "ru": "ИИ сейчас не подключён, поэтому короткий ответ по данным:",
         "en": "The AI is not connected right now, so here is a short answer from the data:"}


def _sse(obj: dict) -> str:
    return "data: " + json.dumps(obj, ensure_ascii=False, default=str) + "\n\n"


def fallback(lang: str) -> str:
    """A plain answer from the numbers when the agent cannot run."""
    try:
        if agent_mode() == "delever":
            from ..web.app_api import today

            t = today(lang)
            lines = [NO_AI.get(lang, NO_AI["en"]), "", t.get("brief", "")]
            for a in t.get("actions", []):
                lines.append(f"- **{a['title']}**: {a['guests']:,} · {a['why']}".replace(",", " "))
            return "\n".join(lines)
    except Exception:
        pass
    return NO_AI.get(lang, NO_AI["en"]) + "\n\n/brief"


async def stream(message: str, history: list[dict], lang: str = "uz") -> AsyncIterator[str]:
    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    yield _sse({"type": "status", "text": THINKING.get(lang, THINKING["en"])})

    def on_event(kind: str, data: dict) -> None:
        loop.call_soon_threadsafe(q.put_nowait, {"type": kind, **data})

    def work() -> None:
        try:
            agent = Agent()
            q_text = f"{message}\n\n(Reply in {LANG_NAME.get(lang, 'Uzbek (Latin)')}.)"
            ans = agent.ask(q_text, history, on_event=on_event)
            loop.call_soon_threadsafe(q.put_nowait, {"type": "answer", "text": ans, "used_ai": True})
        except AgentUnavailable as e:
            log_event("chat_fallback", {"why": str(e)})
            loop.call_soon_threadsafe(q.put_nowait, {"type": "answer", "text": fallback(lang), "used_ai": False})
        except Exception as e:  # never leave the UI hanging
            log_event("chat_error", {"error": f"{type(e).__name__}: {e}"})
            loop.call_soon_threadsafe(q.put_nowait, {"type": "error", "text": f"{type(e).__name__}: {e}"})
        finally:
            loop.call_soon_threadsafe(q.put_nowait, {"type": "done"})

    task = loop.run_in_executor(None, work)
    while True:
        try:
            ev = await asyncio.wait_for(q.get(), timeout=15)
        except asyncio.TimeoutError:
            yield ": keep-alive\n\n"   # comment line: keeps proxies from closing a long agent turn
            continue
        yield _sse(ev)
        if ev["type"] == "done":
            break
    await task


async def refuse(text: str) -> AsyncIterator[str]:
    """The same stream shape for a refused request (rate limit): error, then done."""
    yield _sse({"type": "error", "text": text})
    yield _sse({"type": "done"})
