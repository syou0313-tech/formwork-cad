// B-4 の確認の共通部品（隔離環境 3821/8821 専用。組織 g、XFF 198.51.100.68）
const { chromium } = require('playwright');
const API = 'http://127.0.0.1:8821', UI = 'http://127.0.0.1:3821', XFF = '198.51.100.68', PW = 'Audit-Local-2026!';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const fails = []; let passes = 0;
const ok = (c, l, x) => { console.log((c ? 'OK ' : 'NG ') + l, x === undefined ? '' : JSON.stringify(x).slice(0, 500)); if (c) passes++; else fails.push(l); };
const sessions = {};
async function login(who = 'owner') {
  if (sessions[who]) return sessions[who];
  const r = await fetch(API + '/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Forwarded-For': XFF }, body: JSON.stringify({ email: `${who}-g@audit-g.example.com`, password: PW }) });
  if (r.status !== 200) throw new Error('login ' + who + ' ' + r.status);
  sessions[who] = r.headers.getSetCookie().map(c => c.split(';')[0]);
  return sessions[who];
}
async function api(m, p, b, who = 'owner') {
  const c = await login(who);
  const r = await fetch(API + p, { method: m, headers: { 'Content-Type': 'application/json', 'X-Forwarded-For': XFF, Cookie: c.join('; ') }, body: b === undefined ? undefined : JSON.stringify(b) });
  let j = null; try { j = await r.json(); } catch { /* */ }
  return { s: r.status, j };
}
const gir = (i, extra = {}) => ({ type: 'GIR', name: `R${String(i).padStart(3, '0')}`, width: 6, depth: 0.3, height: 0.7, pos_x: i * 20, pos_y: 0, pos_z: 2.65, ...extra });
async function mk(label, specs) {
  const p = (await api('POST', '/api/projects', { name: '反証 B-4 ' + label })).j; const fid = p.floors[0].id; const list = [];
  for (const s of specs) { const r = await api('POST', `/api/floors/${fid}/members`, s); if (r.s !== 200) throw new Error('作成 ' + r.s + JSON.stringify(r.j).slice(0, 300)); list.push(r.j); }
  return { pid: p.id, fid, list, ids: list.map(m => m.id) };
}
const getM = async id => (await api('GET', `/api/members/${id}`)).j;
const patchApi = (id, changes, expected, who = 'admin') => api('PATCH', `/api/members/${id}`, { changes, expected }, who);
async function newPage(b, width, who = 'owner') {
  const c = await login(who);
  const ctx = await b.newContext({ viewport: { width, height: 900 }, locale: 'ja-JP', extraHTTPHeaders: { 'X-Forwarded-For': XFF } });
  await ctx.addCookies(c.map(x => { const i = x.indexOf('='); return { name: x.slice(0, i), value: x.slice(i + 1), domain: '127.0.0.1', path: '/' }; }));
  const page = await ctx.newPage();
  const mon = { saves: [], put: [], other: [], errors: [], resp: [] };
  page.on('pageerror', e => mon.errors.push(e.message.slice(0, 300)));
  page.on('request', r => {
    const me = r.method(), u = r.url(); if (!u.includes('/api/') || ['GET', 'HEAD', 'OPTIONS'].includes(me)) return;
    if (/\/api\/members\/[^/]+$/.test(u) && me === 'PUT') mon.put.push(u);
    else if (me === 'PATCH' && /\/api\/members\/|\/members\/batch/.test(u)) { let body = {}; try { body = r.postDataJSON(); } catch { /* */ } mon.saves.push({ u, body, t: Date.now() }); }
    else mon.other.push(me + ' ' + u.replace(UI, '').replace(API, ''));
  });
  page.on('response', r => { const me = r.request().method(); if (me === 'PATCH' && /\/api\/members\/|\/members\/batch/.test(r.url())) mon.resp.push(r.status()); });
  page.on('dialog', d => d.accept().catch(() => {}));
  return { page, ctx, mon };
}
async function open(page, pid, wide) {
  await page.goto(`${UI}/projects/${pid}`, { waitUntil: 'networkidle', timeout: 90000 });
  await page.waitForSelector('.spreadsheet-body'); await page.waitForSelector('[data-editable-cell]', { timeout: 20000 }).catch(() => {});
  await sleep(700);
  if (wide) { await page.getByRole('button', { name: /表を広げる/ }).click(); await sleep(400); }
}
const COL = { name: 0, width: 1, depth: 2, height: 3, pos_x: 4, pos_y: 5, pos_z: 6 };
const row = (page, id) => page.locator(`[data-ss-row][data-row-id="${id}"]`);
const cell = (page, id, col) => row(page, id).locator('[data-editable-cell]').nth(COL[col]);
const toasts = page => page.locator('[data-sonner-toast]').allInnerTexts().then(a => a.map(s => s.replace(/\s+/g, ' ').slice(0, 120))).catch(() => []);
const quiet = async (page, ms = 12000) => {
  const t = Date.now();
  while (Date.now() - t < ms) {
    const st = await page.locator('[data-save-status]').first().getAttribute('data-save-status').catch(() => null);
    if (st !== 'pending') break; await sleep(50);
  }
  await sleep(150);
};
const clearMon = mon => { mon.saves.length = 0; mon.resp.length = 0; mon.other.length = 0; };
const finish = (mon, label) => {
  ok(mon.errors.length === 0, `${label}: page error 0`, mon.errors);
  ok(mon.put.length === 0, `${label}: 部材への PUT 0 件`, mon.put.length);
};
const selectRow = async (page, id) => { await cell(page, id, 'name').click(); await sleep(250); await page.keyboard.press('Escape').catch(() => {}); await sleep(150); };
const dialog = page => page.locator('[role="alertdialog"]');
const pf = page => page.locator('aside[aria-label$="のプロパティ"]');
const launch = () => chromium.launch();
const done = async b => { await b.close(); console.log('合格', passes, '失敗', fails.length, fails); process.exit(fails.length ? 1 : 0); };
module.exports = { API, UI, XFF, sleep, ok, fails, api, mk, gir, getM, patchApi, newPage, open, COL, row, cell, toasts, quiet, clearMon, finish, selectRow, dialog, pf, launch, done, login };
