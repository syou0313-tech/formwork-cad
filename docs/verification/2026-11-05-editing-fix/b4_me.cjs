// B-4 の主担当の確認（B-3 の確認を PATCH に合わせて再実行し、保存方式の確認を足した）。担当者のスクリプトは使わない。隔離環境 3821/8821 だけ
// 使い方: PLAYWRIGHT_BROWSERS_PATH=... NODE_PATH=.../frontend/node_modules node b3_me.cjs <W> <H>
const { chromium } = require('playwright');
const API = 'http://127.0.0.1:8821', UI = 'http://127.0.0.1:3821';
const W = +process.argv[2] || 1366, H = +process.argv[3] || 900;
const XFF = W === 1366 ? '198.51.100.120' : '198.51.100.121';
const EMAIL = 'owner-c@audit-c.example.com', PASSWORD = 'Audit-Local-2026!';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const ONLY = process.env.ONLY || '';
const run = k => !ONLY || ONLY.split(',').includes(k);
let pass = 0; const fails = [];
const ok = (c, label, extra) => {
  if (c) pass++; else fails.push(label);
  console.log(`${c ? 'OK' : 'NG'} ${label}${extra === undefined ? '' : ' ' + JSON.stringify(extra).slice(0, 240)}`);
};

let cookie = null;
const login = async () => {
  if (cookie) return cookie;
  const r = await fetch(`${API}/api/auth/login`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Forwarded-For': XFF }, body: JSON.stringify({ email: EMAIL, password: PASSWORD }) });
  if (r.status !== 200) throw new Error('login ' + r.status);
  cookie = r.headers.getSetCookie().map(c => c.split(';')[0]);
  return cookie;
};
const api = async (m, p, b) => {
  const c = await login();
  const r = await fetch(API + p, { method: m, headers: { 'Content-Type': 'application/json', 'X-Forwarded-For': XFF, Cookie: c.join('; ') }, body: b === undefined ? undefined : JSON.stringify(b) });
  let j = null; try { j = await r.json(); } catch { /* 本文なし */ }
  return { s: r.status, j };
};
const girder = (i, n = 'R', extra = {}) => ({ type: 'GIR', name: `${n}${String(i).padStart(3, '0')}`, width: 6, depth: 0.3, height: 0.7, pos_x: i * 20, pos_y: 0, pos_z: 2.65, ...extra });
const mkProject = async (label, specs) => {
  const p = (await api('POST', '/api/projects', { name: `主担当 B-4 ${W} ${label}` })).j;
  const fid = p.floors[0].id; const ids = {};
  for (const s of specs) {
    const r = await api('POST', `/api/floors/${fid}/members`, s);
    if (r.s !== 200) throw new Error('作成 ' + r.s + JSON.stringify(r.j).slice(0, 200));
    ids[s.name] = r.j.id;
  }
  return { pid: p.id, fid, ids };
};
const members = async pid => (await api('GET', `/api/projects/${pid}`)).j.floors.flatMap(f => f.members);
const memberOf = async (pid, id) => (await members(pid)).find(m => m.id === id);

const COL = { name: 0, width: 1, depth: 2, height: 3, pos_x: 4, pos_y: 5, pos_z: 6 };
const rowOf = (page, id) => page.locator(`[data-ss-row][data-row-id="${id}"]`);
const cellOf = (page, id, col) => rowOf(page, id).locator('[data-editable-cell]').nth(COL[col]);
const active = page => page.evaluate(() => {
  const a = document.activeElement; const r = a?.closest?.('[data-ss-row]');
  const cells = r ? Array.from(r.querySelectorAll('[data-editable-cell]')) : [];
  return { tag: a?.tagName, mode: a?.getAttribute?.('data-mode'), value: a?.value, row: r?.getAttribute('data-row-id') ?? null, col: cells.indexOf(a), invalid: a?.getAttribute?.('aria-invalid') };
});
const toasts = page => page.locator('[data-sonner-toast]').allInnerTexts().then(a => a.map(s => s.replace(/\s+/g, ' ').slice(0, 120)));

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: W, height: H }, locale: 'ja-JP', extraHTTPHeaders: { 'X-Forwarded-For': XFF } });
  const c = await login();
  await ctx.addCookies(c.map(x => { const i = x.indexOf('='); return { name: x.slice(0, i), value: x.slice(i + 1), domain: '127.0.0.1', path: '/' }; }));
  const page = await ctx.newPage();
  const mon = { saves: [], put: [], resp: [], others: [], errors: [], external: [] };
  page.on('pageerror', e => mon.errors.push(e.message.slice(0, 300)));
  page.on('request', r => {
    const me = r.method(), u = r.url();
    if (!u.startsWith(UI) && !u.startsWith(API) && !u.startsWith('data:') && !u.startsWith('blob:') && !/fonts\.g(oogleapis|static)\.com/.test(u)) mon.external.push(u.slice(0, 120));
    if (!u.includes('/api/') || ['GET', 'HEAD', 'OPTIONS'].includes(me)) return;
    if (me === 'PUT' && /\/api\/members\//.test(u)) mon.put.push(u);
    else if (me === 'PATCH' && /\/members\/batch/.test(u)) {
      let body = {}; try { body = r.postDataJSON() ?? {}; } catch { /* 本文なし */ }
      mon.saves.push({ me, id: 'batch', body });
    } else if (me === 'PATCH' && /\/api\/members\//.test(u)) {
      let body = {}; try { body = r.postDataJSON() ?? {}; } catch { /* 本文なし */ }
      mon.saves.push({ me, id: u.split('/api/members/')[1].split(/[/?]/)[0], body });
    } else mon.others.push(`${me} ${u.replace(UI, '')}`);
  });
  page.on('response', r => { const me = r.request().method(); if (['PUT', 'PATCH'].includes(me) && /\/api\/members\/|\/members\/batch/.test(r.url())) mon.resp.push(r.status()); });
  const settle = async n => { const t = Date.now(); while (Date.now() - t < 15000 && mon.resp.length < n) await sleep(30); await sleep(100); };
  const open = async (pid, wide = false) => {
    await page.goto(`${UI}/projects/${pid}`, { waitUntil: 'networkidle', timeout: 60000 });
    await page.waitForSelector('.spreadsheet-body'); await page.waitForSelector('[data-editable-cell]'); await sleep(800);
    if (wide) { await page.getByRole('button', { name: /表を広げる/ }).click(); await sleep(400); }
  };

  // ── A. 始め方 6 通り × 値 × 打鍵の間隔。入力欄・保存本文・再取得の 3 つが手書きの値と一致すること ──
  if (run('A')) {
    const { pid, ids } = await mkProject('A', Array.from({ length: 8 }, (_, i) => girder(i)));
    await open(pid);
    let conflicts = 0, n = 0, bad = 0;
    const starts = {
      'クリック': async () => { await cellOf(page, ids.R003, 'width').click(); },
      '上から矢印': async () => { await cellOf(page, ids.R002, 'width').click(); await page.keyboard.press('ArrowDown'); },
      '左から Tab': async () => { await cellOf(page, ids.R003, 'name').click(); await page.keyboard.press('Tab'); },
      '上から Enter': async () => { await cellOf(page, ids.R002, 'width').click(); await page.keyboard.press('Enter'); },
      'F2': async () => { await cellOf(page, ids.R003, 'width').click(); await page.keyboard.press('F2'); },
      'ダブルクリック': async () => { await cellOf(page, ids.R003, 'width').dblclick(); },
    };
    const values = [['3.5', 3.5], ['12', 12], ['1.2', 1.2], ['0.6', 0.6], ['10.05', 10.05]];
    for (const [name, start] of Object.entries(starts)) {
      for (const delay of [0, 30, 150]) {
        for (const [text, expected] of values) {
          n++;
          for (let attempt = 0; attempt < 3; attempt++) {
            const before = mon.saves.length;
            await page.mouse.click(5, 5); // いったん表の外へ
            await sleep(60);
            await start(); await sleep(50);
            const a = await active(page);
            if (a.row !== ids.R003 || a.col !== COL.width) { bad++; console.log('NG 始まりの位置', name, a); break; }
            await page.keyboard.type(text, { delay });
            const shown = (await active(page)).value;
            await page.keyboard.press('Enter');
            await settle(before + 1);
            const saved = mon.saves.slice(before);
            const status = mon.resp[before];
            if (status === 409) { conflicts++; await sleep(1200); continue; } // 裏の更新と重なった時。計画 B-4 で再試行に直す
            const got = await memberOf(pid, ids.R003);
            const same = shown === text && saved.length === 1 && saved[0].id === ids.R003 && saved[0].body.changes?.width === expected && got.width === expected;
            // 値が前回と同じ時は保存しない（同じ文字列）。比較は値を毎回変えているので発生しない
            if (!same) { bad++; console.log('NG', name, delay, text, { shown, saved: saved.map(s => [s.id.slice(0, 6), s.body.changes?.width]), status, api: got.width }); }
            break;
          }
        }
      }
    }
    ok(bad === 0, `A 始め方 6 × 間隔 3 × 値 5 の ${n} 回で打った値がそのまま保存される`, { 裏と重なった409: conflicts });
    ok(conflicts === 0, 'A 裏の更新と重なっても 409 が出ない（B-3 では 90 回中 4 回）', conflicts);
  }

  // ── B. 保存の直後・再取得と重なる時も入力が消えない ──
  if (run('B')) {
    const { pid, ids } = await mkProject('B', Array.from({ length: 4 }, (_, i) => girder(i)));
    await open(pid);
    let before = mon.saves.length;
    await cellOf(page, ids.R000, 'depth').click();
    await page.keyboard.type('0.55', { delay: 20 });
    await page.keyboard.press('Enter');
    await settle(before + 1);
    await sleep(2300); // 2.5 秒の再取得に重ねる
    const a = await active(page);
    ok(a.row === ids.R001 && a.col === COL.depth && a.mode === 'select', 'B Enter で 1 つ下の同じ列へ移る', a);
    before = mon.saves.length;
    await page.keyboard.type('1.2345678', { delay: 120 });
    await page.keyboard.press('Enter');
    await settle(before + 1);
    const got = await memberOf(pid, ids.R001);
    ok(got.depth === 1.2345678, 'B 保存から 2.3 秒後に打ち始めても 1.2345678 がそのまま保存される', got.depth);
  }

  // ── C. 拒否の時は保存せず編集を続ける ──
  if (run('C')) {
    const { pid, ids } = await mkProject('C', [girder(0), girder(1)]);
    await open(pid);
    const before = mon.saves.length;
    await cellOf(page, ids.R000, 'height').click();
    for (const [col, text] of [['height', '600'], ['height', '1e3'], ['height', '1,000'], ['height', '-1'], ['pos_x', '9'.repeat(400)]]) {
      await cellOf(page, ids.R000, col).click(); await sleep(40);
      await page.keyboard.type(text, { delay: 0 });
      await page.keyboard.press('Enter'); await sleep(120);
      const a = await active(page);
      ok(a.mode === 'edit' && a.invalid === 'true' && a.row === ids.R000, `C ${col} の「${text.length > 20 ? text.slice(0, 5) + '…' : text}」は拒否して編集を続ける`, a.mode);
      await page.keyboard.press('Escape'); await sleep(40);
    }
    ok(mon.saves.length === before, 'C 拒否の間は保存要求 0 件', mon.saves.length - before);
    const got = await memberOf(pid, ids.R000);
    ok(got.height === 0.7 && got.pos_x === 0, 'C 保存値は変わらない', [got.height, got.pos_x]);
    const t = await toasts(page);
    ok(t.length > 0, 'C 理由の通知が出る', t.slice(0, 2));
  }

  // ── D. 全角と日本語入力の模擬 ──
  if (run('D')) {
    const { pid, ids } = await mkProject('D', Array.from({ length: 4 }, (_, i) => girder(i)));
    await open(pid);
    for (const [row, text] of [[ids.R000, '３．５'], [ids.R001, '３。５']]) {
      const before = mon.saves.length;
      await cellOf(page, row, 'width').click(); await sleep(40);
      await page.keyboard.insertText(text);
      await page.keyboard.press('Enter');
      await settle(before + 1);
      const got = await memberOf(pid, row);
      ok(got.width === 3.5, `D 全角の「${text}」は 3.5 として保存される`, got.width);
    }
    // CDP で変換を模擬する。Windows の実機の代わりにはならない
    const cdp = await ctx.newCDPSession(page);
    const before = mon.saves.length;
    await cellOf(page, ids.R002, 'width').click(); await sleep(60);
    await cdp.send('Input.imeSetComposition', { text: '３', selectionStart: 1, selectionEnd: 1 });
    await sleep(40);
    await cdp.send('Input.imeSetComposition', { text: '３．５', selectionStart: 3, selectionEnd: 3 });
    await sleep(40);
    let a = await active(page);
    ok(a.mode === 'edit' && a.value === '３．５', 'D 変換中は全選択を置き換えて入る', a.value);
    await cdp.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', windowsVirtualKeyCode: 229, key: 'Process', code: 'Enter' });
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', windowsVirtualKeyCode: 13, key: 'Enter', code: 'Enter' });
    await sleep(60);
    a = await active(page);
    ok(a.row === ids.R002 && a.mode === 'edit' && mon.saves.length === before, 'D 変換中の Enter では確定も移動もしない', a);
    await cdp.send('Input.insertText', { text: '３．５' });
    await sleep(40);
    await page.keyboard.press('Enter');
    await settle(before + 1);
    a = await active(page);
    const got = await memberOf(pid, ids.R002);
    ok(a.row === ids.R003 && got.width === 3.5, 'D 確定の後の Enter で保存して下へ移る', [a.row === ids.R003, got.width]);
  }

  // ── E. 全選択が崩れる操作（担当者の反証で残っていたもの。ここで直した） ──
  if (run('E')) {
    const { pid, ids } = await mkProject('E', Array.from({ length: 5 }, (_, i) => girder(i)));
    await open(pid);
    const run = async (id, col, keys, expected) => {
      const before = mon.saves.length;
      await cellOf(page, id, col).click(); await sleep(40);
      for (const k of keys) { if (k.length > 1) await page.keyboard.press(k); else await page.keyboard.type(k, { delay: 10 }); await sleep(20); }
      await page.keyboard.press('Enter');
      await settle(before + 1);
      const got = await memberOf(pid, id);
      ok(got[col] === expected, `E ${col} で ${keys.join(' ')} → ${expected}`, got[col]);
    };
    await run(ids.R000, 'width', ['6', 'Escape', '7'], 7);   // 同じ値 → Esc → 別の値（修正前は 67）
    await run(ids.R001, 'depth', ['End', '5'], 5);           // 修正前は 0.35
    await run(ids.R002, 'depth', ['Home', '5'], 5);          // 修正前は 50.3
    await run(ids.R003, 'width', ['6', '7'], 67);            // 同じ値に続けて打つとつながるのは正しい
    // 同じ値だけ打って Enter は保存しない
    const before = mon.saves.length;
    await cellOf(page, ids.R004, 'width').click(); await sleep(40);
    await page.keyboard.type('6'); await page.keyboard.press('Enter'); await sleep(300);
    ok(mon.saves.length === before, 'E 同じ値だけ打って Enter は保存しない', mon.saves.length - before);
  }

  // ── F. 右端の列がキー移動で隠れない（通常と表を広げる）。保存先も正しい ──
  if (run('F')) for (const wide of [false, true]) {
    const { pid, ids } = await mkProject(`F${wide}`, [girder(0), girder(1)]);
    await open(pid, wide);
    await cellOf(page, ids.R000, 'name').click(); await sleep(200);
    for (let i = 0; i < 6; i++) { await page.keyboard.press('Tab'); await sleep(50); }
    const box = await page.evaluate(() => {
      const i = document.activeElement.getBoundingClientRect(); const body = document.querySelector('.spreadsheet-body'); const b = body.getBoundingClientRect();
      return { tag: document.activeElement.tagName, left: i.left, right: i.right, bl: b.left, br: b.left + body.clientWidth };
    });
    ok(box.tag === 'INPUT' && box.left >= box.bl && box.right <= box.br, `F ${wide ? '表を広げる' : '通常'}: Tab で Z 列へ移っても入力欄の全体が見える`, box);
    await page.keyboard.press('Shift+Tab'); await sleep(60);
    const before = mon.saves.length;
    await page.keyboard.type('44.5', { delay: 20 });
    await page.keyboard.press('Enter');
    await settle(before + 1);
    const got = await memberOf(pid, ids.R000);
    ok(mon.saves[before]?.id === ids.R000 && got.pos_y === 44.5, `F ${wide ? '表を広げる' : '通常'}: その列へ打った値がその部材へ入る`, got.pos_y);
  }

  // ── G. 並べ替え・絞り込み・スクロールの後でも見ていた部材へ入る ──
  if (run('G')) {
    const specs = Array.from({ length: 60 }, (_, i) => girder(i, 'R', { width: 1 + i * 0.01 }));
    const { pid, ids } = await mkProject('G', specs);
    await open(pid, true);
    // 幅の降順の 2 回クリック
    const th = page.locator('.spreadsheet-th', { hasText: '幅' }).first();
    for (let i = 0; i < 3 && !(await th.innerText()).includes('🔽'); i++) { await th.click(); await sleep(200); }
    await sleep(200);
    const firstRow = await page.locator('[data-ss-row]').first().getAttribute('data-row-id');
    const firstName = Object.entries(ids).find(([, id]) => id === firstRow)?.[0];
    ok(firstName === 'R059', 'G 幅の降順で先頭は R059', firstName);
    let before = mon.saves.length;
    await cellOf(page, ids.R059, 'depth').click(); await page.keyboard.type('0.91', { delay: 20 }); await page.keyboard.press('Enter');
    await settle(before + 1);
    ok(mon.saves[before]?.id === ids.R059 && (await memberOf(pid, ids.R059)).depth === 0.91, 'G 降順の先頭へ打った値はその部材へ', mon.saves[before]?.id === ids.R059);
    // 末尾までスクロールしてから
    await page.locator('.spreadsheet-body').evaluate(el => { el.scrollTop = el.scrollHeight; }); await sleep(250);
    before = mon.saves.length;
    await cellOf(page, ids.R000, 'depth').click(); await page.keyboard.type('0.92', { delay: 20 }); await page.keyboard.press('Enter');
    await settle(before + 1);
    ok(mon.saves[before]?.id === ids.R000 && (await memberOf(pid, ids.R000)).depth === 0.92, 'G スクロール後の末尾の行へ打った値はその部材へ', mon.saves[before]?.id === ids.R000);
    // 編集中にホイールで動かしても残る
    await page.locator('.spreadsheet-body').evaluate(el => { el.scrollTop = 0; }); await sleep(200);
    before = mon.saves.length;
    await cellOf(page, ids.R059, 'depth').click(); await page.keyboard.type('0.9', { delay: 10 });
    const bb = await page.locator('.spreadsheet-body').boundingBox();
    await page.mouse.move(bb.x + 200, bb.y + 200); await page.mouse.wheel(0, 1500); await sleep(300);
    await page.keyboard.type('3', { delay: 10 });
    await page.keyboard.press('Enter');
    await settle(before + 1);
    ok(mon.saves[before]?.id === ids.R059 && (await memberOf(pid, ids.R059)).depth === 0.93, 'G 編集中にホイールで離れても入力は残り、その部材へ', (await memberOf(pid, ids.R059)).depth);
  }

  // ── H. 未選択の行のダブルクリック。表が動かず、狙った部材へ入る ──
  if (run('H')) for (const wide of [false, true]) {
    const { pid, ids } = await mkProject(`H${wide}`, Array.from({ length: 60 }, (_, i) => girder(i)));
    await open(pid, wide);
    const nameOf = id => Object.entries(ids).find(([, v]) => v === id)?.[0];
    let bad = 0, runs = 0;
    for (const interval of [80, 300, 500, 800]) {
      // 毎回 未選択へ戻して、表の中に中心が見えている行を選ぶ（端の行も含む）
      for (const pick of ['first', 'last']) {
        await page.keyboard.press('Escape');
        const clear = page.getByRole('button', { name: '選択を全て解除' });
        if (await clear.count()) await clear.click();
        await sleep(150);
        const visible = await page.evaluate(() => {
          const body = document.querySelector('.spreadsheet-body').getBoundingClientRect();
          return Array.from(document.querySelectorAll('[data-ss-row]')).filter(r => {
            const b = r.getBoundingClientRect(); const c = b.top + b.height / 2;
            return c > body.top && c < body.bottom && c < window.innerHeight;
          }).map(r => r.getAttribute('data-row-id'));
        });
        if (visible.length === 0) { bad++; console.log('NG 見えている行がない', { wide }); continue; }
        const rowId = pick === 'first' ? visible[0] : visible[visible.length - 1];
        const name = nameOf(rowId);
        const cell = cellOf(page, rowId, 'depth');
        const box = await cell.boundingBox();
        const bodyBefore = await page.locator('.spreadsheet-body').boundingBox();
        const x = box.x + 5, y = box.y + box.height / 2;
        await page.mouse.click(x, y); await sleep(interval);
        const bodyAfter = await page.locator('.spreadsheet-body').boundingBox();
        await page.mouse.click(x, y); await sleep(60);
        const a = await active(page);
        const before = mon.saves.length;
        runs++;
        const text = (0.3 + interval / 10000 + Number(name.slice(1)) / 100000 + (pick === 'first' ? 0 : 0.01)).toFixed(5);
        await page.keyboard.type(text, { delay: 5 });
        await page.keyboard.press('Enter');
        await settle(before + 1);
        const moved = bodyBefore.y !== bodyAfter.y || bodyBefore.height !== bodyAfter.height;
        const saved = mon.saves[before];
        const got = await memberOf(pid, rowId);
        if (moved || a.row !== rowId || saved?.id !== rowId || (mon.resp[before] === 200 && got.depth !== Number(text))) {
          bad++; console.log('NG', { wide, interval, name, moved, 焦点の行: a.row === rowId, 保存先: saved?.id === rowId, status: mon.resp[before], depth: got.depth, text });
        }
      }
    }
    ok(bad === 0, `H ${wide ? '表を広げる' : '通常'}: 未選択の行のダブルクリック ${runs} 回で表が動かず、別の部材へ入らない`);
  }

  // ── H2. 通常表示の表の本体の高さ（未選択と選択で同じ。縮めていない） ──
  if (run('H2')) {
    const { pid, ids } = await mkProject('H2', Array.from({ length: 10 }, (_, i) => girder(i)));
    await open(pid);
    const h0 = (await page.locator('.spreadsheet-body').boundingBox()).height;
    await cellOf(page, ids.R000, 'width').click(); await sleep(200);
    const h1 = (await page.locator('.spreadsheet-body').boundingBox()).height;
    console.log(`  通常表示の本体の高さ 未選択 ${h0} 選択 ${h1}`);
    ok(h0 === h1, 'H2 選択しても本体の高さが変わらない', [h0, h1]);
    ok(h0 >= (W === 1366 ? 60 : 140), 'H2 修正前の未選択時の高さより縮めていない', { 修正前: W === 1366 ? 61 : 141, 今: h0 });
  }

  // ── I. 面積の表示。未計算・変更前の値・ロック・未入力 ──
  if (run('I')) {
    const specs = [
      { type: 'COL', name: 'K1', width: 0.8, depth: 0.8, height: 3.5, pos_x: 0, pos_y: 0, pos_z: 1.75 },
      { type: 'COL', name: 'K2', width: 0.8, depth: 0.8, height: 3.5, pos_x: 30, pos_y: 0, pos_z: 1.75 },
      { type: 'COL', name: 'K3', width: 0.6, depth: 0.6, height: 3, pos_x: 60, pos_y: 0, pos_z: 1.75 },
    ];
    const { pid, fid, ids } = await mkProject('I', specs);
    // 寸法 null は今の API では保存できないので応答を書き換えて出す
    await page.route(new RegExp(`/api/floors/${fid}/members/?(\\?.*)?$`), async route => {
      if (route.request().method() !== 'GET') return route.continue();
      const res = await route.fetch(); const json = await res.json(); const arr = json.members ?? json;
      for (const m of arr) if (m.name === 'K3') { m.width = null; }
      await route.fulfill({ response: res, json });
    });
    await open(pid, true);
    const area = id => rowOf(page, id).locator('[data-area-tone]');
    const tone = async id => [await area(id).innerText(), await area(id).getAttribute('data-area-tone')];
    ok((await tone(ids.K1))[0] === '未計算', 'I 積算前の面積は「未計算」で 0 や - にしない', await tone(ids.K1));
    ok(await cellOf(page, ids.K3, 'width').innerText() === '未入力', 'I 寸法が無い部材は 0 と出さず「未入力」', await cellOf(page, ids.K3, 'width').innerText());
    const before0 = mon.saves.length;
    await cellOf(page, ids.K3, 'width').click(); await sleep(40); await page.keyboard.press('F2'); await page.keyboard.press('Enter'); await sleep(250);
    ok(mon.saves.length === before0, 'I 未入力のまま確定しても保存しない', mon.saves.length - before0);
    await page.keyboard.press('Escape');
    await page.mouse.click(5, 5); await sleep(100);
    await page.unroute(new RegExp(`/api/floors/${fid}/members/?(\\?.*)?$`));
    const recalc = async () => {
      const r = await api('POST', `/api/projects/${pid}/calculation/recalc`);
      if (r.s !== 202) throw new Error('積算 ' + r.s);
      const t0 = Date.now();
      for (;;) {
        const t = await api('GET', `/api/spatial-calc/tasks/${r.j.task_id}`);
        if (t.j.status === 'COMPLETED') return;
        if (t.j.status === 'FAILED' || Date.now() - t0 > 120000) throw new Error('task ' + t.j.status);
        await sleep(700);
      }
    };
    const reload = async () => {
      await page.reload({ waitUntil: 'networkidle' }); await page.waitForSelector('[data-area-tone]'); await sleep(800);
      const b = page.getByRole('button', { name: /表を広げる/ });
      if (await b.count()) { await b.click(); await sleep(300); }
    };
    await recalc(); await reload();
    // 手計算: 周長 3.2 × 高さ 3.5 = 11.20㎡。列定義に 2 桁で出る
    ok((await tone(ids.K1))[0] === '11.20' && (await tone(ids.K1))[1] === 'normal', 'I 積算後は手計算の 11.20', await tone(ids.K1));
    // ロック
    const k2 = await memberOf(pid, ids.K2);
    await api('PUT', `/api/members/${k2.id}`, { ...k2, is_locked: true, confirm_input: false });
    await reload();
    ok(await rowOf(page, ids.K2).locator('[data-editable-cell]').count() === 0, 'I ロック行に編集セルは無い', await rowOf(page, ids.K2).locator('[data-editable-cell]').count());
    // 寸法を変える→変更前の値
    let before = mon.saves.length;
    await cellOf(page, ids.K1, 'height').click(); await page.keyboard.type('4', { delay: 20 }); await page.keyboard.press('Enter');
    await settle(before + 1);
    let t = await tone(ids.K1);
    for (let i = 0; i < 30 && t[1] !== 'stale'; i++) { await sleep(200); t = await tone(ids.K1); }
    ok(t[0] === '11.20' && t[1] === 'stale', 'I 寸法を変えると「変更前の値」として薄く出す（数字は積算まで変わらない）', t);
    ok(await page.getByText('変更前の値').count() === 1, 'I 見出しに「変更前の値」が出る');
    const lockedTone = await tone(ids.K2);
    ok(lockedTone[1] === 'normal', 'I ロック行は要再計算でもそのまま', lockedTone);
    await sleep(3200);
    ok((await tone(ids.K1))[0] === '11.20', 'I 再取得の後も裏で数字が変わらない', await tone(ids.K1));
    await recalc(); await reload();
    // 手計算: 周長 3.2 × 高さ 4 = 12.80㎡
    ok((await tone(ids.K1))[0] === '12.80' && (await tone(ids.K1))[1] === 'normal', 'I 積算後は手計算の 12.80 で通常表示へ戻る', await tone(ids.K1));
    ok(await page.getByText('変更前の値').count() === 0, 'I 見出しの「変更前の値」が消える');
  }

  // ── J. 孤立した柱をセルから打って積算し、手計算と合わせる ──
  if (run('J')) {
    const { pid, ids } = await mkProject('J', [{ type: 'COL', name: 'P1', width: 0.6, depth: 0.6, height: 3, pos_x: 0, pos_y: 0, pos_z: 1.5 }]);
    await api('PUT', `/api/projects/${pid}`, { settings: { edge_face_policy: 'exclude' } });
    await open(pid);
    let before = mon.saves.length;
    await cellOf(page, ids.P1, 'width').click(); await page.keyboard.type('0.8', { delay: 20 }); await page.keyboard.press('Tab');
    await settle(before + 1); await sleep(1800);
    before = mon.saves.length;
    await page.keyboard.type('0.8', { delay: 20 }); await page.keyboard.press('Tab');
    await settle(before + 1); await sleep(1800);
    before = mon.saves.length;
    await page.keyboard.type('3.5', { delay: 20 }); await page.keyboard.press('Enter');
    await settle(before + 1);
    const got = await memberOf(pid, ids.P1);
    ok(got.width === 0.8 && got.depth === 0.8 && got.height === 3.5, 'J セルから打った 0.8 / 0.8 / 3.5 が完全一致', [got.width, got.depth, got.height]);
    const r = await api('POST', `/api/projects/${pid}/calculation/recalc`);
    const t0 = Date.now(); let st;
    do { await sleep(700); st = (await api('GET', `/api/spatial-calc/tasks/${r.j.task_id}`)).j.status; } while (!['COMPLETED', 'FAILED'].includes(st) && Date.now() - t0 < 120000);
    const after = await memberOf(pid, ids.P1);
    const area = after.formwork_area_sfcgal ?? after.formwork_area;
    // 手計算: 周長 3.2 × 3.5 = 11.20㎡ / 0.8 × 0.8 × 3.5 = 2.240m³
    ok(st === 'COMPLETED' && area === 11.2, 'J 積算の面積が手計算 11.20 と一致', area);
    ok(after.concrete_volume === undefined || after.concrete_volume === 2.24 || after.volume === 2.24, 'J 体積が手計算 2.240 と一致', after.concrete_volume ?? after.volume);
  }


  // ── 他の利用者（同じ組織の管理者）。API で直接保存する ──
  let otherCookie = null;
  const other = async (m, path, b) => {
    if (!otherCookie) {
      const r = await fetch(`${API}/api/auth/login`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Forwarded-For': XFF }, body: JSON.stringify({ email: 'admin-c@audit-c.example.com', password: PASSWORD }) });
      if (r.status !== 200) throw new Error('管理者のログイン ' + r.status);
      otherCookie = r.headers.getSetCookie().map(c => c.split(';')[0]);
    }
    const r = await fetch(API + path, { method: m, headers: { 'Content-Type': 'application/json', 'X-Forwarded-For': XFF, Cookie: otherCookie.join('; ') }, body: JSON.stringify(b) });
    let j = null; try { j = await r.json(); } catch { /* 本文なし */ }
    return { s: r.status, j };
  };
  const otherSets = (id, changes, expected) => other('PATCH', `/api/members/${id}`, { changes, expected });
  const dialog = () => page.getByRole('alertdialog').filter({ hasText: '見ていた値' });
  const dialogRow = async () => (await dialog().locator('tbody tr').first().locator('td').allInnerTexts()).map(t => t.trim());

  // ── K. ＋追加の部材（寸法なしで作成）へ 幅→奥→高 を待たずに Tab で入力 ──
  if (run('K')) {
    const { pid, ids } = await mkProject('K', [{ type: 'GIR', name: 'N1', pos_x: 40, pos_y: 0, pos_z: 2 }, girder(1)]);
    await open(pid);
    ok(await cellOf(page, ids.N1, 'width').innerText() === '未入力', 'K 寸法なしの部材は「未入力」', await cellOf(page, ids.N1, 'width').innerText());
    const before = mon.saves.length, r0 = mon.resp.length;
    await cellOf(page, ids.N1, 'width').click();
    await page.keyboard.type('6', { delay: 15 }); await page.keyboard.press('Tab');
    await page.keyboard.type('0.3', { delay: 15 }); await page.keyboard.press('Tab');
    await page.keyboard.type('0.7', { delay: 15 }); await page.keyboard.press('Enter');
    const t0 = Date.now();
    let got;
    for (;;) { got = await memberOf(pid, ids.N1); if ((got.width === 6 && got.depth === 0.3 && got.height === 0.7) || Date.now() - t0 > 15000) break; await sleep(150); }
    await sleep(300);
    const statuses = mon.resp.slice(r0);
    ok(got.width === 6 && got.depth === 0.3 && got.height === 0.7, 'K 3 つの寸法が打った値のとおり保存される', [got.width, got.depth, got.height]);
    ok(statuses.length > 0 && statuses.every(x => x === 200), 'K 全要求 200（修正前は 422）', statuses);
    // 手計算: 中心 x=40、y=0、幅 6、奥 0.3 なら x 37〜43、y -0.15〜0.15
    const nums = String(got.geometry).match(/-?\d+(\.\d+)?/g)?.map(Number) ?? [];
    const xs = nums.filter((_, i) => i % 2 === 0), ys = nums.filter((_, i) => i % 2 === 1);
    ok(Math.min(...xs) === 37 && Math.max(...xs) === 43 && Math.abs(Math.min(...ys) + 0.15) < 1e-9 && Math.abs(Math.max(...ys) - 0.15) < 1e-9, 'K 輪郭が手計算と一致（x 37〜43、y ±0.15）', got.geometry);
    ok(mon.saves.length - before <= 3, 'K 要求は 3 件以下（部材ごとに順番に送る）', mon.saves.length - before);
  }

  // ── L. 2 人での編集 ──
  if (run('L')) {
    const { pid, ids } = await mkProject('L', [girder(0), girder(1), girder(2), girder(3), girder(4), girder(5)]);
    await open(pid);
    // L1 別の項目: 両方残る
    let r = await otherSets(ids.R000, { depth: 0.8 }, { depth: 0.3 });
    let before = mon.saves.length;
    await cellOf(page, ids.R000, 'height').click(); await page.keyboard.type('0.9', { delay: 15 }); await page.keyboard.press('Enter');
    await settle(mon.resp.length + 1);
    await sleep(300);
    let got = await memberOf(pid, ids.R000);
    ok(r.s === 200 && got.depth === 0.8 && got.height === 0.9 && await dialog().count() === 0, 'L1 別の項目は確認画面なしで両方残る', [got.depth, got.height]);
    ok(JSON.stringify(mon.saves[before]?.body?.changes) === '{"height":0.9}', 'L1 送るのは変えた項目だけ', mon.saves[before]?.body);

    // L2 同じ項目: 確認画面で 3 つの値を見て「保存しない」
    r = await otherSets(ids.R001, { width: 4 }, { width: 6 });
    await cellOf(page, ids.R001, 'width').click(); await page.keyboard.type('5', { delay: 15 }); await page.keyboard.press('Enter');
    await dialog().waitFor({ timeout: 8000 });
    let row = await dialogRow();
    ok(row.some(t => t.startsWith('6')) && row.some(t => t.startsWith('4')) && row.some(t => t.startsWith('5')), 'L2 確認画面に 見ていた 6・現在 4・入力 5', row);
    got = await memberOf(pid, ids.R001);
    ok(got.width === 4, 'L2 確認画面の間は他の人の値のまま', got.width);
    await page.getByRole('button', { name: /保存しない/ }).click(); await sleep(400);
    got = await memberOf(pid, ids.R001);
    ok(got.width === 4 && await cellOf(page, ids.R001, 'width').innerText() === '4', 'L2 保存しないを選ぶと 4 のまま、表示も 4', [got.width, await cellOf(page, ids.R001, 'width').innerText()]);

    // L3 同じ項目: 上書きを選ぶ
    r = await otherSets(ids.R002, { width: 4 }, { width: 6 });
    await cellOf(page, ids.R002, 'width').click(); await page.keyboard.type('5', { delay: 15 }); await page.keyboard.press('Enter');
    await dialog().waitFor({ timeout: 8000 });
    await page.getByRole('button', { name: /自分の入力で上書き/ }).click(); await sleep(800);
    got = await memberOf(pid, ids.R002);
    ok(got.width === 5 && await cellOf(page, ids.R002, 'width').innerText() === '5', 'L3 上書きを選ぶと 5、表示も 5', [got.width]);

    // L4 打っている間に他の人の値が届く（主担当が直した窓）。表のセル。高さの保存から 2.5 秒後の取り直しで届く
    await cellOf(page, ids.R003, 'height').click(); await page.keyboard.type('0.81', { delay: 10 }); await page.keyboard.press('Enter');
    await sleep(300);
    await cellOf(page, ids.R003, 'width').click(); await page.keyboard.type('5', { delay: 10 });
    r = await otherSets(ids.R003, { width: 4 }, { width: 6 });
    await sleep(3200);
    before = mon.saves.length;
    await page.keyboard.press('Enter'); await sleep(400);
    got = await memberOf(pid, ids.R003);
    const a = await active(page);
    if (a.mode === 'edit') {
      ok(got.width === 4 && mon.saves.length === before, 'L4 打っている間に届いた値を確認なしで上書きしない（表のセル）', [got.width, mon.saves.length - before]);
      const msg = await toasts(page);
      ok(msg.some(t => t.includes('今の値 4')), 'L4 今の値を伝える', msg.slice(-2));
      await page.keyboard.press('Enter');
      await settle(mon.resp.length + 1); await sleep(400);
      got = await memberOf(pid, ids.R003);
      ok(got.width === 5, 'L4 もう一度確定すると、今の値を見た上での変更として保存する', got.width);
    } else {
      // 取り直しが届かなかった時は、見ていた値 6 のまま送られて確認画面で止まる。どちらでも上書きしない
      ok(await dialog().count() === 1 && got.width === 4, 'L4 届く前に送った時は確認画面で止まる', [got.width]);
      await page.getByRole('button', { name: /保存しない/ }).click();
    }

    // L5 同じ窓のプロパティ欄
    await page.mouse.click(5, 5); await sleep(200);
    await cellOf(page, ids.R004, 'height').click(); await page.keyboard.type('0.82', { delay: 10 }); await page.keyboard.press('Enter');
    await sleep(300);
    await cellOf(page, ids.R004, 'name').click(); await sleep(300);
    const panel = page.getByRole('complementary');
    const pw = panel.getByLabel(/^幅/).last(); // 左の編集欄も aside なので、プロパティ欄（画面の右）の欄を指す
    await pw.click(); await pw.fill('5');
    r = await otherSets(ids.R004, { width: 4 }, { width: 6 });
    await sleep(3200);
    before = mon.saves.length;
    await pw.press('Enter'); await sleep(400);
    got = await memberOf(pid, ids.R004);
    const dlg5 = await dialog().count();
    ok(got.width === 4 || dlg5 === 1, 'L5 打っている間に届いた値を確認なしで上書きしない（プロパティ欄）', { 保存値: got.width, 確認画面: dlg5, 要求: mon.saves.length - before });
    if (dlg5) await page.getByRole('button', { name: /保存しない/ }).click();
    await pw.press('Escape').catch(() => {});
    await page.mouse.click(5, 5); await sleep(200);

    // L6 左の編集欄
    const clear = page.getByRole('button', { name: '選択を全て解除' });
    if (await clear.count()) await clear.click();
    await cellOf(page, ids.R005, 'name').click(); await sleep(300);
    const lw = page.locator('#member-width');
    if (await lw.count()) {
      await lw.fill('5');
      r = await otherSets(ids.R005, { width: 4 }, { width: 6 });
      await page.getByRole('button', { name: '部材情報を更新する' }).click();
      await dialog().waitFor({ timeout: 8000 }).catch(() => {});
      got = await memberOf(pid, ids.R005);
      ok(await dialog().count() === 1 && got.width === 4, 'L6 左の編集欄も確認画面で止まり、他の人の値のまま', [await dialog().count(), got.width]);
      if (await dialog().count()) await page.getByRole('button', { name: /保存しない/ }).click();
    } else console.log('  L6 左の編集欄が画面に無いので省略');
  }

  // ── M. 取り消し ──
  if (run('M')) {
    const { pid, ids } = await mkProject('M', Array.from({ length: 6 }, (_, i) => girder(i)));
    await open(pid);
    let before = mon.saves.length;
    await cellOf(page, ids.R000, 'width').click(); await page.keyboard.type('7', { delay: 15 }); await page.keyboard.press('Enter');
    await settle(mon.resp.length + 1); await sleep(300);
    ok((await memberOf(pid, ids.R000)).width === 7, 'M 編集を保存', 7);
    await page.keyboard.press('Control+z'); await sleep(900);
    ok((await memberOf(pid, ids.R000)).width === 6, 'M Ctrl+Z がサーバーへ反映される', (await memberOf(pid, ids.R000)).width);
    await page.keyboard.press('Control+y'); await sleep(900);
    ok((await memberOf(pid, ids.R000)).width === 7, 'M Ctrl+Y もサーバーへ反映される', (await memberOf(pid, ids.R000)).width);
    await page.keyboard.press('Control+z'); await sleep(900);

    // 貼り付け 5 行は 1 要求で、Ctrl+Z 1 回で全部戻る
    await cellOf(page, ids.R001, 'depth').click(); await sleep(200);
    before = mon.saves.length;
    await page.evaluate(t => {
      const dt = new DataTransfer(); dt.setData('text/plain', t);
      document.activeElement.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
    }, ['0.41', '0.42', '0.43', '0.44', '0.45'].join('\n'));
    await settle(mon.resp.length + 1); await sleep(600);
    let list = await members(pid);
    const depthOf = n => list.find(m => m.id === ids[n]).depth;
    ok(mon.saves.length - before === 1 && mon.saves[before].id === 'batch', 'M 貼り付け 5 行は 1 要求', mon.saves.length - before);
    ok(['R001', 'R002', 'R003', 'R004', 'R005'].every((n, i) => Math.abs(depthOf(n) - (0.41 + i / 100)) < 1e-9), 'M 貼り付けの値が入る', ['R001', 'R002', 'R003', 'R004', 'R005'].map(depthOf));
    await page.keyboard.press('Control+z'); await sleep(1200);
    list = await members(pid);
    ok(['R001', 'R002', 'R003', 'R004', 'R005'].every(n => depthOf(n) === 0.3), 'M 貼り付けが Ctrl+Z 1 回で全部戻る', ['R001', 'R002', 'R003', 'R004', 'R005'].map(depthOf));
    await page.reload({ waitUntil: 'networkidle' }); await page.waitForSelector('[data-editable-cell]'); await sleep(600);
    ok(await cellOf(page, ids.R001, 'depth').innerText() === '0.3', 'M 再読込しても戻っている', await cellOf(page, ids.R001, 'depth').innerText());

    // 編集中の Ctrl+Z は入力欄の取り消しだけ
    before = mon.saves.length;
    await cellOf(page, ids.R002, 'width').click(); await page.keyboard.type('9', { delay: 15 });
    await page.keyboard.press('Control+z'); await sleep(400);
    ok(mon.saves.length === before, 'M 編集中の Ctrl+Z は保存要求 0 件', mon.saves.length - before);
    await page.keyboard.press('Escape');

    // 他の人が変えた後の取り消しは黙って戻さない
    await cellOf(page, ids.R003, 'width').click(); await page.keyboard.type('8', { delay: 15 }); await page.keyboard.press('Enter');
    await settle(mon.resp.length + 1); await sleep(300);
    await otherSets(ids.R003, { width: 4 }, { width: 8 });
    await page.keyboard.press('Control+z'); await sleep(900);
    const w = (await memberOf(pid, ids.R003)).width;
    ok(w === 4, 'M 他の人が変えた後の取り消しは他の人の値を戻さない', w);
    if (await dialog().count()) await page.getByRole('button', { name: /保存しない|閉じる/ }).first().click();
  }

  // ── N. プロパティ欄は確定した時だけ保存する ──
  if (run('N')) {
    const { pid, ids } = await mkProject('N', [girder(0), girder(1)]);
    await open(pid);
    await cellOf(page, ids.R000, 'name').click(); await sleep(300);
    const panel = page.getByRole('complementary');
    const pw = panel.getByLabel(/^幅/).last(); // 左の編集欄も aside なので、プロパティ欄（画面の右）の欄を指す
    const before = mon.saves.length;
    await pw.click(); await pw.fill('');
    await page.keyboard.type('5.5', { delay: 40 });
    await sleep(300);
    ok(mon.saves.length === before, 'N 打っている間は保存要求 0 件', mon.saves.length - before);
    await pw.press('Escape'); await sleep(200);
    ok(await pw.inputValue() === '6' && mon.saves.length === before, 'N Esc で破棄', await pw.inputValue());
    await pw.click(); await pw.fill('5.5'); await pw.press('Enter');
    await settle(mon.resp.length + 1); await sleep(300);
    ok(mon.saves.length === before + 1 && (await memberOf(pid, ids.R000)).width === 5.5, 'N Enter で 1 回だけ保存', mon.saves.length - before);
  }

  // ── O. 一括は全部か無か ──
  if (run('O')) {
    const specs = [0, 1, 2].map(i => girder(i, 'GG', { name: 'GG', pos_x: i * 20 }));
    const p = (await api('POST', '/api/projects', { name: `主担当 B-4 ${W} O` })).j; const fid = p.floors[0].id; const list = [];
    for (const s of specs) list.push((await api('POST', `/api/floors/${fid}/members`, s)).j.id);
    const pid = p.id;
    await open(pid);
    await page.getByLabel('名前でグループ化').check(); await sleep(400);
    await page.locator('[data-ss-row]').first().locator('[data-editable-cell]').nth(COL.width).click();
    let before = mon.saves.length;
    await page.keyboard.type('5', { delay: 15 }); await page.keyboard.press('Enter');
    await settle(mon.resp.length + 1); await sleep(400);
    let got = await members(pid);
    ok(mon.saves.length - before === 1 && got.every(m => m.width === 5), 'O グループ編集 3 本は 1 要求で全部保存', got.map(m => m.width));
    // 1 本だけ他の人が変えていると全部止まる
    await otherSets(list[1], { width: 4 }, { width: 5 });
    await page.locator('[data-ss-row]').first().locator('[data-editable-cell]').nth(COL.width).click();
    await page.keyboard.type('7', { delay: 15 }); await page.keyboard.press('Enter');
    await dialog().waitFor({ timeout: 8000 }).catch(() => {});
    got = await members(pid);
    const widths = got.map(m => m.width).sort();
    ok(await dialog().count() === 1 && JSON.stringify(widths) === '[4,5,5]', 'O 1 本でも重なると全部止まり確認画面が出る', widths);
    if (await dialog().count()) await page.getByRole('button', { name: /保存しない/ }).click();
    await page.getByLabel('名前でグループ化').uncheck(); await sleep(300);
  }

  ok(mon.errors.length === 0, 'page error 0', mon.errors);
  ok(mon.others.filter(x => !/\/auth\//.test(x)).length === 0, '部材の保存以外の書込 0', mon.others);
  ok(mon.put.length === 0, '画面から部材への PUT 0 件', mon.put.length);
  ok(mon.external.length === 0, '外部への要求 0（Google フォントの読込を除く）', mon.external.slice(0, 3));
  console.log(`=== ${W}×${H}: 合格 ${pass} 不合格 ${fails.length}`);
  if (fails.length) console.log(fails);
  await browser.close();
  process.exit(fails.length ? 1 : 0);
})().catch(e => { console.error('FAILED', e.stack?.slice(0, 900)); console.log(fails); process.exit(2); });
