"""A simulated network of five restaurants on the Delever MCP shapes, with seven planted scenarios.

Used by `refill delever-sync --fixture network` and the scenario tests. Each restaurant is a separate fake Delever
tenant (a real Delever login sees one restaurant), answering the same tools with the same shapes as fixture.py:

  home  Demo Burger (simulated)  the restaurant Refill works for: fast food, 6 branches, mostly aggregator orders
  B     Chain B (simulated)      fast-food rival, a little cheaper (lavash 3,000 less), 5 branches (one in Samarkand)
  F     Chain F (simulated)      fast-food rival, dearer on every item: who leaves for it did not leave over price
  C, D  Chain C / Chain D        plov houses
  E     Chain E (simulated)      a small plov house that wants new guests

Size: scale 1.0 is the demo (about 400,000 orders in 90 days, about 45,000 people, planted groups 4x the base sizes
below); tests run at scale 0.25 (base sizes, about 100,000 orders).

Everything is invented and marked as such: restaurant names end in "(simulated)", branches start with SIM-,
guests are "Guest N", phones use the unassigned +998 00 prefix, and every rate below is set by us. No number comes
from a real tenant. The planted groups and their decoys live only in World.truth, which is never synced: the
detectors have to find them in the data, as on a real tenant.

Scenario ids follow research/scenarios.md: 1 price switch, 2 taste match, 3 quiet here / active elsewhere,
12 moved not left, 14 the big table, 16 the dish that vanished, 21 away not gone.
"""
from __future__ import annotations

import hashlib
import math
import random
import uuid
from datetime import date, datetime, timedelta

from .fixture import CANCELLED, FINISHED, HOURLY, _Res

NS = uuid.UUID("6f1c3a52-0000-4000-8000-00000000beef")
SEED = 20261220
DAYS = 90
HOME = "home"
DELIVERY_RADIUS_KM = 7.0           # assumption: a branch delivers up to 7 km
DELIVERY_PRICE = 10_000            # own-channel delivery fee, as in fixture.py

RESTAURANTS = {
    "home": "Demo Burger (simulated)",
    "B": "Chain B (simulated)",
    "F": "Chain F (simulated)",
    "C": "Chain C (simulated)",
    "D": "Chain D (simulated)",
    "E": "Chain E (simulated)",
}
# branch name, lat, lon. Coordinates are real Tashkent districts (public geography); the branches are invented.
BRANCHES = {
    "home": [("SIM-01 Center", 41.3111, 69.2797), ("SIM-02 Chilonzor", 41.2756, 69.2034),
             ("SIM-03 Yunusobod", 41.3640, 69.2870), ("SIM-04 Talabalar", 41.3480, 69.2050),
             ("SIM-05 Mirzo Ulugbek", 41.3390, 69.3350), ("SIM-06 Sergeli", 41.2270, 69.2190)],
    "B": [("SIM-B1 Center", 41.3050, 69.2700), ("SIM-B2 Chilonzor", 41.2850, 69.2100),
          ("SIM-B3 Mirzo Ulugbek", 41.3450, 69.3420), ("SIM-B4 Yangihayot", 41.1700, 69.1300),
          ("SIM-B5 Samarkand", 39.6542, 66.9597)],
    "F": [("SIM-F1 Center", 41.3180, 69.2760), ("SIM-F2 Yunusobod", 41.3610, 69.2830),
          ("SIM-F3 Chilonzor", 41.2780, 69.2080), ("SIM-F4 Mirzo Ulugbek", 41.3420, 69.3300)],
    "C": [("SIM-C1 Center", 41.3150, 69.2850), ("SIM-C2 Yunusobod", 41.3700, 69.2900),
          ("SIM-C3 Chilonzor", 41.2700, 69.2000), ("SIM-C4 Sergeli", 41.2300, 69.2250)],
    "D": [("SIM-D1 Yunusobod", 41.3580, 69.2800), ("SIM-D2 Chilonzor", 41.2900, 69.2100),
          ("SIM-D3 Sergeli", 41.2250, 69.2100)],
    "E": [("SIM-E1 Yunusobod", 41.3600, 69.2950), ("SIM-E2 Chilonzor", 41.2800, 69.1950)],
}
# menus: name -> list price (UZS). Price changes over time are in World.price().
MENUS = {
    "home": {"Lavash classic": 39000, "Lavash cheese": 42000, "Shaurma": 30000, "Burger Max": 38000,
             "Cheeseburger": 32000, "Hot-dog": 18000, "Maxi Box": 58000, "Nuggets 9": 27000, "Fries S": 12000,
             "Cola 0.5": 9000, "Donut": 20000, "Tiramisu": 25000},
    "B": {"Lavash": 36000, "Lavash cheese B": 40000, "Shaurma B": 32000, "Big Burger": 38000,
          "Cheeseburger B": 31000, "Hot-dog B": 17000, "Combo B": 55000, "Fries": 11000, "Cola": 9000},
    "F": {"Lavash F": 43000, "Lavash cheese F": 46000, "Shaurma F": 34000, "Burger F": 43000,
          "Cheeseburger F": 36000, "Hot-dog F": 21000, "Box F": 64000, "Fries F": 14000, "Cola F": 10000},
    "C": {"Osh choyxona": 38000, "Lag'mon": 32000, "Shashlik": 25000, "Samsa": 9000,
          "Salat achchiq-chuchuk": 12000, "Choy": 6000},
    "D": {"Plov to'y oshi": 34000, "Manti": 28000, "Lag'mon D": 30000, "Shurva": 26000, "Salat": 11000,
          "Choy D": 6000},
    "E": {"Toshkent oshi": 36000, "Qozon kabob": 45000, "Salat E": 12000, "Kompot": 8000},
}
MAINS = {"home": ["Lavash classic", "Lavash cheese", "Shaurma", "Burger Max", "Cheeseburger", "Hot-dog", "Maxi Box",
                  "Nuggets 9"],
         "B": ["Lavash", "Lavash cheese B", "Shaurma B", "Big Burger", "Cheeseburger B", "Hot-dog B", "Combo B"],
         "F": ["Lavash F", "Lavash cheese F", "Shaurma F", "Burger F", "Cheeseburger F", "Hot-dog F", "Box F"],
         "C": ["Osh choyxona", "Lag'mon", "Shashlik", "Samsa"],
         "D": ["Plov to'y oshi", "Manti", "Lag'mon D", "Shurva"],
         "E": ["Toshkent oshi", "Qozon kabob"]}
