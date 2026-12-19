"""Delever MCP adapter (official `mcp` SDK, Streamable HTTP, Bearer key from .env DELEVER_MCP_KEY).

Morning checklist (once the key is in .env):
  1. `uv run refill delever-discover`  -> saves every tool + JSON schema to refill/data/delever_tools.json
     and a proposed mapping to refill/data/delever_mapping.proposed.json
  2. Copy the proposal to refill/data/delever_mapping.json and fix tool names / field paths.
  3. `uv run refill delever-sync`      -> pulls branches, menu, orders, customers into var/refill_delever.duckdb
  4. `REFILL_SOURCE=delever uv run refill brief` (or set REFILL_SOURCE=delever in .env)

Safety (owner's rule): read-only. Only the exact tool names in refill/delever/guard.py READ_ALLOW can be called;
every write or delete tool is refused in code, with or without approval. The key/token is never printed or logged.
Auth: DELEVER_MCP_KEY (Bearer) if set, otherwise the OAuth sign-in from `uv run refill delever-login`.
The real-data pipeline lives in refill/delever/ (sync, patterns, offers); this module keeps discovery.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from datetime import datetime, timedelta
from typing import Any

import pandas as pd

from ..config import DATA_DIR, VAR_DIR, env
from .base import fill_guests_from_orders, normalize_orders, write_tables

TOOLS_FILE = DATA_DIR / "delever_tools.json"
MAPPING_FILE = DATA_DIR / "delever_mapping.json"
PROPOSED_FILE = DATA_DIR / "delever_mapping.proposed.json"

BLOCKED = re.compile(r"(delete|remove|destroy|drop|purge|wipe|erase|truncate|deactivate|ban)", re.I)
WRITE = re.compile(r"(create|update|set|add|send|post|edit|patch|upsert|assign|apply|change|toggle|publish|cancel|"
                   r"refund|write|insert|import|notify|push|broadcast|enable|disable|approve|reject|start|stop)", re.I)
READ = re.compile(r"^(get|list|search|find|read|fetch|query|count|describe|stats|statistics|report|show|lookup|check|"
                  r"export|analy[sz]e|summary|top)", re.I)


def classify(name: str, description: str = "") -> str:
    """'read' | 'write' | 'blocked'. Unknown verbs count as write (approval needed): safe by default."""
    if BLOCKED.search(name):
        return "blocked"
    if READ.search(name) and not WRITE.search(name.split("_", 1)[0]):
        return "read"
    if WRITE.search(name):
        return "write"
    if BLOCKED.search(description):
        return "blocked"
    return "write"


def _url() -> str:
    return env("DELEVER_MCP_URL", "https://mcp.delever.uz/mcp")


def _key() -> str | None:
    return env("DELEVER_MCP_KEY")


async def _with_client(fn):
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client

    if _key():
        http = create_mcp_http_client(headers={"Authorization": f"Bearer {_key()}"})
    else:
        from ..delever.auth import provider
        http = create_mcp_http_client(auth=provider(_url(), interactive=False))
    async with http:
        async with Client(streamable_http_client(_url(), http_client=http)) as client:
            return await fn(client)


def _result_to_python(res) -> Any:
    sc = getattr(res, "structured_content", None)
    if sc:
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    texts = [c.text for c in (getattr(res, "content", None) or []) if getattr(c, "type", "") == "text"]
    joined = "\n".join(texts)
    try:
        return json.loads(joined)
    except Exception:
        return joined


async def discover() -> dict:
    async def work(client):
        res = await client.list_tools()
        tools = []
        for t in res.tools:
            tools.append({"name": t.name, "description": t.description or "", "kind": classify(t.name, t.description or ""),
                          "input_schema": getattr(t, "input_schema", None),
                          "output_schema": getattr(t, "output_schema", None)})
        return tools

    tools = await _with_client(work)
    TOOLS_FILE.write_text(json.dumps({"discovered_at": datetime.now().isoformat(timespec="seconds"), "url": _url(),
                                      "tools": tools}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    proposal = propose_mapping(tools)
    PROPOSED_FILE.write_text(json.dumps(proposal, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"tools": len(tools), "by_kind": {k: sum(1 for t in tools if t["kind"] == k) for k in ("read", "write", "blocked")},
            "saved": str(TOOLS_FILE), "proposed_mapping": str(PROPOSED_FILE),
            "names": [f"{t['name']} [{t['kind']}]" for t in tools]}


def discover_sync() -> dict:
    return asyncio.run(discover())


async def call_tool(name: str, arguments: dict | None = None, allow_write: bool = False) -> Any:
    from ..delever import guard

    guard.check(name)  # exact read allowlist; allow_write cannot override it
    kinds = {t["name"]: t["kind"] for t in _known_tools()}
    kind = kinds.get(name) or classify(name)
    # the owner may mark a misclassified tool as read in delever_mapping.json ("_read_overrides": [...]);
    # blocked tools can never be unblocked
    if kind == "write" and name in (load_mapping().get("_read_overrides") or []):
        kind = "read"
    if kind == "blocked":
        raise PermissionError(f"Delever tool {name} is blocked (delete/remove)")
    if kind == "write" and not allow_write:
        raise PermissionError(f"Delever tool {name} writes data: request owner approval (kind=delever_write)")

    async def work(client):
        return _result_to_python(await client.call_tool(name, arguments or {}))

    return await _with_client(work)


def call_tool_sync(name: str, arguments: dict | None = None, allow_write: bool = False) -> Any:
    return asyncio.run(call_tool(name, arguments, allow_write))


def _known_tools() -> list[dict]:
    if TOOLS_FILE.exists():
        return json.loads(TOOLS_FILE.read_text(encoding="utf-8")).get("tools", [])
    return []


# ------------------------------------------------------------------ mapping layer

NEEDS = {
    # our need: keywords to find the Delever tool
    "restaurant": ["restaurant", "company", "merchant", "shop", "profile"],
    "branches": ["branch", "branches", "filial", "store", "outlet", "location"],
    "menu": ["menu", "product", "products", "item", "items", "catalog"],
    "orders": ["order", "orders", "sale", "sales", "check", "receipt"],
    "order_items": ["order_item", "order_items", "order_products", "order_detail"],
    "customers": ["customer", "customers", "client", "clients", "guest", "user", "users"],
    "customer_contact": ["customer", "client", "phone", "contact"],
    "stop_list": ["stop", "stoplist", "stop_list", "unavailable", "availability"],
    "promo_create": ["promo", "promocode", "coupon", "discount"],
    "push_send": ["push", "notification", "notify", "broadcast", "mailing"],
}


def propose_mapping(tools: list[dict]) -> dict:
    """Best-guess tool per need by keyword score; field maps are templates to fix by hand."""
    out: dict[str, Any] = {"_note": "copy to delever_mapping.json and fix tool names, args and field paths"}
    for need, kws in NEEDS.items():
        want_write = need in ("promo_create", "push_send")
        scored = []
        for t in tools:
            if (t["kind"] == "write") != want_write or t["kind"] == "blocked":
                continue
            text = (t["name"] + " " + t["description"]).lower()
            score = sum(2 if k in t["name"].lower() else 1 for k in kws if k in text)
            if score:
                scored.append((score, t["name"]))
        scored.sort(reverse=True)
        out[need] = {"tool": scored[0][1] if scored else None, "candidates": [n for _, n in scored[:5]],
                     "args": {}, "items_path": "", "fields": TEMPLATE_FIELDS.get(need, {})}
    return out


TEMPLATE_FIELDS = {
    "branches": {"branch_id": "id", "name": "name", "district": "address"},
    "menu": {"item_id": "id", "name": "name", "category": "category.name", "price_uzs": "price", "cost_uzs": "cost_price"},
    "orders": {"order_id": "id", "guest_ref": "customer_id", "branch_id": "branch_id", "created_at": "created_at",
               "status": "status", "subtotal_uzs": "sub_total", "discount_uzs": "discount", "total_uzs": "total_price",
               "promo_code": "promocode", "source": "source"},
    "order_items": {"order_id": "order_id", "item_id": "product_id", "qty": "quantity", "price_uzs": "price"},
    "customers": {"guest_ref": "id", "language": "language", "consent_sms": "sms_agreement",
                  "consent_push": "push_enabled", "consent_telegram": "telegram_id"},
    "customer_contact": {"phone": "phone"},
    "stop_list": {"branch_id": "branch_id", "item_id": "product_id"},
}


def load_mapping() -> dict:
    if MAPPING_FILE.exists():
        return json.loads(MAPPING_FILE.read_text(encoding="utf-8"))
    return {}


MAPPING = load_mapping()


def _get(obj: Any, path: str) -> Any:
    if not path:
        return obj
    for part in path.split("."):
        if obj is None:
            return None
        if isinstance(obj, list):
            try:
                obj = obj[int(part)]
            except (ValueError, IndexError):
                return None
        else:
            obj = obj.get(part) if isinstance(obj, dict) else None
    return obj


def _rows(need: str, mapping: dict, fmt: dict | None = None, max_pages: int = 200) -> pd.DataFrame:
    m = mapping.get(need) or {}
    if not m.get("tool"):
        return pd.DataFrame()
    args = {k: (v.format(**(fmt or {})) if isinstance(v, str) else v) for k, v in (m.get("args") or {}).items()}
    page_param, rows = m.get("page_param"), []
    page = m.get("page_start", 1)
    for _ in range(max_pages if page_param else 1):
        a = {**args, **({page_param: page} if page_param else {})}
        data = call_tool_sync(m["tool"], a)
        items = _get(data, m.get("items_path", "")) or []
        if isinstance(items, dict):
            items = [items]
        for it in items:
            rows.append({col: _get(it, path) for col, path in (m.get("fields") or {}).items()})
        if not page_param or not items:
            break
        page += 1
    return pd.DataFrame(rows)


def pseudonymize(customer_id: Any) -> str:
    """Delever customer id -> guest_ref. If the id looks like a phone number, hash it (no phones in our DB)."""
    s = str(customer_id)
    digits = re.sub(r"[\s\-().]", "", s)  # "+998 00 123-45-67" is a phone number too
    if re.fullmatch(r"\+?\d{9,15}", digits):
        s = digits
        salt = env("REFILL_GUEST_SALT", "refill")
        return "dlv_h_" + hashlib.sha256(f"{salt}:{s}".encode()).hexdigest()[:16]
    return f"dlv_{s}"


class DeleverSource:
    """Pull Delever data through MCP into the local Refill data model (var/refill_delever.duckdb)."""

    def __init__(self, mapping: dict | None = None, days: int = 365):
        self.mapping = mapping or load_mapping()
        self.days = days

    def load(self, path=None) -> dict:
        if not self.mapping:
            raise RuntimeError("no refill/data/delever_mapping.json yet: run `uv run refill delever-discover` first")
        end = datetime.now()
        fmt = {"start": (end - timedelta(days=self.days)).strftime("%Y-%m-%d"), "end": end.strftime("%Y-%m-%d")}
        rid = env("DELEVER_RESTAURANT_ID", "delever")
        settings = self.mapping.get("_settings", {})
        courier = int(settings.get("courier_cost_uzs", 0))
        cost_ratio = float(settings.get("default_cost_ratio", 0.35))
        branches = _rows("branches", self.mapping, fmt)
        menu = _rows("menu", self.mapping, fmt)
        orders = _rows("orders", self.mapping, fmt)
        items = _rows("order_items", self.mapping, fmt)
        customers = _rows("customers", self.mapping, fmt)
        if orders.empty:
            raise RuntimeError("Delever returned no orders with the current mapping")
        orders["guest_ref"] = orders["guest_ref"].map(pseudonymize)
        orders["restaurant_id"] = rid
        orders = normalize_orders(orders, courier, cost_ratio)
        if not customers.empty:
            customers["guest_ref"] = customers["guest_ref"].map(pseudonymize)
            for c in ("consent_sms", "consent_push", "consent_telegram", "consent_call"):
                if c in customers:
                    customers[c] = customers[c].map(lambda v: bool(v) and str(v).lower() not in ("0", "false", "none", ""))
        guests = fill_guests_from_orders(orders, rid, customers if not customers.empty else None)
        if not menu.empty:
            menu["restaurant_id"] = rid
            menu["cost_uzs"] = menu.get("cost_uzs", pd.Series(dtype=float)).fillna(menu["price_uzs"] * cost_ratio)
            menu["price_uzs"] = menu["price_uzs"].astype(float).round().astype("int64")
            menu["cost_uzs"] = menu["cost_uzs"].astype(float).round().astype("int64")
        if branches.empty:
            branches = pd.DataFrame({"branch_id": orders["branch_id"].dropna().unique()})
            branches["name"] = branches["branch_id"]
        branches["restaurant_id"] = rid
        restaurants = pd.DataFrame([{"restaurant_id": rid, "name": settings.get("restaurant_name", rid),
                                     "margin_floor_pct": float(settings.get("margin_floor_pct", 0.30)),
                                     "courier_cost_uzs": courier, "source": "delever"}])
        tables = {"restaurants": restaurants, "branches": branches, "menu_items": menu, "guests": guests,
                  "orders": orders, "order_items": items}
        counts = write_tables(tables, path or (VAR_DIR / "refill_delever.duckdb"))
        return {"written": counts, "db": str(path or (VAR_DIR / "refill_delever.duckdb")),
                "next": "set REFILL_SOURCE=delever, then `uv run refill train` and `uv run refill brief`"}
