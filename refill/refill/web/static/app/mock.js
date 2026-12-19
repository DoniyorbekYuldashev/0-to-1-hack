// Mock layer: answers /api/app/* from ./mock/*.json (built from the live simulated network) when an endpoint
// does not answer yet. POSTs are simulated in memory. Only the console says when mock data is used.

const BASE = new URL('mock/', import.meta.url);
const files = {};
const mem = {campaigns: null, details: {}, settings: null, approved: {}};
const sleep = ms => new Promise(r => setTimeout(r, ms));
const clone = v => (v == null ? v : JSON.parse(JSON.stringify(v)));

async function file(name) {
  if (!(name in files)) files[name] = fetch(new URL(name, BASE)).then(r => (r.ok ? r.json() : null)).catch(() => null);
  return clone(await files[name]);
}

async function campaignList() {
  if (!mem.campaigns) mem.campaigns = ((await file('campaigns.json')) || {campaigns: []}).campaigns;
  return mem.campaigns;
}

async function detail(id) {
  if (mem.details[id]) return clone(mem.details[id]);
  const d = await file(`campaign_${id}.json`);
  if (!d) return {error: `unknown plan ${id}`};
  if (mem.approved[id] && d.status === 'draft') d.status = 'approved';
  d._mock = true;
  mem.details[id] = d;
  return clone(d);
}

function brief(d) {
  const keys = ['plan_id', 'created_at', 'status', 'scenarios', 'budget_uzs', 'treated', 'control', 'held', 'expected_net_uzs', 'approved_at'];
  const o = Object.fromEntries(keys.map(k => [k, d[k]]));
  const r = d.result || {};
  o.result = {status: r.status, lift_pp: r.lift_pp ?? null, kept_uzs: r.kept_uzs ?? null, proven: r.proven ?? null, scenarios_measured: r.scenarios_measured ?? null};
  return o;
}

