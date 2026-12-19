"""Placing real outbound calls. Nothing is wired to a carrier yet (see NOTES.md for the recommendation).

A carrier adapter only has to: dial `phone`, then stream the call audio both ways to `voice.VoiceCall`
(16 kHz PCM in, TTS audio out) and post status events to POST /events. Twilio Media Streams and Asterisk
chan_websocket / ARI externalMedia both deliver 8 kHz u-law frames over a WebSocket, which `voice.audio`
already converts.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class Dialed:
    ok: bool
    provider_ref: str | None = None
    detail: str = ""


class Telephony(Protocol):
    name: str

    def dial(self, phone: str, request_id: str, *, max_seconds: int) -> Dialed: ...


class NotConfigured:
    name = "none"

    def dial(self, phone: str, request_id: str, *, max_seconds: int) -> Dialed:
        return Dialed(ok=False, detail="no telephony provider configured (CALL_TELEPHONY=none)")


def make_telephony(kind: str) -> Telephony:
    # Only "none" exists today. Adding a provider = one class with dial() + a media WebSocket route in api.py.
    return NotConfigured()
