"""Pull real Delever data (read-only) into var/qayt_delever.duckdb, without personal data.

Per active branch and business day: get_branch_orders_with_products (lines, discounts, payment type),
plus search_orders per day (order source), plus each branch menu's stop list. In memory, every client_id becomes a
salted hash (guest_ref) and names/phones/addresses/comments are dropped before anything is written.

Tables written:
  dlv_orders, dlv_items, dlv_branches, dlv_stoplist, dlv_meta   (Delever-shaped, for patterns and offers)
  restaurants, branches, menu_items, guests, orders, order_items (Refill's canonical model, for the existing agent)
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from .. import db
from ..config import VAR_DIR, env

DB_FILE = "qayt_delever.duckdb"
STATUS = {"e665273d-5415-4243-a329-aee410e39465": "finished", "b5d1aa93-bccd-40bb-ae29-ea5a85a2b1d1": "cancelled"}
AGG_HINTS = ("yandex", "яндекс", "uzum", "wolt", "express24", "glovo", "bolt", "chocofood", "melissa", "мелиса")
SOURCE_TO_CHANNEL = {"bot": "telegram", "app": "app", "ios": "app", "android": "app", "website": "website",
                     "admin_panel": "call_center", "kiosk": "kiosk", "hall": "hall", "kassa": "hall", "qr": "hall"}
PACKAGING_HINTS = ("пакет", "paket", "соус", "sous", "приборы", "салфет", "bag")


def db_path() -> Path:
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    return VAR_DIR / DB_FILE


def _salt() -> str:
    s = env("QAYT_GUEST_SALT")
    if s:
        return s
    f = VAR_DIR / "guest_salt"
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        f.write_text(secrets.token_hex(16), encoding="utf-8")
    return f.read_text(encoding="utf-8").strip()


def guest_ref(client_id: Any, salt: str) -> str:
    return "dlv_" + hmac.new(salt.encode(), str(client_id).encode(), hashlib.sha256).hexdigest()[:16]


def _is_agg_name(name: Any, agg_names: set[str]) -> bool:
    n = str(name or "").strip().lower()
    return bool(n) and (n in agg_names or any(h in n for h in AGG_HINTS))


def is_packaging(name: str, price: float) -> bool:
    n = (name or "").lower()
    return price <= 5000 or any(h in n for h in PACKAGING_HINTS)


async def _pages(reader, tool: str, args: dict, items_key: str, limit: int, max_pages: int = 400) -> list[dict]:
    out, page = [], 1
    while page <= max_pages:
        data = await reader.call(tool, {**args, "limit": limit, "page": page}) or {}
        items = data.get(items_key) or []
        out.extend(items)
        more = data.get("has_more")
        if more is False or (more is None and len(items) < limit) or not items:
            break
        page += 1
    return out


async def pull(reader, days: int = 30, today: date | None = None,
               progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Read everything needed from Delever. Returns raw-but-anonymized frames (no PII) and metadata."""
    say = progress or (lambda m: None)
    today = today or (datetime.now() - timedelta(hours=5)).date()  # business day starts 05:00
    day_list = [today - timedelta(days=i) for i in range(days - 1, -1, -1)]
    salt = _salt()

    rest = await reader.call("get_restaurant") or {}
    branches = (await reader.call("get_branches", {"limit": 100}) or {}).get("items", [])
    sources = (await reader.call("get_sources", {"type": "all", "limit": 100}) or {}).get("items", [])
    pays = (await reader.call("get_payment_types", {"limit": 100}) or {}).get("items", [])
    active = [b for b in branches if b.get("is_active", False)]
    agg_names = {str(s.get("name", "")).lower() for s in sources if s.get("type") == "aggregator"}
    agg_names |= {str(p.get("name", "")).lower() for p in pays if _is_agg_name(p.get("name"), set())}
    say(f"{rest.get('name')}: {len(active)} active branches, {days} days")

    # orders with lines, per branch x day (pages inside are sequential, tasks run in parallel)
    async def branch_day(b, d):
        return b["id"], await _pages(reader, "get_branch_orders_with_products",
                                     {"branch_id": b["id"], "from": d.isoformat(), "to": (d + timedelta(days=1)).isoformat()},
                                     "orders", 50)

    async def day_headers(d):
        return await _pages(reader, "search_orders", {"from": d.isoformat(), "to": (d + timedelta(days=1)).isoformat()},
                            "items", 100)

    async def stoplist(b):
        if not b.get("menu_id"):
            return b["id"], []
        return b["id"], await _pages(reader, "get_menu_products", {"menu_id": b["menu_id"], "status": False},
                                     "items", 100, max_pages=20)

    raw_orders: list[tuple[str, dict]] = []
    jobs = [branch_day(b, d) for d in day_list for b in active]
    for i in range(0, len(jobs), 40):
        for bid, orders in await asyncio.gather(*jobs[i:i + 40]):
            raw_orders.extend((bid, o) for o in orders)
        say(f"orders: {len(raw_orders)} read ({reader.calls} calls)")
    source_of: dict[str, str] = {}
    for hs in await asyncio.gather(*[day_headers(d) for d in day_list]):
        for h in hs:
            source_of[str(h.get("order_id") or h.get("id"))] = str(h.get("source") or "")
    stops = await asyncio.gather(*[stoplist(b) for b in active])
    say(f"read done: {len(raw_orders)} orders, {reader.calls} calls")

    # ---- anonymize in memory: names/phones/addresses/comments never leave this function
    pseudo_ids: set[str] = set()
    for _, o in raw_orders:
        if _is_agg_name(o.get("client_name"), agg_names):
            pseudo_ids.add(str(o.get("client_id")))
    orders_rows, item_rows = [], []
    for bid, o in raw_orders:
        oid = str(o.get("order_id"))
        cid = str(o.get("client_id") or "")
        src = source_of.get(oid, "")
        dtype = str(o.get("delivery_type") or "")
        channel = "aggregator" if dtype == "aggregator" or src == "aggregator" else "own"
        lines = o.get("products") or []
        line_disc = sum(-float(p.get("discount_price") or 0) for p in lines)
        order_disc = -float(o.get("discount_price") or 0)
        names = sorted({str(d.get("name")) for p in lines for d in (p.get("discounts") or []) if d.get("name")})
        created = pd.to_datetime(o.get("created_at"))
        orders_rows.append({
            "order_id": oid, "branch_id": str(o.get("branch_id") or bid), "created_at": created,
            "business_day": (created - timedelta(hours=5)).date(), "hour": created.hour, "weekday": created.weekday(),
            "status": STATUS.get(str(o.get("status_id")), "other"), "delivery_type": dtype, "channel": channel,
            "aggregator": str(o.get("payment_type")) if channel == "aggregator" else None,
            "source": src or None, "own_channel": SOURCE_TO_CHANNEL.get(src) if channel == "own" else None,
            "payment_type": o.get("payment_type"), "total_uzs": float(o.get("order_amount") or 0),
            "subtotal_uzs": float(sum(float(p.get("price") or 0) * float(p.get("quantity") or 0) for p in lines)),
            "discount_order_uzs": order_disc, "discount_lines_uzs": line_disc,
            "discount_uzs": order_disc + line_disc, "has_discount": (order_disc + line_disc) > 0,
            "discount_names": ", ".join(names) or None, "delivery_price": float(o.get("delivery_price") or 0),
            "n_lines": len(lines), "guest_ref": guest_ref(cid, salt) if cid else None,
            "guest_pseudo": cid in pseudo_ids or not cid,
        })
        for p in lines:
            item_rows.append({
                "order_id": oid, "product_id": str(p.get("product_id")), "name": str(p.get("name") or ""),
                "qty": float(p.get("quantity") or 0), "unit_price": float(p.get("price") or 0),
                "line_total": float(p.get("total_amount") or 0), "line_discount_uzs": -float(p.get("discount_price") or 0),
                "discount_names": ", ".join(sorted({str(d.get("name")) for d in (p.get("discounts") or []) if d.get("name")})) or None,
            })
    branch_rows = [{"branch_id": b["id"], "name": b.get("name"), "is_active": bool(b.get("is_active", False)),
                    "open_time": b.get("open_time") or b.get("work_hour_start"),
                    "close_time": b.get("close_time") or b.get("work_hour_end"),
                    "lat": (b.get("location") or {}).get("lat"), "lon": (b.get("location") or {}).get("long"),
                    "delivery_time": b.get("delivery_time"), "orders_limit": b.get("orders_limit"),
                    "menu_id": b.get("menu_id")} for b in branches]
    stop_rows = [{"branch_id": bid, "product_id": str(p.get("product_id")), "name": p.get("name")}
                 for bid, ps in stops for p in ps]
    meta = {"restaurant": rest.get("name"), "currency": (rest.get("country") or {}).get("currency", "UZS"),
            "synced_at": datetime.now().isoformat(timespec="seconds"), "days": days,
            "first_day": day_list[0].isoformat(), "last_day": day_list[-1].isoformat(), "calls": reader.calls,
            "branches_active": len(active), "aggregator_names": sorted(agg_names),
            "sources": sorted({s for s in source_of.values() if s})}
    return {"orders": pd.DataFrame(orders_rows), "items": pd.DataFrame(item_rows),
            "branches": pd.DataFrame(branch_rows), "stoplist": pd.DataFrame(stop_rows), "meta": meta}


