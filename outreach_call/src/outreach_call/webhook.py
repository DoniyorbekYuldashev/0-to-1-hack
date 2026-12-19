"""Push finished interview results to Refill core (CALL_RESULT_WEBHOOK_URL), so the manager report updates live.

Fire and forget: a background thread, 3 s timeout, never raises; errors are logged without phone numbers.
The payload is the contract Result (with `insight`) plus guest_ref, restaurant_id and campaign_id, never the
transcript.
"""

from __future__ import annotations

import logging
import threading

import httpx

from .privacy import scrub

log = logging.getLogger("outreach_call.webhook")
TIMEOUT_SEC = 3.0


class ResultWebhook:
    def __init__(self, url: str, token: str = "", client: httpx.Client | None = None) -> None:
        self.url = url
        self.token = token
        self.client = client
        self.last_thread: threading.Thread | None = None  # tests join it

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    def post(self, payload: dict) -> threading.Thread | None:
        if not self.enabled:
            return None
        payload = {key: value for key, value in payload.items() if key != "transcript"}
        thread = threading.Thread(target=self._send, args=(payload,), name="refill-webhook", daemon=True)
        self.last_thread = thread
        thread.start()
        return thread

    def _send(self, payload: dict) -> None:
        headers = {"X-Refill-Token": self.token} if self.token else {}
        try:
            if self.client is not None:
                response = self.client.post(self.url, json=payload, headers=headers, timeout=TIMEOUT_SEC)
            else:
                response = httpx.post(self.url, json=payload, headers=headers, timeout=TIMEOUT_SEC)
            if response.status_code >= 400:
                log.warning("result webhook got HTTP %s for request_id=%s", response.status_code,
                            payload.get("request_id"))
        except Exception as error:  # never raise: Refill being down must not affect calls
            log.warning("result webhook failed for request_id=%s: %s %s", payload.get("request_id"),
                        type(error).__name__, scrub(str(error))[:200])
