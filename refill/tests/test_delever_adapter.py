"""Delever MCP adapter safety: read is free, write needs approval, delete/remove is blocked. No network here."""
import pytest

from refill.adapters import delever_mcp as d


@pytest.mark.parametrize("name,kind", [
    ("get_orders", "read"), ("list_customers", "read"), ("search_menu", "read"),
    ("create_promo_code", "write"), ("update_menu_item", "write"), ("send_push", "write"),
    ("delete_order", "blocked"), ("remove_customer", "blocked"),
    ("frobnicate", "write"),  # unknown verbs need approval
])
def test_classify(name, kind):
    assert d.classify(name) == kind


def test_blocked_and_write_refused_before_network(monkeypatch):
    monkeypatch.setattr(d, "_known_tools", lambda: [])
    with pytest.raises(PermissionError):
        d.call_tool_sync("delete_order", {"id": 1})
    with pytest.raises(PermissionError):
        d.call_tool_sync("create_promo_code", {"code": "X"})


def test_pseudonymize_hashes_phone_like_ids():
    g = d.pseudonymize("+998001234567")
    assert g.startswith("dlv_h_") and "998" not in g
    assert d.pseudonymize("+998001234567") == g
    assert d.pseudonymize(12345) == "dlv_12345"
