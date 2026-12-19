"""Contact resolution at send time. Phone numbers are never stored or logged unmasked.

resolve_contact(restaurant_id, guest_ref) -> {"phone": "+998..."} | {"telegram_chat_id": 123} | None
"""
from __future__ import annotations

import hashlib
import re
from typing import Protocol


class ContactResolver(Protocol):
    def resolve_contact(self, restaurant_id: str, guest_ref: str) -> dict | None: ...


def mask_phone(phone: str | None) -> str:
    """'+998001234567' -> '+998 00 *** ** 67'"""
    if not phone:
        return "-"
    d = re.sub(r"\D", "", phone)
    if len(d) < 6:
        return "***"
    return f"+{d[:3]} {d[3:5]} *** ** {d[-2:]}"


class FakeResolver:
    """Dry-run / tests: deterministic fake numbers in the +998 00 ... range (not a real operator code)."""

    def resolve_contact(self, restaurant_id: str, guest_ref: str) -> dict | None:
        h = int(hashlib.sha1(f"{restaurant_id}:{guest_ref}".encode()).hexdigest()[:8], 16)
        return {"phone": f"+99800{h % 10_000_000:07d}", "telegram_chat_id": None}


class DeleverResolver:
    """Real resolver: reads the guest's phone from Delever MCP at send time.

    The Delever tool name and field are filled in once the MCP key arrives (see NOTES.md).
    The result is used for one send and dropped; never written to DB or logs.
    """

    def __init__(self, tool_name: str | None = None, phone_field: str = "phone"):
        from ..adapters.delever_mcp import MAPPING

        self.tool_name = tool_name or MAPPING.get("customer_contact", {}).get("tool")
        self.phone_field = phone_field

    def resolve_contact(self, restaurant_id: str, guest_ref: str) -> dict | None:
        if not self.tool_name:
            raise RuntimeError("Delever contact tool not mapped yet: run `uv run refill delever-discover` and fill MAPPING")
        from ..adapters.delever_mcp import call_tool_sync

        customer_id = guest_ref.removeprefix("dlv_")
        res = call_tool_sync(self.tool_name, {"customer_id": customer_id, "restaurant_id": restaurant_id})
        phone = (res or {}).get(self.phone_field) if isinstance(res, dict) else None
        return {"phone": phone} if phone else None


def default_resolver(dry_run: bool) -> ContactResolver:
    """Dry-run uses fake numbers; live sends must use the real resolver (never fall back to fakes)."""
    return FakeResolver() if dry_run else DeleverResolver()