SIDES = {"home": ["Fries S", "Donut", "Tiramisu"], "B": ["Fries"], "F": ["Fries F"], "C": ["Salat achchiq-chuchuk"],
         "D": ["Salat"], "E": ["Salat E"]}
DRINKS = {"home": "Cola 0.5", "B": "Cola", "F": "Cola F", "C": "Choy", "D": "Choy D", "E": "Kompot"}
PACK = {"home": "Kraft paket", "B": "Kraft paket", "F": "Kraft paket"}
FAST = ("home", "B", "F")
AGG_MARKUP = {"home": 1.0, "B": 1.06, "F": 1.05}   # menu price on aggregators relative to the own channel
AGGS = (("Yandex Eats", 0.55), ("Uzum Tezkor", 0.45))   # Wolt left Uzbekistan in March 2026
PLOV_HOURLY = [.2, .1, 0, 0, 0, 0, 0, 0, 0, .1, .4, .8, 1.0, 1.0, .7, .35, .25, .3, .5, .6, .5, .35, .25, .2]

# hidden "7 days later" response, invented and shown as simulated (section E8 of research/scenarios.md):
# (scenario, group) -> (share who order with no offer, share who order with the scenario's offer)
RESPONSE = {
    (1, "lavash"): (0.06, 0.15), (1, "shaurma_dearer"): (0.08, 0.14), (1, "lavash_to_F"): (0.05, 0.07),
    (2, "match"): (0.01, 0.08),
    (3, "quiet_home"): (0.07, 0.20), (3, "quiet_D"): (0.07, 0.18),
    (12, "near_branch"): (0.04, 0.20), (12, "out_of_reach"): (0.01, 0.02), (12, "other_city"): (0.0, 0.0),
    (14, "two_rhythms"): (0.07, 0.18), (14, "big_elsewhere"): (0.03, 0.14), (14, "new_year"): (0.09, 0.22),
    (16, "to_rival"): (0.06, 0.18), (16, "silent"): (0.05, 0.14),
    (21, "left_early"): (0.02, 0.03), (21, "still_here"): (0.10, 0.12),
}
BACKGROUND_RESPONSE = 0.22   # a guest nobody planted orders at this rate in a week, offer or not (no lift)
BACKGROUND_PEOPLE = 28_000   # at scale 1.0; planted groups and their decoys add about 17,000 more


def _id(*parts) -> str:
    return str(uuid.uuid5(NS, "/".join(map(str, parts))))


def km(a: tuple, b: tuple) -> float:
    dlat = (a[0] - b[0]) * 111.0
    dlon = (a[1] - b[1]) * 111.0 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dlat, dlon)


def family(name: str) -> str | None:
    """Dish family across menus (a keyword table here; a real network needs a model for this)."""
    n = (name or "").lower()
    for key, fam in (("lavash", "lavash"), ("shaurma", "shaurma"), ("burger", "burger"), ("hot-dog", "hotdog"),
                     ("combo", "combo"), ("box", "combo"), ("lag'mon", "lagmon")):
        if key in n:
            return fam
    words = n.replace("'", " ").split()
    if "plov" in words or "osh" in words or "oshi" in words:
        return "plov"
    return None


def break_dates(today: date) -> tuple[date, date]:
    """Winter break for schools and universities this season: 21 Dec to 17 Jan (spot.uz, 17 Dec 2026)."""
    y = today.year if today.month >= 7 else today.year - 1
    return date(y, 12, 21), date(y + 1, 1, 17)


