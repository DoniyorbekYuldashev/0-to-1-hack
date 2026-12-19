"""Results store, the validation chart (SVG) and the auto-generated tables of VALIDATION.md.

Results live in var/validation/*.json (git-ignored). `save()` also refreshes a small committed snapshot
(refill/validation/snapshot.json) so the dashboard, the agent tool and the pitch show the last real run even on a
machine that has not downloaded the public data.
"""
from __future__ import annotations

import json
from html import escape
from pathlib import Path

from ..config import PROJECT_DIR, VAR_DIR

SNAPSHOT = Path(__file__).parent / "snapshot.json"
CHART = PROJECT_DIR / "VALIDATION_chart.svg"
DOC = PROJECT_DIR / "VALIDATION.md"
KINDS = ("public", "sim", "order_log")
NAMES = {"s": "S-learner (Refill)", "t": "T-learner", "x": "X-learner", "dr": "DR-learner", "s_dr": "S+DR blend"}
SHORT = {"hillstrom": "Hillstrom (e-mail)", "x5": "X5 RetailHero", "lenta": "Lenta", "criteo": "Criteo (ads)"}


def _var(kind: str) -> Path:
    return VAR_DIR / "validation" / f"{kind}.json"


def save(kind: str, obj: dict, snapshot: bool = True) -> None:
    p = _var(kind)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if snapshot:
        snap = json.loads(SNAPSHOT.read_text(encoding="utf-8")) if SNAPSHOT.exists() else {}
        snap[kind] = _slim(kind, obj)
        SNAPSHOT.write_text(json.dumps(snap, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def _slim(kind: str, obj: dict) -> dict:
    """Snapshot without the bulky curves (deciles kept for the S-learner and the default only)."""
    if kind != "public":
        return obj
    o = json.loads(json.dumps(obj, default=str))
    for d in o.get("datasets", []):
        for k, l in d.get("learners", {}).items():
            l.pop("cost_curve", None)
            if k not in ("s", o.get("verdict", {}).get("default", "s")):
                l.pop("deciles", None)
    return o


def load(kind: str) -> dict | None:
    p = _var(kind)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    if SNAPSHOT.exists():
        return json.loads(SNAPSHOT.read_text(encoding="utf-8")).get(kind)
    return None


# ---------------------------------------------------------------- chart

def chart_svg(public: dict) -> str:
    """Two panels. Left: held-out Qini with 90% interval, learner x dataset (own x-scale per dataset).
    Right: extra conversions per 1,000 sends on the held-out part, the default model's top 30% vs everyone."""
    ds = public.get("datasets", [])
    default = public.get("verdict", {}).get("default", "s")
    learners = [k for k in NAMES if all(k in d["learners"] for d in ds)]
    W, H = 980, 120 + 34 * len(learners) + 40
    ink, ink2, grid, blue, orange, gray = "#191919", "#666666", "#e6e6e6", "#257de0", "#f47230", "#a3a3a3"
    col = {k: (blue if k == default else orange if k == "s" else gray) for k in learners}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="system-ui, Segoe UI, '
           f'sans-serif" font-size="12" role="img" aria-label="Out-of-sample validation of uplift learners">',
           f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
           f'<text x="16" y="24" font-size="15" font-weight="600" fill="{ink}">Real randomized campaigns, '
           f'held-out 30%: does the model rank who responds?</text>',
           f'<text x="16" y="42" fill="{ink2}">Left: normalized Qini (0 = random order), dot = estimate, line = 90% '
           f'bootstrap interval. Right: extra responses per 1,000 sends.</text>']
    # left panel geometry
    x0, lab_w, cw, gap = 16, 120, 120, 14
    top = 92
    for j, d in enumerate(ds):
        cx = x0 + lab_w + j * (cw + gap)
        vals = [v for k in learners for v in d["learners"][k]["qini_test_ci90"]] + [0.0]
        lo, hi = min(vals), max(vals)
        pad = (hi - lo) * 0.08 or 0.01
        lo, hi = lo - pad, hi + pad
        sx = lambda v, cx=cx, lo=lo, hi=hi: cx + (v - lo) / (hi - lo) * cw  # noqa: E731
        out.append(f'<text x="{cx + cw / 2}" y="{top - 14}" text-anchor="middle" font-weight="600" fill="{ink}">'
                   f'{escape(SHORT.get(d["dataset"], d["dataset"]))}</text>')
        out.append(f'<line x1="{sx(0):.1f}" x2="{sx(0):.1f}" y1="{top - 6}" y2="{top + 34 * len(learners) - 8}" '
                   f'stroke="{grid}" stroke-width="1"/>')
        for i, k in enumerate(learners):
            y = top + 34 * i + 10
            l = d["learners"][k]
            a, b = l["qini_test_ci90"]
            out.append(f'<g><title>{escape(NAMES[k])} on {escape(d["dataset"])}: Qini {l["qini_test"]:.4f} '
                       f'(90% {a:.4f} to {b:.4f}); in-sample {l["qini_train"]:.4f}</title>'
                       f'<rect x="{cx}" y="{y - 12}" width="{cw}" height="24" fill="transparent"/>'
                       f'<line x1="{sx(a):.1f}" x2="{sx(b):.1f}" y1="{y}" y2="{y}" stroke="{col[k]}" '
                       f'stroke-width="2" stroke-linecap="round"/>'
                       f'<circle cx="{sx(l["qini_test"]):.1f}" cy="{y}" r="4.5" fill="{col[k]}" stroke="#fff" '
                       f'stroke-width="2"/></g>')
        out.append(f'<text x="{cx}" y="{top + 34 * len(learners) + 6}" fill="{ink2}" font-size="10">{lo:.3f}</text>')
        out.append(f'<text x="{cx + cw}" y="{top + 34 * len(learners) + 6}" fill="{ink2}" font-size="10" '
                   f'text-anchor="end">{hi:.3f}</text>')
    for i, k in enumerate(learners):
        y = top + 34 * i + 14
        w = "600" if k in (default, "s") else "400"
        out.append(f'<text x="{x0}" y="{y}" fill="{ink}" font-weight="{w}">{escape(NAMES[k])}</text>')
    # right panel: bars
    rx = x0 + lab_w + len(ds) * (cw + gap) + 30
    rw = W - rx - 70
    out.append(f'<text x="{rx}" y="{top - 14}" font-weight="600" fill="{ink}">Extra responses per 1,000 sends</text>')
    rows = []
    for d in ds:
        rep = d.get("replay", {})
        t = rep.get(f"top30_{default}", {}).get("extra_per_1000_dr")
        e = rep.get("everyone", {}).get("extra_per_1000_dr")
        rows.append((d["dataset"], t, e, rep.get(f"top30_{default}", {}).get("extra_per_1000_dr_ci90")))
    mx = max([abs(v) for r in rows for v in r[1:3] if v is not None] + [1])
    bh, rgap = 11, 2
    for i, (name, t, e, ci) in enumerate(rows):
        y = top + i * 44
        out.append(f'<text x="{rx}" y="{y + 2}" fill="{ink2}" font-size="11">{escape(SHORT.get(name, name))}</text>')
        for k, (v, c, lab) in enumerate(((t, blue, "Refill top 30%"), (e, gray, "everyone"))):
            if v is None:
                continue
            yy = y + 8 + k * (bh + rgap)
            w = max(1.0, abs(v) / mx * rw)
            out.append(f'<g><title>{escape(name)}: {lab} {v:.1f} extra per 1,000 sends'
                       + (f' (90% {ci[0]:.1f} to {ci[1]:.1f})' if k == 0 and ci else '') + '</title>'
                       f'<rect x="{rx}" y="{yy}" width="{w:.1f}" height="{bh}" rx="4" fill="{c}"/>'
                       f'<text x="{rx + w + 5:.1f}" y="{yy + 9.5}" fill="{ink}" font-size="11">{v:.0f}</text></g>')
    ly = H - 18
    out.append(f'<circle cx="{x0 + 5}" cy="{ly - 4}" r="4.5" fill="{blue}"/><text x="{x0 + 14}" y="{ly}" '
               f'fill="{ink2}">{escape(NAMES[default])}: Refill default after this check</text>')
    if default != "s":
        out.append(f'<circle cx="{x0 + 300}" cy="{ly - 4}" r="4.5" fill="{orange}"/><text x="{x0 + 309}" y="{ly}" '
                   f'fill="{ink2}">S-learner: the previous default</text>')
    out.append(f'<rect x="{rx}" y="{ly - 10}" width="12" height="11" rx="3" fill="{blue}"/><text x="{rx + 17}" '
               f'y="{ly}" fill="{ink2}">Refill top 30%</text>'
               f'<rect x="{rx + 110}" y="{ly - 10}" width="12" height="11" rx="3" fill="{gray}"/><text x="{rx + 127}" '
               f'y="{ly}" fill="{ink2}">offer to everyone</text>')
    out.append("</svg>")
    return "\n".join(out)


# ---------------------------------------------------------------- markdown

def _pp(v):
    return "" if v is None else f"{v:+.2f}"


def markdown(public: dict | None, sim: dict | None, orders: dict | None) -> str:
    L = []
    if public and public.get("datasets"):
        v = public.get("verdict", {})
        learners = [k for k in NAMES if all(k in d["learners"] for d in public["datasets"])]
        L.append("### Held-out Qini by dataset (90% bootstrap interval; in-sample in brackets)\n")
        L.append("| Learner | " + " | ".join(SHORT.get(d["dataset"], d["dataset"]) for d in public["datasets"])
                 + " | mean rank |")
        L.append("|---|" + "---|" * (len(public["datasets"]) + 1))
        for k in learners:
            cells = []
            for d in public["datasets"]:
                l = d["learners"][k]
                best = max(d["learners"].values(), key=lambda x: x["qini_test"])["qini_test"]
                q = f"{l['qini_test']:.4f}"
                q = f"**{q}**" if l["qini_test"] == best else q
                cells.append(f"{q} ({l['qini_test_ci90'][0]:.3f}..{l['qini_test_ci90'][1]:.3f}) [{l['qini_train']:.3f}]")
            L.append(f"| {NAMES[k]} | " + " | ".join(cells) + f" | {v.get('mean_rank', {}).get(k, '')} |")
        L.append("")
        L.append("### Uplift in the top 30% and the replay (held-out part)\n")
        L.append("| Dataset | rows (test) | treated | response | ATE (pp) | top-30% uplift S / default (pp) | "
                 "extra per 1,000 sends: default top 30% / everyone / random 30% |")
        L.append("|---|---|---|---|---|---|---|")
        dflt = v.get("default", "s")
        for d in public["datasets"]:
            r = d["replay"]
            t = r.get(f"top30_{dflt}", {})
            L.append(f"| {SHORT.get(d['dataset'], d['dataset'])} | {d['rows']:,} ({d['test_rows']:,}) | "
                     f"{d['treated_share']:.0%} | {d['response_rate']:.1%} | {d['test_ate_pp']:+.2f} | "
                     f"{d['learners']['s']['uplift_top30_pp']:+.2f} / {d['learners'][dflt]['uplift_top30_pp']:+.2f} | "
                     f"{t.get('extra_per_1000_dr', 0):.1f} ({t.get('extra_per_1000_dr_ci90', ['', ''])[0]}.."
                     f"{t.get('extra_per_1000_dr_ci90', ['', ''])[1]}) / {r['everyone']['extra_per_1000_dr']:.1f} / "
                     f"{r['random30']['extra_per_1000_dr']:.1f} |")
        L.append("")
        L.append("### Uplift by decile of predicted uplift, default model (observed treated - control, pp)\n")
        L.append("| Dataset | " + " | ".join(f"D{i}" for i in range(1, 11)) + " |")
        L.append("|---|" + "---|" * 10)
        for d in public["datasets"]:
            dec = d["learners"].get(dflt, {}).get("deciles") or d["learners"]["s"].get("deciles") or []
            L.append(f"| {SHORT.get(d['dataset'], d['dataset'])} | "
                     + " | ".join(f"{100 * x['observed_uplift']:+.1f}" for x in dec) + " |")
        L.append("")
        aucc = {d["dataset"]: {k: d["learners"][k].get("cost_curve", {}).get("aucc") for k in learners}
                for d in public["datasets"]}
        if any(x for a in aucc.values() for x in a.values()):
            L.append("Cost curve AUCC (0.5 = random targeting; above 1 = the curve peaks before 100%, the last guests "
                     "react negatively): " + "; ".join(
                f"{SHORT.get(n, n)} " + ", ".join(f"{k} {a[k]:.3f}" for k in learners if a.get(k)) for n, a in aucc.items()))
            L.append("")
    if sim and "policies" in sim:
        L.append(f"### Simulator: train on {', '.join(sim['train'])}, judge on {sim['test']} ({sim['test_guests']:,} "
                 f"guests), next to the hidden truth\n")
        L.append("| Learner | held-out Qini | Spearman vs true uplift | true uplift, top 30% (pp) | all (pp) |")
        L.append("|---|---|---|---|---|")
        for r in sim["ranking"].values():
            L.append(f"| {r['name']} | {r['qini_test']:+.4f} | {r['spearman_vs_truth']:+.3f} | "
                     f"{r['top30_true_pp']:.2f} | {r['all_true_pp']:.2f} |")
        L.append("")
        L.append("| Policy | sends | extra returns: truth | DR estimate (90% CI) | truth in CI | per 1,000 sends "
                 "(truth) | profit, truth (so'm) |")
        L.append("|---|---|---|---|---|---|---|")
        for p in sim["policies"].values():
            L.append(f"| {p['label']} | {p['sends']:,} | {p['extra_true']:.0f} | {p['extra_dr']:.0f} "
                     f"({p['extra_dr_ci90'][0]:.0f}..{p['extra_dr_ci90'][1]:.0f}) | "
                     f"{'yes' if p['truth_inside_ci90'] else 'no'} | {p['extra_per_1000_true']:.1f} | "
                     f"{p['profit_true_uzs']:,} |")
        L.append("")
        L.append("| Rhythm state at send time | guests | true uplift of a 15% SMS (pp) | true no-offer return |")
        L.append("|---|---|---|---|")
        for g in sim["rhythm_gate"]:
            L.append(f"| {g['state']} | {g['guests']:,} | {g['true_uplift_sms15_pp']} | {g['p0_true']} |")
        L.append("")
        L.append(f"CUPAC: out-of-sample R² of the no-offer prediction on {sim['test']}'s control group = "
                 f"{sim['cupac_r2_out_of_sample']}.")
        L.append("")
    if orders and "lapse" in orders and "error" not in orders["lapse"]:
        la, fo = orders["lapse"], orders["forecast"]
        L.append(f"### Order-log backtest ({orders.get('label')}: {orders['orders']['rows']:,} orders, "
                 f"{orders['orders']['from']}..{orders['orders']['to']})\n")
        L.append(f"- Lapse, cutoff {la['cutoff']}, outcome = no order in the next {la['horizon_days']} days, "
                 f"{la['guests_scored']:,} guests: ROC AUC own-rhythm overdue {la['auc_no_return']['own_rhythm_overdue']}"
                 f" vs days silent {la['auc_no_return']['days_silent']}; flagged {la['flagged_same_count']['guests']:,} "
                 f"guests return at {la['flagged_same_count']['own_rhythm_return_rate']:.1%} (rhythm 3x) vs "
                 f"{la['flagged_same_count']['days_silent_return_rate']:.1%} (longest silent).")
        L.append(f"- Forecast, last {fo['days']} days held out: daily WAPE {fo['daily_wape_model_mean']:.1%} "
                 f"(LightGBM) vs {fo['daily_wape_naive_same_weekday']:.1%} (same weekday last week); hourly "
                 f"{fo['hourly_wape_model']:.1%}.")
        L.append("")
    return "\n".join(L)


def update_doc(public, sim, orders) -> None:
    """Refresh the block between the auto markers in VALIDATION.md and the chart file."""
    if public and public.get("datasets"):
        CHART.write_text(chart_svg(public), encoding="utf-8")
    if not DOC.exists():
        return
    s = DOC.read_text(encoding="utf-8")
    a, b = "<!-- auto:start -->", "<!-- auto:end -->"
    if a in s and b in s:
        s = s[: s.index(a) + len(a)] + "\n" + markdown(public, sim, orders) + "\n" + s[s.index(b):]
        DOC.write_text(s, encoding="utf-8")
