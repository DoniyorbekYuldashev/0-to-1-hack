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


def net_salt() -> str:
    """The network salt. In the story it belongs to Delever, which links one person across its restaurants."""
    s = env("QAYT_NETWORK_SALT")
    if s:
        return s
    f = VAR_DIR / "network_salt"
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        f.write_text(secrets.token_hex(16), encoding="utf-8")
    return f.read_text(encoding="utf-8").strip()


def net_ref(phone_digits: str, salt: str) -> str:
    return "net_" + hmac.new(salt.encode(), phone_digits.encode(), hashlib.sha256).hexdigest()[:16]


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
               progress: Callable[[str], None] | None = None, net_salt: str | None = None,
               with_stoplist: bool = True) -> dict[str, Any]:
    """Read everything needed from Delever. Returns raw-but-anonymized frames (no PII) and metadata.

    net_salt (network mode only): also derive net_ref = HMAC(network salt, phone) per client, from phones seen on
    the restaurant's own-channel orders (aggregators pass relay numbers), plus the network consent flag. The phone
    itself never leaves this function.
    """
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
    distance_of: dict[str, float] = {}
    for hs in await asyncio.gather(*[day_headers(d) for d in day_list]):
        for h in hs:
            hid = str(h.get("order_id") or h.get("id"))
            source_of[hid] = str(h.get("source") or "")
            if h.get("delivery_distance_km") is not None:
                distance_of[hid] = float(h["delivery_distance_km"])
    stops = await asyncio.gather(*[stoplist(b) for b in active]) if with_stoplist else []
    say(f"read done: {len(raw_orders)} orders, {reader.calls} calls")

    # ---- anonymize in memory: names/phones/addresses/comments never leave this function
    pseudo_ids: set[str] = set()
    for _, o in raw_orders:
        if _is_agg_name(o.get("client_name"), agg_names):
            pseudo_ids.add(str(o.get("client_id")))
    net_of: dict[str, str] = {}
    consent_of: dict[str, bool] = {}
    if net_salt:
        phones: dict[str, dict[str, int]] = {}
        for _, o in raw_orders:
            cid = str(o.get("client_id") or "")
            own = str(o.get("delivery_type") or "") != "aggregator" and source_of.get(str(o.get("order_id"))) != "aggregator"
            if cid and own and cid not in pseudo_ids and o.get("client_phone_number"):
                ph = "".join(ch for ch in str(o["client_phone_number"]) if ch.isdigit())
                phones.setdefault(cid, {})[ph] = phones.get(cid, {}).get(ph, 0) + 1
            if cid and o.get("client_network_opt_in") is not None:
                consent_of[cid] = consent_of.get(cid, False) or bool(o["client_network_opt_in"])
        net_of = {cid: net_ref(max(ph, key=ph.get), net_salt) for cid, ph in phones.items()}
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
        if distance_of:
            orders_rows[-1]["distance_km"] = distance_of.get(oid)
        if net_salt:
            orders_rows[-1].update(restaurant=rest.get("name"), net_ref=net_of.get(cid),
                                   net_consent=bool(consent_of.get(cid, False)))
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
        _append_stoplog(con, frames.get("stoplog"), frames["stoplist"], frames["meta"].get("synced_at"),
                        replace=bool(frames.get("stoplog") is not None))
        meta = {**frames["meta"], "food_cost_ratio": cost_ratio,
                "pseudo_guests": int(frames["orders"].loc[frames["orders"]["guest_pseudo"], "guest_ref"].nunique())
                if len(frames["orders"]) else 0}
        con.execute("CREATE OR REPLACE TABLE dlv_meta (k VARCHAR, v VARCHAR)")
        con.executemany("INSERT INTO dlv_meta VALUES (?, ?)", [(k, json.dumps(v, default=str)) for k, v in meta.items()])
    return {"db": str(path), "written": counts}


def _append_stoplog(con, history: pd.DataFrame | None, current: pd.DataFrame, seen_at: str | None,
                    replace: bool = False) -> None:
    """dlv_stoplist_log: every stop-list snapshot ever seen (Delever shows only the current list, so Refill keeps
    a dated copy at each sync). Network fixture: the full simulated history replaces the log."""
    cols = ["branch_id", "product_id", "name", "seen_at"]
    if history is not None and len(history):
        new = history[cols].copy()
    elif len(current):
        new = current.assign(seen_at=pd.Timestamp(seen_at or datetime.now()))[cols]
    else:
        new = pd.DataFrame({c: pd.Series(dtype=str) for c in cols}).astype({"seen_at": "datetime64[ns]"})
    new["seen_at"] = pd.to_datetime(new["seen_at"])
    if not replace:
        try:
            old = con.execute("SELECT * FROM dlv_stoplist_log").df()
            new = pd.concat([old, new], ignore_index=True).drop_duplicates()
        except Exception:
            pass
    con.register("_sl", new)
    con.execute("CREATE OR REPLACE TABLE dlv_stoplist_log AS SELECT * FROM _sl")
    con.unregister("_sl")


