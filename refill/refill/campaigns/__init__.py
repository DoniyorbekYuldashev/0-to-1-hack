"""Campaign layer shared by every Refill campaign (quiet-hours offers, win-back, regulars):

- store.py     SQLite registry of runs, per-guest rows and contacts (var/campaigns.sqlite3);
- controls.py  5% global control, local control per campaign (50/50 small, 90/10 otherwise, off once proven),
               weekly frequency cap across all campaigns;
- measure.py   treated vs local control and targeted vs global control: incremental orders, incremental margin
               after discount cost, margin of campaign orders (the guardrail), "Refill earned you".
"""
