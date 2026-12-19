// Refill charts: hand-written SVG and CSS, no libraries.
// Colors are CSS variables from app.css (validated default palette: series-1 blue = here / with offer,
// series-2 orange = elsewhere, neutral gray = control). Text always uses text inks, never a series color.

export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

const DAY = 864e5;
export const d0 = s => new Date(String(s).slice(0, 10) + 'T00:00:00');
export const addDays = (t, n) => new Date(+t + n * DAY);

// ------------------------------------------------------------------ order timeline (one example guest)
/**
 * rows: [{label, from, to, endLabel, dots: [{t, where, uzs, dish, big}], bands: [{from, to, label}], events: [{t, label}]}]
 * opt: {W, lanes: {here, elsewhere}, tipOf(dot) -> text, dateShort(Date) -> text, aria}
 */
export function timeline(rows, opt) {
  const W = Math.max(280, Math.round(opt.W || 480));
  // the label column fits the longer lane name (rough 11.5px text width), within 60..110px
  const laneW = Math.max(...[opt.lanes.here, opt.lanes.elsewhere].map(n => String(n || '').length * 6.4)) + 12;
  const LBL = Math.round(Math.max(60, Math.min(110, laneW))), R = 8, laneH = 20, rowH = 2 * laneH + 40;
  const H = rows.length * rowH + 6;
  let g = '';
  rows.forEach((row, k) => {
    const y0 = k * rowH + 20, span = (row.to - row.from) || 1;
    const X = t => LBL + (W - LBL - R) * (t - row.from) / span;
    const yb = y0 + 2 * laneH;
    g += `<text class="tl-row" x="0" y="${y0 - 8}">${esc(row.label)}</text>`;
    (row.bands || []).forEach(b => {
      const x1 = Math.max(LBL, X(b.from)), x2 = Math.min(W - R, X(b.to));
      if (x2 <= x1) return;
      g += `<rect class="tl-band" x="${x1.toFixed(1)}" y="${y0}" width="${(x2 - x1).toFixed(1)}" height="${2 * laneH}" rx="4"/>` +
        `<text class="tl-evt" x="${((x1 + x2) / 2).toFixed(1)}" y="${yb + 26}" text-anchor="middle">${esc(b.label)}</text>`;
    });
    [['here', opt.lanes.here], ['elsewhere', opt.lanes.elsewhere]].forEach(([, name], i) => {
      const y = y0 + laneH * i + laneH / 2;
      g += `<text class="tl-lane" x="0" y="${y + 4}">${esc(name)}</text>` +
        `<line class="tl-base" x1="${LBL}" x2="${W - R}" y1="${y}" y2="${y}"/>`;
    });
    (row.events || []).forEach(e => {
      const x = X(e.t);
      if (x < LBL - 1 || x > W - R + 1) return;
      g += `<line class="tl-ev" x1="${x.toFixed(1)}" x2="${x.toFixed(1)}" y1="${y0 - 3}" y2="${yb + 3}"/>`;
      if (e.label) {
        // keep the event label clear of the row label on the same line (rough text widths)
        const lw = row.label ? String(row.label).length * 6.9 + 12 : 0, ew = String(e.label).length * 6;
        let end = x > W - 150 || x + 4 + ew > W - R, tx = end ? x - 4 : x + 4;
        if (end && tx - ew < lw) { end = false; tx = Math.max(lw, x + 4); }
        if (!end && tx < lw) tx = lw;
        if (!end && tx + ew > W - R) { end = true; tx = W - R; }
        g += `<text class="tl-evt" x="${tx.toFixed(1)}" y="${y0 - 8}" text-anchor="${end ? 'end' : 'start'}">${esc(e.label)}</text>`;
      }
    });
    row.dots.forEach(p => {
      const t = new Date(p.t), x = X(t);
      if (x < LBL - 2 || x > W - R + 2) return;
      const here = p.where === 'here', y = y0 + laneH * (here ? 0 : 1) + laneH / 2, r = p.big ? 6.5 : 4.5;
      g += `<g class="tl-dot" data-tip="${esc(opt.tipOf(p))}" tabindex="-1">` +
        `<circle cx="${x.toFixed(1)}" cy="${y}" r="${r}" fill="var(--series-${here ? 1 : 2})" stroke="var(--surface)" stroke-width="2"/>` +
        `<circle cx="${x.toFixed(1)}" cy="${y}" r="11" fill="transparent"/></g>`;
    });
    g += `<text class="tl-ax" x="${LBL}" y="${yb + 13}">${esc(opt.dateShort(row.from))}</text>` +
      `<text class="tl-ax" x="${W - R}" y="${yb + 13}" text-anchor="end">${esc(row.endLabel || opt.dateShort(row.to))}</text>`;
  });
  return `<svg class="tl-svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(opt.aria || '')}">${g}</svg>`;
}

