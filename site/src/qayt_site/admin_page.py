"""Private admin page (server-rendered, no scripts): visits, demo calls, pilot requests. Behind SITE_ADMIN_TOKEN."""
from __future__ import annotations

from html import escape

CSS = """
:root{color-scheme:light dark;--bg:light-dark(#fff,#0e0e0e);--ink:light-dark(#111,#f2f2f2);--mute:light-dark(#666,#9a9a9a);
--line:light-dark(#e4e4e4,#2a2a2a);--red:#e4002b}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 Archivo,system-ui,sans-serif}
main{max-width:1100px;margin:0 auto;padding:32px max(16px,4vw) 64px;border-top:8px solid var(--ink)}
h1{font-size:32px;line-height:1.05;margin:0 0 4px}h2{font-size:20px;margin:36px 0 8px}
p.sub{color:var(--mute);margin:0 0 24px}
.figs{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,170px),1fr));gap:0;border-top:2px solid var(--ink)}
.figs div{padding:12px 12px 14px 0;border-bottom:1px solid var(--line)}
.figs b{display:block;font-size:40px;line-height:1.05;font-weight:800}.figs b.hot{color:var(--red)}
.figs span{color:var(--mute);font-size:14px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;padding:7px 10px 7px 0;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mute);font-weight:600}td.n{text-align:right;font-variant-numeric:tabular-nums}
form{display:inline}button,input{font:inherit;font-size:16px;min-height:44px}
button{background:var(--ink);color:var(--bg);border:0;padding:0 18px;cursor:pointer}
input{border:2px solid var(--ink);background:var(--bg);color:var(--ink);padding:0 12px;width:min(100%,360px)}
.ok{color:#0a7d24}.bad{color:var(--red)}a{color:inherit}
.bar{display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin-top:12px}
"""


def _page(title: str, body: str) -> str:
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">'
            f'<title>{escape(title)}</title><style>{CSS}</style></head><body><main>{body}</main></body></html>')


def disabled() -> str:
    return _page("Not found", "<h1>Not found</h1>")


def login(bad: bool) -> str:
    msg = '<p class="bad">Wrong token.</p>' if bad else ""
    return _page("Qayt admin", f"""<h1>Qayt admin</h1><p class="sub">Private counts. Token = SITE_ADMIN_TOKEN from
the server's .env.</p>{msg}<form method="post" action="/admin/login" class="bar"><label for="token">Token</label>
<input id="token" name="token" type="password" autocomplete="current-password" required><button>Open</button></form>""")


def _flag(v) -> str:
    if v is True:
        return '<span class="ok">dry-run</span>'
    if v is False:
        return '<span class="bad">LIVE</span>'
    return '<span class="bad">no answer</span>'


def render(stats: dict, pilots: list[dict], health: dict, s) -> str:
    ev = stats.get("events", {})
    figs = [
        (stats["pilots"], "pilot requests", True),
        (stats["visitor_days"], "unique visitors (per day, summed)", False),
        (stats["views"], "page views (bots excluded)", False),
        (ev.get("demo_call_start", 0), "voice demo calls started", False),
        (ev.get("demo_open", 0), "voice demo opened (full page)", False),
        (stats.get("bot_views", 0), "bot / script views (not counted)", False),
    ]
    fig_html = "".join(f'<div><b class="{"hot" if hot else ""}">{int(n):,}</b><span>{escape(label)}</span></div>'
                       for n, label, hot in figs)
    days = "".join(
        f"<tr><td>{escape(d['day'])}</td><td class=n>{d['visitors']}</td><td class=n>{d['views']}</td>"
        f"<td class=n>{d['events'].get('demo_call_start', 0)}</td><td class=n>{d['events'].get('step_view', 0)}</td>"
        f"<td class=n>{d['pilots']}</td></tr>" for d in reversed(stats["per_day"])) or \
        '<tr><td colspan="6">No visits yet.</td></tr>'
    paths = "".join(f"<tr><td>{escape(p['path'])}</td><td class=n>{p['visitors']}</td><td class=n>{p['views']}</td></tr>"
                    for p in stats["paths"]) or '<tr><td colspan="3">—</td></tr>'
    refs = "".join(f"<tr><td>{escape(r['ref'])}</td><td class=n>{r['views']}</td></tr>" for r in stats["refs"]) or \
        '<tr><td colspan="2">—</td></tr>'
    pil = "".join(
        f"<tr><td>{p['id']}</td><td>{escape(p['created_at'][:16].replace('T', ' '))}</td><td>{escape(p['restaurant'])}"
        f"</td><td>{escape(p['city'])}</td><td class=n>{p['branches']}</td><td>{escape(p['contact'])}</td>"
        f"<td>{escape(p['lang'] or '')}</td></tr>" for p in pilots) or '<tr><td colspan="7">No requests yet.</td></tr>'
    svc = "".join(f"<tr><td>{escape(k)}</td><td>{'up' if v.get('up') else 'down'}</td>"
                  f"<td>{_flag(v.get('dry_run')) if k != 'qayt' else '—'}</td></tr>" for k, v in health.items())
    langs = ", ".join(f"{escape(k)}: {v}" for k, v in stats.get("langs", {}).items()) or "—"
    return _page("Qayt admin", f"""
<h1>Qayt admin</h1><p class="sub">Self-hosted counts from this server's database. Visitors are daily salted hashes;
raw IPs are not stored. Languages: {langs}.</p>
<div class="figs">{fig_html}</div>
<div class="bar"><a href="/admin/pilots.csv">Download pilot requests (CSV)</a> · <a href="/admin/stats.json">JSON</a>
<form method="post" action="/admin/logout"><button>Log out</button></form></div>
<h2>Pilot requests</h2><div class="scroll"><table><thead><tr><th>#</th><th>When (Tashkent)</th><th>Restaurant</th>
<th>City</th><th>Branches</th><th>Contact</th><th>Lang</th></tr></thead><tbody>{pil}</tbody></table></div>
<h2>Last 14 days</h2><div class="scroll"><table><thead><tr><th>Day</th><th>Visitors</th><th>Views</th><th>Demo calls</th>
<th>Step views</th><th>Pilots</th></tr></thead><tbody>{days}</tbody></table></div>
<h2>Pages</h2><div class="scroll"><table><thead><tr><th>Path</th><th>Visitors</th><th>Views</th></tr></thead>
<tbody>{paths}</tbody></table></div>
<h2>Referrers</h2><div class="scroll"><table><thead><tr><th>Site</th><th>Views</th></tr></thead><tbody>{refs}</tbody>
</table></div>
<h2>Services</h2><div class="scroll"><table><thead><tr><th>Service</th><th>State</th><th>Mode</th></tr></thead>
<tbody>{svc}</tbody></table></div>
<p class="sub">Public mode: {"on" if s.public_mode else "off"} · demo code: {"set" if s.demo_code else "not set"} ·
limits: {s.calls_per_hour} calls/hour per IP, {s.calls_concurrent_total} at once, {s.call_max_seconds}s per call.</p>
""")
