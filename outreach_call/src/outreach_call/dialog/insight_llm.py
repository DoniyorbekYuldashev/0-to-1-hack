"""Which extractor turns an interview transcript into an insight (CALL_INSIGHT_LLM), and the Claude one.

- hybrid (default): Claude for voice-demo and live calls when credentials exist, keywords for simulated dry runs.
- always: Claude whenever credentials exist (simulated calls too).
- off: keywords only.

Claude gets the transcript with phone numbers already masked (privacy.scrub) and answers with a JSON object fixed by
a schema (reason is an enum). Any failure - no credentials, timeout, refusal, bad JSON - gives the keyword insight.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import date, datetime
from pathlib import Path

import anthropic

from ..privacy import scrub
from .grounding import ground, grounded_keyword_insight
from .llm import request_options
from .insight import QUOTE_MAX, REASONS, SENTIMENTS, callback_answer, heard_reason, keyword_insight, make_quote, to_date

log = logging.getLogger("outreach_call.insight")

SYSTEM_PROMPT = """You turn one short phone interview into a structured insight for a restaurant manager in Tashkent.
An AI assistant called a guest who used to order delivery from the restaurant and has stopped, and asked why. The
transcript comes from speech recognition, in Uzbek (Latin or Cyrillic) or Russian, possibly mixed, with errors.

Fill the schema from what the GUEST said. Never invent facts: leave a field empty ("") when the guest did not say it.

- reason: the main reason the guest stopped ordering.
  food_quality = taste, freshness, portion, raw or burnt food. wrong_or_missing_items = wrong dish or items missing.
  late_delivery = slow or late delivery; food that arrived cold also counts here. courier_behaviour = rude or
  unprofessional courier. price = too expensive, delivery fee, saving money. moved_or_away = moved, travelling,
  outside the delivery zone. switched_competitor = orders from another restaurant or an aggregator (e.g. Yandex Eats,
  Uzum Tezkor, Express24). ordering_problem = app, website, payment or phone-ordering problems. health_diet = diet,
  doctor's advice, illness. other = anything else, or unclear.
- dish, branch: as the guest named them (dish in Uzbek Latin, e.g. "Osh", "Lag'mon"; branch = Tashkent district or
  branch name in Uzbek Latin, e.g. "Chilonzor", "Yunusobod", "Mirzo Ulug'bek").
- approx_date: when the bad experience happened, "YYYY-MM-DD" if a day is known, "YYYY-MM" if only the month;
  resolve relative words ("last month") against call_date.
