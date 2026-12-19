{
const D = window.I18N, R = window.REASONS;
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
let lang = pickLang();
let REPORT = null, SMS = null, STATUS = null, lastReport = "";
const seenLive = new Set();
let liveReady = false;
const visible = {};

function pickLang() {
  const q = new URLSearchParams(location.search).get("lang");
  let saved = null;
  try { saved = localStorage.getItem("qayt-lang"); } catch (e) { /* private mode */ }
  const nav = (navigator.language || "").slice(0, 2);
  return [q, saved, nav].find((x) => x && D[x]) || "uz";
}
function t(key, vars) {
  let s = (D[lang] && D[lang][key]) ?? D.uz[key] ?? key;
  if (vars && typeof s === "string") for (const [k, v] of Object.entries(vars)) s = s.split("{" + k + "}").join(v);
  return s;
}
const loc = () => (lang === "en" ? "en-US" : "ru-RU");
const nf = (x, d = 0) => (x == null || isNaN(x) ? "—" : new Intl.NumberFormat(loc(), {maximumFractionDigits: d, minimumFractionDigits: d}).format(x));
const pct = (x, d = 1) => (x == null || isNaN(x) ? "—" : new Intl.NumberFormat(loc(), {style: "percent", maximumFractionDigits: d, minimumFractionDigits: d}).format(x));
const pp = (x) => (x == null ? "—" : (x > 0 ? "+" : x < 0 ? "−" : "") + nf(Math.abs(x), 1));
const reasonLabel = (code, fallback) => (R[code] && R[code][lang]) || fallback || code || "—";
const langName = (code) => t("lang_" + code) === "lang_" + code ? code : t("lang_" + code);

function beacon(kind, detail) {
  try {
    const body = JSON.stringify({kind, detail: String(detail || "").slice(0, 60)});
    if (navigator.sendBeacon) navigator.sendBeacon("/p/event", new Blob([body], {type: "application/json"}));
    else fetch("/p/event", {method: "POST", body, keepalive: true, headers: {"content-type": "application/json"}});
  } catch (e) { /* analytics never breaks the page */ }
}

// ------------------------------------------------------------------ language

function applyLang() {
  document.documentElement.lang = lang;
  for (const el of $$("[data-i18n]")) {
    const v = D[lang][el.dataset.i18n];
    if (typeof v === "string") el.textContent = v;
  }
  for (const b of $$(".langs button")) b.setAttribute("aria-pressed", String(b.dataset.lang === lang));
  try { localStorage.setItem("qayt-lang", lang); } catch (e) { /* ignore */ }
  document.cookie = `qlang=${lang}; path=/; max-age=31536000; samesite=lax`;
  renderAll();
}

// ------------------------------------------------------------------ hero

function renderHero() {
  const f = REPORT && REPORT.funnel;
  const proof = REPORT && REPORT.proof;
  if (f && f.lapsed) {
    $("#hero-title").textContent = t("hero_title", {lapsed: nf(f.lapsed), lift: nf(Math.round(f.lift_pp || 0))});
    $("#f-lapsed").textContent = nf(f.lapsed);
    $("#f-returned").textContent = pct(f.returned_rate);
    $("#f-returned-l").textContent = t("fig_returned", {c: pct(f.control_rate)});
    $("#f-interviews").textContent = nf((f.reasons || 0) + (f.live_interviews || 0));
  }
  if (proof && proof.mix_overlap != null) $("#f-match").textContent = pct(proof.mix_overlap, 0);
  drawRhythm();
}

function pickGuest() {
  const s = (SMS && SMS.samples) || [];
  return s.find((g) => g.n_orders >= 5 && g.median_gap >= 5 && g.median_gap <= 21 && g.recency_days <= 120) || s[0] ||
    {guest_ref: "g_000000", n_orders: 9, median_gap: 9, recency_days: 76, overdue: 8.4, discount_pct: 10};
}

function drawRhythm() {
  const svg = $("#rhythm");
  const W = svg.clientWidth, H = svg.clientHeight;
  if (!W || !H) return;
  const g = pickGuest();
  const gap = Math.max(1, Math.round(g.median_gap || 9)), silent = Math.max(gap * 3, g.recency_days || gap * 3);
  const m = Math.min(Math.max(g.n_orders || 6, 3), W < 560 ? 5 : 7);
  const last = (m - 1) * gap, today = last + silent;
  const compact = W < 520;  // phone: smaller type, fewer labels
  const L = compact ? 10 : 18, Rm = compact ? 10 : 18, futW = Math.min(240, Math.max(130, W * 0.24));
  const xPast = (d) => L + (d / today) * (W - L - Rm - futW);
  const xb = xPast(today), xCall = xb + futW * 0.5, xEnd = W - Rm;
  const base = Math.round(H * 0.6);
  const ghosts = [];
  for (let d = last + gap; d < today - gap * 0.4; d += gap) ghosts.push(d);
  const overdue = g.overdue ? nf(g.overdue, 1) : nf(silent / gap, 1);
  const parts = [];
  parts.push(`<line x1="${L}" y1="${base}" x2="${xPast(last)}" y2="${base}" stroke="currentColor" stroke-width="3"/>`);
  parts.push(`<line x1="${xPast(last)}" y1="${base}" x2="${xb}" y2="${base}" stroke="var(--red)" stroke-width="3" stroke-dasharray="2 7" stroke-linecap="round"/>`);
  parts.push(`<line x1="${xb}" y1="${base}" x2="${xEnd}" y2="${base}" stroke="currentColor" stroke-width="3"/>`);
  for (let i = 0; i < m; i++) parts.push(`<circle cx="${xPast(i * gap)}" cy="${base}" r="8" fill="currentColor"/>`);
  for (const d of ghosts) parts.push(`<circle cx="${xPast(d)}" cy="${base}" r="7" fill="var(--soft)" stroke="var(--grey)" stroke-width="2" stroke-dasharray="3 3"/>`);
  if (ghosts.length && !compact) parts.push(`<text x="${xPast(ghosts[0])}" y="${base + 30}" class="g">${esc(t("pic_expected"))}</text>`);
  parts.push(`<text x="${L}" y="${base - 22}" class="big">${esc(t("pic_orders", {g: gap}))}</text>`);
  const yb = base - 64, mid = (xPast(last) + xb) / 2;
  parts.push(`<path d="M${xPast(last)} ${yb + 10} V${yb} H${xb} V${yb + 10}" fill="none" stroke="var(--red)" stroke-width="2"/>`);
  parts.push(`<text x="${compact ? L : mid}" y="${yb - 10}" text-anchor="${compact ? "start" : "middle"}" class="big r fit">${esc(t("pic_silent", {d: nf(g.recency_days || silent), x: overdue}))}</text>`);
  parts.push(`<line x1="${xb}" y1="${base - 36}" x2="${xb}" y2="${base + 54}" stroke="var(--grey)" stroke-width="1"/>`);
  parts.push(`<text x="${xb + 6}" y="${base + 52}" class="g">${esc(t("pic_today"))}</text>`);
  parts.push(`<rect x="${xb - 17}" y="${base - 12}" width="34" height="24" fill="var(--red)"/>`);
  parts.push(`<path d="M${xb - 11} ${base - 7} L${xb} ${base + 2} L${xb + 11} ${base - 7}" fill="none" stroke="#fff" stroke-width="2"/>`);
  parts.push(`<text x="${xb + 22}" y="${base - 20}" class="big r">${esc(t("pic_sms", {p: g.discount_pct || 10}))}</text>`);
  parts.push(`<circle cx="${xCall}" cy="${base}" r="12" fill="var(--bg)" stroke="currentColor" stroke-width="3"/>`);
  parts.push(`<circle cx="${xCall}" cy="${base}" r="4.5" fill="currentColor"/>`);
  parts.push(`<text x="${xCall}" y="${base + 32}" text-anchor="middle" class="big">${esc(t("pic_call"))}</text>`);
  parts.push(`<path d="M${xCall + 16} ${base} H${xEnd - 4} M${xEnd - 12} ${base - 6} L${xEnd - 4} ${base} L${xEnd - 12} ${base + 6}" fill="none" stroke="var(--red)" stroke-width="3"/>`);
  parts.push(`<text x="${xEnd}" y="${base - 46}" text-anchor="end" class="big r">${esc(t("pic_reason"))}</text>`);
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.classList.toggle("compact", compact);
  for (const el of svg.querySelectorAll("text.fit")) {  // squeeze a long label into narrow screens
    if (el.getComputedTextLength() > W - 2 * L) { el.setAttribute("textLength", W - 2 * L); el.setAttribute("lengthAdjust", "spacingAndGlyphs"); }
  }
  svg.style.color = "var(--ink)";
  svg.innerHTML = parts.join("");
  $("#rhythm-cap").textContent = SMS && SMS.samples && SMS.samples.length ? t("pic_caption", {ref: g.guest_ref}) : t("pic_caption_static");
}

// ------------------------------------------------------------------ step 2

function renderSegs() {
  const lp = REPORT && REPORT.summary && REPORT.summary.lapsed;
  if (!lp) return;
  $("#segs").innerHTML = ["abrupt", "fading"].filter((k) => lp[k]).map((k) => {
    const x = lp[k];
    return `<div class="seg"><b>${nf(x.guests)}</b> ${esc(t("s2_" + k))}
      <div class="kv"><span>${esc(t("s2_gap"))} <strong>${nf(x.median_gap_days)} ${esc(t("s2_days"))}</strong></span>
      <span>${esc(t("s2_silent"))} <strong>${nf(x.median_silent_days)} ${esc(t("s2_days"))}</strong></span>
      <span><strong>${nf(x.median_overdue_x, 1)}×</strong> ${esc(t("s2_late"))}</span></div></div>`;
  }).join("");
}

function bar(cls, w, label) {
  const inside = w > 70;
  return `<div class="bar ${cls}"><i style="width:${w.toFixed(1)}%"></i><span style="${inside ? "color:var(--bg)" : `left:calc(${w.toFixed(1)}% + 8px)`}">${esc(label)}</span></div>`;
}

function renderUplift() {
  const res = REPORT && REPORT.summary && REPORT.summary.wave1 && REPORT.summary.wave1.results;
  if (!res) return;
  const keys = ["all", "fading", "abrupt"].filter((k) => res[k]);
  const mx = Math.max(0.05, ...keys.flatMap((k) => [res[k].treated_rate, res[k].control_rate])) * 1.1;
  $("#uplift").innerHTML = keys.map((k) => {
    const x = res[k];
    const ci = x.ci90_pp || [];
    return `<div class="row"><div class="name">${esc(t("s2_" + k))}<small>n = ${nf(x.treated)} + ${nf(x.control)}</small></div><div>
      ${bar("", (x.treated_rate / mx) * 100, `${t("s2_sms_row")} ${pct(x.treated_rate)}`)}
      ${bar("ctrl", (x.control_rate / mx) * 100, `${t("s2_ctrl_row")} ${pct(x.control_rate)}`)}
      <div class="lift"><b>${esc(t("s2_lift", {lift: pp(x.lift_pp)}))}</b> · ${esc(t("s2_ci", {lo: pp(ci[0]), hi: pp(ci[1])}))} ·
      ${esc(x.significant ? t("s2_sig") : t("s2_notsig"))}</div></div></div>`;
  }).join("");
}

// ------------------------------------------------------------------ step 3

function renderSms() {
  if (!SMS) return;
  if (!SMS.available) {
    $("#s3-lead").textContent = t("s3_none");
    $("#sms").innerHTML = "";
    $("#s3-cost").textContent = "";
    return;
  }
  $("#s3-lead").textContent = t("s3_lead", {sms: nf(SMS.sms_count), ctrl: nf(SMS.control_count)});
  $("#sms").innerHTML = SMS.samples.map((s) => `<article class="sms">
    <header><b>${esc(s.guest_ref)}</b><span class="chip ${s.segment === "abrupt" ? "abrupt" : ""}">${esc(t("s2_" + s.segment))}</span>
      <span>${esc(langName(s.language))}</span>
      <span class="mute" style="flex-basis:100%">${esc(t("s3_overdue", {x: nf(s.overdue, 1), g: nf(s.median_gap)}))}</span></header>
    <div class="bubble" lang="${s.language === "ru" ? "ru" : "uz"}">${esc(s.text || "—")}</div>
    <footer><span><code>${esc(s.promo_code)}</code> −${esc(s.discount_pct)}%</span>
      ${s.segments ? `<span>${esc(t("s3_parts", {n: s.segments, enc: s.encoding}))}</span>` : ""}
      <span>${nf(s.cost_uzs)} so'm</span><span class="dry">${esc(t("s3_status"))}</span></footer></article>`).join("");
  const langs = Object.entries(SMS.by_language || {}).map(([k, v]) => `${langName(k)} ${nf(v)}`).join(", ");
  $("#s3-cost").textContent = t("s3_cost", {n: SMS.samples.length, cost: nf(SMS.sms_cost_uzs), langs});
}

// ------------------------------------------------------------------ step 4

function renderStep4() {
  if (!STATUS) return;
  $("#s4-limits").textContent = t("s4_limits", {n: STATUS.limits.calls_per_hour, s: STATUS.limits.call_max_seconds});
}

function setupDemo() {
  if (!STATUS) return;
  const frame = $("#demo");
  if (STATUS.demo_code_required && !STATUS.demo_unlocked) { $("#unlock").hidden = false; return; }
  $("#unlock").hidden = true;
  if (!STATUS.demo_ready) { $("#demo-offline").hidden = false; return; }
  const load = () => { if (!frame.src) { frame.src = "/demo"; frame.hidden = false; } };
  // same origin: grow the frame with the demo page, so the walkthrough has one scrollbar
  frame.addEventListener("load", () => {
    try {
      const doc = frame.contentDocument.documentElement;
      const fit = () => { frame.style.height = Math.max(640, doc.scrollHeight + 4) + "px"; };
      new ResizeObserver(fit).observe(frame.contentDocument.body);
      fit();
    } catch (e) { /* keep the fixed height */ }
  });
  const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { load(); io.disconnect(); } }, {rootMargin: "700px"});
  io.observe($("#step-4"));
}

