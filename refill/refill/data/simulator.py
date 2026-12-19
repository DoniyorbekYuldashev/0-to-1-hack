"""Simulator: a realistic Tashkent delivery restaurant with 3 branches and 12 months of orders.

What it models
- 15-20k pseudonymous guests with personas (loyal / regular / occasional / rare), each with its own
  order rate, lifetime and gradual fading after churn ("sleeping" guests still order rarely).
- Daily demand: weekday/weekend, Uzbek holidays (`holidays` lib, UZ), New Year's Eve, a winter season,
  Ramadan (lunch drops, a spike before iftar), weather noise (AR(1) + bad-weather days).
- Hourly profile with lunch 12-14 and dinner 19-22 peaks. Kitchen capacity per branch: hours over
  capacity get slower delivery and lost (cancelled) orders, which is what peak shaving fixes.
- Menu with prices and food costs, baskets, a courier cost per order.
- Channel consents (push / telegram / sms / call), languages, opt-outs.
- Campaigns: a past "Скучаем −15%" SMS blast with no control group (to show wasted discount) and two
  randomized Refill tests with a 20% control group (to train and validate the uplift model).
- Ground truth: the true uplift of every offer x channel for every guest (``true_uplift``) and the true
  no-contact return probability, saved to ``sim_truth_uplift``. Tests check that the model recovers it.

Run: ``uv run refill simulate`` (writes var/refill.duckdb).
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from .. import db
from ..analytics.calendar import holiday_strength, iftar_hour, ramadan_day
from ..config import CAMPAIGN_WINDOW_DAYS, CHANNELS, DISCOUNT_LEVELS, ChannelPrices

RESTAURANT_ID = "demo_lazzat"
RESTAURANT_NAME = "Lazzat (demo)"
COURIER_COST_UZS = 6000
MARGIN_FLOOR_PCT = 0.35

BRANCHES = [  # branch_id, name, district, share of guests
    ("b_chilonzor", "Chilonzor", "Chilonzor", 0.40),
    ("b_yunusobod", "Yunusobod", "Yunusobod", 0.33),
    ("b_mirzo", "Mirzo Ulug'bek", "Mirzo Ulug'bek", 0.27),
]

MENU = [  # item_id, name, category, price, food cost, popularity
    ("m_plov", "Osh (choyxona palovi)", "main", 45000, 17000, 1.6),
    ("m_lagman", "Lag'mon", "main", 38000, 12500, 1.2),
    ("m_manti", "Manti (5 dona)", "main", 36000, 12000, 1.0),
    ("m_shashlik", "Shashlik (2 six)", "main", 52000, 24000, 1.0),
    ("m_lavash", "Lavash", "main", 32000, 12500, 1.5),
    ("m_shaurma", "Shaurma", "main", 30000, 11500, 1.1),
    ("m_burger", "Burger klassik", "main", 39000, 15000, 0.9),
    ("m_norin", "Norin", "main", 35000, 12000, 0.5),
    ("m_shurva", "Sho'rva", "main", 32000, 10500, 0.6),
    ("m_chuchvara", "Chuchvara", "main", 30000, 9500, 0.6),
    ("m_somsa", "Tandir somsa", "side", 12000, 4200, 1.0),
    ("m_achchiq", "Achchiq-chuchuk salat", "side", 15000, 3500, 1.0),
    ("m_fries", "Kartoshka fri", "side", 18000, 5000, 0.8),
    ("m_non", "Tandir non", "bread", 5000, 1500, 1.0),
    ("m_kola", "Kola 1 l", "drink", 14000, 8500, 1.0),
    ("m_kompot", "Kompot 1 l", "drink", 16000, 3500, 0.7),
    ("m_choy", "Ko'k choy (choynak)", "drink", 8000, 1000, 0.6),
    ("m_napoleon", "Napoleon tort (bo'lak)", "dessert", 22000, 8000, 1.0),
]

PERSONAS = {  # share, mean days between orders, mean lifetime (days) before fading
    "loyal": (0.12, 6.0, 420.0),
    "regular": (0.28, 14.0, 230.0),
    "occasional": (0.35, 35.0, 160.0),
    "rare": (0.25, 90.0, 120.0),
}

H = np.zeros(24)
WEEKDAY = H.copy()
WEEKDAY[9:24] = [0.35, 0.6, 1.2, 2.5, 2.6, 1.5, 0.85, 0.75, 1.0, 1.7, 2.5, 2.8, 2.2, 1.3, 0.6]
WEEKEND = H.copy()
WEEKEND[9:24] = [0.25, 0.45, 0.9, 1.8, 2.3, 1.9, 1.2, 1.0, 1.2, 1.8, 2.8, 3.2, 2.8, 1.7, 0.9]
NYE = H.copy()  # New Year's Eve: everything happens in the evening
NYE[9:24] = [0.2, 0.3, 0.6, 1.2, 1.4, 1.2, 1.1, 1.3, 1.9, 2.8, 3.6, 3.8, 3.4, 2.4, 1.2]

BAD_WEATHER_P = {1: 0.16, 2: 0.14, 3: 0.10, 4: 0.08, 5: 0.06, 6: 0.10, 7: 0.14, 8: 0.12,
                 9: 0.06, 10: 0.07, 11: 0.10, 12: 0.15}

# Each guest's usual time of day (truth, saved to sim_truth_guests): a habit share of their orders falls in their own
# daypart, the rest follows the restaurant's hourly profile. Daypart odds = the weekday profile's mass in each part, so
# the restaurant's hourly curve is unchanged on average. Quiet-hour offers work best on guests whose habit fits the slot.
DAYPARTS = {"morning": (9, 11), "lunch": (11, 15), "afternoon": (15, 18), "dinner": (18, 22), "late": (22, 24)}

# Channel effect on uplift: reach (open/answer rate) x persuasion.
CHANNEL_EFFECT = {"push": 0.55, "telegram": 0.80, "sms": 0.90, "call": 1.60}
U_MAX = 0.16


@dataclass
class SimConfig:
    seed: int = 7
    start: date = date(2025, 12, 19)
    end: date = date(2026, 12, 18)  # last day of history (inclusive); "today" is end + 1
    n_guests: int = 18000


# ---------------------------------------------------------------- ground truth

def true_uplift(recency_days, price_sens, churned, discount_pct, channel: str):
    """True added probability of an order within 7 days from one offer on one channel.

    Bell-shaped in recency (guests who stopped ~1-3 months ago respond most; active guests would order
    anyway; long-lost guests barely react), diminishing returns in discount depth, stronger for
    price-sensitive guests, scaled by channel reach and persuasion.
    """
    rec = np.asarray(recency_days, dtype=float)
    s = np.asarray(price_sens, dtype=float)
    ch = np.asarray(churned, dtype=bool)
    r = np.exp(-((np.log1p(rec) - np.log(50.0)) ** 2) / (2 * 0.70 ** 2))
    d = float(discount_pct)
    offer = 0.25 + (1.0 - np.exp(-d / 9.0)) * (0.6 + 0.8 * s)
    return U_MAX * r * offer * CHANNEL_EFFECT[channel] * np.where(ch, 0.75, 1.0)


# ---------------------------------------------------------------- calendar

def hour_profile(d: date) -> np.ndarray:
    if d.month == 12 and d.day == 31:
        prof = NYE.copy()
    elif d.weekday() >= 5 or holiday_strength(d) > 0:
        prof = WEEKEND.copy()
    else:
        prof = WEEKDAY.copy()
        if d.weekday() == 4:  # Friday evening
            prof[18:23] *= 1.12
    if ramadan_day(d):
        ih = iftar_hour(d) or 18.5
        peak = int(ih - 0.75)  # orders are placed ~45 min before iftar
        prof[11:15] *= 0.45
        prof[15:peak] *= 0.6
        prof[peak] *= 2.6
        prof[peak + 1] *= 1.8
        prof[22:24] *= 1.5
    return prof / prof.sum()


def day_multipliers(days: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    n = len(days)
    dow = np.array([0.93, 0.91, 0.94, 0.98, 1.08, 1.17, 1.10])[days.day_of_week]
    hol = np.array([{0.0: 1.0, 1.0: 1.12, 2.0: 1.35}[holiday_strength(d.date())] for d in days])
    season = 1 + 0.07 * np.cos(2 * np.pi * (days.day_of_year.to_numpy() - 15) / 365.25)
    ram = np.array([0.93 if ramadan_day(d.date()) else 1.0 for d in days])
    e = rng.normal(0, 1, n)
    z = np.zeros(n)
    for i in range(1, n):
        z[i] = 0.7 * z[i - 1] + 0.714 * e[i]
    bad = rng.random(n) < np.array([BAD_WEATHER_P[m] for m in days.month])
    weather = np.exp(0.05 * z) * np.where(bad, 1.15, 1.0)
    return dow * hol * season * ram * weather


# ---------------------------------------------------------------- helpers

def promo_code(campaign_id: str, guest_ref: str) -> str:
    h = hashlib.sha1(f"{campaign_id}:{guest_ref}".encode()).hexdigest().upper()
    alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    n = int(h[:12], 16)
    code = ""
    for _ in range(6):
        code += alphabet[n % 32]
        n //= 32
    return f"QYT-{code}"


CAMPAIGNS = [
    dict(campaign_id="c_test_sep", name="Refill test: uxlab qolgan mehmonlar (sentyabr)", source="refill",
         day=date(2026, 9, 16), kind="random", control=0.20, max_guests=9000),
    dict(campaign_id="c_skuchaem", name="Скучаем −15%", source="history",
         day=date(2026, 10, 14), kind="blast", discount=15, channel="sms", code="SKUCHAEM15"),
    dict(campaign_id="c_test_nov", name="Refill test: uxlab qolgan mehmonlar (noyabr)", source="refill",
         day=date(2026, 11, 18), kind="random", control=0.20, max_guests=9000),
    dict(campaign_id="c_refill_dec", name="Refill: uxlab qolganlarni qaytarish (dekabr)", source="refill",
         day=date(2026, 12, 2), kind="targeted", control=0.20),
]


# ---------------------------------------------------------------- main simulation

def simulate(cfg: SimConfig | None = None) -> dict[str, pd.DataFrame]:
    cfg = cfg or SimConfig()
    rng = np.random.default_rng(cfg.seed)
    t0 = time.time()

    D = (cfg.end - cfg.start).days + 1
    all_days = pd.date_range(cfg.start, cfg.end + timedelta(days=21), freq="D")
    cal = day_multipliers(all_days, rng)
    G = cfg.n_guests
    refs = np.array([f"g_{i:06d}" for i in range(G)])

    # ---- guests
    pnames = list(PERSONAS)
    shares = np.array([PERSONAS[p][0] for p in pnames])
    persona_idx = rng.choice(len(pnames), G, p=shares / shares.sum())
    base_int = np.array([PERSONAS[p][1] for p in pnames])[persona_idx]
    base_life = np.array([PERSONAS[p][2] for p in pnames])[persona_idx]
    rate = np.clip(1.0 / (base_int * rng.lognormal(0, 0.35, G)), 0.003, 0.4)
    existing = rng.random(G) < 0.40
    signup = np.where(existing, rng.integers(0, 21, G), (rng.beta(1.15, 1.0, G) * (D - 1)).astype(int))
    churn = (signup + base_life * rng.exponential(1.0, G)).astype(float)
    price_sens = rng.beta(2.0, 2.5, G)
    branch_ids = [b[0] for b in BRANCHES]
    bshare = np.array([b[3] for b in BRANCHES])
    home = rng.choice(len(BRANCHES), G, p=bshare)
    loyal_boost = np.isin(persona_idx, [0, 1]).astype(float)
    consent_push = rng.random(G) < 0.42 + 0.18 * loyal_boost
    consent_tg = rng.random(G) < 0.26 + 0.10 * loyal_boost
    consent_sms = rng.random(G) < 0.45
    consent_call = rng.random(G) < 0.15
    opted_sms = consent_sms & (rng.random(G) < 0.03)
    lang = rng.choice(["uz_latn", "ru", "uz_cyrl"], G, p=[0.55, 0.35, 0.10])
    mains = [m for m in MENU if m[2] == "main"]
    main_pop = np.array([m[5] for m in mains])
    fav_main = rng.choice(len(mains), G, p=main_pop / main_pop.sum())

    # ---- daily loop
    last_order = np.full(G, -10_000)
    camp_codes: dict[int, np.ndarray] = {}
    camp_discs: dict[int, np.ndarray] = {}
    scheduled: dict[int, list[tuple[np.ndarray, int]]] = {}
    ev_g, ev_d, ev_kind = [], [], []  # order events: guest, day, kind (0 organic, 1 induced)
    assignments, outreach = [], []
    truth_assign = []  # per campaign guest: the hidden inputs of true_uplift at send time (for the replay check)
    camps_by_day = {(c["day"] - cfg.start).days: (i, c) for i, c in enumerate(CAMPAIGNS)}
    prices = ChannelPrices()

    def fade_at(di: int, idx=None) -> np.ndarray:
        ch = churn if idx is None else churn[idx]
        return np.where(di <= ch, 1.0, 0.06 + 0.94 * np.exp(-(di - ch) / 18.0))

    def p0_window(idx: np.ndarray, d0: int) -> np.ndarray:
        """True P(at least one organic order in [d0, d0+7)) for guests idx, no contact."""
        stay = np.ones(len(idx))
        for k in range(CAMPAIGN_WINDOW_DAYS):
            p = np.clip(rate[idx] * fade_at(d0 + k, idx) * cal[d0 + k], 0, 0.9)
            stay *= 1 - p
        return 1 - stay

    for di in range(D):
        active = signup < di
        p = np.clip(rate * fade_at(di) * cal[di], 0, 0.9) * active
        hit = (rng.random(G) < p) | (signup == di)

        if di in camps_by_day:
            ci, c = camps_by_day[di]
            rec = di - last_order
            seen = last_order >= 0
            if c["kind"] == "blast":
                elig = np.where(seen & (rec >= 30) & (rec <= 150))[0]
                variants = np.array(["A"] * len(elig))
                discs = np.full(len(elig), c["discount"])
                chans = np.array([c["channel"]] * len(elig))
                codes = np.array([c["code"]] * len(elig))
            elif c["kind"] == "targeted":
                # what Refill's planner picks: 30-110 days silent, cheapest working channel, 10-15%
                ok = consent_tg | consent_push | (consent_sms & ~opted_sms)
                elig = np.where(seen & (rec >= 30) & (rec <= 110) & ok)[0]
                is_ctrl = rng.random(len(elig)) < c["control"]
                chans = np.where(consent_tg[elig], "telegram", np.where(consent_push[elig], "push", "sms"))
                discs = rng.choice([10, 15], len(elig))
                variants = np.where(is_ctrl, "control", np.array([f"{a}_{b}" for a, b in zip(chans, discs)]))
                discs = np.where(is_ctrl, 0, discs)
                codes = np.array([promo_code(c["campaign_id"], refs[g]) for g in elig], dtype=object)
                codes = np.where(is_ctrl, None, codes)
            else:
                any_consent = consent_push | consent_tg | (consent_sms & ~opted_sms) | consent_call
                elig = np.where(seen & (rec >= 7) & (rec <= 240) & any_consent)[0]
                if len(elig) > c["max_guests"]:
                    elig = np.sort(rng.choice(elig, c["max_guests"], replace=False))
                is_ctrl = rng.random(len(elig)) < c["control"]
                discs = rng.choice(DISCOUNT_LEVELS, len(elig))
                chans = []
                for g in elig:
                    opts = []
                    if consent_push[g]:
                        opts.append("push")
                    if consent_tg[g]:
                        opts.append("telegram")
                    if consent_sms[g] and not opted_sms[g]:
                        opts.append("sms")
                    if consent_call[g] and rng.random() < 0.35:
                        opts.append("call")
                    chans.append(opts[rng.integers(len(opts))] if opts else "push")
                chans = np.array(chans)
                variants = np.where(is_ctrl, "control", np.array([f"d{x}" for x in discs]))
                discs = np.where(is_ctrl, 0, discs)
                codes = np.array([promo_code(c["campaign_id"], refs[g]) for g in elig])
                codes = np.where(is_ctrl, None, codes)
            treated = variants != "control"
            # hidden truth at send time (consumes no random numbers, so the simulated data is unchanged)
            truth_assign.append(pd.DataFrame({
                "campaign_id": c["campaign_id"], "guest_ref": refs[elig], "recency_days": rec[elig].astype(float),
                "price_sensitivity": price_sens[elig], "churned": di > churn[elig], "p0_true": p0_window(elig, di)}))
            camp_codes[ci] = np.full(G, None, dtype=object)
            camp_codes[ci][elig] = codes
            camp_discs[ci] = np.zeros(G, dtype=int)
            camp_discs[ci][elig] = discs
            delivered = treated & (rng.random(len(elig)) < 0.97)
            # effect only for delivered contacts
            tg = elig[delivered]
            if len(tg):
                p0 = p0_window(tg, di)
                u = np.zeros(len(tg))
                rec_t = rec[tg]
                churned_t = di > churn[tg]
                for ch in CHANNELS:
                    m = chans[delivered] == ch
                    if m.any():
                        u[m] = true_uplift(rec_t[m], price_sens[tg][m], churned_t[m], 0, ch)
                for dl in DISCOUNT_LEVELS:
                    m = discs[delivered] == dl
                    if m.any() and dl > 0:
                        for ch in CHANNELS:
                            mm = m & (chans[delivered] == ch)
                            if mm.any():
                                u[mm] = true_uplift(rec_t[mm], price_sens[tg][mm], churned_t[mm], dl, ch)
                q = np.clip(u / np.clip(1 - p0, 1e-6, None), 0, 1)
                induced = rng.random(len(tg)) < q
                offs = rng.choice(CAMPAIGN_WINDOW_DAYS, len(tg), p=[0.35, 0.25, 0.15, 0.1, 0.07, 0.05, 0.03])
                for g, o in zip(tg[induced], offs[induced]):
                    scheduled.setdefault(di + int(o), []).append((np.array([g]), ci))
                # reactivation of churned guests who came back
                react = induced & churned_t & (rng.random(len(tg)) < 0.35)
                rg = tg[react]
                churn[rg] = di + base_life[rg] * 0.5 * rng.exponential(1.0, len(rg))
            ts = datetime.combine(c["day"], datetime.min.time()) + timedelta(hours=11)
            for k, g in enumerate(elig):
                assignments.append((c["campaign_id"], refs[g], variants[k], chans[k], int(discs[k]),
                                    codes[k], ts))
                if variants[k] != "control":
                    st = "delivered" if delivered[k] else "failed"
                    outreach.append((f"{c['campaign_id']}:{refs[g]}", c["campaign_id"], refs[g], chans[k],
                                     variants[k], st, None if delivered[k] else "provider_error",
                                     prices.cost(chans[k]) if delivered[k] or chans[k] != "call" else 0,
                                     ts + timedelta(minutes=int(rng.integers(0, 240)))))

        org = np.where(hit)[0]
        ev_g.append(org)
        ev_d.append(np.full(len(org), di))
        ev_kind.append(np.zeros(len(org), dtype=int))
        for arr, ci in scheduled.pop(di, []):
            ev_g.append(arr)
            ev_d.append(np.full(len(arr), di))
            ev_kind.append(np.full(len(arr), 1 + ci))
            last_order[arr] = di
        last_order[hit] = di

    g_all = np.concatenate(ev_g)
    d_all = np.concatenate(ev_d)
    k_all = np.concatenate(ev_kind)
    n = len(g_all)

    # ---- hours, branches, timestamps
    hours = np.zeros(n, dtype=int)
    for di in np.unique(d_all):
        m = d_all == di
        hours[m] = rng.choice(24, m.sum(), p=hour_profile((cfg.start + timedelta(days=int(di)))))
    daypart, habit = _hour_habits(cfg, G, g_all, d_all, hours)
    branch = np.where(rng.random(n) < 0.88, home[g_all], rng.integers(0, len(BRANCHES), n))
    minutes = rng.integers(0, 60, n)
    base_ts = np.datetime64(cfg.start) + d_all.astype("timedelta64[D]")
    created = base_ts.astype("datetime64[m]") + (hours * 60 + minutes).astype("timedelta64[m]")
    order_ids = np.array([f"o_{i:07d}" for i in range(n)])

    # ---- baskets
    item_rows = _baskets(rng, n, g_all, fav_main, d_all, cfg.start)
    menu_df = pd.DataFrame(MENU, columns=["item_id", "name", "category", "price_uzs", "cost_uzs", "pop"])
    oi = pd.DataFrame(item_rows, columns=["oidx", "item_id", "qty"])
    oi = oi.merge(menu_df[["item_id", "price_uzs", "cost_uzs"]], on="item_id")
    oi["line_price"] = oi["qty"] * oi["price_uzs"]
    oi["line_cost"] = oi["qty"] * oi["cost_uzs"]
    agg = oi.groupby("oidx")[["line_price", "line_cost"]].sum()
    subtotal = agg["line_price"].reindex(range(n)).fillna(0).astype(int).to_numpy()
    cost = agg["line_cost"].reindex(range(n)).fillna(0).astype(int).to_numpy()

    # ---- promos: campaign codes (window), organic restaurant promo
    promo = np.full(n, None, dtype=object)
    camp_of = np.full(n, None, dtype=object)
    disc_pct = np.zeros(n, dtype=int)
    induced = k_all > 0
    for ci, c in enumerate(CAMPAIGNS):
        m = k_all == 1 + ci
        if m.any():
            promo[m] = camp_codes[ci][g_all[m]]
            camp_of[m] = c["campaign_id"]
            disc_pct[m] = camp_discs[ci][g_all[m]]
    # organic orders inside a campaign window redeem the code with prob 0.8 (would have come anyway)
    cday = {ci: (c["day"] - cfg.start).days for ci, c in enumerate(CAMPAIGNS)}
    org_m = ~induced
    for ci, c in enumerate(CAMPAIGNS):
        d0 = cday[ci]
        win = org_m & (d_all >= d0) & (d_all < d0 + CAMPAIGN_WINDOW_DAYS)
        idx = np.where(win)[0]
        if not len(idx):
            continue
        codes = camp_codes[ci][g_all[idx]]
        has = np.array([x is not None for x in codes]) & (rng.random(len(idx)) < 0.8)
        sel = idx[has]
        promo[sel] = codes[has]
        camp_of[sel] = c["campaign_id"]
        disc_pct[sel] = camp_discs[ci][g_all[sel]]
    # campaign rows with 0% (message only) are not promo redemptions
    zero = (disc_pct == 0) & np.array([x is not None for x in promo])
    promo[zero & ~induced] = None
    camp_of[zero & ~induced] = None
    org_promo = (np.array([x is None for x in promo])) & (rng.random(n) < 0.03 + 0.10 * price_sens[g_all])
    promo[org_promo] = "LAZZAT10"
    disc_pct[org_promo] = 10
    discount = (np.round(subtotal * disc_pct / 100 / 100) * 100).astype(int)

    # ---- capacity, overload, delivery time
    orders = pd.DataFrame({
        "order_id": order_ids, "restaurant_id": RESTAURANT_ID,
        "branch_id": np.array(branch_ids)[branch], "guest_ref": refs[g_all],
        "created_at": pd.to_datetime(created), "subtotal_uzs": subtotal, "discount_uzs": discount,
        "total_uzs": subtotal - discount, "cost_uzs": cost, "promo_code": promo, "campaign_id": camp_of,
    })
    orders["hour_key"] = orders["created_at"].dt.floor("h")
    cnt = orders.groupby(["branch_id", "hour_key"]).size().rename("n").reset_index()
    caps = {}
    for b in branch_ids:
        caps[b] = int(np.ceil(cnt.loc[cnt.branch_id == b, "n"].quantile(0.975)))
    cnt["cap"] = cnt["branch_id"].map(caps)
    orders = orders.merge(cnt, on=["branch_id", "hour_key"], how="left")
    load = orders["n"] / orders["cap"]
    excess_share = np.clip((orders["n"] - orders["cap"]) / orders["n"], 0, None)
    cancel = rng.random(n) < excess_share.to_numpy() * 0.55
    base_min = np.clip(rng.normal(34, 8, n), 18, 80)
    orders["delivery_minutes"] = np.round(base_min + 70 * np.clip(load.to_numpy() - 0.8, 0, None)).astype(int)
    orders["status"] = np.where(cancel, "cancelled", "delivered")
    orders["cancel_reason"] = np.where(cancel, "overload", None)
    src_r = rng.random(n)
    gp, gt = consent_push[g_all], consent_tg[g_all]
    orders["source"] = np.where(gp & (src_r < 0.75), "app",
                                np.where(gt & (src_r < 0.85), "telegram",
                                         rng.choice(["web", "phone", "app"], n, p=[0.35, 0.25, 0.40])))
    orders = orders.drop(columns=["hour_key", "n", "cap"]).sort_values("created_at").reset_index(drop=True)

    order_items = pd.DataFrame({
        "order_id": order_ids[oi["oidx"].to_numpy()], "item_id": oi["item_id"], "qty": oi["qty"],
        "price_uzs": oi["price_uzs"], "cost_uzs": oi["cost_uzs"],
    })

    first_order = orders.groupby("guest_ref")["created_at"].min()
    guests = pd.DataFrame({
        "guest_ref": refs, "restaurant_id": RESTAURANT_ID, "home_branch_id": np.array(branch_ids)[home],
        "first_order_at": first_order.reindex(refs).to_numpy(), "language": lang,
        "consent_push": consent_push, "consent_telegram": consent_tg, "consent_sms": consent_sms,
        "consent_call": consent_call, "opted_out_sms": opted_sms, "opted_out_call": False,
    })
    guests = guests[guests["first_order_at"].notna()].reset_index(drop=True)

    restaurants = pd.DataFrame([{
        "restaurant_id": RESTAURANT_ID, "name": RESTAURANT_NAME, "currency": "UZS",
        "margin_floor_pct": MARGIN_FLOOR_PCT, "courier_cost_uzs": COURIER_COST_UZS, "source": "simulator"}])
    branches = pd.DataFrame([{
        "branch_id": b, "restaurant_id": RESTAURANT_ID, "name": nm, "district": dist,
        "open_hour": 9, "close_hour": 24, "capacity_override": None} for b, nm, dist, _ in BRANCHES])
    menu_items = menu_df.drop(columns=["pop"]).assign(restaurant_id=RESTAURANT_ID, active=True)[
        ["item_id", "restaurant_id", "name", "category", "price_uzs", "cost_uzs", "active"]]
    today = cfg.end + timedelta(days=1)
    tomorrow = today + timedelta(days=1)
    stop_list = pd.DataFrame([  # out-of-stock dishes: quiet-hour offers never push them
        {"branch_id": "b_yunusobod", "item_id": "m_norin", "day": today},
        {"branch_id": "b_mirzo", "item_id": "m_napoleon", "day": today},
        {"branch_id": "b_chilonzor", "item_id": "m_shashlik", "day": today},
        {"branch_id": "b_chilonzor", "item_id": "m_shashlik", "day": tomorrow},
        {"branch_id": "b_chilonzor", "item_id": "m_somsa", "day": tomorrow},
        {"branch_id": "b_yunusobod", "item_id": "m_manti", "day": tomorrow},
    ])

    campaigns = []
    for c in CAMPAIGNS:
        st = datetime.combine(c["day"], datetime.min.time()) + timedelta(hours=11)
        nsent = sum(1 for a in assignments if a[0] == c["campaign_id"] and a[2] != "control")
        campaigns.append({
            "campaign_id": c["campaign_id"], "restaurant_id": RESTAURANT_ID, "name": c["name"],
            "source": c["source"], "goal": "bring back sleeping guests", "created_at": st, "start_at": st,
            "end_at": st + timedelta(days=CAMPAIGN_WINDOW_DAYS), "budget_uzs": None,
            "has_control": c["kind"] in ("random", "targeted"), "status": "done",
            "plan_json": f'{{"contacted": {nsent}}}'})
    campaigns = pd.DataFrame(campaigns)
    camp_assign = pd.DataFrame(assignments, columns=["campaign_id", "guest_ref", "variant", "channel",
                                                     "discount_pct", "promo_code", "assigned_at"])
    outreach_events = pd.DataFrame(outreach, columns=["request_id", "campaign_id", "guest_ref", "channel",
                                                      "variant", "status", "reason", "cost_uzs", "event_at"])
    outreach_events.insert(0, "event_id", [f"ev_{i:07d}" for i in range(len(outreach_events))])
    outreach_events["outcome"] = None
    outreach_events["dry_run"] = False
    outreach_events = outreach_events[["event_id", "request_id", "campaign_id", "guest_ref", "channel", "variant",
                                       "status", "reason", "cost_uzs", "outcome", "event_at", "dry_run"]]

    # ---- ground truth as of today, for every guest seen so far
    last_seen = orders.groupby("guest_ref")["created_at"].max()
    seen_idx = np.array([int(r[2:]) for r in last_seen.index])
    t_idx = D  # index of "today"
    rec_today = (pd.Timestamp(today) - last_seen.dt.normalize()).dt.days.to_numpy()
    p0_true = p0_window(seen_idx, t_idx)
    churned_now = t_idx > churn[seen_idx]
    truth = []
    for ch in CHANNELS:
        for dl in DISCOUNT_LEVELS:
            u = true_uplift(rec_today, price_sens[seen_idx], churned_now, dl, ch)
            u = np.minimum(u, 0.97 - p0_true)
            truth.append(pd.DataFrame({"guest_ref": refs[seen_idx], "as_of": today, "channel": ch,
                                       "discount_pct": dl, "p0_true": p0_true, "uplift_true": u}))
    sim_truth = pd.concat(truth, ignore_index=True)
    truth_cap = pd.DataFrame([{"branch_id": b, "true_capacity": caps[b]} for b in branch_ids])
    truth_guests = pd.DataFrame({"guest_ref": refs[seen_idx],
                                 "persona": np.array(pnames)[persona_idx[seen_idx]],
                                 "price_sensitivity": price_sens[seen_idx], "churned": churned_now,
                                 "daypart": np.array(list(DAYPARTS))[daypart[seen_idx]],
                                 "habit": habit[seen_idx]})

    print(f"simulated {len(orders):,} orders, {len(guests):,} guests in {time.time() - t0:.1f}s")
    return {
        "restaurants": restaurants, "branches": branches, "menu_items": menu_items, "stop_list": stop_list,
        "guests": guests, "orders": orders, "order_items": order_items, "campaigns": campaigns,
        "campaign_assignments": camp_assign, "outreach_events": outreach_events,
        "sim_truth_uplift": sim_truth, "sim_truth_capacity": truth_cap, "sim_truth_guests": truth_guests,
        "sim_truth_assign": pd.concat(truth_assign, ignore_index=True) if truth_assign else pd.DataFrame(),
    }


def daypart_mass(prof: np.ndarray) -> np.ndarray:
    return np.array([prof[a:b].sum() for a, b in DAYPARTS.values()])


def _hour_habits(cfg: SimConfig, G: int, g_all: np.ndarray, d_all: np.ndarray, hours: np.ndarray):
    """Give each guest a usual daypart and a habit strength, then re-draw a habit share of their order hours inside
    that daypart. A separate random stream: every other simulated draw stays exactly as before."""
    hrng = np.random.default_rng(cfg.seed + 7919)
    mass = daypart_mass(WEEKDAY / WEEKDAY.sum())
    daypart = hrng.choice(len(DAYPARTS), G, p=mass / mass.sum())
    habit = hrng.beta(2.0, 2.0, G) * 0.8
    redraw = hrng.random(len(g_all)) < habit[g_all]
    parts = list(DAYPARTS.values())
    for di in np.unique(d_all[redraw]):
        prof = hour_profile(cfg.start + timedelta(days=int(di)))
        m_day = redraw & (d_all == di)
        for k, (a, b) in enumerate(parts):
            idx = np.where(m_day & (daypart[g_all] == k))[0]
            p = prof[a:b]
            if len(idx) and p.sum() > 0:
                hours[idx] = a + hrng.choice(b - a, len(idx), p=p / p.sum())
    return daypart, habit


def _baskets(rng, n, g_all, fav_main, d_all, start: date):
    mains = [m for m in MENU if m[2] == "main"]
    pop = np.array([m[5] for m in mains])
    main_choice = np.where(rng.random(n) < 0.55, fav_main[g_all], rng.choice(len(mains), n, p=pop / pop.sum()))
    weekday = (pd.Timestamp(start) + pd.to_timedelta(d_all, unit="D")).day_of_week.to_numpy()
    fam = rng.random(n) < np.where(weekday >= 5, 0.30, 0.18)
    qty = np.where(fam, rng.integers(2, 5, n), np.where(rng.random(n) < 0.15, 2, 1))
    rows = []
    oidx = np.arange(n)
    main_ids = np.array([m[0] for m in mains])
    rows.append(pd.DataFrame({"oidx": oidx, "item_id": main_ids[main_choice], "qty": qty}))

    def add(item_ids, prob, qty_from_main=False, weights=None):
        m = rng.random(n) < prob
        ids = np.array(item_ids)
        pick = rng.choice(len(ids), m.sum(), p=weights) if len(ids) > 1 else np.zeros(m.sum(), dtype=int)
        q = qty[m] if qty_from_main else np.ones(m.sum(), dtype=int)
        rows.append(pd.DataFrame({"oidx": oidx[m], "item_id": ids[pick], "qty": q}))

    add(["m_somsa", "m_achchiq", "m_fries"], 0.45, True, [0.35, 0.40, 0.25])
    add(["m_non"], 0.5, True)
    add(["m_kola", "m_kompot", "m_choy"], 0.6, False, [0.45, 0.33, 0.22])
    add(["m_napoleon"], 0.10, False)
    return pd.concat(rows, ignore_index=True).to_numpy().tolist()


def write(tables: dict[str, pd.DataFrame], path=None) -> None:
    con = db.connect(path)
    extra = {"sim_truth_guests": "CREATE TABLE IF NOT EXISTS sim_truth_guests (guest_ref VARCHAR, persona VARCHAR,"
                                 " price_sensitivity DOUBLE, churned BOOLEAN, daypart VARCHAR, habit DOUBLE)",
             "sim_truth_assign": "CREATE TABLE IF NOT EXISTS sim_truth_assign (campaign_id VARCHAR, guest_ref VARCHAR,"
                                 " recency_days DOUBLE, price_sensitivity DOUBLE, churned BOOLEAN, p0_true DOUBLE)"}
    with db._lock:
        for t in list(tables) + ["approvals"]:
            con.execute(f"DROP TABLE IF EXISTS {t}")
        db.init_schema(con)
        for ddl in extra.values():
            con.execute(ddl)
        for name, frame in tables.items():
            if frame is None or not len(frame):
                continue
            con.register("_tmp", frame)
            cols = ", ".join(frame.columns)
            con.execute(f"INSERT INTO {name} ({cols}) SELECT {cols} FROM _tmp")
            con.unregister("_tmp")


def run(seed: int = 7, n_guests: int = 18000, path=None) -> dict[str, int]:
    tables = simulate(SimConfig(seed=seed, n_guests=n_guests))
    write(tables, path)
    return {k: len(v) for k, v in tables.items()}
