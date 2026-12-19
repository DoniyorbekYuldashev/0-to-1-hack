"""Real randomized marketing campaigns, for an out-of-sample check of the uplift model.

Files come from scikit-uplift's official data release (the same URLs and MD5 hashes as its `fetch_*` loaders,
https://github.com/maks-sh/scikit-uplift-data/releases) into var/public_data/<name>/ (git-ignored). No Kaggle
account. Downloads are refused above `max_mb` and checked against the published MD5. Files are read as untrusted
data: plain CSV through DuckDB, numeric features only, nothing executed.

Each loader returns a `PublicSet`: X (float32 features), t (1 = offer/communication), y (1 = response), and the
dataset card (source, licence as stated by the publisher, what the treatment and the outcome are).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from ..config import VAR_DIR

RELEASES = "https://github.com/maks-sh/scikit-uplift-data/releases/download"


def data_dir() -> Path:
    return VAR_DIR / "public_data"


@dataclass
class FileSpec:
    url: str
    md5: str | tuple[str, ...]
    mb: float


@dataclass
class Card:
    name: str
    title: str
    source: str
    licence: str
    treatment: str
    outcome: str
    files: dict[str, FileSpec]
    note: str = ""


@dataclass
class PublicSet:
    card: Card
    X: pd.DataFrame
    t: np.ndarray
    y: np.ndarray
    info: dict = field(default_factory=dict)


CARDS: dict[str, Card] = {
    "hillstrom": Card(
        "hillstrom", "Hillstrom MineThatData e-mail test (US retailer, 2008)",
        "Kevin Hillstrom, MineThatData E-Mail Analytics Challenge "
        "(blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html); copy from scikit-uplift-data",
        "published by the author for public analysis; no formal licence stated",
        "women's merchandise e-mail vs no e-mail (random 1/3 each; the men's e-mail arm is left out)",
        "visited the website within 2 weeks",
        {"hillstorm_no_indices.csv.gz": FileSpec(f"{RELEASES}/hillstrom-v1/hillstorm_no_indices.csv.gz",
                                                 "a68a81291f53a14f4e29002629803ba3", 0.5)}),
    "x5": Card(
        "x5", "X5 RetailHero (Russian grocery retailer, 2019)",
        "X5 Retail Group, RetailHero uplift hackathon (ods.ai/competitions/x5-retailhero-uplift-modeling); "
        "copy from scikit-uplift-data",
        "competition data shared for research; no formal licence stated",
        "communication with an offer vs none (an SMS in scikit-uplift's RetailHero tutorial); 50/50 random",
        "purchased after the communication",
        {"uplift_train.csv.gz": FileSpec(f"{RELEASES}/x5-v1/uplift_train.csv.gz",
                                         ("2720bbb659daa9e0989b2777b6a42d19", "1e8cc349ec573a25a3ae476938dc6c74"), 1.2),
         "clients.csv.gz": FileSpec(f"{RELEASES}/x5-v1/clients.csv.gz", "b9cdeb2806b732771de03e819b3354c5", 7.6),
         "purchases.csv.gz": FileSpec(f"{RELEASES}/x5-v1/purchases.csv.gz",
                                      ("48d2de13428e24e8b61d66fef02957a8", "9930b62febb9b321b35d6dabc06d5bb1"), 611)},
        "features: client age/gender/card dates + aggregates of the purchase history before the communication"),
    "lenta": Card(
        "lenta", "Lenta BigTarget (Russian hypermarket chain, 2020)",
        "Lenta and Microsoft, BigTarget hackathon 2020; copy from scikit-uplift-data",
        "hackathon data shared for research; no formal licence stated",
        "marketing communication vs none (channel not documented; features include past SMS response); 75/25",
        "visited a store (response_att)",
        {"lenta_dataset.csv.gz": FileSpec(f"{RELEASES}/lenta-v1/lenta_dataset.csv.gz",
                                          "6ab28ff0989ed8b8647f530e2e86452f", 145)},
        "random subsample of 300,000 of 687,029 customers (memory/time on an 8 GB laptop)"),
    "criteo": Card(
        "criteo", "Criteo uplift (display advertising incrementality tests)",
        "Criteo AI Lab, Diemert et al. AdKDD 2018 (ailab.criteo.com/criteo-uplift-prediction-dataset); "
        "10% sample from scikit-uplift-data",
        "CC BY-NC-SA 4.0 (non-commercial; cite the paper)",
        "eligible for ad targeting vs held out (not a message channel); 85/15",
        "visited the advertiser's site",
        {"criteo10.csv.gz": FileSpec(f"{RELEASES}/criteo-v1/criteo10.csv.gz", "fe159bcee2cea57548e48eb2d7d5d00c", 32)},
        "random subsample of 1,000,000 of the 10% sample (1.4M rows)"),
}


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(name: str, max_mb: float = 700, download: bool = True) -> Path:
    """Make sure the dataset's files are present and intact; returns its folder."""
    import httpx

    card = CARDS[name]
    folder = data_dir() / name
    folder.mkdir(parents=True, exist_ok=True)
    for fname, spec in card.files.items():
        p = folder / fname
        ok = {spec.md5} if isinstance(spec.md5, str) else set(spec.md5)
        if p.exists() and _md5(p) in ok:
            continue
        if not download:
            raise FileNotFoundError(f"{p} missing; run `uv run refill validate --download`")
        if spec.mb > max_mb:
            raise RuntimeError(f"{fname} is ~{spec.mb:.0f} MB, above max_mb={max_mb}")
        with httpx.Client(follow_redirects=True, timeout=600) as c:
            head = c.head(spec.url)
            size = int(head.headers.get("content-length") or 0)
            if size > max_mb * 1e6:
                raise RuntimeError(f"{fname}: server says {size / 1e6:.0f} MB, above max_mb={max_mb}")
            tmp = p.with_suffix(p.suffix + ".part")
            with c.stream("GET", spec.url) as r, open(tmp, "wb") as fh:
                r.raise_for_status()
                for chunk in r.iter_bytes(1 << 20):
                    fh.write(chunk)
        if _md5(tmp) not in ok:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"{fname}: MD5 does not match the published hash; file removed")
        tmp.replace(p)
    return folder


