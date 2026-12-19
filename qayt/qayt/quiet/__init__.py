"""Quiet-hours offers ("fill the quiet hours"), per branch:

plan.py      forecast vs capacity -> quiet slots; guests of the branch whose habits fit the slot and who are
             discount-sensitive (uplift model: high / medium / none); offer depth per guest under the margin floor and
             budget; capacity headroom; stop-list; channel cascade push -> Telegram -> SMS; frequency cap;
             global + local control.
simtruth.py  simulator only: the hidden true response to a quiet-hour offer (induced, shifted, would-come-anyway)
             and outcome draws.
run.py       send (dry-run) through the channels, draw outcomes (simulator) and measure vs the controls.
report.py    the morning-brief line, the Uzbek report and the before/after curve.
"""
