"""Strict read-only guard for the Delever MCP: an exact allowlist, nothing else ever runs.

The owner's rule: never call write or delete tools on Delever. A regex on verbs is not enough (a tool named
`activate_product` writes), so only names listed here can be called. Reads that return secrets or staff data
(bot tokens, kiosk passwords, website settings, staff users, courier names) are not listed either.
"""
from __future__ import annotations

READ_ALLOW: frozenset[str] = frozenset({
    # tenant and reference lists
    "get_restaurant", "get_branches", "get_sources", "get_order_types", "get_payment_types",
    "get_working_hours", "get_branch_working_hours", "get_branch_working_time", "get_branch_delivery_time",
    "get_delivery_zones", "get_delivery_zone",
    # orders and reports
    "search_orders", "get_order", "get_branch_orders_with_products", "get_order_report",
    "get_order_daily_report", "get_main_report", "get_branch_report",
    # menu and catalog
    "get_menu", "get_menu_products", "get_menu_product", "search_products", "get_product",
    "search_categories", "get_category",
})

# Read tools we deliberately never call: they return credentials, staff accounts or bulk personal data.
NEVER_READ: frozenset[str] = frozenset({
    "get_tg_bot", "get_bot_settings", "get_kiosk", "get_kiosks", "get_website_settings",
    "get_website_settings_schema", "search_shipper_users", "get_courier_report",
    "search_clients", "get_client",
})


class DeleverWriteRefused(PermissionError):
    """Raised for any Delever tool that is not on the read allowlist."""


def check(name: str) -> None:
    if name in NEVER_READ:
        raise DeleverWriteRefused(f"Delever tool {name} is not used by Refill (secrets, staff or bulk personal data)")
    if name not in READ_ALLOW:
        raise DeleverWriteRefused(f"Delever tool {name} is not on Refill's read-only allowlist: refused")


def kind(name: str) -> str:
    """'read' for allowlisted tools, 'refused' for everything else (write, delete, unknown, sensitive)."""
    return "read" if name in READ_ALLOW else "refused"