def _q(con, sql: str, *params) -> pd.DataFrame:
    return con.execute(sql, list(params)).df()


def _numeric(df: pd.DataFrame) -> pd.DataFrame:
    out = df.apply(pd.to_numeric, errors="coerce").astype(np.float32)
    return out.replace([np.inf, -np.inf], np.nan)


# ------------------------------------------------------------------ loaders

def load_hillstrom(folder: Path, **_) -> PublicSet:
    con = duckdb.connect()
    d = _q(con, "SELECT * FROM read_csv_auto(?, header=true)", str(folder / "hillstorm_no_indices.csv.gz"))
    d = d[d["segment"].isin(["Womens E-Mail", "No E-Mail"])].reset_index(drop=True)
    X = pd.DataFrame({
        "recency": d["recency"], "history": d["history"], "mens": d["mens"], "womens": d["womens"],
        "newbie": d["newbie"], "history_segment": d["history_segment"].astype(str).str[0].astype(int),
    })
    for c in ("Urban", "Surburban", "Rural"):
        X[f"zip_{c.lower()}"] = (d["zip_code"] == c).astype(int)
    for c in ("Phone", "Web", "Multichannel"):
        X[f"channel_{c.lower()}"] = (d["channel"] == c).astype(int)
    return PublicSet(CARDS["hillstrom"], _numeric(X), (d["segment"] == "Womens E-Mail").to_numpy(np.int8),
                     d["visit"].to_numpy(np.int8))


X5_FEATURES_SQL = """
WITH tx AS (
  SELECT client_id, transaction_id, min(transaction_datetime::TIMESTAMP) AS ts, max(purchase_sum) AS purchase_sum,
         max(regular_points_received) AS rp_recv, max(express_points_received) AS ep_recv,
         max(regular_points_spent) AS rp_spent, max(express_points_spent) AS ep_spent,
         any_value(store_id) AS store_id, count(DISTINCT product_id) AS n_products
  FROM read_csv_auto(?, header=true) GROUP BY 1, 2),
ref AS (SELECT max(ts) AS ref FROM tx)
SELECT client_id,
       count(*) AS n_tx,
       count(*) FILTER (WHERE ts >= ref - INTERVAL 30 DAY) AS n_tx_30d,
       count(*) FILTER (WHERE ts >= ref - INTERVAL 7 DAY) AS n_tx_7d,
       date_diff('hour', max(ts), any_value(ref)) / 24.0 AS recency_days,
       date_diff('hour', min(ts), any_value(ref)) / 24.0 AS tenure_days,
       sum(purchase_sum) AS spend, avg(purchase_sum) AS avg_check, max(purchase_sum) AS max_check,
       sum(purchase_sum) FILTER (WHERE ts >= ref - INTERVAL 30 DAY) AS spend_30d,
       sum(rp_recv) AS rp_recv, sum(ep_recv) AS ep_recv, sum(rp_spent) AS rp_spent, sum(ep_spent) AS ep_spent,
       avg(CASE WHEN ep_recv > 0 THEN 1.0 ELSE 0.0 END) AS express_share,
       count(DISTINCT store_id) AS n_stores, avg(n_products) AS avg_products,
       avg(hour(ts)) AS avg_hour, avg(CASE WHEN dayofweek(ts) IN (0, 6) THEN 1.0 ELSE 0.0 END) AS weekend_share
FROM tx, ref GROUP BY client_id
"""