$("#unlock").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#code-err").hidden = true;
  const r = await fetch("/p/unlock", {method: "POST", headers: {"content-type": "application/json"},
    body: JSON.stringify({code: $("#code").value})}).catch(() => null);
  if (r && r.ok) { STATUS.demo_unlocked = true; setupDemo(); } else $("#code-err").hidden = false;
});

// ------------------------------------------------------------------ step 5

function renderReport() {
  if (!REPORT) return;
  const rows = (REPORT.problems && REPORT.problems.rows && REPORT.problems.rows.length ? REPORT.problems.rows : REPORT.top_reasons || [])
    .slice().sort((a, b) => (a.rank || 99) - (b.rank || 99)).slice(0, 6);
  const mx = Math.max(1, ...rows.map((r) => r.count || 0));
  $("#reasons").innerHTML = rows.length ? rows.map((r, i) => {
    const q = (r.quotes || [])[0];
    const quote = q && typeof q === "object" ? q.text : q;
    return `<div class="reason"><div class="top-line"><span><span class="rank">${i + 1}</span>${esc(reasonLabel(r.reason, r.label_uz))}</span>
      <span>${esc(t("s5_guests", {n: nf(r.count), s: pct(r.share)}))}</span></div>
      ${bar("", ((r.count || 0) / mx) * 100, "")}
      ${r.som_month ? `<div class="risk">${esc(t("s5_risk", {v: nf(r.som_month)}))}</div>` : ""}
      ${quote ? `<q>${esc(quote)}</q>` : ""}</div>`;
  }).join("") : `<p class="note">${esc(t("s5_none"))}</p>`;
  const cb = (REPORT.callbacks || []).length;
  $("#callbacks").textContent = cb ? t("s5_callbacks", {n: nf(cb)}) : "";
  const live = REPORT.live || [];
  $("#live-n").textContent = live.length ? `● ${live.length}` : "";
  $("#live").innerHTML = live.length ? live.slice(0, 6).map((x) => {
    const key = (x.insight_id || x.received_at) + (x.guest_ref || "");
    const fresh = liveReady && !seenLive.has(key);
    seenLive.add(key);
    const det = x.details || {};
    const meta = [det.dish, det.branch, det.approx_date, x.wants_callback ? t("s5_callback") : null,
      x.source === "llm" || x.source === "claude" || x.model ? t("s5_src_llm") : t("s5_src_kw"),
      (x.received_at || "").slice(11, 16)].filter(Boolean);
    return `<div class="item${fresh ? " new" : ""}"><b>${esc(reasonLabel(x.reason))}</b>${x.quote ? `<q>${esc(x.quote)}</q>` : ""}
      <small>${meta.map(esc).join(" · ")}</small></div>`;
  }).join("") : `<p class="note">${esc(t("s5_live_empty"))}</p>`;
  liveReady = true;
}