class World:
    """All people and orders of the simulated network, built once from a seed (deterministic)."""

    def __init__(self, seed: int = SEED, now: datetime | None = None, scale: float = 1.0) -> None:
        self.rng = random.Random(seed)
        self.seed = seed
        self.scale = scale
        self.now = now or datetime.now()
        self.today = (self.now - timedelta(hours=5)).date()
        self.start = self.today - timedelta(days=DAYS - 1)
        b0, b1 = break_dates(self.today)
        self.break_this = (b0, b1)
        self.break_last = (b0 - timedelta(days=365), b1 - timedelta(days=365))
        self.year_ago = (self.today - timedelta(days=365 + 26), self.today - timedelta(days=365 - 43))
        self.ny_last = date(b0.year - 1, 12, 30)
        fridays = [self.today - timedelta(days=k) for k in range(14, 40) if (self.today - timedelta(days=k)).weekday() == 4]
        self.stop_fridays = sorted(fridays[:3])
        self.people: dict[int, dict] = {}
        self._near: dict[tuple, list[int]] = {}
        self.visits: dict[str, list[tuple]] = {r: [] for r in RESTAURANTS}
        self.truth: list[dict] = []
        self.stoplog: list[tuple] = []     # (restaurant, branch index, product, from, to)
        self._pid = 0
        self._background(int(BACKGROUND_PEOPLE * scale))
        self._s1_price_switch()
        self._s2_taste_match()
        self._s3_quiet_elsewhere()
        self._s12_moved()
        self._s14_big_table()
        self._s16_dish_vanished()
        self._s21_away()
        self._stoplist_noise()

    # ------------------------------------------------------------------ helpers
    def n(self, base: int) -> int:
        """A planted group's size: the base size at scale 0.25 (tests), 4x at scale 1.0 (the demo)."""
        return max(4, int(round(base * 4 * self.scale)))

    def price(self, r: str, name: str, d: date, channel: str = "own") -> int:
        p = MENUS[r].get(name) or {"Kraft paket": 1000}.get(name, 1000)
        day = (d - self.start).days
        if r == "home" and name == "Lavash classic" and day < 40:
            p = 36000                                   # home raised lavash 36,000 -> 39,000 on day 40
        if r == "B" and name == "Shaurma B" and day < 80:
            p = 27000                                   # Chain B raised shaurma 27,000 -> 32,000 on day 80
        if channel == "agg" and r in MAINS and name in MAINS[r] and AGG_MARKUP.get(r, 1.0) != 1.0:
            p = int(round(p * AGG_MARKUP[r], -3))       # chains B and F are dearer on aggregators
        return p

    def branch_loc(self, r: str, i: int) -> tuple:
        return BRANCHES[r][i][1], BRANCHES[r][i][2]

    def nearest(self, r: str, loc: tuple, k: int = 0) -> int:
        key = (r, loc)
        order = self._near.get(key)
        if order is None:
            order = self._near[key] = sorted(range(len(BRANCHES[r])), key=lambda i: km(loc, self.branch_loc(r, i)))
        return order[min(k, len(order) - 1)]

    def _jitter(self, c: tuple, r0: float, r1: float) -> tuple:
        a, d = self.rng.uniform(0, 2 * math.pi), self.rng.uniform(r0, r1)
        return (c[0] + d * math.cos(a) / 111.0, c[1] + d * math.sin(a) / (111.0 * math.cos(math.radians(c[0]))))

    def _person(self, loc: tuple, consent: float = 0.2, scenario: int | None = None, role: str | None = None,
                group: str | None = None, restaurant: str = "home") -> int:
        self._pid += 1
        pid = self._pid
        self.people[pid] = {"loc": loc, "moves": [], "consent": self.rng.random() < consent, "chan": {},
                            "src": {}, "agg": {}, "fav_hour": None}
        if scenario is not None:
            self.truth.append({"pid": pid, "scenario": scenario, "role": role, "group": group, "restaurant": restaurant})
        return pid

    def phone(self, pid: int) -> str:
        return f"+998 00 {pid // 10000:03d} {pid // 100 % 100:02d} {pid % 100:02d}"

    def client_id(self, r: str, pid: int) -> str:
        return _id("c", r, pid)

    def loc_at(self, pid: int, dt: datetime) -> tuple:
        p = self.people[pid]
        loc = p["loc"]
        for when, new in p["moves"]:
            if dt >= when:
                loc = new
        return loc

    def _chan(self, pid: int, r: str, own_share: float, src: str | None = None) -> None:
        """How this person orders at restaurant r: 'own' (bot/app/website), 'agg' or 'mixed'."""
        p = self.people[pid]
        x = self.rng.random()
        p["chan"][r] = "own" if x < own_share * 0.7 else "mixed" if x < own_share else "agg"
        p["src"][r] = src or self.rng.choices(["bot", "app", "website"], [0.6, 0.3, 0.1])[0]
        p["agg"][r] = self.rng.choices([a for a, _ in AGGS], [w for _, w in AGGS])[0]

    def _dt(self, d: date, hour: int, minute: int | None = None) -> datetime:
        m = self.rng.randrange(60) if minute is None else minute
        return datetime.combine(d, datetime.min.time()) + timedelta(hours=hour if hour >= 5 else hour + 24, minutes=m)

    def _hour(self, r: str, pid: int) -> int:
        fav = self.people[pid]["fav_hour"]
        if fav is not None and self.rng.random() < 0.5:
            return fav
        curve = PLOV_HOURLY if r in ("C", "D", "E") else list(HOURLY)
        h = self.rng.choices(range(24), curve)[0]
        return h if curve[h] > 0 else 13

    def _rhythm(self, d0: float, d1: float, gap: float, shape: float = 6.0, first: float | None = None) -> list[int]:
        out, t = [], d0 + (self.rng.uniform(0, gap) if first is None else first)
        while t < d1:
            out.append(int(t))
            t += self.rng.gammavariate(shape, gap / shape)
        return out

    def _basket(self, r: str, fav: str, extra: float = 0.5) -> list[tuple[str, int]]:
        main = fav if self.rng.random() < 0.75 else self.rng.choice(MAINS[r])
        items = [(main, 1)]
        if self.rng.random() < extra * 0.6:
            items.append((self.rng.choice(SIDES[r]), 1))
        if self.rng.random() < extra:
            items.append((DRINKS[r], 1))
        return items

    def visit(self, r: str, pid: int, dt: datetime, branch: int | None = None, items: list | None = None,
              channel: str | None = None, promo: str | None = None, pickup: bool | None = None,
              cancelled: bool | None = None, fav: str | None = None) -> None:
        """Add one order. channel: 'agg' or an own source; None = the person's habit at r."""
        p = self.people[pid]
        rng = self.rng
        loc = self.loc_at(pid, dt)
        if branch is None:
            branch = self.nearest(r, loc) if rng.random() < 0.88 else self.nearest(r, loc, 1)
        if channel is None:
            kind = p["chan"].get(r, "agg")
            own = kind == "own" or (kind == "mixed" and rng.random() < 0.4)
            channel = p["src"].get(r, "bot") if own else "agg"
        agg = p["agg"].get(r, "Yandex Eats") if channel == "agg" else None
        if pickup is None:
            pickup = channel != "agg" and rng.random() < 0.15
        dist = None if pickup else round(km(loc, self.branch_loc(r, branch)) * rng.uniform(1.05, 1.25), 1)
        if promo is None:
            x = rng.random()
            promo = "agg" if agg and x < 0.3 else "1+1" if x > 0.95 else None
        if cancelled is None:
            cancelled = rng.random() < 0.035
        self.visits[r].append((dt, pid, branch, tuple(items or self._basket(r, fav or rng.choice(MAINS[r]))),
                               channel, agg, promo, dist, cancelled, pickup))

    def _plan(self, pid: int, r: str, days: list[int], fav: str, branch: int | None = None, hours: tuple | None = None,
              items: list | None = None, channel: str | None = None, year_ago: bool = False) -> None:
        base = self.year_ago[0] if year_ago else self.start
        for d in days:
            day = base + timedelta(days=d)
            h = self.rng.choice(hours) if hours else self._hour(r, pid)
            self.visit(r, pid, self._dt(day, h), branch, items or self._basket(r, fav), channel, cancelled=False
                       if hours else None)

    # ------------------------------------------------------------------ background
    def _background(self, n: int) -> None:
        rng = self.rng
        p_r = (("home", 0.10), ("B", 0.05), ("F", 0.04), ("C", 0.02), ("D", 0.02), ("E", 0.02))
        areas = [self.branch_loc("home", i) for i in range(6)]
        for _ in range(n):
            pid = self._person(self._jitter(rng.choice(areas), 0.3, 3.0))
            self.people[pid]["fav_hour"] = rng.choices(range(24), list(HOURLY))[0] or 13
            rs = [r for r, pr in p_r if rng.random() < pr] or rng.choices(list(RESTAURANTS), [6, 1.6, 1.3, .8, .6, .6])
            one_time = rng.random() < 0.35
            churn = rng.randint(10, 80) if rng.random() < 0.15 else DAYS
            for r in rs:
                self._chan(pid, r, own_share=0.35 if r in FAST else 0.6)
                fav = rng.choice(MAINS[r])
                lo, hi = (7, 20) if r == "home" else (6, 18)
                days = [rng.randrange(DAYS)] if one_time else self._rhythm(0, churn, rng.uniform(lo, hi))
                for d in days:
                    day = self.start + timedelta(days=d)
                    h = self._hour(r, pid)
                    items = self._basket(r, fav)
                    if r in FAST and day.weekday() >= 5 and h >= 18 and rng.random() < 0.02:
                        items = self._big(r)          # an occasional one-off group order
                    self.visit(r, pid, self._dt(day, h), items=items)

    def _big(self, r: str) -> list[tuple[str, int]]:
        rng = self.rng
        if r == "B":
            return [("Combo B", 1), ("Lavash", rng.choice([2, 3])), ("Big Burger", 1), ("Fries", 2), ("Cola", 3)]
        if r == "F":
            return [("Box F", 1), ("Lavash F", rng.choice([2, 3])), ("Burger F", 1), ("Fries F", 2), ("Cola F", 3)]
        return [("Maxi Box", 1), ("Lavash classic", rng.choice([2, 3])), ("Burger Max", rng.choice([1, 2])),
                ("Fries S", 2), ("Cola 0.5", rng.choice([3, 4]))]

    # ------------------------------------------------------------------ 1. price switch
    def _s1_price_switch(self) -> None:
        rng = self.rng
        areas = [self.branch_loc("home", i) for i in (0, 1, 2, 4)]
        # lavash: left after the price rise for Chain B's cheaper lavash. shaurma_dearer: left for Chain B's shaurma,
        # which has since become dearer than ours. lavash_to_F: left for Chain F, dearer on every item: not price.
        for group, n, fav, rival, rv in (("lavash", 450, "Lavash classic", "Lavash", "B"),
                                         ("shaurma_dearer", 60, "Shaurma", "Shaurma B", "B"),
                                         ("lavash_to_F", 120, "Lavash classic", "Lavash F", "F")):
            for _ in range(self.n(n)):
                pid = self._person(self._jitter(rng.choice(areas), 0.3, 2.5), 0.3, 1, "planted", group)
                self._chan(pid, "home", 0.65)
                p = self.people[pid]
                p["chan"][rv] = "agg" if rng.random() < 0.25 else rng.choice(["own", "mixed"])
                p["src"][rv], p["agg"][rv] = "bot", "Yandex Eats"
                stop = rng.randint(48, 56) if group == "shaurma_dearer" else rng.randint(50, 60)
                gap = rng.uniform(5, 9)
                self._plan(pid, "home", self._rhythm(0, stop, gap), fav,
                           items=None)
                for d in self._rhythm(stop + rng.uniform(1, 6), DAYS, gap, first=0):
                    day = self.start + timedelta(days=d)
                    self.visit(rv, pid, self._dt(day, self._hour(rv, pid)),
                               items=[(rival, 1)] + ([(DRINKS[rv], 1)] if rng.random() < 0.5 else []), cancelled=False)
        # decoys: loyal guests exposed to the same price who stay; guests who stop everywhere; slow regulars
        for group, n in (("loyal", 350), ("stopped_everywhere", 200), ("slow", 120)):
            for _ in range(self.n(n)):
                pid = self._person(self._jitter(rng.choice(areas), 0.3, 2.5), 0.3, 1, "decoy", group)
                self._chan(pid, "home", 0.65)
                p = self.people[pid]
                p["chan"]["B"], p["src"]["B"] = "own", "bot"
                if group == "loyal":
                    self._plan(pid, "home", self._rhythm(0, DAYS, rng.uniform(5, 9)), "Lavash classic")
                    if rng.random() < 0.3:
                        self._plan(pid, "B", self._rhythm(0, DAYS, 30), "Lavash")
                elif group == "stopped_everywhere":
                    self._plan(pid, "home", self._rhythm(0, rng.randint(50, 60), rng.uniform(5, 9)), "Lavash classic")
                else:
                    self._plan(pid, "home", self._rhythm(0, DAYS, rng.uniform(25, 30), shape=12), "Lavash classic")

    # ------------------------------------------------------------------ 2. taste match (for Chain E)
    def _s2_taste_match(self) -> None:
        rng = self.rng
        near_e = [self.branch_loc("C", 1), self.branch_loc("C", 2)]       # Yunusobod, Chilonzor: E has branches
        sergeli = self.branch_loc("C", 3)

        def plov_both(pid, gap):
            p = self.people[pid]
            for r in ("C", "D"):
                p["chan"][r], p["src"][r] = "own", "bot"
            for d in self._rhythm(0, DAYS, gap):
                r = "C" if rng.random() < 0.55 else "D"
                fav = "Osh choyxona" if r == "C" else "Plov to'y oshi"
                day = self.start + timedelta(days=d)
                self.visit(r, pid, self._dt(day, rng.choice([12, 13, 13, 19])),
                           items=[(fav, rng.choice([1, 1, 2])), (DRINKS[r], 1)], cancelled=False)

        n_match, n_block = self.n(200), self.n(100)
        for i in range(n_match + n_block):
            pid = self._person(self._jitter(rng.choice(near_e), 0.2, 1.8), 1.0 if i < n_match else 0.0, 2,
                               "planted" if i < n_match else "decoy", "match" if i < n_match else "no_consent", "E")
            plov_both(pid, rng.uniform(4.5, 8))
        for _ in range(self.n(200)):
            pid = self._person(self._jitter(rng.choice(near_e), 0.2, 1.8), 0.5, 2, "decoy", "loyal_C", "E")
            self.people[pid]["chan"]["C"], self.people[pid]["src"]["C"] = "own", "bot"
            for d in self._rhythm(0, DAYS, rng.uniform(5, 7.5)):
                self.visit("C", pid, self._dt(self.start + timedelta(days=d), rng.choice([12, 13, 19])),
                           items=[("Osh choyxona", 1), ("Choy", 1)], cancelled=False)
        for _ in range(self.n(120)):
            pid = self._person(self._jitter(sergeli, 0.2, 1.5), 0.6, 2, "decoy", "outside_area", "E")
            plov_both(pid, rng.uniform(4.5, 8))

    # ------------------------------------------------------------------ 3. quiet here, active elsewhere
    def _s3_quiet_elsewhere(self) -> None:
        rng = self.rng
        areas = [self.branch_loc("home", 0)]                              # Center: C nearby, D a few km away
        mains = ["Burger Max", "Cheeseburger", "Maxi Box", "Nuggets 9"]
        for group, n, role in (("quiet_home", 220, "planted"), ("quiet_D", 100, "planted"),
                               ("rotating", 120, "decoy"), ("stopped_all", 100, "decoy")):
            for _ in range(self.n(n)):
                pid = self._person(self._jitter(rng.choice(areas), 0.3, 2.0), 0.3, 3, role, group,
                                   "D" if group == "quiet_D" else "home")
                p = self.people[pid]
                self._chan(pid, "home", 0.8)
                for r in ("C", "D"):
                    p["chan"][r], p["src"][r] = "own", "bot"
                stop = rng.randint(48, 54) if group == "quiet_D" else rng.randint(58, 64)
                end = {"home": stop if group in ("quiet_home", "stopped_all") else DAYS,
                       "C": stop if group == "stopped_all" else DAYS,
                       "D": stop if group in ("quiet_D", "stopped_all") else DAYS}
                for r, gap, fav in (("home", rng.uniform(6, 8), rng.choice(mains)),
                                    ("C", rng.uniform(9, 11), "Osh choyxona"),
                                    ("D", rng.uniform(11, 13), "Plov to'y oshi")):
                    self._plan(pid, r, self._rhythm(0, end[r], gap, shape=10), fav)

    # ------------------------------------------------------------------ 12. moved, not left
    def _s12_moved(self) -> None:
        rng = self.rng
        chil = self.branch_loc("home", 1)
        new_area = {"near_branch": self.branch_loc("B", 2), "out_of_reach": self.branch_loc("B", 3),
                    "other_city": self.branch_loc("B", 4)}
        b_branch = {"near_branch": 2, "out_of_reach": 3, "other_city": 4}
        for group, n, last_far in (("near_branch", 160, 100), ("out_of_reach", 55, 30), ("other_city", 35, 0)):
            n, last_far = self.n(n), self.n(last_far) if last_far else 0
            for i in range(n):
                pid = self._person(self._jitter(chil, 1.0, 2.8), 0.3, 12, "planted", group)
                self._chan(pid, "home", 0.85)
                p = self.people[pid]
                p["chan"]["B"], p["src"]["B"] = rng.choice(["own", "own", "mixed"]), "bot"
                move = rng.randint(52, 60)
                p["moves"].append((datetime.combine(self.start + timedelta(days=move), datetime.min.time()),
                                   self._jitter(new_area[group], 0.2, 1.6)))
                self._plan(pid, "home", self._rhythm(0, move, rng.uniform(5, 8)), "Burger Max", branch=1)
                if i < last_far:   # one last order after the move, still sent from their old branch SIM-02
                    day = self.start + timedelta(days=move + rng.randint(0, 3))
                    self.visit("home", pid, self._dt(day, rng.choice([13, 19, 20])), branch=1,
                               items=[("Burger Max", 1), ("Fries S", 1)], pickup=False, cancelled=False)
                # near Mirzo Ulugbek a third of them now order from Chain F (dearer): a move, not a price
                rv, rb = ("F", 3) if group == "near_branch" and rng.random() < 0.35 else ("B", b_branch[group])
                if rv == "F":
                    p["chan"]["F"], p["src"]["F"] = p["chan"]["B"], "bot"
                dish = [("Burger F", 1), ("Cola F", 1)] if rv == "F" else [("Big Burger", 1), ("Cola", 1)]
                for d in self._rhythm(move + rng.uniform(10, 20), DAYS, rng.uniform(5, 8), first=0):
                    self.visit(rv, pid, self._dt(self.start + timedelta(days=d), self._hour(rv, pid)),
                               branch=rb, items=dish, pickup=False, cancelled=False)
        for _ in range(self.n(150)):   # decoys: silent with no change of distance and no orders anywhere
            pid = self._person(self._jitter(chil, 1.0, 2.8), 0.3, 12, "decoy", "lapsed")
            self._chan(pid, "home", 0.85)
            self._plan(pid, "home", self._rhythm(0, rng.randint(52, 60), rng.uniform(5, 8)), "Burger Max", branch=1)

    # ------------------------------------------------------------------ 14. the big table
    def _s14_big_table(self) -> None:
        rng = self.rng
        areas = [self.branch_loc("home", i) for i in (0, 1, 2, 4, 5)]
        for group, n in (("two_rhythms", 130, ), ("big_elsewhere", 90), ("new_year", 260), ("one_big", 150)):
            for _ in range(self.n(n)):
                role = "decoy" if group == "one_big" else "planted"
                pid = self._person(self._jitter(rng.choice(areas), 0.3, 2.5), 0.3, 14, role, group)
                self._chan(pid, "home", 0.8)
                p = self.people[pid]
                p["chan"]["B"], p["src"]["B"] = "own", "bot"
                self._plan(pid, "home", self._rhythm(0, DAYS, rng.uniform(5, 8)), rng.choice(MAINS["home"][:6]))
                if group in ("two_rhythms", "big_elsewhere"):
                    gap = rng.uniform(28, 35)
                    t = (DAYS - 1) - rng.uniform(24, 30)      # last big order 24-30 days ago: the next is due now
                    bigs = []
                    while t >= 0:
                        bigs.append(t)
                        t -= gap + rng.uniform(-2, 2)
                    r = "B" if group == "big_elsewhere" else "home"
                    for t in bigs:
                        day = self.start + timedelta(days=int(t))
                        while day.weekday() < 5:              # gatherings are on a weekend evening
                            day -= timedelta(days=1)
                        self.visit(r, pid, self._dt(day, rng.choice([18, 19, 20])), items=self._big(r),
                                   channel="bot", cancelled=False, pickup=False, promo="")
                    if rng.random() < 0.6:                    # a New Year table last year as well
                        self._ny_last(pid, r)
                elif group == "new_year":
                    self._ny_last(pid, "home")
                    for d in self._rhythm(0, 60, rng.uniform(6, 10)):
                        self._plan(pid, "home", [d], "Burger Max", year_ago=True)
                else:
                    day = self.start + timedelta(days=rng.randint(5, 80))
                    while day.weekday() < 5:
                        day -= timedelta(days=1)
                    self.visit("home", pid, self._dt(day, rng.choice([18, 19, 20])), items=self._big("home"),
                               channel="bot", cancelled=False, pickup=False, promo="")

    def _ny_last(self, pid: int, r: str) -> None:
        day = self.ny_last + timedelta(days=self.rng.choice([0, 1]))
        self.visit(r, pid, self._dt(day, self.rng.choice([15, 17, 19])), items=self._big(r), channel="bot",
                   cancelled=False, pickup=False, promo="")

    # ------------------------------------------------------------------ 16. the dish that vanished
    def _s16_dish_vanished(self) -> None:
        rng = self.rng
        yun, b3 = 2, self.branch_loc("home", 2)
        for f in self.stop_fridays:          # Burger Max off at SIM-03 on three Friday evenings, 18:00-22:00
            self.stoplog.append(("home", yun, "Burger Max", self._dt(f, 18, 0), self._dt(f, 22, 0)))
        last_stop = self.stop_fridays[-1]
        fridays = [self.start + timedelta(days=d) for d in range(DAYS) if (self.start + timedelta(days=d)).weekday() == 4]
        near = {"B": self.nearest("B", b3), "F": self.nearest("F", b3)}
        burger = {"B": [("Big Burger", 1), ("Cola", 1)], "F": [("Burger F", 1), ("Cola F", 1)]}

        def friday_regular(pid, branch, dish, stop_hits: bool, group: str, hours=(19, 20), rv: str = "B"):
            for f in fridays:
                if f in self.stop_fridays and stop_hits:
                    if group == "to_rival":    # the dish was not there: same dish family at a rival within 2 h
                        self.visit(rv, pid, self._dt(f, 20, rng.randrange(30, 59)), branch=near[rv],
                                   items=burger[rv], channel="bot", cancelled=False, pickup=False)
                    continue
                if stop_hits and f > last_stop:
                    if group == "to_rival" and rng.random() < 0.85:
                        self.visit(rv, pid, self._dt(f, rng.choice(hours)), branch=near[rv],
                                   items=burger[rv], channel="bot", cancelled=False, pickup=False)
                    continue
                if rng.random() < 0.88:
                    self.visit("home", pid, self._dt(f, rng.choice(hours)), branch=branch,
                               items=[(dish, 1)] + ([("Fries S", 1)] if rng.random() < 0.6 else []), cancelled=False)
            # a few orders on other days too, until they left
            for d in self._rhythm(0, DAYS, 14):
                day = self.start + timedelta(days=d)
                if day.weekday() != 4 and not (stop_hits and day > self.stop_fridays[0]):
                    self.visit("home", pid, self._dt(day, self._hour("home", pid)), branch=branch,
                               items=[(rng.choice(MAINS["home"]), 1)], cancelled=False)

        for group, n in (("to_rival", 110), ("silent", 70)):
            for _ in range(self.n(n)):
                pid = self._person(self._jitter(b3, 0.3, 2.0), 0.3, 16, "planted", group)
                self._chan(pid, "home", 0.8)
                rv = "F" if rng.random() < 0.4 else "B"       # 4 in 10 go to the dearer chain: not over price
                self.people[pid]["chan"][rv], self.people[pid]["src"][rv] = "own", "bot"
                friday_regular(pid, yun, "Burger Max", True, group, rv=rv)
        for group, n in (("other_branch", 150), ("other_dish", 80), ("lunch_time", 60)):
            for _ in range(self.n(n)):
                branch = rng.choice([0, 4]) if group == "other_branch" else yun
                pid = self._person(self._jitter(self.branch_loc("home", branch), 0.3, 2.0), 0.3, 16, "decoy", group)
                self._chan(pid, "home", 0.8)
                if group == "lunch_time":     # same dish, same branch, but at weekday lunch: never hit
                    for d in self._rhythm(0, DAYS, 4.5):
                        day = self.start + timedelta(days=d)
                        if day.weekday() < 5:
                            self.visit("home", pid, self._dt(day, rng.choice([12, 13])), branch=yun,
                                       items=[("Burger Max", 1)], cancelled=False)
                else:
                    dish = "Burger Max" if group == "other_branch" else rng.choice(["Lavash cheese", "Maxi Box"])
                    friday_regular(pid, branch, dish, False, group)

    def _stoplist_noise(self) -> None:
        """Ordinary stop-list events at every restaurant (a dish runs out for a few hours), plus a few right now."""
        rng = self.rng
        for r in RESTAURANTS:
            nb = len(BRANCHES[r])
            for _ in range(5 * nb):
                d = self.start + timedelta(days=rng.randrange(DAYS))
                h = rng.randint(10, 20)
                self.stoplog.append((r, rng.randrange(nb), rng.choice(list(MENUS[r])), self._dt(d, h, 0),
                                     self._dt(d, h, 0) + timedelta(hours=rng.randint(2, 5))))
            for i in range(min(nb, 4) if r == "home" else 1):   # stopped right now
                self.stoplog.append((r, i, rng.choice(SIDES[r] + [MAINS[r][-1]]),
                                     self.now - timedelta(hours=3), self.now + timedelta(hours=6)))

    # ------------------------------------------------------------------ 21. away, not gone
    def _s21_away(self) -> None:
        rng = self.rng
        uni = self.branch_loc("home", 3)
        b0, b1 = self.break_last
        ya0 = self.year_ago[0]
        cheap = ["Lavash classic", "Hot-dog", "Shaurma"]
        hours = (20, 21, 22, 23, 0)

        def student(pid, last_day: int, year_ago: bool):
            self.people[pid]["fav_hour"] = 22
            days = [d for d in self._rhythm(0, last_day, rng.uniform(3, 5.5), first=rng.uniform(0, 3)) if d < last_day - 1]
            self._plan(pid, "home", days + [last_day], rng.choice(cheap), branch=3, hours=hours)
            if year_ago:   # last season: home for the break from ~20 Dec, back from ~18 Jan
                left = (b0 - ya0).days - rng.randint(0, 3)
                back = (b1 - ya0).days + rng.randint(1, 4)
                end = (self.year_ago[1] - ya0).days
                gap = rng.uniform(3, 5.5)
                days = self._rhythm(0, left, gap) + self._rhythm(back, end, gap, first=0)
                self._plan(pid, "home", days, rng.choice(cheap), branch=3, hours=hours, year_ago=True)

        for group, n in (("left_early", 120), ("still_here", 80)):
            for _ in range(self.n(n)):
                pid = self._person(self._jitter(uni, 0.2, 1.5), 0.3, 21, "planted", group)
                self._chan(pid, "home", 0.9, src="bot")
                student(pid, rng.randint(83, 86) if group == "left_early" else rng.randint(87, 89), True)
        for _ in range(self.n(100)):   # decoys: student-like guests with no history a year ago (first-years)
            pid = self._person(self._jitter(uni, 0.2, 1.5), 0.3, 21, "decoy", "no_history")
            self._chan(pid, "home", 0.9, src="bot")
            student(pid, rng.randint(80, 89), False)
        areas = [self.branch_loc("home", i) for i in (0, 2, 4)]
        for _ in range(self.n(150)):   # decoys: regulars quiet now who ordered right through last winter
            pid = self._person(self._jitter(rng.choice(areas), 0.3, 2.5), 0.3, 21, "decoy", "quiet_regular")
            self._chan(pid, "home", 0.85)
            fav = rng.choice(MAINS["home"])
            gap = rng.uniform(3.5, 6)
            self._plan(pid, "home", self._rhythm(0, rng.randint(76, 82), gap, shape=10), fav)
            self._plan(pid, "home", self._rhythm(0, (self.year_ago[1] - ya0).days, gap, shape=10), fav, year_ago=True)

    # ------------------------------------------------------------------ tenants and the hidden response
    def tenant(self, r: str, extra: list[tuple] | None = None) -> "FakeTenant":
        return FakeTenant(self, r, self.visits[r] if extra is None else extra)

    def truth_rows(self) -> list[dict]:
        return list(self.truth)

    def respond(self, assignments: list[dict], start: datetime, horizon_days: int = 7) -> dict[str, list[tuple]]:
        """The hidden week after a campaign: who orders, by planted group and by arm (offer or control).

        assignments: [{"pid", "scenario", "control", "sender" (restaurant key), "product", "level", "gift_uzs",
                       "code", "hold"}]. Rates are invented (RESPONSE); a guest nobody planted orders at the same
        rate with or without an offer. Responders are drawn by a hash, so the result is deterministic.
        """
        group_of = {(t["pid"], t["scenario"]): t["group"] for t in self.truth}
        cells: dict[tuple, list[dict]] = {}
        for a in assignments:
            g = group_of.get((a["pid"], a["scenario"]))
            cells.setdefault((a["scenario"], g, bool(a.get("control")) or bool(a.get("hold"))), []).append(a)
        out: dict[str, list[tuple]] = {r: [] for r in RESTAURANTS}
        rng = random.Random(self.seed + 7)
        for (sc, g, ctrl), rows in sorted(cells.items(), key=lambda kv: str(kv[0])):
            base, offer = RESPONSE.get((sc, g), (BACKGROUND_RESPONSE, BACKGROUND_RESPONSE))
            rate = base if ctrl else offer
            rows = sorted(rows, key=lambda a: hashlib.sha256(f"{a['pid']}:{start}".encode()).hexdigest())
            k = max(0, min(len(rows), int(round(rate * len(rows) + rng.uniform(-0.6, 0.6)))))
            for a in rows[:k]:
                r = a.get("sender") or "home"
                pid = a["pid"]
                when = start + timedelta(days=rng.uniform(0.3, horizon_days - 0.5))
                day = (when - timedelta(hours=5)).date()
                hour = self.people[pid].get("fav_hour") or rng.choice([13, 19, 20])
                dt = datetime.combine(day, datetime.min.time()) + timedelta(hours=hour if hour >= 5 else hour + 24,
                                                                            minutes=rng.randrange(60))
                if dt <= start:
                    dt = start + timedelta(hours=rng.uniform(3, 30))
                prod = a.get("product") if a.get("product") in MENUS[r] else rng.choice(MAINS[r])
                treated = not ctrl
                promo = None
                if treated and a.get("code") and (a.get("level") or a.get("gift_uzs")):
                    promo = f"code:{a['code']}:{a.get('level') or 0}:{a.get('gift_uzs') or 0}:{prod}"
                items = [(prod, 1), (DRINKS[r], 1)]
                if sc == 14:
                    items = self._big(r if r in FAST else "home")
                out[r].append((dt, pid, None, tuple(items), self.people[pid]["src"].get(r, "bot"), None, promo,
                               None, False, False))
        # resolve branch and distance like a normal order
        for r, vs in out.items():
            fixed = []
            for (dt, pid, _, items, ch, agg, promo, dist, canc, pick) in vs:
                b = self.nearest(r, self.loc_at(pid, dt))
                d = round(km(self.loc_at(pid, dt), self.branch_loc(r, b)) * 1.1, 1)
                fixed.append((dt, pid, b, items, ch, agg, promo, d, canc, pick))
            out[r] = fixed
        return out


