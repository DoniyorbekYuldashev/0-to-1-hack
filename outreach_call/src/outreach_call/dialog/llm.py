"""Claude as the call's ear: it classifies the guest's reply and may add one short, fact-free bridge sentence.

It never writes offers, prices, discounts, times or promo codes: the script (texts.py) says all of those, and
`safe_bridge` drops any LLM sentence that carries a digit or money/offer words. Any failure (no credentials,
timeout, refusal, bad JSON) falls back to the keyword matcher, so a call never stalls on the LLM.
"""

from __future__ import annotations

import json
import logging
import re
import time

import anthropic

from .nlu import INTENTS, OBJECTIONS, QUESTIONS, KeywordNLU, Understanding

log = logging.getLogger("outreach_call.llm")

SYSTEM_PROMPT = """You are the listening part of a short outbound phone call made by an AI assistant on behalf of a
restaurant in Uzbekistan. The guest agreed to receive calls. The call follows a fixed script that the program
controls; you do not write the script lines. Your only job on each turn is to read what the guest just said
(a speech-to-text transcript in Uzbek - Latin or Cyrillic - or Russian, often with recognition errors and mixed
languages) and classify it.

Script states:
- greet: the assistant said hello, disclosed it is an AI assistant, said the call is recorded, and asked if the
  guest has a minute.
- offer: the assistant made the restaurant's offer and asked whether the guest will order.
- after_objection: the assistant answered one objection and asked again.
- confirm: the guest agreed; the assistant gave the promo code and asked whether to repeat it.

Intents:
- yes: agrees (can talk now / will order / wants the code repeated).
- no: declines without a reason.
- busy_later: cannot talk now, asks to be called another time.
- opt_out: does not want any more calls from this restaurant ("don't call me", "remove my number", "stop").
  If there is any doubt between opt_out and something else, choose opt_out.
- objection: gives a reason not to order. Set objection to one of: price (too expensive, no money),
  no_time (busy, no time), not_hungry (already ate, not hungry, on a diet), bad_experience (complaint about a
  previous order), other.
- question: asks something. Set question to one of: who_are_you (who is calling, is this a robot),
  offer_details (which dish, what discount), validity (until when, which hours), promo_code (what is the code,
  repeat it), how_to_order (how or where to order, delivery), other.
- unclear: noise, a fragment, or meaning you cannot tell.

bridge: optional. When the intent is objection, you may write ONE short, warm sentence in the guest's language
(Uzbek Latin for Uzbek, Russian for Russian) that acknowledges the guest's feeling, at most 12 words, e.g.
"Sizni tushunaman, bu juda muhim." or "Понимаю вас, это важно." It must not contain any number, price, discount,
time, date, promo code, dish, promise, or claim about the restaurant, menu or delivery, and must not ask a
question. Otherwise set bridge to an empty string.

Answer only with the JSON object the schema describes."""

SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": list(INTENTS[:-1])},  # silence is decided in code
        "objection": {"type": "string", "enum": [*OBJECTIONS, "none"]},
        "question": {"type": "string", "enum": [*QUESTIONS, "none"]},
        "bridge": {"type": "string"},
    },
    "required": ["intent", "objection", "question", "bridge"],
    "additionalProperties": False,
}

# Words that would make a bridge sentence a factual claim about the offer. Digits are refused too.
_BANNED = re.compile(
    r"\d|%|foiz|so'?m\b|sum\b|chegirma|promo|kod|bepul|tekin|aksiya|yetkaz|dostavka|soat|"
    r"процент|сум|скидк|промокод|код|бесплатн|акци|доставк|час|руб",
    re.IGNORECASE,
)


# Models that accept the server-side refusal fallback (Haiku 5.5 has none: its refusal falls back to keywords).
FALLBACK_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2")
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def request_options(model: str, effort: str, *, max_tokens: int) -> dict:
    """Model-specific request fields. Haiku 5.5 runs with thinking off (fastest); Opus 5.5 cannot turn it off."""
    options: dict = {"model": model, "max_tokens": max_tokens}
    if "haiku" in model and effort in ("low", "medium", "high"):
        options["thinking"] = {"type": "disabled"}
        options["max_tokens"] = min(max_tokens, 400)
    if model in FALLBACK_MODELS:
        options.update(betas=[FALLBACK_BETA], fallbacks="default")
    return options


