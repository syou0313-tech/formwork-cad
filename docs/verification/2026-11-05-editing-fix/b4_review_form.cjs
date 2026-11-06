// B-4 指摘の修正の実画面確認（隔離環境 3821/8821、組織 g）。入力確認フォームと左の編集欄
const L = require('./b4_review_lib.cjs');
const { sleep, ok, mk, gir, getM, patchApi, api, newPage, open, cell, toasts, quiet, clearMon, finish, dialog, pf, launch, done } = L;
const W = +(process.argv[2] || 1366);
const COL = { type: 'COL', name: 'C1', width: 0.6, depth: 0.6, height: 3, pos_x: 0, pos_y: 0, pos_z: 1.5 };
const sel = async (page, id) => { await cell(page, id, 'name').click(); await sleep(300); await page.keyboard.press('Escape'); await sleep(200); };
const openForm = async (page) => { await pf(page).getByRole('button', { name: /原図と照合/ }).click(); await page.getByLabel('採用根拠').waitFor(); await sleep(300); return page.getByRole('region', { name: '採用入力と原図確認' }); };
const fillReview = async form => { await form.getByLabel('採用寸法の基準').selectOption('design'); await form.getByLabel('標高の基準').selectOption('center'); await form.getByLabel('階基準からの標高 (m)').fill('1.5'); await form.getByLabel('採用根拠').fill('1 頁'); };
const check = async form => { await form.getByLabel('寸法・採用基準・対象範囲を原図または追加資料と照合した').check(); await form.getByLabel('位置・偏心・天端／下端／中心を照合した').check(); };
const confirmBtn = form => form.getByRole('button', { name: '照合して確認済みにする' });
const saveBtn = form => form.getByRole('button', { name: '入力を保存' });
const closeDlg = async page => { await dialog(page).getByRole('button', { name: /閉じる|保存しない/ }).click(); await sleep(400); };
const depthOf = form => form.getByLabel('奥行（Y寸法） (m)').inputValue();
const widthOf = form => form.getByLabel('幅（X寸法） (m)').inputValue();
const statusText = form => form.getByRole('status').allInnerTexts().then(a => a.join(' / '));