async def stoplist_history(reader, tenant, start: datetime, end: datetime, step_minutes: int = 60) -> pd.DataFrame:
    """Network fixture only: snapshot every branch's stop list at each step, as hourly syncs would have done."""
    branches = (await reader.call("get_branches", {"limit": 100}) or {}).get("items", [])
    rows, t = [], start
    while t <= end:
        tenant.clock = t
        for b in branches:
            if not b.get("menu_id"):
                continue
            items = await _pages(reader, "get_menu_products", {"menu_id": b["menu_id"], "status": False}, "items", 100, 5)
            rows.extend({"branch_id": b["id"], "product_id": str(p.get("product_id")), "name": p.get("name"),
                         "seen_at": t} for p in items)
        t += timedelta(minutes=step_minutes)
    tenant.clock = end
    return pd.DataFrame(rows, columns=["branch_id", "product_id", "name", "seen_at"])


NET_TABLES = ("orders", "items", "branches", "guests")


def write_network(parts: list[dict], path: Path | None = None) -> dict:
    """net_* tables: Delever's network view (all simulated restaurants, recent 90 days plus a thin year-ago window).

    net_orders/net_items carry the restaurant and the period; net_guests holds one row per network person with the
    consent flag. A restaurant's own tables (dlv_*) never contain another restaurant's guests.
    """
    path = path or db_path()
    orders = pd.concat([p["orders"].assign(period=p["period"]) for p in parts], ignore_index=True)
    items = pd.concat([p["items"].merge(p["orders"][["order_id"]], on="order_id").assign(
        restaurant=p["meta"]["restaurant"]) for p in parts], ignore_index=True)
    branches = pd.concat([p["branches"].assign(restaurant=p["meta"]["restaurant"]) for p in parts
                          if p["period"] == "recent"], ignore_index=True)
    linked = orders[orders["net_ref"].notna()]
    guests = (linked.groupby("net_ref").agg(consent=("net_consent", "max"), restaurants=("restaurant", "nunique"))
              .reset_index())
    frames = {"orders": orders.drop(columns=["discount_names"], errors="ignore"), "items": items,
              "branches": branches, "guests": guests}
    con = db.connect(path)
    counts = {}
    with db._lock:
        for name in NET_TABLES:
            con.register("_n", frames[name])
            con.execute(f"CREATE OR REPLACE TABLE net_{name} AS SELECT * FROM _n")
            con.unregister("_n")
            counts[f"net_{name}"] = len(frames[name])
    return counts


async def sync_network(days: int = 90, progress: Callable[[str], None] | None = None, path: Path | None = None,
                       now: datetime | None = None, scale: float = 1.0, seed: int | None = None,
                       demo: bool = False, budget: int = 2_000_000) -> dict:
    """`qayt delever-sync --fixture network`: five simulated tenants, synced one at a time (8 GB laptop)."""
    from .client import Reader
    from .network import HOME, RESTAURANTS, SEED, World

    say = progress or (lambda m: None)
    world = World(seed=seed or SEED, now=now, scale=scale)
    nsalt = net_salt()
    parts, home, calls = [], None, 0
    for rk in RESTAURANTS:
        tenant = world.tenant(rk)
        reader = Reader(tenant, 8)
        fr = await pull(reader, days=days, today=world.today, progress=say, net_salt=nsalt)
        parts.append({**fr, "period": "recent"})
        ya_days = (world.year_ago[1] - world.year_ago[0]).days
        ya = await pull(reader, days=ya_days, today=world.year_ago[1] - timedelta(days=1), net_salt=nsalt,
                        with_stoplist=False)
        if len(ya["orders"]):
            parts.append({**ya, "period": "year_ago"})
        if rk == HOME:
            t1 = datetime.combine(world.today, datetime.min.time()) + timedelta(hours=world.now.hour)
            t0 = datetime.combine(world.start, datetime.min.time()) + timedelta(hours=5)
            fr["stoplog"] = await stoplist_history(reader, tenant, t0, t1)
            home = fr
        calls += reader.calls
        say(f"{RESTAURANTS[rk]}: {len(fr['orders'])} orders (+{len(ya['orders'])} a year ago)")
        del tenant, reader
    home["meta"].update(fixture=True, simulated=True, network=True, calls=calls, seed=world.seed,
                        now=world.now.isoformat(timespec="seconds"), scale=scale,
                        restaurants=list(RESTAURANTS.values()),
                        year_ago=[world.year_ago[0].isoformat(), world.year_ago[1].isoformat()])
    out = write(home, path)
    out["written"].update(write_network(parts, path))
    out["orders"] = int(len(home["orders"]))
    out["restaurant"] = home["meta"].get("restaurant")
    out["calls"] = calls
    out["network_orders"] = int(sum(len(p["orders"]) for p in parts))
    if demo:   # the demo campaign on all seven scenarios, then the simulated week after it
        from . import patterns as P
        from . import scenarios as SC

        P._cache.clear()
        say("planning the seven scenarios and simulating the week after ...")
        p = SC.plan(budget=budget, goal="scenarios", d=P.load(path), now=world.now, respect_cap=False)
        out["demo_plan"] = p.get("plan_id")
        out["week_after"] = await SC.week_after(p["plan_id"], path, world)
    return out


async def sync(days: int = 30, fixture: bool | str = False, interactive: bool = False, concurrency: int = 4,
               progress: Callable[[str], None] | None = None, path: Path | None = None) -> dict:
    from .client import Reader, open_reader

    if fixture == "network":
        return await sync_network(days=max(days, 90), progress=progress, path=path, demo=True)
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
