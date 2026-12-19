"""Console fallback for the morning brief (no Telegram token needed)."""
from __future__ import annotations

import json

from ..agent import approval
from ..analytics import models
from .brief import build_brief


def run_console_brief(budget: int = 1_000_000, goal: str = "sleeping", use_llm: bool = True, auto_yes: bool = False,
                      prompt: bool = True) -> int:
    models.train_all()
    b = build_brief(budget_uzs=budget, goal=goal, use_llm=use_llm)
    print(b["text"])
    print()
    if not b.get("approval_id"):
        return 1
    if not prompt and not auto_yes:
        print(f"(tasdiq kutilmoqda: {b['approval_id']})")
        return 0
    print("[1] Ishga tushir   [2] O'zgartir   [3] Yo'q")
    choice = "1" if auto_yes else input("> ").strip()
    if choice == "1":
        res = approval.decide(b["approval_id"], True, by="owner:console")
        r = res.get("result", {})
        print(f"✅ Ishga tushirildi: {r.get('campaign_id')} — {json.dumps(r.get('results'), ensure_ascii=False)}"
              f"{' (dry-run: hech narsa yuborilmadi)' if r.get('dry_run') else ''}")
    elif choice == "2":
        new = input("Yangi byudjet (so'm): ").strip().replace(" ", "")
        approval.decide(b["approval_id"], False, by="owner:console")
        if new.isdigit():
            return run_console_brief(int(new), goal, use_llm=False, auto_yes=False, prompt=True)
    else:
        approval.decide(b["approval_id"], False, by="owner:console")
        print("❌ Bekor qilindi.")
    return 0
