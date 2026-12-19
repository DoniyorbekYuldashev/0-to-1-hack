"""Pre-render script lines so agent turns play from the TTS cache (TTS latency ~0).

Agent turns are template lines joined by spaces and the session speaks sentence by sentence, so caching each
template sentence for a request's restaurant name and language covers every turn of that call (only an LLM bridge
sentence can be new).
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from ..timeutil import now_tashkent, parse_time

log = logging.getLogger("outreach_call.prewarm")


def split_sentences(text: str) -> list[str]:
    import re

    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    return parts or [text]


def request_lines(channel, req: dict, langs: tuple[str, ...] | None = None) -> set[tuple[str, str]]:
    """Every sentence the script can say in this call: (sentence, tts language)."""
    from ..dialog.texts import RU, UZ, Facts, render

    if langs is None:
        langs = ("ru",) if req.get("language") == "ru" else ("uz",)
    jobs: set[tuple[str, str]] = set()
    for lang in langs:
        when = parse_time(req.get("send_at")) or now_tashkent()
        facts = Facts.build(lang, channel.restaurant_name(req), req.get("offer"), when)
        for key in (RU if lang == "ru" else UZ):
            if key.endswith("_nodeal"):
                continue
            try:
                speech = render(lang, "latn", [key], facts)[1]
            except (KeyError, IndexError, TypeError, ValueError):  # a deal-only line in a no-discount call
                continue
            jobs.update((s, lang) for s in split_sentences(speech))
    return jobs


def warm(tts, jobs: set[tuple[str, str]], workers: int = 4) -> int:
    def one(job: tuple[str, str]) -> bool:
        try:
            tts.synthesize(*job)
            return True
        except Exception:
            return False

    if not jobs:
        return 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return sum(pool.map(one, sorted(jobs)))