(async () => {
  const b = await launch();
  { // 経路 1: 他の人が奥行を変更 → 確認は 409 で止まる → 閉じる → フォームが 0.8 に直り、もう一度押しても古い値では確認済みにならない
    const P = await mk(`rf1 ${W}`, [COL]); const [a] = P.ids; const { page, mon, ctx } = await newPage(b, W); await open(page, P.pid);
    await sel(page, a); const form = await openForm(page); await fillReview(form);
    await patchApi(a, { depth: 0.8 }, { depth: 0.6 }, 'admin'); await check(form); clearMon(mon);
    await confirmBtn(form).click(); await quiet(page); await sleep(500);
    let g = await getM(a); ok(!g.input_status.is_confirmed && mon.resp.at(-1) === 409 && await dialog(page).count() === 1, '経路1 1 回目: 409 で止まり確認画面', [g.input_status.is_confirmed, mon.resp]);
    await page.screenshot({ path: `${process.env.SHOT_DIR || require("os").tmpdir()}/path1-dialog-${W}.png` });
    await closeDlg(page);
    ok(await depthOf(form) === '0.8', '経路1 閉じた後: フォームの奥行が保存値 0.8 に直る', await depthOf(form));
    const unchecked = !(await form.getByLabel('寸法・採用基準・対象範囲を原図または追加資料と照合した').isChecked()) && !(await form.getByLabel('位置・偏心・天端／下端／中心を照合した').isChecked());
    ok(unchecked, '経路1 閉じた後: 照合のチェックが外れている');
    const t1 = await statusText(form); ok(/他の変更を反映しました（奥行/.test(t1), '経路1 閉じた後: 「他の変更を反映した」と伝える', t1);
    await sleep(300); const inView = await form.getByText(/他の変更を反映しました/).evaluate(el => { const r = el.getBoundingClientRect(); const box = el.closest('.overflow-y-auto, .overflow-auto')?.getBoundingClientRect() ?? { top: 0, bottom: innerHeight }; return r.top >= box.top - 1 && r.bottom <= Math.min(box.bottom, innerHeight) + 1; }); ok(inView, '経路1 案内がスクロールしなくても見える位置にある', inView);
    await page.screenshot({ path: `${process.env.SHOT_DIR || require("os").tmpdir()}/path1-after-${W}.png` });
    clearMon(mon); await confirmBtn(form).click(); await sleep(400);
    g = await getM(a); ok(mon.saves.length === 0 && !g.input_status.is_confirmed, '経路1 2 回目（チェックなしのまま押す）: 要求なしで確認済みにならない', [mon.saves.length, g.input_status.is_confirmed]);
    await check(form); clearMon(mon); await confirmBtn(form).click(); await quiet(page); await sleep(500);
    g = await getM(a); ok(g.input_status.is_confirmed && g.depth === 0.8 && await depthOf(form) === '0.8' && mon.resp.at(-1) === 200, '経路1 見直して確認: フォームと保存値が 0.8 で揃って確認済み', [g.input_status.is_confirmed, g.depth, await depthOf(form), mon.resp]);
    const sent = mon.saves.at(-1).body; ok(!('depth' in sent.changes) && sent.confirm_input === true, '経路1 確認の本文に奥行を入れない', sent.changes);
    finish(mon, '経路1'); await ctx.close();
  }
  { // 経路 2: 1 人の操作。モーダルで Ctrl+Z しても裏の保存値が動かない
    const P = await mk(`rf2 ${W}`, [COL]); const [a] = P.ids; const { page, mon, ctx } = await newPage(b, W); await open(page, P.pid);
    await cell(page, a, 'width').click(); await page.keyboard.type('0.7', { delay: 10 }); await page.keyboard.press('Enter'); await quiet(page);
    await page.keyboard.press('Escape'); await sleep(200);
    const form = await openForm(page); ok(await widthOf(form) === '0.7', '経路2 開いた時のフォームは 0.7', await widthOf(form));
    await fillReview(form); await check(form);
    await form.getByLabel('位置・偏心・天端／下端／中心を照合した').focus();
    clearMon(mon); await page.keyboard.press('Control+z'); await sleep(400); await quiet(page); await sleep(300);
    let g = await getM(a); ok(mon.saves.length === 0 && g.width === 0.7, '経路2 モーダルで Ctrl+Z: 要求なし、保存値 0.7 のまま', [mon.saves.length, g.width]);
    await page.keyboard.press('Control+y'); await sleep(300); ok(mon.saves.length === 0, '経路2 モーダルで Ctrl+Y: 要求なし', mon.saves.length);
    clearMon(mon); await confirmBtn(form).click(); await quiet(page); await sleep(500);
    g = await getM(a); ok(g.input_status.is_confirmed && g.width === 0.7 && await widthOf(form) === '0.7', '経路2 確認: フォームと保存値が 0.7 で確認済み', [g.input_status.is_confirmed, g.width, await widthOf(form), mon.resp]);
    // モーダルを閉じれば取り消しは効く
    await page.getByRole('dialog', { name: '図面と照合' }).getByRole('button', { name: /閉じる|✕|×/ }).first().click().catch(async () => { await page.keyboard.press('Escape'); });
    await sleep(400); await page.evaluate(() => document.activeElement?.blur?.());
    clearMon(mon); await page.keyboard.press('Control+z'); await sleep(400); await quiet(page); await sleep(300);
    g = await getM(a); ok(mon.saves.length >= 1, '経路2 閉じた後の Ctrl+Z は効く', [mon.saves.length, g.width, g.input_status.is_confirmed, await toasts(page)]);
    finish(mon, '経路2'); await ctx.close();
  }
  { // 経路 3 の a: 古いフォームで保存を押す（他の人の値はまだ画面に届いていない）→ 指紋で止まる。上書きされない
    const P = await mk(`rf3a ${W}`, [COL]); const [a] = P.ids; const { page, mon, ctx } = await newPage(b, W); await open(page, P.pid);
    await sel(page, a); const form = await openForm(page);
    await patchApi(a, { depth: 0.8 }, { depth: 0.6 }, 'admin');
    await form.getByLabel('採用根拠').fill('1 頁'); clearMon(mon); await saveBtn(form).click(); await quiet(page); await sleep(500);
    let g = await getM(a); ok(mon.resp.at(-1) === 409 && await dialog(page).count() === 1 && g.depth === 0.8 && !g.properties?.input_review, '経路3a 他の人の変更が画面に届く前の保存は 409 で確認画面', [mon.resp, g.depth]);
    await closeDlg(page);
    ok(await depthOf(form) === '0.8', '経路3a 閉じるとフォームは 0.8', await depthOf(form));
    ok(await form.getByLabel('採用根拠').inputValue() === '1 頁', '経路3a 打っていた根拠は残る');
    // 0.8 を見た上で打てば、本人の判断の上書き
    await form.getByLabel('奥行（Y寸法） (m)').fill('0.65'); clearMon(mon); await saveBtn(form).click(); await quiet(page); await sleep(500);
    g = await getM(a); const body = mon.saves.at(-1).body; ok(g.depth === 0.65 && body.expected.depth === 0.8 && mon.resp.at(-1) === 200, '経路3a 0.8 を見た上で 0.65: 見ていた値 0.8 で保存', [g.depth, body.expected, mon.resp]);
    finish(mon, '経路3a'); await ctx.close();
  }
  { // 経路 3 の b: 0.6 → 0.65 と打っている間に他の人が 0.8 → 確認なしで上書きしない
    const P = await mk(`rf3b ${W}`, [COL]); const [a] = P.ids; const { page, mon, ctx } = await newPage(b, W); await open(page, P.pid);
    await sel(page, a); const form = await openForm(page);
    await form.getByLabel('奥行（Y寸法） (m)').fill('0.65');
    await patchApi(a, { depth: 0.8 }, { depth: 0.6 }, 'admin');
    clearMon(mon); await saveBtn(form).click(); await quiet(page); await sleep(500);
    let g = await getM(a); let rows = await dialog(page).locator('[data-conflict-row]').count();
    ok(g.depth === 0.8 && await dialog(page).count() === 1 && rows >= 1, '経路3b 1 回目: 上書きせず確認画面', [g.depth, rows, mon.saves.at(-1).body.expected]);
    await page.screenshot({ path: `${process.env.SHOT_DIR || require("os").tmpdir()}/path3b-dialog-${W}.png` });
    await closeDlg(page);
    ok(await depthOf(form) === '0.65', '経路3b 保存しないを選んでも入力 0.65 は残る', await depthOf(form));
    const t = await statusText(form); ok(/保存値も変わっています/.test(t), '経路3b 保存値も変わったと伝える', t);
    clearMon(mon); await saveBtn(form).click(); await quiet(page); await sleep(500);
    g = await getM(a); rows = await dialog(page).locator('[data-conflict-row]').count();
    ok(g.depth === 0.8 && await dialog(page).count() === 1 && mon.saves.at(-1).body.expected.depth === 0.6, '経路3b もう一度押しても確認なしで上書きしない', [g.depth, mon.saves.at(-1).body.expected, mon.resp]);
    await dialog(page).getByRole('button', { name: '自分の入力で上書きして保存' }).click(); await sleep(400); await quiet(page); await sleep(500);
    g = await getM(a); ok(g.depth === 0.65, '経路3b 上書きを選んだ時だけ 0.65 になる', g.depth);
    ok(await depthOf(form) === '0.65', '経路3b 上書き後のフォームも 0.65', await depthOf(form));
    await fillReview(form); await check(form); clearMon(mon); await confirmBtn(form).click(); await quiet(page); await sleep(500);
    g = await getM(a); ok(g.input_status.is_confirmed && g.depth === 0.65, '経路3b 上書き後に確認できる', [g.input_status.is_confirmed, g.depth, mon.resp]);
    finish(mon, '経路3b'); await ctx.close();
  }
  { // 経路 3 の c: 打ち直して見ていた値に戻しても古い表示のまま確認済みにしない
    const P = await mk(`rf3c ${W}`, [COL]); const [a] = P.ids; const { page, mon, ctx } = await newPage(b, W); await open(page, P.pid);
    await sel(page, a); const form = await openForm(page); await fillReview(form);
    await form.getByLabel('奥行（Y寸法） (m)').fill('0.65');
    await patchApi(a, { depth: 0.8 }, { depth: 0.6 }, 'admin');
    await saveBtn(form).click(); await quiet(page); await sleep(500); await closeDlg(page);
    await form.getByLabel('奥行（Y寸法） (m)').fill('0.6'); await check(form);
    clearMon(mon); await confirmBtn(form).click(); await quiet(page); await sleep(500);
    const g = await getM(a); ok(!g.input_status.is_confirmed && g.depth === 0.8 && await dialog(page).count() === 1 && mon.resp.at(-1) === 409, '経路3c 見ていた 0.6 へ打ち直して確認: 止まる', [g.input_status.is_confirmed, g.depth, mon.resp, mon.saves.at(-1).body.changes]);
    await closeDlg(page); finish(mon, '経路3c'); await ctx.close();
  }
  { // 通常の 1 人の流れ: 他の変更の案内が出ない、保存→確認
    const P = await mk(`rfn ${W}`, [COL]); const [a] = P.ids; const { page, mon, ctx } = await newPage(b, W); await open(page, P.pid);
    await sel(page, a); const form = await openForm(page); await fillReview(form); await check(form);
    await form.getByLabel('幅（X寸法） (m)').fill('.7'); await check(form);
    clearMon(mon); await saveBtn(form).click(); await quiet(page); await sleep(4000); // 形状更新の取り直し（2.5 秒）を待つ
    let t = await statusText(form); ok(/入力を保存しました/.test(t) && !/他の変更/.test(t), '通常: 自分の保存で他の変更と言わない', t);
    ok(await form.getByLabel('位置・偏心・天端／下端／中心を照合した').isChecked() && await form.getByLabel('寸法・採用基準・対象範囲を原図または追加資料と照合した').isChecked(), '通常: 自分の保存でチェックが外れない');
    const g0 = await getM(a); console.log('  保存後の本文', JSON.stringify(mon.saves.at(-1).body.expected), '保存値', g0.width, g0.pos_z);
    ok(g0.width === 0.7 && mon.saves.length === 1 && mon.resp[0] === 200, '通常: 1 要求 200 で保存', [g0.width, mon.saves.length, mon.resp]);
    clearMon(mon); await confirmBtn(form).click(); await quiet(page); await sleep(500);
    const g = await getM(a); ok(g.input_status.is_confirmed && mon.resp[0] === 200 && mon.saves.length === 1, '通常: 続けて確認できる', [g.input_status.is_confirmed, mon.resp]);
    // 確認後に通常の根拠の更新
    finish(mon, '通常'); await ctx.close();
  }
  { // 左の編集欄: ＋追加と同じ寸法なしの部材
    const P = await mk(`rfe ${W}`, [{ type: 'COL', name: 'M1', pos_x: 2, pos_y: 3, pos_z: 0 }]); const [a] = P.ids; const { page, mon, ctx } = await newPage(b, W); await open(page, P.pid);
    const g0 = await getM(a); console.log('  作成時 寸法', g0.width, g0.depth, g0.height, '不足', g0.input_status.missing_fields);
    await sel(page, a); const w = page.locator('#member-width'), d = page.locator('#member-depth'), h = page.locator('#member-height'); await w.waitFor();
    const vals = [await w.inputValue(), await d.inputValue(), await h.inputValue()];
    ok(vals.every(v => v === ''), '左の欄: 未入力の寸法は空欄', vals);
    ok(await w.getAttribute('placeholder') === '未入力', '左の欄: placeholder は未入力');
    await page.screenshot({ path: `${process.env.SHOT_DIR || require("os").tmpdir()}/editor-missing-${W}.png` });
    await page.getByRole('button', { name: '◀ 左' }).click();
    const apply = page.getByRole('button', { name: '部材情報を更新する' });
    await d.click(); await page.keyboard.type('0.7', { delay: 20 }); await sleep(100);
    ok(await d.inputValue() === '0.7', '左の欄: 1 文字ずつ打てる', await d.inputValue());
    clearMon(mon); await apply.click(); await quiet(page); await sleep(500);
    const body = mon.saves.at(-1)?.body; ok(body && JSON.stringify(body.changes) === JSON.stringify({ depth: 0.7 }), '左の欄: 打った奥行だけ送る。幅・高さの 0 を送らない', body?.changes);
    const g = await getM(a); ok(g.depth === 0.7 && g.pos_x === 2 && g.pos_y === 3 && g.input_status.missing_fields.includes('width'), '左の欄: 保存値は奥行だけ変わり、幅は未入力のまま', [g.depth, g.pos_x, g.pos_y, g.input_status.missing_fields]);
    ok(await w.inputValue() === '' && await d.inputValue() === '0.7', '左の欄: 保存後も幅は空欄、奥行 0.7', [await w.inputValue(), await d.inputValue()]);
    // 値のある部材の基準点
    finish(mon, '左の欄'); await ctx.close();
  }
  { // 左の編集欄: 値のある部材の基準点、空欄は変更しない
    const P = await mk(`rfe2 ${W}`, [gir(0)]); const [a] = P.ids; const { page, mon, ctx } = await newPage(b, W); await open(page, P.pid);
    await sel(page, a); const w = page.locator('#member-width'); await w.waitFor(); ok(await w.inputValue() === '6', '左の欄: 値はそのまま', await w.inputValue());
    await page.getByRole('button', { name: '◀ 左' }).click(); await w.fill('5');
    const apply = page.getByRole('button', { name: '部材情報を更新する' }); clearMon(mon); await apply.click(); await quiet(page); await sleep(500);
    let g = await getM(a); ok(g.width === 5 && g.pos_x === -0.5, '左の欄: 左基準で幅 6→5 は中心が -0.5', [g.width, g.pos_x, mon.saves.at(-1)?.body.changes]);
    await sleep(3000); await w.fill(''); clearMon(mon); await apply.click(); await quiet(page); await sleep(500);
    g = await getM(a); ok(g.width === 5 && g.pos_x === -0.5 && mon.saves.length === 0 && await w.inputValue() === '5', '左の欄: 空欄で更新は何も送らず表示を戻す', [g.width, mon.saves.length, await w.inputValue()]);
    finish(mon, '左の欄 値あり'); await ctx.close();
  }
  await done(b);
})().catch(e => { console.error('FAILED', e.stack.slice(0, 1500)); console.log(L.fails); process.exit(2); });