def x5_purchase_features(folder: Path) -> pd.DataFrame:
    """Aggregates of each client's purchase history (45.8M product rows), cached as parquet (~1-3 min once)."""
    cache = folder / "purchase_features.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    con = duckdb.connect()
    con.execute("SET memory_limit='2GB'")
    con.execute("SET preserve_insertion_order=false")
    f = _q(con, X5_FEATURES_SQL, str(folder / "purchases.csv.gz"))
    f["mean_gap_days"] = f["tenure_days"] / (f["n_tx"] - 1).clip(lower=1)
    f["overdue"] = f["recency_days"] / f["mean_gap_days"].clip(lower=0.5)
    f.to_parquet(cache, index=False)
    return f


def load_x5(folder: Path, purchases: bool = True, **_) -> PublicSet:
    con = duckdb.connect()
    tr = _q(con, "SELECT * FROM read_csv_auto(?, header=true)", str(folder / "uplift_train.csv.gz"))
    cl = _q(con, "SELECT * FROM read_csv_auto(?, header=true)", str(folder / "clients.csv.gz"))
    d = tr.merge(cl, on="client_id", how="left")
    ref = pd.Timestamp("2019-03-19")
    issue = pd.to_datetime(d["first_issue_date"], errors="coerce")
    redeem = pd.to_datetime(d["first_redeem_date"], errors="coerce")
    X = pd.DataFrame({
        "age": pd.to_numeric(d["age"], errors="coerce").where(lambda a: a.between(10, 100)),
        "gender_f": (d["gender"] == "F").astype(int), "gender_m": (d["gender"] == "M").astype(int),
        "issue_days": (ref - issue).dt.days, "redeem_days": (ref - redeem).dt.days,
        "redeemed": redeem.notna().astype(int), "issue_to_redeem_days": (redeem - issue).dt.days,
    })
    if purchases and (folder / "purchases.csv.gz").exists():
        pf = x5_purchase_features(folder)
        X = pd.concat([X, d[["client_id"]].merge(pf, on="client_id", how="left").drop(columns="client_id")], axis=1)
    return PublicSet(CARDS["x5"], _numeric(X), d["treatment_flg"].to_numpy(np.int8), d["target"].to_numpy(np.int8),
                     {"purchase_features": purchases})


def load_lenta(folder: Path, max_rows: int = 300_000, seed: int = 42, **_) -> PublicSet:
    con = duckdb.connect()
    con.execute("SET memory_limit='3GB'")
    d = _q(con, f"SELECT * FROM read_csv_auto(?, header=true) USING SAMPLE reservoir({int(max_rows)} ROWS) "
                f"REPEATABLE ({int(seed)})", str(folder / "lenta_dataset.csv.gz"))
    t = (d.pop("group").astype(str) == "test").to_numpy(np.int8)
    y = d.pop("response_att").to_numpy(np.int8)
    g = d.pop("gender").astype(str)
    d = d.drop(columns=[c for c in ("CardHolder",) if c in d])
    X = _numeric(d)
    X["gender_f"] = (g.str.upper().str.startswith(("Ж", "F"))).astype(np.float32)
    X["gender_m"] = (g.str.upper().str.startswith(("М", "M"))).astype(np.float32)
    return PublicSet(CARDS["lenta"], X, t, y, {"rows_used": int(len(y)), "rows_total": 687_029})


def load_criteo(folder: Path, max_rows: int = 1_000_000, seed: int = 42, **_) -> PublicSet:
    con = duckdb.connect()
    d = _q(con, f"SELECT * FROM read_csv_auto(?, header=true) USING SAMPLE reservoir({int(max_rows)} ROWS) "
                f"REPEATABLE ({int(seed)})", str(folder / "criteo10.csv.gz"))
    X = _numeric(d[[f"f{i}" for i in range(12)]])
    return PublicSet(CARDS["criteo"], X, d["treatment"].to_numpy(np.int8), d["visit"].to_numpy(np.int8),
                     {"rows_used": int(len(d))})


LOADERS = {"hillstrom": load_hillstrom, "x5": load_x5, "lenta": load_lenta, "criteo": load_criteo}


def load(name: str, download: bool = False, max_mb: float = 700, **kw) -> PublicSet:
    folder = fetch(name, max_mb=max_mb, download=download)
    return LOADERS[name](folder, **kw)


def available() -> dict[str, bool]:
    out = {}
    for name, card in CARDS.items():
        out[name] = all((data_dir() / name / f).exists() for f in card.files)
    return out