function stamp() {
  const d = new Date(), p = n => String(n).padStart(2, '0');
  return {id: `dlv_${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}_sc`,
    iso: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`};
}

async function plan(body) {
  const list = await campaignList();
  // the template is the draft with the most scenarios
  const tplId = ([...list].filter(c => c.status === 'draft').sort((a, b) => (b.scenarios || []).length - (a.scenarios || []).length)[0] || list[0] || {}).plan_id;
  const tpl = tplId && (await detail(tplId));
  if (!tpl || tpl.error) return {error: 'no template plan in mock data'};
  const want = (body.scenarios || []).map(Number).filter(Boolean);
  const keep = x => !want.length || want.includes(Number(x));
  const budget = Math.max(100000, Number(body.budget_uzs) || 2000000);
  const scale = budget / (tpl.budget_uzs || budget);
  const by = tpl.by_scenario.filter(b => keep(b.scenario)).map(b => ({...b,
    expected_spend_uzs: Math.round(b.expected_spend_uzs * Math.min(1, scale)), expected_gain_uzs: Math.round(b.expected_gain_uzs * Math.min(1, scale))}));
  const s = stamp();
  const d = {...tpl, plan_id: s.id, created_at: s.iso, status: 'draft', approved_at: null, budget_uzs: budget,
    scenarios: by.map(b => b.scenario).filter(x => x !== 21), by_scenario: by,
    treated: by.reduce((a, b) => a + (b.treated || 0), 0), control: by.reduce((a, b) => a + (b.control || 0), 0),
    held: (by.find(b => b.scenario === 21) || {}).held || 0,
    offers: tpl.offers.filter(o => keep(o.scenario)),
    send_list_url: `/api/delever/send_list/${s.id}.csv`, result: {status: 'waiting', note: 'Results come 7 days after sending.'},
    _mock: true};
  d.expected_net_uzs = by.reduce((a, b) => a + (b.expected_gain_uzs || 0), 0);
  d.forecast = {...(tpl.forecast || {}), net_expected: d.expected_net_uzs,
    spend_expected: by.reduce((a, b) => a + (b.expected_spend_uzs || 0), 0)};
  mem.details[s.id] = d;
  list.unshift(brief(d));
  await sleep(900);
  return clone(d);
}


export async function handle(path, method = 'GET', body = {}) {
  const [p, q] = path.split('?');
  const qs = new URLSearchParams(q || '');
  const parts = p.split('/');
  if (p === 'me') return file('me.json');
  if (p === 'today') {
    const t = (await file(`today_${qs.get('lang') || 'uz'}.json`)) || (await file('today_en.json'));
    if (t && t.kpis) {
      const n = (await campaignList()).filter(c => c.status !== 'draft').length;
      t.kpis.forEach(k => { if (k.id === 'campaigns') k.value = Math.max(k.value || 0, n); });
    }
    return t;
  }
  if (p === 'scenarios') return file('scenarios.json');
  if (parts[0] === 'scenarios' && parts[2] === 'guests') {
    const g = await file(`guests_${parts[1]}.json`);
    if (!g) return {error: `unknown scenario ${parts[1]}`};
    const lim = Number(qs.get('limit')) || 20;
    if (Array.isArray(g.rows)) g.rows = g.rows.slice(0, lim);
    return g;
  }
  if (p === 'campaigns') return {campaigns: clone(await campaignList()), simulated: true};
  if (p === 'campaigns/plan') return plan(body || {});
  if (parts[0] === 'campaigns' && parts[2] === 'approve') {
    const d = await detail(parts[1]);
    if (d.error) return d;
    mem.approved[parts[1]] = true;
    const at = stamp().iso;
    if (mem.details[parts[1]].status === 'draft') Object.assign(mem.details[parts[1]], {status: 'approved', approved_at: at});
    const list = await campaignList();
    const i = list.findIndex(x => x.plan_id === parts[1]);
    if (i >= 0) list[i] = brief(mem.details[parts[1]]);
    await sleep(400);
    return {plan_id: parts[1], status: 'approved', dry_run: true, send_list_url: d.send_list_url,
      note: 'Dry run: nothing was sent to guests. The send list is ready.'};
  }
  if (parts[0] === 'campaigns' && parts[1]) return detail(parts[1]);
  if (p === 'settings') {
    if (!mem.settings) mem.settings = await file('settings.json');
    if (method === 'POST' && body) {
      ['budget_month_uzs', 'max_discount', 'margin_floor', 'freq_cap_days', 'control_share', 'channels'].forEach(k => {
        if (body[k] != null) mem.settings[k] = body[k];
      });
      await sleep(300);
    }
    return clone(mem.settings);
  }
  if (p === 'pilot-request') {
    const phone = String((body || {}).phone || '').replace(/[^\d+]/g, '');
    await sleep(500);
    if (!String((body || {}).restaurant || '').trim() || phone.length < 7) return {ok: false, error: 'restaurant and phone are required'};
    return {ok: true};
  }
  return {error: `no mock for ${method} ${path}`};
}

// ------------------------------------------------------------------ chat: a scripted stream from the mock numbers
const TEXT = {
  uz: {head: '**Mehmonlar nega jim bo\'lib qoldi** (simulyatsiya qilingan tarmoq):', cols: '| Ssenariy | Mehmon | Oyiga |',
    top: (t, m) => `Eng ko'p pul **${t}** ssenariysida: oyiga ${m}.`, next: 'Tavsiya: shu ssenariy uchun 2 mln so\'m byudjet bilan kampaniya rejalang. Nazorat guruhi natijani isbotlaydi.',
    note: '_Namuna javob: agent hali ulanmagan._', status: 'O\'ylayapman…'},
  ru: {head: '**Почему гости замолчали** (симулированная сеть):', cols: '| Сценарий | Гостей | В месяц |',
    top: (t, m) => `Больше всего денег в сценарии **${t}**: ${m} в месяц.`, next: 'Совет: запланируйте кампанию по этому сценарию с бюджетом 2 млн сум. Контрольная группа докажет результат.',
    note: '_Пример ответа: агент ещё не подключён._', status: 'Думаю…'},
  en: {head: '**Why guests went quiet** (simulated network):', cols: '| Scenario | Guests | A month |',
    top: (t, m) => `The most money sits in **${t}**: ${m} a month.`, next: 'Next: plan a campaign for it with a 2 mln so\'m budget. The control group will prove the result.',
    note: '_Sample answer: the agent is not connected yet._', status: 'Thinking…'},
};

/** Yields the same events the real SSE stream sends. h: {lang, title(sc), money(v), num(v)} */
export async function* chatStream(message, h) {
  const L = TEXT[h.lang] || TEXT.en;
  yield {type: 'status', text: L.status};
  await sleep(500);
  yield {type: 'tool', name: 'delever_scenarios', label: 'Checking the seven scenarios'};   // the server's labels are English
  const sc = ((await file('scenarios.json')) || {}).scenarios || [];
  await sleep(900);
  yield {type: 'tool', name: 'delever_measure', label: 'Measuring against control'};
  await sleep(700);
  const mine = c => (c.home ? {g: c.home.guests, m: c.home.money_30d} : {g: c.guests, m: c.money_30d});   // this restaurant's share
  const rows = sc.filter(c => c.goal !== 'away' && mine(c).g).sort((a, b) => mine(b).m - mine(a).m);
  const tbl = rows.map(c => `| ${h.title(c)} | ${h.num(mine(c).g)} | ${h.money(mine(c).m)} |`).join('\n');
  const top = rows[0];
  const text = [L.head, '', L.cols, '|---|---:|---:|', tbl, '', top ? L.top(h.title(top), h.money(mine(top).m)) : '', L.next, '', L.note].join('\n');
  yield {type: 'answer', text, used_ai: false};
  yield {type: 'done'};
}
