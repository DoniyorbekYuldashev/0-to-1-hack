"""CSV adapter (backup when MCP is unavailable): a folder with orders.csv [+ branches.csv, menu.csv, guests.csv].

orders.csv columns (header names as in schema.sql): order_id, guest_ref, branch_id, created_at, total_uzs
[, subtotal_uzs, discount_uzs, cost_uzs, status, promo_code]. guest_ref must be pseudonymous (no phones):
phone-like values are hashed on load.

Run: REFILL_SOURCE=csv uv run python -m refill.adapters.csv <folder>
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

from ..config import VAR_DIR, env
from .base import fill_guests_from_orders, normalize_orders, write_tables
from .delever_mcp import pseudonymize


class CsvSource:
    def __init__(self, folder: str | Path, restaurant_id: str = "csv_restaurant", restaurant_name: str = "Restaurant",
                 margin_floor_pct: float = 0.30, courier_cost_uzs: int = 0, default_cost_ratio: float = 0.35):
        self.folder = Path(folder)
        self.rid, self.name = restaurant_id, restaurant_name
        self.floor, self.courier, self.ratio = margin_floor_pct, courier_cost_uzs, default_cost_ratio

    def _read(self, name: str) -> pd.DataFrame:
        p = self.folder / f"{name}.csv"
        return pd.read_csv(p) if p.exists() else pd.DataFrame()

    def load(self, path=None) -> dict:
        orders = self._read("orders")
        if orders.empty:
            raise FileNotFoundError(f"{self.folder / 'orders.csv'} is missing or empty")
        orders["guest_ref"] = orders["guest_ref"].map(lambda v: v if str(v).startswith(("g_", "dlv_")) else pseudonymize(v))
        orders["restaurant_id"] = self.rid
        orders = normalize_orders(orders, self.courier, self.ratio)
        guests_in = self._read("guests")
        if not guests_in.empty:
            guests_in["guest_ref"] = guests_in["guest_ref"].map(lambda v: v if str(v).startswith(("g_", "dlv_")) else pseudonymize(v))
        guests = fill_guests_from_orders(orders, self.rid, guests_in if not guests_in.empty else None)
        branches = self._read("branches")
        if branches.empty:
            branches = pd.DataFrame({"branch_id": orders["branch_id"].unique()})
            branches["name"] = branches["branch_id"]
        branches["restaurant_id"] = self.rid
        menu = self._read("menu")
        if not menu.empty:
            menu["restaurant_id"] = self.rid
            if "cost_uzs" not in menu:
                menu["cost_uzs"] = (menu["price_uzs"] * self.ratio).round().astype("int64")
        restaurants = pd.DataFrame([{"restaurant_id": self.rid, "name": self.name, "margin_floor_pct": self.floor,
                                     "courier_cost_uzs": self.courier, "source": "csv"}])
        return write_tables({"restaurants": restaurants, "branches": branches, "menu_items": menu, "guests": guests,
                             "orders": orders, "order_items": self._read("order_items")},
                            path or (VAR_DIR / "refill_csv.duckdb"))


if __name__ == "__main__":
    print(CsvSource(sys.argv[1], restaurant_name=env("CSV_RESTAURANT_NAME", "Restaurant") or "Restaurant").load())