// ------------------------------------------------------------------ with offer vs control (two bars)
/** r: {treated, control, ordered_treated, ordered_control}; L: {withOffer, control}; f: {pct, num} */
export function resultBars(r, L, f) {
  const mx = Math.max(r.ordered_treated || 0, r.ordered_control || 0, 0.01) * 1.15;
  const row = (cls, name, n, v) =>
    `<span class="rb-name"><i class="key ${cls}"></i>${esc(name)} <em>${f.num(n)}</em></span>` +
    `<span class="rb-track"><i class="rb ${cls}" style="width:${Math.max(1, (v || 0) / mx * 100).toFixed(1)}%"></i></span>` +
    `<span class="rb-v">${f.pct(v)}</span>`;
  return `<div class="rbars">${row('t', L.withOffer, r.treated, r.ordered_treated)}${row('c', L.control, r.control, r.ordered_control)}</div>`;
}

// ------------------------------------------------------------------ nice ticks
export function ticks(lo, hi, want = 5) {
  const span = (hi - lo) || 1, raw = span / want, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => span / s <= want + 0.5) || 10 * mag;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v * 1000) / 1000);
  return out;
}

function domain(items) {
  let lo = 0, hi = 0;
  items.forEach(x => { lo = Math.min(lo, x.lo, x.lift); hi = Math.max(hi, x.hi, x.lift); });
  const t = ticks(lo, hi, 5), step = t.length > 1 ? t[1] - t[0] : 1;
  return [Math.min(lo, t[0]) - (lo < 0 ? step * 0.2 : 0), Math.max(hi, t[t.length - 1]) + step * 0.15, t];
}

// ------------------------------------------------------------------ lift with 95% interval (one row)
/** lift, lo, hi in percentage points; f.pp formats */
export function ciRange(lift, lo, hi, L, f) {
  if (lift == null || lo == null || hi == null) return '';
  const [a, b, t] = domain([{lift, lo, hi}]), X = v => ((v - a) / (b - a) * 100).toFixed(2) + '%';
  const tip = `${L.lift}: ${f.pp(lift)} · 95%: ${f.pp(lo)} … ${f.pp(hi)}`;
  return `<div class="ci" data-tip="${esc(tip)}" role="img" aria-label="${esc(tip)}">
    <div class="ci-track">${t.map(v => `<span class="ci-grid" style="left:${X(v)}"></span>`).join('')}
      <span class="ci-zero" style="left:${X(0)}"></span>
      <span class="ci-bar" style="left:${X(lo)};width:calc(${X(hi)} - ${X(lo)})"></span>
      <span class="ci-dot" style="left:${X(lift)}"></span></div>
    <div class="ci-axis">${t.map(v => `<span style="left:${X(v)}">${esc(f.ppTick(v))}</span>`).join('')}</div></div>`;
}

// ------------------------------------------------------------------ lift by scenario (dot + 95% whisker per row)
/** items: [{id, label, lift, lo, hi, proven, tip}] */
export function forest(items, L, f) {
  if (!items.length) return '';
  const [a, b, t] = domain(items), X = v => ((v - a) / (b - a) * 100).toFixed(2) + '%';
  const grid = t.map(v => `<span class="fr-grid" style="left:${X(v)}"></span>`).join('') + `<span class="fr-zero" style="left:${X(0)}"></span>`;
  const rows = items.map(x => `<div class="fr-row" data-tip="${esc(x.tip)}" tabindex="0" aria-label="${esc(x.tip)}">
      <div class="fr-label"><span class="num-badge">${esc(x.id)}</span><span>${esc(x.label)}</span></div>
      <div class="fr-plot">${grid}<span class="fr-ci" style="left:${X(x.lo)};width:calc(${X(x.hi)} - ${X(x.lo)})"></span><span class="fr-dot" style="left:${X(x.lift)}"></span></div>
      <div class="fr-val">${esc(f.pp(x.lift))}${x.proven ? ' <span class="ok-mark" title="' + esc(L.proven) + '">✓</span>' : ''}</div></div>`).join('');
  return `<div class="forest">${rows}
    <div class="fr-row fr-axisrow" aria-hidden="true"><div></div><div class="fr-axis">${t.map((v, i) => `<span${i % 2 ? ' class="odd"' : ''} style="left:${X(v)}">${esc(f.ppTick(v))}</span>`).join('')}
      <span class="fr-zero-lbl" style="left:${X(0)}">${esc(L.noEffect)}</span></div><div></div></div></div>`;
}