// ------------------------------------------------------------------ step 6

function renderProof() {
  const all = REPORT && REPORT.summary && REPORT.summary.wave1 && REPORT.summary.wave1.results && REPORT.summary.wave1.results.all;
  if (all) {
    $("#vs").innerHTML = `<div class="t"><b>${pct(all.treated_rate)}</b><span>${esc(t("s6_t"))}</span></div>
      <div><b>${pct(all.control_rate)}</b><span>${esc(t("s6_c"))}</span></div>`;
    const ci = all.ci90_pp || [];
    $("#s6-ctrl").textContent = t("s6_ctrl", {lift: pp(all.lift_pp), lo: pp(ci[0]), hi: pp(ci[1]), nt: nf(all.treated),
      nc: nf(all.control), cpe: nf(all.cost_per_extra_returned_uzs)});
  }
  const pr = REPORT && REPORT.proof;
  if (pr && pr.true_mix) {
    $("#s6-truth").textContent = t("s6_truth", {n: nf(pr.interviews), m: pct(pr.mix_overlap, 1)});
    const keys = Object.keys(pr.true_mix).sort((a, b) => (pr.true_mix[b] || 0) - (pr.true_mix[a] || 0));
    const mx = Math.max(1, ...keys.flatMap((k) => [pr.true_mix[k] || 0, (pr.recovered_mix || {})[k] || 0]));
    $("#mix").innerHTML = `<div class="legend"><span><i></i>${esc(t("s6_true"))}</span><span><i class="f"></i>${esc(t("s6_found"))}</span></div>` +
      keys.map((k) => `<div class="m"><span>${esc(reasonLabel(k))}</span><div class="pair">
        <div class="bar"><i style="width:${((pr.true_mix[k] || 0) / mx) * 100}%"></i></div>
        <div class="bar found"><i style="width:${(((pr.recovered_mix || {})[k] || 0) / mx) * 100}%"></i></div></div></div>`).join("");
  }
  $("#real-table tbody").innerHTML = t("rows").map(([part, st, how]) =>
    `<tr><td>${esc(part)}</td><td><span class="st ${st}">${esc(t("st_" + st))}</span></td><td>${esc(how)}</td></tr>`).join("");
}

