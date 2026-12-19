"""Simulator adapter: generate the demo restaurant into var/refill.duckdb (same data model as Delever)."""
from __future__ import annotations

from ..data.simulator import run


class SimulatorSource:
    def __init__(self, seed: int = 7, n_guests: int = 18000):
        self.seed, self.n_guests = seed, n_guests

    def load(self, path=None) -> dict:
        return run(seed=self.seed, n_guests=self.n_guests, path=path)