class FakeTenant:
    """One restaurant of the network behind the Delever MCP surface (same tools and shapes as fixture.FakeDelever)."""

    def __init__(self, world: World, r: str, visits: list[tuple]) -> None:
        self.w, self.r = world, r
        self.name = RESTAURANTS[r]
        self.clock = world.now
        self.branches = [{"id": _id("b", r, i), "name": n, "open_time": "10:00", "close_time": "03:00",
                          "is_active": True, "menu_id": _id("m", r, i), "location": {"lat": lat, "long": lon},
                          "delivery_time": 40, "orders_limit": 100, "phones": ["+998 00 000 00 00"]}
                         for i, (n, lat, lon) in enumerate(BRANCHES[r])]
        self.menu_branch = {b["menu_id"]: i for i, b in enumerate(self.branches)}
        names = list(MENUS[r]) + ([PACK[r]] if r in PACK else [])
        self.products = [{"product_id": _id("p", r, n), "name": n, "price": MENUS[r].get(n, 1000),
                          "aggregator_availability": [
                              {"source_id": _id("s", a), "on": True,
                               "price": world.price(r, n, world.today, "agg")} for a, _ in AGGS]}
                         for n in names]
        self.pid_of_name = {p["name"]: p for p in self.products}
        self.by_branch_day: dict[tuple, list[int]] = {}
        self.by_day: dict[date, list[int]] = {}
        self.visits = sorted(visits, key=lambda v: v[0], reverse=True)
        for i, v in enumerate(self.visits):
            d = (v[0] - timedelta(hours=5)).date()
            self.by_branch_day.setdefault((v[2], d), []).append(i)
            self.by_day.setdefault(d, []).append(i)
        self._cache: dict[int, dict] = {}

    def drop_cache(self) -> None:
        self._cache.clear()

    def _order(self, i: int) -> dict:
        if i in self._cache:
            return self._cache[i]
        w, r = self.w, self.r
        dt, pid, b, items, channel, agg, promo, dist, cancelled, pickup = self.visits[i]
        bday = (dt - timedelta(hours=5)).date()
        ch = "agg" if agg else "own"
        lines = []
        for n, q in items:
            p = w.price(r, n, bday, ch)
            lines.append({"product_id": _id("p", r, n), "name": n, "quantity": q, "price": p, "total_amount": p * q,
                          "discount_price": 0, "discounts": []})
        if promo == "1+1" and lines:
            first = lines[0]
            lines.insert(0, dict(first, total_amount=0, quantity=1, discount_price=-first["price"],
                                 discounts=[{"discount_id": _id("d", r, "1+1"), "name": "1+1",
                                             "price": -first["price"]}]))
        disc = 0
        delivery = 0 if agg or pickup else DELIVERY_PRICE
        if promo and promo.startswith("code:"):
            _, code, level, gift, prod = promo.split(":", 4)
            for ln in lines:
                if ln["name"] == prod and float(level) > 0:
                    cut = int(round(ln["price"] * float(level), -2))
                    ln.update(total_amount=ln["total_amount"] - cut, discount_price=-cut,
                              discounts=[{"discount_id": _id("d", r, code), "name": f"Promokod {code}", "price": -cut}])
                    break
            if float(gift) > 0:
                if float(gift) >= DELIVERY_PRICE and delivery:
                    delivery = 0
                else:
                    disc = int(float(gift))
        if r in PACK:
            lines.append({"product_id": _id("p", r, PACK[r]), "name": PACK[r], "quantity": 1, "price": 1000,
                          "total_amount": 1000, "discount_price": 0, "discounts": []})
        sub = sum(ln["total_amount"] for ln in lines)
        if promo == "agg":
            disc = min(28600, sub // 5)
        uzum_shared = agg == "Uzum Tezkor" and (pid * 7919 + i) % 100 < 8
        if uzum_shared:
            who = (_id("c", r, "uzum-shared"), "UZUM Tezkor", "+998 00 000 00 01")
        elif agg:   # aggregators pass a relay number, never the guest's own phone
            who = (w.client_id(r, pid), f"Guest {pid}", f"+998 00 9{(pid * 31 + i) % 100:02d} {i % 100:02d} {pid % 100:02d}")
        else:
            who = (w.client_id(r, pid), f"Guest {pid}", w.phone(pid))
        o = {"order_id": _id("o", r, dt.isoformat(), pid, i), "external_order_id": 200000 + i,
             "aggregator_order_id": f"SIM-{r}-{i}" if agg else None, "status_id": CANCELLED if cancelled else FINISHED,
             "created_at": dt.isoformat(sep=" ", timespec="seconds"),
             "delivery_type": "aggregator" if agg else ("self-pickup" if pickup else "delivery"),
             "branch_id": self.branches[b]["id"], "branch_name": self.branches[b]["name"],
             "client_id": who[0], "client_name": who[1], "client_phone_number": who[2], "courier_id": None,
             "payment_type": agg or ("Click", "Payme", "Наличные")[i % 3], "paid": bool(agg),
             "order_amount": sub - disc + delivery, "delivery_price": delivery, "discount_price": -disc,
             "to_address": None if agg else "Simulated street 1", "comment": "Количество персон: 1",
             "products": lines,
             # made-up field, not in Delever: "agreed to offers from partner restaurants" (network consent)
             "client_network_opt_in": None if agg else bool(w.people[pid]["consent"]),
             "_source": "aggregator" if agg else channel, "_distance": dist}
        self._cache[i] = o
        return o

    async def call_tool(self, name: str, args: dict):
        fn = getattr(self, "t_" + name, None)
        if fn is None:
            raise RuntimeError(f"network fixture has no tool {name}")
        return _Res(fn(**args))

    def t_get_restaurant(self):
        return {"id": _id("r", self.r), "name": self.name, "country": {"currency": "UZS"},
                "work_hour_start": "10:00", "work_hour_end": "03:00", "phone": ["+998 00 000 00 00"]}

    def t_get_branches(self, limit=20, page=1, **_):
        return {"items": self.branches, "count": len(self.branches), "page": page, "limit": limit}

    def t_get_sources(self, type="all", limit=20, page=1, **_):  # noqa: A002
        items = [{"source_id": _id("s", a), "name": a, "type": "aggregator", "aggregator": a.lower()} for a, _ in AGGS]
        items += [{"source_id": _id("s", s), "name": s, "type": s if s != "app" else "android"}
                  for s in ("bot", "app", "website")]
        return {"items": items, "count": len(items)}

    def t_get_payment_types(self, limit=20, page=1, **_):
        names = [a for a, _ in AGGS] + ["Click", "Payme", "Наличные"]
        return {"items": [{"payment_type_id": _id("pt", n), "name": n, "type": "cash"} for n in names]}

    def _range(self, f, t):
        d0 = datetime.fromisoformat(str(f)[:10]).date()
        d1 = datetime.fromisoformat(str(t)[:10]).date()
        return [d0 + timedelta(days=i) for i in range((d1 - d0).days)]

    def t_get_branch_orders_with_products(self, branch_id, **a):
        b = next(i for i, x in enumerate(self.branches) if x["id"] == branch_id)
        rows = [i for d in self._range(a["from"], a["to"]) for i in self.by_branch_day.get((b, d), [])]
        limit, page = int(a.get("limit", 10)), int(a.get("page", 1))
        chunk = rows[(page - 1) * limit: page * limit]
        out = [{k: v for k, v in self._order(i).items() if not k.startswith("_")} for i in chunk]
        return {"branch_id": branch_id, "orders": out, "orders_count": len(out),
                "has_more": page * limit < len(rows), "page": page, "limit": limit}

    def t_search_orders(self, **a):
        rows = [i for d in self._range(a["from"], a["to"]) for i in self.by_day.get(d, [])]
        limit, page = int(a.get("limit", 20)), int(a.get("page", 1))
        out = []
        for i in rows[(page - 1) * limit: page * limit]:
            o = self._order(i)
            out.append({"order_id": o["order_id"], "id": o["order_id"], "client_id": o["client_id"],
                        "client_name": o["client_name"], "client_phone_number": o["client_phone_number"],
                        "source": o["_source"], "status_id": o["status_id"], "branch_id": o["branch_id"],
                        "order_amount": o["order_amount"], "delivery_price": o["delivery_price"],
                        "delivery_distance_km": o["_distance"], "created_at": o["created_at"]})
        return {"items": out, "count": len(rows), "page": page, "limit": limit}

    def t_get_menu_products(self, menu_id, status=None, limit=20, page=1, **_):
        if status in (False, "false", "inactive"):
            b = self.menu_branch.get(menu_id)
            names = sorted({p for (r, bi, p, t0, t1) in self.w.stoplog
                            if r == self.r and bi == b and t0 <= self.clock < t1})
            items = [self.pid_of_name[n] for n in names if n in self.pid_of_name]
        else:
            items = self.products
        chunk = items[(page - 1) * limit: page * limit]
        return {"items": [{"product_id": p["product_id"], "name": p["name"], "price": p["price"],
                           "aggregator_availability": p["aggregator_availability"],
                           "is_active": status not in (False, "false", "inactive")} for p in chunk],
                "count": len(items)}