- note: a few English words for a concrete detail (e.g. "food arrived cold", "waited about 1.5 hours").
- sentiment: the guest's attitude toward the restaurant.
- summary: one sentence in Uzbek (Latin script) for the manager.
- quote: the guest's own words that best show the reason, copied from the transcript, at most 160 characters.
- wants_callback: the guest's answer to whether a manager may contact them; not_asked if there was no answer.
- confidence: 0 to 1, how sure you are about the reason."""

SCHEMA = {
    "type": "object",
    "properties": {
        "reason": {"type": "string", "enum": list(REASONS)},
        "dish": {"type": "string"},
        "branch": {"type": "string"},
        "approx_date": {"type": "string"},
        "note": {"type": "string"},
        "sentiment": {"type": "string", "enum": list(SENTIMENTS)},
        "summary": {"type": "string"},
        "quote": {"type": "string"},
        "wants_callback": {"type": "string", "enum": ["yes", "no", "not_asked"]},
        "confidence": {"type": "number"},
    },
    "required": ["reason", "dish", "branch", "approx_date", "note", "sentiment", "summary", "quote",
                 "wants_callback", "confidence"],
    "additionalProperties": False,
}

_DATE = re.compile(r"\d{4}-\d{2}(?:-\d{2})?")


class KeywordInsight:
    name = "keywords"

    def extract(self, transcript: list[dict], *, language: str, now: datetime | date | None = None,
                simulated: bool = False) -> dict | None:
        return grounded_keyword_insight(transcript, language=language, now=now)


def has_credentials(api_key: str = "") -> bool:
    """A key, a token, or an `ant auth login` profile (checked by its folder only; its files are never read)."""
    if api_key or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") \
            or os.environ.get("ANTHROPIC_PROFILE"):
        return True
    folders = [Path.home() / ".config" / "anthropic"]
    if os.environ.get("XDG_CONFIG_HOME"):
        folders.append(Path(os.environ["XDG_CONFIG_HOME"]) / "anthropic")
    if os.environ.get("APPDATA"):
        folders.append(Path(os.environ["APPDATA"]) / "anthropic")
    return any(folder.is_dir() for folder in folders)


class ClaudeInsight:
    """Claude extractor with the keyword extractor as its fallback."""

    name = "claude"

    def __init__(self, *, api_key: str = "", model: str = "claude-opus-5-5", effort: str = "low",
                 timeout: float = 20.0, mode: str = "hybrid", client=None) -> None:
        self.model = model
        self.effort = effort
        self.mode = mode
        self.keywords = KeywordInsight()
        self.client = client
        self.available = client is not None
        if client is None and mode != "off":
            try:
                kwargs = {"timeout": timeout, "max_retries": 1}
                self.client = anthropic.Anthropic(api_key=api_key, **kwargs) if api_key else anthropic.Anthropic(**kwargs)
                self.available = has_credentials(api_key)
            except Exception as error:  # no credentials at all
                log.info("Claude insight off: %s", type(error).__name__)
                self.available = False

    def extract(self, transcript: list[dict], *, language: str, now: datetime | date | None = None,
                simulated: bool = False) -> dict | None:
        raw = keyword_insight(transcript, language=language, now=now)
        if raw is None or not heard_reason(transcript):  # no reason heard: nothing to ask Claude
            return None
        fallback = ground(raw, transcript, keyword_reason=raw["reason"])
        if not self.available or self.mode == "off" or (self.mode == "hybrid" and simulated):
            return fallback
        started = time.perf_counter()
        try:
            data, served_by = self._ask(transcript, language, to_date(now))
        except anthropic.APIConnectionError as error:  # includes timeouts
            log.warning("Claude insight: connection failed (%s), using keywords", type(error).__name__)
            return fallback
        except anthropic.RateLimitError:
            log.warning("Claude insight: rate limited, using keywords")
            return fallback
        except anthropic.APIStatusError as error:
            log.warning("Claude insight: HTTP %s, using keywords", error.status_code)
            return fallback
        except (ValueError, KeyError, TypeError, StopIteration) as error:
            log.warning("Claude insight: unusable output (%s), using keywords", type(error).__name__)
            return fallback
        except Exception as error:  # missing credentials and anything else: the call must still finish
            log.warning("Claude insight failed (%s), using keywords", type(error).__name__)
            return fallback
        if data is None:
            log.warning("Claude insight: refused, using keywords")
            return fallback
        insight = ground(self._clean(data, transcript, language, served_by, raw), transcript,
                         keyword_reason=raw["reason"], fallback_quote=raw["quote"])
        log.info("Claude insight in %d ms: %s%s", int((time.perf_counter() - started) * 1000), insight["reason"],
                 f" (needs check: {', '.join(insight['checks'])})" if insight["needs_check"] else "")
        return insight

    def _ask(self, transcript: list[dict], language: str, call_date: date) -> tuple[dict | None, str]:
        lines = [{"speaker": "assistant" if line.get("role") == "agent" else "guest", "state": line.get("state"),
                  "text": scrub(line.get("text") or "")}  # phone numbers masked before anything leaves
                 for line in transcript]
        turn = {"call_language": language, "call_date": call_date.isoformat(), "transcript": lines}
        response = self.client.beta.messages.create(
            **request_options(self.model, self.effort, max_tokens=4000),
            system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": json.dumps(turn, ensure_ascii=False)}],
        )
        if response.stop_reason == "refusal":
            return None, self.model
        text = next(block.text for block in response.content if block.type == "text")
        data = json.loads(text)
        if not isinstance(data, dict) or "reason" not in data:
            raise ValueError("no reason")
        return data, str(getattr(response, "model", None) or self.model)

    @staticmethod
    def _clean(data: dict, transcript: list[dict], language: str, served_by: str, fallback: dict) -> dict:
        def text(key: str, limit: int = 120) -> str | None:
            value = data.get(key)
            value = scrub(value.strip())[:limit] if isinstance(value, str) else ""
            return value or None

        approx = data.get("approx_date")  # a date, never scrubbed (scrub would mask it as a phone number)
        approx = approx.strip() if isinstance(approx, str) and _DATE.fullmatch(approx.strip()) else None
        wants = {"yes": True, "no": False}.get(data.get("wants_callback"))
        if wants is None:
            wants = callback_answer(transcript)
        quote = data.get("quote") if isinstance(data.get("quote"), str) and data["quote"].strip() else fallback["quote"]
        try:
            confidence = max(0.0, min(1.0, float(data.get("confidence"))))
        except (TypeError, ValueError):
            confidence = 0.5
        return {
            "reason": data["reason"] if data["reason"] in REASONS else "other",
            "details": {"dish": text("dish", 60), "branch": text("branch", 60), "approx_date": approx,
                        "note": text("note")},
            "sentiment": data.get("sentiment") if data.get("sentiment") in SENTIMENTS else fallback["sentiment"],
            "summary": text("summary", 300) or fallback["summary"],
            "quote": make_quote([quote])[:QUOTE_MAX],
            "wants_callback": wants,
            "language": language,
            "source": "claude",
            "model": served_by,
            "confidence": round(confidence, 2),
        }


def make_insight_extractor(settings) -> KeywordInsight | ClaudeInsight:
    if settings.insight_llm == "off":
        return KeywordInsight()
    return ClaudeInsight(api_key=settings.anthropic_api_key, model=settings.llm_model, effort=settings.llm_effort,
                         timeout=settings.insight_timeout_sec, mode=settings.insight_llm)