def _canonical(frames: dict, cost_ratio: float) -> dict[str, pd.DataFrame]:
    """Map Delever frames onto Refill's canonical tables so the existing agent (quiet hours, win-back) runs on them."""
    from ..adapters.base import fill_guests_from_orders, normalize_orders

    o = frames["orders"]
    rid = "delever"
    meta = frames["meta"]
    o = o[(o["status"] != "other") & o["guest_ref"].notna()].copy()
    co = pd.DataFrame({
        "order_id": o["order_id"], "restaurant_id": rid, "branch_id": o["branch_id"], "guest_ref": o["guest_ref"],
        "created_at": o["created_at"], "status": o["status"].map({"finished": "delivered", "cancelled": "cancelled"}),
        "subtotal_uzs": o["subtotal_uzs"].where(o["subtotal_uzs"] > 0, o["total_uzs"] + o["discount_uzs"]),
        "discount_uzs": o["discount_uzs"], "total_uzs": o["total_uzs"],
        "source": o["own_channel"].fillna(o["channel"]),
    })
    co = normalize_orders(co, 0, cost_ratio)
    # aggregator guests and shared aggregator accounts are not ours to contact
    guests = fill_guests_from_orders(co, rid)
    pseudo = set(o.loc[o["guest_pseudo"], "guest_ref"])
    guests.loc[guests["guest_ref"].isin(pseudo), ["consent_push", "consent_telegram"]] = False
    it = frames["items"]
    menu = (it.groupby("product_id").agg(name=("name", "last"), price_uzs=("unit_price", "median")).reset_index()
            .rename(columns={"product_id": "item_id"}))
    menu["restaurant_id"] = rid
    menu["price_uzs"] = menu["price_uzs"].round().astype("int64")
    menu["cost_uzs"] = (menu["price_uzs"] * cost_ratio).round().astype("int64")
    oi = it[it["order_id"].isin(set(co["order_id"]))].rename(columns={"product_id": "item_id"})
    oi = pd.DataFrame({"order_id": oi["order_id"], "item_id": oi["item_id"], "qty": oi["qty"].round().astype("int64"),
                       "price_uzs": oi["unit_price"].round().astype("int64"),
                       "cost_uzs": (oi["unit_price"] * cost_ratio).round().astype("int64")})
    b = frames["branches"]
    b = b[b["is_active"]]

    def hour(t, default):
        try:
            h = int(str(t).split(":")[0])
            return h if h > 0 else 24
        except Exception:
            return default

    branches = pd.DataFrame({"branch_id": b["branch_id"], "restaurant_id": rid, "name": b["name"],
                             "open_hour": [hour(t, 9) for t in b["open_time"]],
                             "close_hour": [min(24, hour(t, 24)) if hour(t, 24) > hour(ot, 9) else 24
                                            for t, ot in zip(b["close_time"], b["open_time"])]})
    restaurants = pd.DataFrame([{"restaurant_id": rid, "name": meta.get("restaurant") or "Delever",
                                 "currency": meta.get("currency", "UZS"), "margin_floor_pct": 0.30,
                                 "courier_cost_uzs": 0, "source": "delever"}])
    return {"restaurants": restaurants, "branches": branches, "menu_items": menu, "guests": guests,
            "orders": co, "order_items": oi}


