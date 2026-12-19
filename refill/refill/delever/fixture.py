"""A fake Delever MCP with the exact response shapes seen on mcp.delever.uz, filled with synthetic data.

Used by tests and by `refill delever-sync --fixture` (demo without signing in). Every person here is invented:
names are 'Guest N', phones use the unassigned +998 00 prefix. Shapes, not values, come from the real server.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import numpy as np

NS = uuid.UUID("6f1c3a52-0000-4000-8000-000000000000")
FINISHED = "e665273d-5415-4243-a329-aee410e39465"
CANCELLED = "b5d1aa93-bccd-40bb-ae29-ea5a85a2b1d1"
PRODUCTS = [("Klabjon M + Fri S", 44000), ("Lavash classic", 32000), ("Lavash cheese", 36000), ("Burger Max", 38000),
            ("Hot-dog", 18000), ("Maxi Box", 58000), ("Shaurma", 30000), ("Donut strawberry", 20000),
            ("Tiramisu", 25000), ("Cola 0.5", 9000), ("Fries S", 12000), ("Nuggets 9", 27000)]
EXTRAS = [("Kraft paket", 1000), ("Garlic sauce", 4000)]
AGGS = [("Yandex Eats", 0.45), ("Uzum Tezkor", 0.40), ("Wolt", 0.15)]
OWN = ["bot", "app", "website"]
BRANCHES = [("FX01-CENTER", "10:00", "03:00"), ("FX02-CHILONZOR", "09:00", "03:00"),
            ("FX03-YUNUSOBOD", "09:00", "01:00"), ("FX04-SERGELI", "10:00", "23:00")]
# relative hourly demand (0..23); lunch and evening peaks, a dip mid-afternoon
HOURLY = np.array([.5, .3, .15, .05, 0, 0, 0, 0, 0, .05, .25, .55, 1.0, .95, .6, .3, .28, .4, .75, 1.0, .95, .8, .6, .45])


def _id(*parts) -> str:
    return str(uuid.uuid5(NS, "/".join(map(str, parts))))


class _Res:
    def __init__(self, data):
        self.structured_content = {"success": True, "data": data}
        self.content = []
        self.is_error = False


class FakeDelever:
    def __init__(self, days: int = 35, guests: int = 2600, seed: int = 11, now: datetime | None = None):
        self.rng = np.random.default_rng(seed)
        now = now or datetime.now()
        self.today = (now - timedelta(hours=5)).date()
        self.start = self.today - timedelta(days=days - 1)
        self.days = days
        self.branches = [{"id": _id("b", i), "name": n, "open_time": o, "close_time": c, "is_active": True,
                          "menu_id": _id("m", i), "location": {"lat": 41.3 + i / 100, "long": 69.2 + i / 100},
                          "delivery_time": 40, "orders_limit": 100, "phones": ["+998 00 000 00 00"]}
                         for i, (n, o, c) in enumerate(BRANCHES)]
        self.branches.append({"id": _id("b", "closed"), "name": "FX00-CLOSED", "open_time": "10:00",
                              "close_time": "22:00", "menu_id": _id("m", "closed")})
        self.products = [{"product_id": _id("p", n), "name": n, "price": p} for n, p in PRODUCTS + EXTRAS]
        self.stop = {b["menu_id"]: [self.products[(i * 5 + 3) % len(PRODUCTS)]] for i, b in enumerate(self.branches[:4])}
        self.orders: list[dict] = []
        self._make(guests)
        self.by_branch_day: dict[tuple, list] = {}
        self.by_day: dict = {}
        for o in sorted(self.orders, key=lambda o: o["created_at"], reverse=True):
            d = (datetime.fromisoformat(o["created_at"]) - timedelta(hours=5)).date()
            self.by_branch_day.setdefault((o["branch_id"], d), []).append(o)
            self.by_day.setdefault(d, []).append(o)

    # ---- synthetic world
    def _make(self, n_guests: int) -> None:
        r = self.rng
        kinds = r.choice(["agg", "bot", "app", "mixed", "hunter", "once"], size=n_guests,
                         p=[.40, .11, .09, .12, .08, .20])
        promo_day = self.today - timedelta(days=1)
        pseudo = {"client_id": _id("c", "uzum-shared"), "client_name": "UZUM Tezkor", "phone": "+998 00 000 00 01"}
        for g in range(n_guests):
            kind = kinds[g]
            cid, name = _id("c", g), f"Guest {g}"
            phone = f"+998 00 {g // 10000:03d} {g // 100 % 100:02d} {g % 100:02d}"
            home = int(r.integers(0, 4))
            gap = float(r.uniform(5, 18))
            favs = list(r.choice(len(PRODUCTS), size=2, replace=False))
            fav_hour = int(r.choice(24, p=HOURLY / HOURLY.sum()))
            agg = AGGS[int(r.choice(3, p=[a[1] for a in AGGS]))][0]
            stop_after = self.days if r.random() > .18 else int(r.integers(5, self.days - 10))
            if kind == "once":
                times = [float(r.uniform(0, self.days))]
            else:
                times, t = [], float(r.uniform(-gap, gap))
                while t < self.days:
                    if t >= 0 and t < stop_after:
                        times.append(t)
                    t += float(r.exponential(gap))
            for t in times:
                day = self.start + timedelta(days=int(t))
                if kind == "hunter" and day != promo_day and r.random() < .55:
                    continue
                hour = fav_hour if r.random() < .5 else int(r.choice(24, p=HOURLY / HOURLY.sum()))
                own = kind in ("bot", "app") or (kind == "mixed" and r.random() < .4)
                channel_agg = None if own else agg
                src = (kind if kind in ("bot", "app") else str(r.choice(OWN, p=[.6, .3, .1]))) if own else "aggregator"
                who = pseudo if (channel_agg == "Uzum Tezkor" and r.random() < .08) else \
                    {"client_id": cid, "client_name": name, "phone": phone}
                self._order(who, home if r.random() < .85 else int(r.integers(0, 4)), day, hour, favs, channel_agg, src,
                            promo=(day == promo_day), hunter=(kind == "hunter"))
        # promo day: aggregator crowd orders much more
        for _ in range(int(len(self.orders) / self.days * .6)):
            g = int(r.integers(0, n_guests))
            self._order({"client_id": _id("c", g), "client_name": f"Guest {g}", "phone": "+998 00 999 99 99"},
                        int(r.integers(0, 4)), promo_day, int(r.choice(24, p=HOURLY / HOURLY.sum())),
                        list(r.choice(len(PRODUCTS), size=2, replace=False)), "Yandex Eats", "aggregator", promo=True,
                        hunter=True)
        self._routines(n_guests)

    def _routines(self, base: int) -> None:
        """Guests whose one routine went quiet while they keep ordering otherwise (what routines.py finds)."""
        r = self.rng
        cut = self.days - 16
        g = base
        # 1) weekday-lunch regulars who stopped lunch but still order on weekends
        for _ in range(60):
            who = {"client_id": _id("c", g), "client_name": f"Guest {g}", "phone": f"+998 00 777 {g // 100 % 100:02d} {g % 100:02d}"}
            src, fav, home = str(r.choice(["bot", "app"])), int(r.integers(0, 9)), int(r.integers(0, 4))
            for t in range(self.days):
                day = self.start + timedelta(days=t)
                if day.weekday() < 5 and t < cut and r.random() < .5:
                    self._order(who, home, day, int(r.choice([12, 13])), [fav, fav], None, src, items=[fav])
                if day.weekday() >= 5 and r.random() < .6:
                    self._order(who, home, day, int(r.choice([19, 20])), [fav, fav], None, src, items=[fav, 9])
            g += 1
        # 2) own-bot regulars who moved to an aggregator
        for _ in range(45):
            who = {"client_id": _id("c", g), "client_name": f"Guest {g}", "phone": f"+998 00 778 {g // 100 % 100:02d} {g % 100:02d}"}
            fav, home, t = int(r.integers(0, 9)), int(r.integers(0, 4)), float(r.uniform(0, 3))
            while t < self.days:
                day = self.start + timedelta(days=int(t))
                own = t < cut + 1
                self._order(who, home, day, int(r.choice([13, 19, 20])), [fav, fav], None if own else "Yandex Eats",
                            "bot" if own else "aggregator", items=[fav])
                t += float(r.uniform(3, 6))
            g += 1
        # 3) regulars who always added a second dish and stopped adding it
        for _ in range(45):
            who = {"client_id": _id("c", g), "client_name": f"Guest {g}", "phone": f"+998 00 779 {g // 100 % 100:02d} {g % 100:02d}"}
            main, extra = (int(x) for x in r.choice(9, size=2, replace=False))
            home, t, src = int(r.integers(0, 4)), float(r.uniform(0, 3)), str(r.choice(["bot", "app"]))
            while t < self.days:
                day = self.start + timedelta(days=int(t))
                self._order(who, home, day, int(r.choice([13, 20])), [main, extra], None, src,
                            items=[main, extra] if t < cut + 2 else [main])
                t += float(r.uniform(2.5, 5))
            g += 1

    def _order(self, who, b, day, hour, favs, agg, src, promo=False, hunter=False, items=None) -> None:
        r = self.rng
        if HOURLY[hour] == 0:
            hour = 13
        dt = datetime.combine(day, datetime.min.time()) + timedelta(hours=hour if hour >= 5 else hour + 24,
                                                                     minutes=int(r.integers(0, 60)))
        lines = []
        picks = [PRODUCTS[i] for i in items] if items is not None else [
            PRODUCTS[favs[k % 2]] if r.random() < .75 else PRODUCTS[int(r.integers(0, len(PRODUCTS)))]
            for k in range(int(r.integers(1, 4)))]
        for n, p in picks:
            lines.append({"product_id": _id("p", n), "name": n, "quantity": 1, "price": p, "total_amount": p,
                          "discount_price": 0, "discounts": []})
        if r.random() < .05:  # 2-for-1 line
            first = dict(lines[0], total_amount=0, discount_price=-lines[0]["price"],
                         discounts=[{"discount_id": _id("d", "2for1"), "name": "Скидка на продукт",
                                     "price": -lines[0]["price"]}])
            lines.insert(0, first)
        lines.append({"product_id": _id("p", "Kraft paket"), "name": "Kraft paket", "quantity": 1, "price": 1000,
                      "total_amount": 1000, "discount_price": 0, "discounts": []})
        sub = sum(l["total_amount"] for l in lines)
        disc = 0
        if agg == "Yandex Eats" and (r.random() < (.9 if hunter else .3) or promo):
            disc = min(28600, sub // 3)
        status = FINISHED if r.random() > .04 else CANCELLED
        dtype = "aggregator" if agg else str(r.choice(["delivery", "self-pickup"], p=[.75, .25]))
        self.orders.append({
            "order_id": _id("o", len(self.orders)), "external_order_id": 100000 + len(self.orders),
            "aggregator_order_id": f"FX-{len(self.orders)}" if agg else None, "status_id": status,
            "created_at": dt.isoformat(sep=" ", timespec="seconds"), "delivery_type": dtype,
            "branch_id": self.branches[b]["id"], "branch_name": self.branches[b]["name"],
            "client_id": who["client_id"], "client_name": who["client_name"], "client_phone_number": who["phone"],
            "courier_id": None, "payment_type": agg or str(r.choice(["Click", "Payme", "Наличные"])), "paid": bool(agg),
            "order_amount": sub - disc, "delivery_price": 0 if agg else 10000, "discount_price": -disc,
            "to_address": "Fake street 1" if not agg else None, "comment": "Количество персон: 1",
            "products": lines, "_source": src,
        })

    # ---- MCP surface
    async def call_tool(self, name: str, args: dict):
        fn = getattr(self, "t_" + name, None)
        if fn is None:
            raise RuntimeError(f"fixture has no tool {name}")
        return _Res(fn(**args))

    def t_get_restaurant(self):
        return {"id": _id("r"), "name": "Demo Burger (fixture)", "country": {"currency": "UZS"},
                "work_hour_start": "09:00", "work_hour_end": "03:00", "phone": ["+998 00 000 00 00"]}

    def t_get_branches(self, limit=20, page=1, **_):
        return {"items": self.branches, "count": len(self.branches), "page": page, "limit": limit}

    def t_get_sources(self, type="all", limit=20, page=1, **_):  # noqa: A002
        items = [{"source_id": _id("s", a), "name": a, "type": "aggregator", "aggregator": a.lower()} for a, _ in AGGS]
        items += [{"source_id": _id("s", s), "name": s, "type": s if s != "app" else "android"} for s in OWN]
        return {"items": items, "count": len(items)}

    def t_get_payment_types(self, limit=20, page=1, **_):
        names = [a for a, _ in AGGS] + ["Click", "Payme", "Наличные"]
        return {"items": [{"payment_type_id": _id("pt", n), "name": n, "type": "cash"} for n in names]}

    def _range(self, f, t):
        d0 = datetime.fromisoformat(str(f)[:10]).date()
        d1 = datetime.fromisoformat(str(t)[:10]).date()
        return [d0 + timedelta(days=i) for i in range((d1 - d0).days)]

    def t_get_branch_orders_with_products(self, branch_id, **a):
        rows = [o for d in self._range(a["from"], a["to"]) for o in self.by_branch_day.get((branch_id, d), [])]
        limit, page = int(a.get("limit", 10)), int(a.get("page", 1))
        chunk = rows[(page - 1) * limit: page * limit]
        out = [{k: v for k, v in o.items() if k != "_source"} for o in chunk]
        return {"branch_id": branch_id, "orders": out, "orders_count": len(out),
                "has_more": page * limit < len(rows), "page": page, "limit": limit}

    def t_search_orders(self, **a):
        rows = [o for d in self._range(a["from"], a["to"]) for o in self.by_day.get(d, [])]
        limit, page = int(a.get("limit", 20)), int(a.get("page", 1))
        chunk = rows[(page - 1) * limit: page * limit]
        return {"items": [{"order_id": o["order_id"], "id": o["order_id"], "client_id": o["client_id"],
                           "client_name": o["client_name"], "client_phone_number": o["client_phone_number"],
                           "source": o["_source"], "status_id": o["status_id"], "branch_id": o["branch_id"],
                           "order_amount": o["order_amount"], "created_at": o["created_at"]} for o in chunk],
                "count": len(rows), "page": page, "limit": limit}

    def t_get_menu_products(self, menu_id, status=None, limit=20, page=1, **_):
        items = self.stop.get(menu_id, []) if status in (False, "false", "inactive") else self.products
        chunk = items[(page - 1) * limit: page * limit]
        return {"items": [{"product_id": p["product_id"], "name": p["name"], "price": p["price"],
                           "is_active": status not in (False, "false", "inactive")} for p in chunk],
                "count": len(items)}