function renderAll() {
  renderHero(); renderSegs(); renderUplift(); renderSms(); renderStep4(); renderReport(); renderProof();
}

// ------------------------------------------------------------------ pilot form

$("#pilot-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  for (const el of $$("#pilot-form .err[data-for]")) el.textContent = "";
  $("#p-err").hidden = true;
  const body = {restaurant: f.restaurant.value, city: f.city.value, branches: f.branches.value, contact: f.contact.value,
    consent: f.consent.checked, website: f.website.value, lang};
  $("#p-submit").disabled = true;
  let r = null;
  try { r = await fetch("/p/pilot", {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify(body)}); }
  catch (err) { r = null; }
  $("#p-submit").disabled = false;
  if (r && r.ok) {
    $("#p-ok").hidden = false;
    for (const el of f.elements) el.disabled = true;
    return;
  }
  if (r && r.status === 422) {
    const data = await r.json().catch(() => ({}));
    for (const [k, code] of Object.entries(data.errors || {})) {
      const slot = $(`#pilot-form .err[data-for="${k}"]`);
      if (slot) slot.textContent = t("e_" + code);
    }
    return;
  }
  $("#p-err").textContent = t(r && r.status === 429 ? "e_rate" : "e_net");
  $("#p-err").hidden = false;
});