def write(frames: dict, path: Path | None = None, cost_ratio: float | None = None) -> dict:
    from ..adapters.base import write_tables

    path = path or db_path()
    cost_ratio = float(cost_ratio if cost_ratio is not None else env("QAYT_FOOD_COST_RATIO", "0.35"))
    counts = write_tables(_canonical(frames, cost_ratio), path)
    con = db.connect(path)
    with db._lock:
        for name in ("orders", "items", "branches", "stoplist"):
            df = frames[name]
            if df is None or df.empty:
                df = pd.DataFrame({"_empty": pd.Series(dtype=str)})
            con.register("_f", df)
            con.execute(f"CREATE OR REPLACE TABLE dlv_{name} AS SELECT * FROM _f")
            con.unregister("_f")
            counts[f"dlv_{name}"] = len(frames[name])
        meta = {**frames["meta"], "food_cost_ratio": cost_ratio,
                "pseudo_guests": int(frames["orders"].loc[frames["orders"]["guest_pseudo"], "guest_ref"].nunique())
                if len(frames["orders"]) else 0}
        con.execute("CREATE OR REPLACE TABLE dlv_meta (k VARCHAR, v VARCHAR)")
        con.executemany("INSERT INTO dlv_meta VALUES (?, ?)", [(k, json.dumps(v, default=str)) for k, v in meta.items()])
    return {"db": str(path), "written": counts}


async def sync(days: int = 30, fixture: bool = False, interactive: bool = False, concurrency: int = 4,
               progress: Callable[[str], None] | None = None, path: Path | None = None) -> dict:
    from .client import Reader, open_reader

    if fixture:
        from .fixture import FakeDelever
        frames = await pull(Reader(FakeDelever(days=days), concurrency), days=days, progress=progress)
        frames["meta"]["fixture"] = True
    else:
        async with open_reader(interactive=interactive, concurrency=concurrency) as reader:
            frames = await pull(reader, days=days, progress=progress)
    out = write(frames, path)
    out["orders"] = int(len(frames["orders"]))
    out["restaurant"] = frames["meta"].get("restaurant")
    out["calls"] = frames["meta"].get("calls")
    return out


def load_meta(con) -> dict:
    try:
        return {k: json.loads(v) for k, v in con.execute("SELECT k, v FROM dlv_meta").fetchall()}
    except Exception:
        return {}