def safe_bridge(text: str | None) -> str | None:
    text = (text or "").strip()
    if not text or len(text) > 100 or "?" in text or _BANNED.search(text):
        return None
    if len(re.findall(r"[.!]", text.rstrip(".!"))) > 0:  # one sentence only
        return None
    return text


class ClaudeNLU:
    """Hybrid by default: clear short replies are decided by keywords (no LLM latency), the rest by Claude."""

    name = "claude"

    def __init__(self, *, api_key: str = "", model: str = "claude-haiku-5-5", effort: str = "low",
                 timeout: float = 2.0, mode: str = "hybrid", client: anthropic.Anthropic | None = None) -> None:
        self.model = model
        self.effort = effort
        self.mode = mode
        self.keywords = KeywordNLU()
        self.client = client
        self.available = client is not None
        if client is None and mode != "off":
            try:
                kwargs = {"timeout": timeout, "max_retries": 0}  # a retry would blow the turn's latency budget
                self.client = anthropic.Anthropic(api_key=api_key, **kwargs) if api_key else anthropic.Anthropic(**kwargs)
                self.available = bool(api_key) or self._has_ambient_credentials()
            except Exception as error:  # no credentials at all
                log.info("Claude NLU off: %s", type(error).__name__)
                self.available = False

    @staticmethod
    def _has_ambient_credentials() -> bool:
        import os

        return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
                    or os.environ.get("ANTHROPIC_PROFILE"))

    def understand(self, utterance: str, state: str = "", *, language: str = "uz", last_agent_line: str = "",
                   **_: object) -> Understanding:
        guess = self.keywords.understand(utterance, state)
        if guess.intent in ("silence", "opt_out") or not self.available or self.mode == "off":
            return guess
        if self.mode == "hybrid" and guess.confident:
            return guess
        started = time.perf_counter()
        try:
            data = self._ask(utterance, state, language, last_agent_line, guess)
        except (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.APIStatusError) as error:
            log.warning("Claude NLU failed (%s), using keywords", type(error).__name__)
            guess.source = "keywords (llm failed)"
            return guess
        except (ValueError, KeyError, StopIteration) as error:
            log.warning("Claude NLU returned unusable output (%s), using keywords", type(error).__name__)
            guess.source = "keywords (llm output)"
            return guess
        ms = int((time.perf_counter() - started) * 1000)
        if data is None:
            guess.source = "keywords (llm refused)"
            guess.ms = ms
            return guess
        intent = data["intent"] if data["intent"] in INTENTS else "unclear"
        result = Understanding(
            intent=intent,
            objection=(data["objection"] if data["objection"] in OBJECTIONS else "other") if intent == "objection" else None,
            question=(data["question"] if data["question"] in QUESTIONS else "other") if intent == "question" else None,
            bridge=safe_bridge(data.get("bridge")) if intent == "objection" else None,
            source=f"claude ({self.model})",
            ms=ms,
            matched=guess.matched,
        )
        return result

    def _ask(self, utterance: str, state: str, language: str, last_agent_line: str, guess: Understanding) -> dict | None:
        turn = {
            "state": state,
            "call_language": language,
            "assistant_just_said": last_agent_line,
            "guest_said": utterance,
            "keyword_hint": guess.intent if guess.intent != "unclear" else None,
        }
        response = self.client.beta.messages.create(
            **request_options(self.model, self.effort, max_tokens=2000),
            system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": json.dumps(turn, ensure_ascii=False)}],
        )
        if response.stop_reason == "refusal":
            return None
        text = next(block.text for block in response.content if block.type == "text")
        data = json.loads(text)
        if not isinstance(data, dict) or "intent" not in data:
            raise ValueError("no intent")
        return data


def make_nlu(settings) -> KeywordNLU | ClaudeNLU:
    if settings.llm_mode == "off":
        return KeywordNLU()
    nlu = ClaudeNLU(api_key=settings.anthropic_api_key, model=settings.turn_llm_model,
                    effort=settings.turn_llm_effort, timeout=settings.turn_llm_timeout_sec, mode=settings.llm_mode)
    return nlu if nlu.available else KeywordNLU()