// ------------------------------------------------------------------ data, polling, analytics

async function getJson(url) {
  try { const r = await fetch(url, {cache: "no-store"}); return r.ok ? await r.json() : null; } catch (e) { return null; }
}

async function refreshReport() {
  const r = await fetch("/api/winback/report", {cache: "no-store"}).catch(() => null);
  if (!r || !r.ok) return;
  const text = await r.text();
  if (text === lastReport) return;
  lastReport = text;
  REPORT = JSON.parse(text);
  renderHero(); renderSegs(); renderUplift(); renderReport(); renderProof();
}

async function load() {
  const [st, sms] = await Promise.all([getJson("/p/status"), getJson("/p/sms"), refreshReport()]);
  STATUS = st; SMS = sms;
  renderAll();
  setupDemo();
  // the content above an anchor only exists now: land on it again
  const target = location.hash && document.getElementById(location.hash.slice(1));
  if (target) target.scrollIntoView({block: "start"});
}

for (const b of $$(".langs button")) b.addEventListener("click", () => { lang = b.dataset.lang; applyLang(); beacon("lang", lang); });
for (const a of $$("[data-cta]")) a.addEventListener("click", () => beacon("cta", a.dataset.cta));

const seen = new Set();
const stepIO = new IntersectionObserver((es) => {
  for (const e of es) {
    visible[e.target.id] = e.isIntersecting;
    if (e.isIntersecting && !seen.has(e.target.id)) { seen.add(e.target.id); beacon("step_view", e.target.id); }
    if (e.isIntersecting) for (const a of $$(".steps-nav a")) a.classList.toggle("on", a.getAttribute("href") === "#" + e.target.id);
  }
}, {threshold: 0.25});
for (const s of $$(".step, .pilot")) stepIO.observe(s);

setInterval(() => {
  if (document.visibilityState === "visible" && (visible["step-4"] || visible["step-5"])) refreshReport();
}, 3000);

const rhythmRO = new ResizeObserver(() => drawRhythm());
rhythmRO.observe($("#rhythm"));

applyLang();
load();
}
