{
const D = window.I18N;
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
let lang = pickLang();
let OFFERS = null;

function pickLang() {
  const q = new URLSearchParams(location.search).get("lang");
  let saved = null;
  try { saved = localStorage.getItem("refill-lang"); } catch (e) { /* private mode */ }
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
const sign = (x, d = 1) => (x == null || isNaN(x) ? "—" : (x > 0 ? "+" : x < 0 ? "−" : "") + nf(Math.abs(x), d));
const som = (x) => {  // 1 234 567 -> "1,2 mln so'm"
  if (x == null || isNaN(x)) return "—";
  const a = Math.abs(x);
  const v = a >= 1e6 ? `${nf(a / 1e6, 1)} ${t("mln")}` : nf(a);
  return `${x < 0 ? "−" : ""}${v} ${t("som")}`;
};
const ci = (c, d = 1) => (c && c.length === 2 ? t("r_ci", {lo: sign(c[0], d), hi: sign(c[1], d)}) : "");
const langName = (code) => ({uz_latn: "o'zbek", uz_cyrl: "ўзбек", ru: "русский"}[code] || code || "");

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
  try { localStorage.setItem("refill-lang", lang); } catch (e) { /* ignore */ }
  document.cookie = `qlang=${lang}; path=/; max-age=31536000; samesite=lax`;
  renderAll();
}

// ------------------------------------------------------------------ data helpers

const Q = () => (OFFERS && OFFERS.quiet && OFFERS.quiet.available ? OFFERS.quiet : null);
const W = () => (OFFERS && OFFERS.winback && OFFERS.winback.available ? OFFERS.winback : null);
const plan = () => (Q() && Q().plan) || {};
const local = () => (Q() && Q().results && Q().results.local) || null;
const whenWord = (p) => t(p.when === "today" ? "when_today" : "when_tomorrow");

// ------------------------------------------------------------------ forecast chart (before / after vs capacity)

function chart(svg, b, opts = {}) {
  const Wd = svg.clientWidth, H = svg.clientHeight;
  if (!Wd || !H || !b || !b.curve || !b.curve.length) return;
  const cv = b.curve;
  const compact = Wd < 520;
  const L = compact ? 26 : 36, R = 8, T = opts.label === false ? 12 : 48, B = 26;
  const mx = Math.max(...cv.map((c) => Math.max(c.capacity, c.before, c.after))) * 1.08;
  const bw = (Wd - L - R) / cv.length;
  const y = (v) => T + (H - T - B) * (1 - v / mx);
  const x = (i) => L + i * bw;
  const parts = [];
  // slot shading
  cv.forEach((c, i) => { if (c.in_slot) parts.push(`<rect x="${x(i)}" y="${T}" width="${bw}" height="${H - T - B}" fill="var(--red)" opacity=".08"/>`); });
  // bars: before (grey), extra after (red) on top
  cv.forEach((c, i) => {
    const w = Math.max(2, bw * 0.62), x0 = x(i) + (bw - w) / 2;
    parts.push(`<rect x="${x0}" y="${y(c.before)}" width="${w}" height="${y(0) - y(c.before)}" fill="var(--grey)" opacity=".55"/>`);
    if (c.after > c.before + 0.05) parts.push(`<rect x="${x0}" y="${y(c.after)}" width="${w}" height="${y(c.before) - y(c.after)}" fill="var(--red)"/>`);
    else if (c.after < c.before - 0.05) parts.push(`<rect x="${x0}" y="${y(c.before)}" width="${w}" height="${y(c.after) - y(c.before)}" fill="var(--bg)" opacity=".7"/>`);
  });
  // capacity and the 85% cap
  const cap = cv.map((c, i) => `${i ? "L" : "M"}${x(i)} ${y(c.capacity)} H${x(i) + bw}`).join(" ");
  const cap85 = cv.map((c, i) => `${i ? "L" : "M"}${x(i)} ${y(0.85 * c.capacity)} H${x(i) + bw}`).join(" ");
  parts.push(`<path d="${cap}" fill="none" stroke="var(--ink)" stroke-width="2"/>`);
  parts.push(`<path d="${cap85}" fill="none" stroke="var(--ink)" stroke-width="1" stroke-dasharray="2 4"/>`);
  // axes
  parts.push(`<line x1="${L}" y1="${y(0)}" x2="${Wd - R}" y2="${y(0)}" stroke="var(--ink)" stroke-width="1"/>`);
  const step = compact ? 3 : 2;
  cv.forEach((c, i) => { if (c.hour % step === 0) parts.push(`<text x="${x(i) + bw / 2}" y="${H - 8}" text-anchor="middle" class="g">${c.hour}</text>`); });
  const ticks = [0, Math.round(mx / 2), Math.round(mx * 0.9)];
  for (const v of ticks) parts.push(`<text x="${L - 4}" y="${y(v) + 4}" text-anchor="end" class="g">${v}</text>`);
  if (opts.label !== false) {
    const head = `${b.branch} · ${b.slot}`;
    parts.push(`<text x="${L}" y="8" class="big" dominant-baseline="hanging">${esc(head)}</text>`);
    parts.push(`<text x="${L}" y="27" class="r" dominant-baseline="hanging">${esc(t("c_load", {a: nf(100 * b.util_before), b: nf(100 * b.util_after)}))}</text>`);
  }
  svg.setAttribute("viewBox", `0 0 ${Wd} ${H}`);
  svg.classList.toggle("compact", compact);
  svg.innerHTML = parts.join("");
}

// ------------------------------------------------------------------ hero

function renderHero() {
  const q = Q(), p = plan();
  const b = (p.branches || [])[0];
  const lc = local();
  if (b) {
    $("#hero-title").textContent = t("hero_title", {when: whenWord(p), slot: b.slot, branch: b.branch, util: nf(100 * b.util_before),
      offers: nf(p.expected && p.expected.offers), orders: nf(lc && lc.incremental_orders ? lc.incremental_orders.value : p.expected.incremental_orders)});
    $("#curve-cap").textContent = t("pic_caption", {branch: b.branch, day: p.day});
  }
  if (q) {
    $("#f-offers").textContent = nf(q.sent ?? (p.expected && p.expected.offers));
    if (lc && lc.incremental_orders && lc.incremental_orders.value != null) {
      $("#f-orders").textContent = sign(lc.incremental_orders.value, 0);
      $("#f-orders-l").textContent = t("fig_orders", {lo: sign(lc.incremental_orders.ci95[0], 0), hi: sign(lc.incremental_orders.ci95[1], 0)});
      $("#f-margin").textContent = som(lc.incremental_margin_uzs.value);
    } else if (p.expected) {
      $("#f-orders").textContent = sign(p.expected.incremental_orders, 0);
      $("#f-margin").textContent = som(p.expected.margin_uzs);
    }
    $("#f-saved").textContent = nf(p.would_order_anyway);
  }
  chart($("#curve"), b);
}

// ------------------------------------------------------------------ step 2: analysis

function renderAnalysis() {
  const p = plan();
  const host = $("#charts");
  const bs = p.branches || [];
  host.innerHTML = bs.map((b, i) => `<figure class="chart"><svg id="ch-${i}" role="img" aria-label="${esc(b.branch)}"></svg>
    <figcaption>${esc(t("c_offers", {n: nf(b.offers), o: nf(b.expected_incremental_orders, 0), m: som(b.expected_margin_uzs)}))}
    ${b.stop_list && b.stop_list.length ? ` · <span class="mute">${esc(t("c_stop", {x: b.stop_list.join(", ")}))}</span>` : ""}</figcaption></figure>`).join("") +
    Object.entries(p.blocked_branches || {}).map(([b, why]) => `<p class="note">${esc(t("blocked", {b, why: typeof why === "string" ? why : JSON.stringify(why)}))}</p>`).join("");
  bs.forEach((b, i) => chart($("#ch-" + i), b));
  const tiers = p.by_tier || {}, got = p.offers_by_tier || {};
  const mx = Math.max(1, ...Object.values(tiers));
  $("#tiers").innerHTML = ["high", "medium", "none"].filter((k) => tiers[k] != null).map((k) => `<div class="row">
    <div class="name">${esc(t("tier_" + k))}<small>${esc(t("tier_row", {n: nf(tiers[k])}))}</small></div><div>
    ${bar(k === "none" ? "ctrl" : "", (tiers[k] / mx) * 100, nf(tiers[k]))}
    ${k !== "none" ? bar("hot", ((got[k] || 0) / mx) * 100, t("tier_offers", {n: nf(got[k] || 0)})) : ""}</div></div>`).join("");
  const no = p.not_offered || {};
  const list = Object.entries(no).filter(([k]) => k !== "offer").map(([k, v]) => `${t("why_" + k)} ${nf(v)}`).join(", ");
  $("#s2-note").textContent = p.margin_saved_uzs != null ? t("s2_note", {list: list || "—", n: nf(p.would_order_anyway), saved: som(p.margin_saved_uzs)}) : "";
}

function bar(cls, w, label) {
  const inside = w > 70;
  return `<div class="bar ${cls}"><i style="width:${Math.max(0, w).toFixed(1)}%"></i><span style="${inside ? "color:var(--bg)" : `left:calc(${w.toFixed(1)}% + 8px)`}">${esc(label)}</span></div>`;
}

// ------------------------------------------------------------------ step 3: offers

function renderOffers() {
  const q = Q(), p = plan();
  if (!q) { $("#s3-lead").textContent = t("s3_none"); $("#offers").innerHTML = ""; $("#s3-note").textContent = ""; return; }
  const ch = p.by_channel || {}, of = p.by_offer || {}, c = p.control || {};
  const disc = Object.entries(p.by_discount || {}).map(([k, v]) => `${k}% ×${nf(v)}`).join(", ") || nf(of.discount || 0);
  $("#s3-lead").textContent = t("s3_lead", {n: nf((p.expected || {}).offers), push: nf(ch.push || 0), tg: nf(ch.telegram || 0), sms: nf(ch.sms || 0),
    disc, gift: nf(of.gift || 0), ctrl: nf(c.local_control || 0), gc: nf(c.global_control || 0)});
  $("#offers").innerHTML = (q.samples || []).map((s) => `<article class="sms">
    <header><b>${esc(s.guest_ref)}</b><span class="chip ${s.channel === "sms" ? "abrupt" : ""}">${esc(t("ch_" + s.channel))}</span>
      <span>${esc(s.branch)} · ${esc(s.slot)}</span>
      <span class="mute" style="flex-basis:100%">${esc(t("s3_sens", {t: t("tier_" + s.tier), pp: nf(s.sens_pp, 1)}))}</span></header>
    <div class="bubble" lang="${s.language === "ru" ? "ru" : "uz"}">${esc(s.text || "—")}</div>
    <footer><span><code>${esc(s.promo_code || "")}</code> ${esc(s.offer_kind === "gift" ? "🎁 " + String(s.offer || "").replace(/^free /, "") : s.offer || "")}</span>
      ${s.segments ? `<span>${esc(t("s3_parts", {n: s.segments, enc: s.encoding}))}</span>` : ""}
      <span>${esc(langName(s.language))}</span><span class="dry">${esc(t("s3_status"))}</span></footer></article>`).join("");
  $("#s3-note").textContent = t("s3_note");
}

// ------------------------------------------------------------------ step 4: results

function tile(big, label, hot) { return `<div><b class="${hot ? "hot" : ""}">${big}</b><span>${esc(label)}</span></div>`; }

function renderResults() {
  const q = Q(), lc = local();
  const res = (q && q.results) || {};
  if (!lc) { $("#s4-lead").textContent = t("s4_none"); $("#vs").innerHTML = ""; $("#res-figs").innerHTML = ""; $("#by-tier").innerHTML = ""; }
  else {
    const c = plan().control || {};
    $("#s4-lead").textContent = t("s4_lead", {sent: nf(lc.treated), ctrl: nf(lc.control), gc: nf(c.global_control || (res.global || {}).global_control || 0)});
    $("#vs").innerHTML = lc.order_rate_treated != null ? `<div class="t"><b>${pct(lc.order_rate_treated)}</b><span>${esc(t("s4_t"))}</span></div>
      <div><b>${pct(lc.order_rate_control)}</b><span>${esc(t("s4_c"))}</span></div>` : "";
    const g = lc.guardrail || {}, io = lc.incremental_orders || {}, im = lc.incremental_margin_uzs || {};
    const se = lc.slot_orders_extra || {}, cn = lc.cannibalized_orders || {};
    const gl = res.global;
    $("#res-figs").innerHTML = [
      io.value != null ? tile(sign(io.value, 0), `${t("r_orders")} · ${ci(io.ci95, 0)}`, true) : "",
      se.value != null ? tile(sign(se.value, 0), t("r_slot", {c: nf(cn.value, 0)})) : "",
      im.value != null ? tile(som(im.value), `${t("r_margin")} · ${ci((im.ci95 || []).map((v) => v / 1e6), 1)} ${t("mln")}`) : "",
      g.margin_pct != null ? tile(`${pct(g.margin_pct)} ${g.ok ? "✅" : "⚠️"}`, t("r_guard", {f: pct(g.floor_pct, 0)})) : "",
      gl && gl.incremental_orders && gl.incremental_orders.value != null ? tile(sign(gl.incremental_orders.value, 0), `${t("r_global")} · ${ci(gl.incremental_orders.ci95, 0)}`) : "",
    ].join("");
    const bt = res.by_tier || {};
    const keys = ["high", "medium"].filter((k) => bt[k]);
    $("#by-tier").innerHTML = keys.map((k) => {
      const x = bt[k], w = Math.max(0, Math.min(100, (x.uplift_pp / Math.max(1, ...keys.map((j) => bt[j].uplift_pp || 0))) * 100));
      return `<div class="row"><div class="name">${esc(t("tier_" + k))}<small>${esc(t("tier_res_row", {t: nf(x.treated), c: nf(x.control)}))}</small></div>
        <div>${bar("hot", w, `${sign(x.incremental_orders, 0)}`)}<div class="lift"><b>${esc(t("tier_lift", {lift: sign(x.uplift_pp, 2), lo: sign(x.uplift_ci95_pp[0], 2), hi: sign(x.uplift_ci95_pp[1], 2)}))}</b></div></div></div>`;
    }).join("");
  }
  renderWinback();
}

function renderWinback() {
  const w = W();
  if (!w || !w.rates) { $("#winback").innerHTML = `<p class="note">${esc(t("wb_none"))}</p>`; return; }
  const r = w.rates;
  const keys = ["all", "fading", "abrupt"].filter((k) => r[k] && r[k].treated);
  const mx = Math.max(0.05, ...keys.flatMap((k) => [r[k].treated_rate || 0, r[k].control_rate || 0])) * 1.1;
  $("#winback").innerHTML = keys.map((k) => {
    const x = r[k], c = x.ci90_pp || [];
    return `<div class="row"><div class="name">${esc(t("seg_" + k))}<small>n = ${nf(x.treated)} + ${nf(x.control)}</small></div><div>
      ${bar("", (x.treated_rate / mx) * 100, `${t("wb_sms")} ${pct(x.treated_rate)}`)}
      ${x.control_rate != null ? bar("ctrl", (x.control_rate / mx) * 100, `${t("wb_ctrl")} ${pct(x.control_rate)}`) : ""}
      ${x.lift_pp != null ? `<div class="lift"><b>${esc(t("wb_lift", {lift: sign(x.lift_pp), lo: sign(c[0]), hi: sign(c[1])}))}</b></div>` : ""}</div></div>`;
  }).join("");
}

// ------------------------------------------------------------------ step 5: proof

function truthRow(name, tr) {
  if (!tr || tr.true_uplift_pp == null) return "";
  const c = tr.measured_ci95_pp || [];
  const lo = Math.min(0, tr.true_uplift_pp, c[0] ?? 0), hi = Math.max(tr.true_uplift_pp, c[1] ?? 0, tr.measured_uplift_pp ?? 0) * 1.1 || 1;
  const X = (v) => (((v - lo) / (hi - lo)) * 100).toFixed(1);
  return `<div class="truth"><div class="top-line"><b>${esc(name)}</b><span>${esc(tr.true_inside_ci ? t("truth_in") : t("truth_out"))} ${tr.true_inside_ci ? "✅" : "⚠️"}</span></div>
    <div class="track">${c.length === 2 ? `<i class="ci" style="left:${X(c[0])}%;width:${(X(c[1]) - X(c[0])).toFixed(1)}%"></i>` : ""}
      ${tr.measured_uplift_pp != null ? `<i class="meas" style="left:${X(tr.measured_uplift_pp)}%"></i>` : ""}
      <i class="true" style="left:${X(tr.true_uplift_pp)}%"></i></div>
    <div class="kv"><span><i class="k true"></i>${esc(t("truth_true"))} <strong>${sign(tr.true_uplift_pp, 2)} ${esc(t("pp"))}</strong></span>
      <span><i class="k meas"></i>${esc(t("truth_meas"))} <strong>${sign(tr.measured_uplift_pp, 2)} ${esc(t("pp"))}</strong>${c.length === 2 ? ` · 95% ${sign(c[0], 2)} … ${sign(c[1], 2)}` : ""}</span></div></div>`;
}

function renderProof() {
  const q = Q(), w = W();
  $("#truth").innerHTML = truthRow(t("truth_quiet"), q && q.truth) + truthRow(t("truth_wb"), w && w.truth);
  $("#real-table tbody").innerHTML = t("rows").map(([part, st, how]) =>
    `<tr><td data-l="${esc(t("t_part"))}">${esc(part)}</td><td data-l="${esc(t("t_status"))}"><span class="st ${st}">${esc(t("st_" + st))}</span></td><td data-l="${esc(t("t_how"))}">${esc(how)}</td></tr>`).join("");
}

function renderAll() {
  renderHero(); renderAnalysis(); renderOffers(); renderResults(); renderProof();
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

// ------------------------------------------------------------------ data, analytics

async function getJson(url) {
  try { const r = await fetch(url, {cache: "no-store"}); return r.ok ? await r.json() : null; } catch (e) { return null; }
}

async function load() {
  OFFERS = await getJson("/p/offers");
  renderAll();
  // the content above an anchor only exists now: land on it again
  const target = location.hash && document.getElementById(location.hash.slice(1));
  if (target) target.scrollIntoView({block: "start"});
}

for (const b of $$(".langs button")) b.addEventListener("click", () => { lang = b.dataset.lang; applyLang(); beacon("lang", lang); });
for (const a of $$("[data-cta]")) a.addEventListener("click", () => {
  beacon(/^(quiet|winback|proof)/.test(a.dataset.cta) ? "dashboard_open" : "cta", a.dataset.cta);
});

const seen = new Set();
const stepIO = new IntersectionObserver((es) => {
  for (const e of es) {
    if (e.isIntersecting && !seen.has(e.target.id)) { seen.add(e.target.id); beacon("step_view", e.target.id); }
    if (e.isIntersecting) for (const a of $$(".steps-nav a")) a.classList.toggle("on", a.getAttribute("href") === "#" + e.target.id);
  }
}, {threshold: 0.25});
for (const s of $$(".step, .pilot")) stepIO.observe(s);

let rt = 0, lastW = window.innerWidth;
window.addEventListener("resize", () => {
  if (window.innerWidth === lastW) return;
  lastW = window.innerWidth;
  clearTimeout(rt); rt = setTimeout(() => { renderHero(); renderAnalysis(); }, 80);
});

applyLang();
load();
}
