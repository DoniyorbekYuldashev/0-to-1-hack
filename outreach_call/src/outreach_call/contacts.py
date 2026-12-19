"""Contact resolvers: resolve_contact(restaurant_id, guest_ref) -> {"phone": "+998..."} | None.

The number is fetched right before dialing and dropped after; it is never stored or logged unmasked.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx

Resolver = Callable[[str, str], dict | None]


class FakeResolver:
    """Dry-run, demo and tests: +998 00 000 00 01, 02, ... (not real numbers)."""

    def __init__(self) -> None:
        self._numbers: dict[tuple[str, str], str] = {}

    def __call__(self, restaurant_id: str, guest_ref: str) -> dict:
        key = (restaurant_id, guest_ref)
        number = self._numbers.setdefault(key, f"+998000{len(self._numbers) + 1:06d}")
        return {"phone": number}


class HttpResolver:
    """The resolver Refill core serves (it reads Delever MCP). Same shape as the SMS channel uses."""

    def __init__(self, url: str, client: httpx.Client | None = None) -> None:
        self.url = url
        self.client = client or httpx.Client(timeout=10)

    def __call__(self, restaurant_id: str, guest_ref: str) -> dict | None:
        response = self.client.post(self.url, json={"restaurant_id": restaurant_id, "guest_ref": guest_ref})
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()
