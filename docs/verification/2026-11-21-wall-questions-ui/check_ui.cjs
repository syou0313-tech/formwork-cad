/* 壁の質問の画面（C4・2026-11-21）の実画面の確かめ。run_check.py が隔離環境を起こしてから呼ぶ。
 *
 *   node check_ui.cjs <answer|after|stale> <画面の URL> <資格の置き場> <結果 JSON> <案件 id>
 *
 * API へは画面の中継（<画面>/api）だけで行く。1920×1080 で確かめ、answer では 2560×1440 でも 1 回開く。
 *   answer: 測り（GET の行・推奨・状態・秒）→「その他」から開く → 推奨を受ける・直して答える（垂壁 450mm・理由）・
 *           全高で答える（伏図の帯に無い区間）・受けてから外す → PUT の中身・読み直した状態・要再計算の印
 *   after : 再計算の後、受けた区間が「答えから壁を作った」・見落としの疑いの壁の項目から壁の質問へ移れる
 *   stale : 読み直しの前（写しは読みの後に頁の部材が外され、壁の帯の鍵が今と違う）に、見張りの「壁の帯の読み直しが
 *           要る図面 N 件」と、壁の質問の読み直しの知らせ。run_check.py はこの後に製品の流れで読み直してから answer
 *   part  : 一部だけの壁の入力の欄（2026-11-23 第 84 回）。1366×900 で直して答える欄に長さ・測る端・空きを入れて送り、
 *           長さの無い空きを断る・PUT の中身・GET の答え・行の言葉。推奨の範囲がある区間は受けて範囲が送られるか。
 *           1920×1080・2560×1440 で欄を開いてはみ出さない（やめるで閉じ、送らない）。run_check.py は FW_WQ_PART=1 で
 *           読み直しの後にこの段だけを流す（再計算をしない）
 * どの段も page error 0・意図しない書込 0（許すのはログイン・更新と、answer の壁の答えの PUT だけ）。
 * 画面写真と結果は案件の名前が写るので、リポジトリの外（結果 JSON の置き場）に出す。
 */
'use strict';
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module');
const assert = require('node:assert/strict');

const req = Module.createRequire(path.join(process.env.FW_FRONT_MODULES || '/tmp/fw-c4ui/frontend', 'package.json'));
const { chromium } = req('@playwright/test');

const [phase, uiUrl, credDir, outPath, pid] = process.argv.slice(2);
const ui = new URL(uiUrl);
assert(ui.hostname === '127.0.0.1', '手元の隔離環境だけ');
assert(!['3800', '8800', '4041'].includes(ui.port), '公開中の環境には送らない');
const cred = JSON.parse(fs.readFileSync(path.join(credDir, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const WALL_PUT = /^\/api\/projects\/[0-9a-f-]{36}\/wall-answers$/;
const ALLOWED = [[/^\/api\/auth\/(login|refresh)$/, 'POST']].concat(['answer', 'part'].includes(phase) ? [[WALL_PUT, 'PUT']] : []);
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const report = { phase, started_at: new Date().toISOString(), checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], put_bodies: [], screenshots: [], public_measure: null };
function record(name, passed, detail) {
    report.checks.push({ name, passed: !!passed, detail: detail ?? null });
    console.log(`${passed ? 'PASS' : 'FAIL'} ${name} ${detail ? JSON.stringify(detail).slice(0, 300) : ''}`);
}

let headers;
async function call(method, pathName, body) {
    const started = Date.now();
    const response = await fetch(ui.origin + pathName, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    let json = null;
    try { json = await response.json(); } catch { /* 本文なし */ }
    return { status: response.status, json, seconds: (Date.now() - started) / 1000 };
}

async function open(browser, width, height) {
    const context = await browser.newContext({ viewport: { width, height }, serviceWorkers: 'block', locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
    await context.route('**/*', route => {
        const request = route.request(), url = new URL(request.url()), method = request.method();
        if (url.origin !== ui.origin) {
            if (/fonts\.googleapis\.com/.test(url.hostname)) return route.fulfill({ status: 200, contentType: 'text/css', body: '' });
            return route.abort();
        }
        if (method === 'GET') return route.continue();
        const shown = url.pathname.replace(/[0-9a-f-]{36}/g, '{id}');
        report.non_get_requests.push({ width, method, path: shown });
        if (ALLOWED.some(([pattern, allowed]) => allowed === method && pattern.test(url.pathname))) {
            if (WALL_PUT.test(url.pathname)) report.put_bodies.push(JSON.parse(request.postData() || 'null'));
            return route.continue();
        }
        report.unexpected_writes.push({ width, method, path: shown });
        return route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(120000);
    page.on('pageerror', error => report.page_errors.push({ width, message: String(error.message).slice(0, 400) }));
    page.on('console', message => { if (message.type() === 'error') report.console_errors.push({ width, text: message.text().slice(0, 240) }); });
    await page.goto(`${ui.origin}/login?redirect=${encodeURIComponent('/projects/' + pid)}`, { waitUntil: 'domcontentloaded' });
    await page.locator('#email').fill(cred.email);
    await page.locator('#password').fill(cred.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await page.waitForURL(`${ui.origin}/projects/${pid}`, { timeout: 180000 });
    await page.waitForSelector('.spreadsheet-body', { timeout: 300000 });
    // 表の枠は案件を読み込む前から出る。案件が来る前に「その他」から開くと、案件が来た時に開いた画面が閉じられる
    // （別の案件へ移った時の片付け・setProject）。案件の名前が出るまで待つ（2026-11-22 第 56 回。読み直しの直後は遅い）
    await page.waitForFunction(() => !document.body.innerText.includes('No Project'), null, { timeout: 300000 });
    await sleep(3000);
    return { context, page };
}

async function shot(page, name) {
    const file = path.join(outDir, `${phase}-${name}.png`);
    await page.screenshot({ path: file });
    report.screenshots.push(file);
}

function questionsResponse(page) {
    return page.waitForResponse(r => r.request().method() === 'GET' && /\/wall-questions$/.test(new URL(r.url()).pathname), { timeout: 600000 });
}

async function openWallQuestions(page) {
    const wait = questionsResponse(page);
    wait.catch(() => {});       // 開けずに頁を閉じた時の待ちの失敗で、node ごと落ちない（結果を書けなくなる）
    await page.getByLabel('その他の操作').click();
    await page.getByRole('button', { name: '🧱 壁の質問に答える（区間ごと）' }).click();
    const dialog = page.getByTestId('wall-questions-dialog');
    await dialog.waitFor();
    await wait;
    await dialog.getByTestId('wall-questions-summary').waitFor();
    return dialog;
}

async function overflow(page) {
    return page.evaluate(() => {
        const dialog = document.querySelector('[data-testid="wall-questions-dialog"]');
        const box = dialog.getBoundingClientRect();
        const list = dialog.querySelector('section[aria-label="壁の区間の一覧"]');
        return { doc: document.documentElement.scrollWidth <= window.innerWidth,
            inside: box.left >= 0 && box.top >= 0 && box.right <= window.innerWidth && box.bottom <= window.innerHeight,
            list: list ? list.scrollWidth <= list.clientWidth + 1 : null, width: Math.round(box.width), height: Math.round(box.height) };
    });
}

async function editorFit(page) {
    return page.evaluate(() => {
        const editor = document.querySelector('[data-testid="wall-answer-editor"]');
        const box = editor.getBoundingClientRect();
        const fields = [...editor.querySelectorAll('input, select, button')].map(el => el.getBoundingClientRect());
        return { doc: document.documentElement.scrollWidth <= window.innerWidth,
            inside: box.left >= 0 && box.right <= window.innerWidth + 1,
            fields: fields.every(f => f.left >= box.left - 1 && f.right <= box.right + 1),
            width: Math.round(box.width), height: Math.round(box.height) };
    });
}

function rowOf(dialog, key) {
    return dialog.locator(`[data-testid="wall-question-row"][data-key="${key}"]`);
}

async function save(page, action) {
    const put = page.waitForResponse(r => r.request().method() === 'PUT' && WALL_PUT.test(new URL(r.url()).pathname), { timeout: 120000 });
    const reread = questionsResponse(page);
    await action();
    const response = await put;
    await reread;
    await sleep(500);
    return response.status();
}

async function openWatch(page) {
    await page.getByTitle('積算準備の状態（クリックで詳細）').click();
    const item = page.locator('[data-readiness-key="watch_suspicions"]');
    await item.getByRole('button', { name: '見落としの疑いを開く' }).click({ timeout: 300000 });
    const dialog = page.getByTestId('watch-dialog');
    await dialog.waitFor();
    await page.waitForFunction(() => {
        const list = document.querySelector('[data-testid="watch-suspicions"]');
        return list && !list.textContent.includes('読み込んでいます');
    }, null, { timeout: 900000 });
    return dialog;
}

const LOOK = new Set(['unanswered', 'ask', 'unmatched', 'stale']);
const short = row => row && { key: row.key.replace(/^[0-9a-f-]{36}/, '{floor}'), floor: row.floor_name, state: row.state,
    sources: row.sources, recommended: row.recommended, answer: row.answer && { ...row.answer, by: undefined, at: undefined },
    state_code: row.state_code, differs: row.differs };

(async () => {
    const login = await fetch(ui.origin + '/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cred.email, password: cred.password }) });
    assert.equal(login.status, 200, 'ログインできない');
    headers = { 'Content-Type': 'application/json', Cookie: login.headers.getSetCookie().map(c => c.split(';')[0]).join('; ') };
    const first = await call('GET', `/api/projects/${pid}/wall-questions`);
    assert.equal(first.status, 200, JSON.stringify(first.json).slice(0, 300));
    const data = first.json;
    const bySources = {};
    for (const row of data.rows) { const k = row.sources.join('+'); bySources[k] = (bySources[k] || 0) + 1; }
    report.public_measure = { seconds: first.seconds, rows: data.rows.length, summary: data.summary,
        unmapped_floors: data.unmapped_floors, by_sources: bySources,
        recommended_asks: data.rows.filter(r => r.recommended_ask).reduce((acc, r) => { acc[r.recommended_ask.code] = (acc[r.recommended_ask.code] || 0) + 1; return acc; }, {}) };
    console.log('measure', JSON.stringify(report.public_measure));
    const picksPath = path.join(outDir, 'picks.json');
    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        if (phase === 'part') {
            const free = data.rows.filter(r => r.answer === null && r.state === 'unanswered');
            const P = free.find(r => r.sources.includes('band'));
            const Q = free.find(r => r !== P);
            const R = data.rows.find(r => r !== P && r.answer === null && r.recommended && r.recommended.length_mm != null);
            report.picks = { P: short(P), Q: short(Q), R: short(R) };
            report.recommended_ranges = data.rows.filter(r => r.recommended && r.recommended.length_mm != null).length;
            record('区間を選べた（P 直して一部だけ・Q 欄を開くだけ）', P && Q, { P: !!P, Q: !!Q, R: !!R });

            const { context, page } = await open(browser, 1366, 900);
            const dialog = await openWallQuestions(page);
            await dialog.getByRole('button', { name: /^全部（/ }).click();
            await rowOf(dialog, P.key).getByRole('button', { name: '直して答える' }).click();
            const editor = dialog.getByTestId('wall-answer-editor');
            const fit = await editorFit(page);
            record('1366×900 で答えの欄（一部だけの壁を含む）がはみ出さない', fit.doc && fit.inside && fit.fields, fit);
            await editor.getByLabel('壁の長さ（mm）').scrollIntoViewIfNeeded();
            await shot(page, 'editor-1366');
            const from = editor.getByLabel('長さを測る端');
            const options = await from.locator('option').evaluateAll(list => list.map(o => o.value));
            record('測る端の選択肢は「指定しない」と区間の両端', JSON.stringify(options) === JSON.stringify(['', P.start, P.end]), options);
            await editor.getByLabel('壁の種類').selectOption('full');
            await editor.getByLabel('端からの空き（mm）').fill('300');
            await editor.getByRole('button', { name: 'この答えを保存' }).click();
            const alert = await editor.getByRole('alert').innerText();
            record('長さの無い空きは送らずに断る', alert.includes('壁の長さと一緒に入れてください') && report.put_bodies.length === 0, alert);
            await editor.getByLabel('壁の長さ（mm）').fill('1800');
            await from.selectOption(P.end);
            await editor.getByLabel('理由').fill('画面の確かめ（一部だけの壁・合成の答え）');
            const statuses = { P: await save(page, () => editor.getByRole('button', { name: 'この答えを保存' }).click()) };
            const bodyP = report.put_bodies[0]?.answers?.[0] ?? {};
            record('一部だけの PUT は長さ 1800・測る端・空き 300', bodyP.kind === 'full' && bodyP.length_mm === 1800
                && bodyP.range_from === P.end && bodyP.offset_mm === 300 && bodyP.line === P.line, { ...bodyP, floor_id: '{floor}' });
            let after = (await call('GET', `/api/projects/${pid}/wall-questions`)).json;
            let saved = after.rows.find(r => r.key === P.key);
            report.after_states = { P: short(saved) };
            record('保存した答えに長さ・測る端・空きが残り、状態が付く', saved?.answer?.length_mm === 1800 && saved?.answer?.range_from === P.end
                && saved?.answer?.offset_mm === 300 && saved?.state !== 'unanswered', saved?.state);
            const answerText = await rowOf(dialog, P.key).getByTestId('wall-answer').innerText();
            record('行の答えに「一部だけ 長さ 1,800mm〈端 の端から 300mm 空けて〉」',
                answerText.includes(`一部だけ 長さ 1,800mm〈${P.end} の端から 300mm 空けて〉`), answerText);
            if (R) {
                statuses.R = await save(page, () => rowOf(dialog, R.key).getByRole('button', { name: '推奨を受ける' }).click());
                const bodyR = report.put_bodies[1]?.answers?.[0] ?? {};
                record('推奨の範囲を受けた PUT に長さが入る', bodyR.length_mm === R.recommended.length_mm
                    && (bodyR.range_from ?? null) === (R.recommended.range_from ?? null), { ...bodyR, floor_id: '{floor}' });
            } else {
                report.note = '写しに推奨の範囲がある未回答の区間が無い（推奨を受けて範囲が送られることは画面の試験で確かめる）';
            }
            record('PUT がすべて 200', Object.values(statuses).every(s => s === 200), statuses);
            await shot(page, 'part-answered-1366');
            await context.close();

            for (const [width, height] of [[1920, 1080], [2560, 1440]]) {
                const view = await open(browser, width, height);
                const d = await openWallQuestions(view.page);
                await d.getByRole('button', { name: /^全部（/ }).click();
                await rowOf(d, Q.key).getByRole('button', { name: '直して答える' }).click();
                const f = await editorFit(view.page);
                const o = await overflow(view.page);
                record(`${width}×${height} で答えの欄がはみ出さない`, f.doc && f.inside && f.fields && o.inside, { editor: f, dialog: o });
                await shot(view.page, `editor-${width}`);
                const before = report.put_bodies.length;
                await d.getByTestId('wall-answer-editor').getByRole('button', { name: 'やめる' }).click();
                record(`${width}×${height} でやめると送らない`, report.put_bodies.length === before);
                await view.context.close();
            }
        } else if (phase === 'answer') {
            const free = data.rows.filter(r => r.answer === null && r.state === 'unanswered');
            const A = free.find(r => r.recommended && r.sources.includes('band'));
            const B = free.find(r => r !== A && r.sources.includes('band') && !r.recommended);
            const C = free.find(r => !r.sources.includes('band') && r.sources.includes('elevation'));
            const D = free.find(r => r !== A && r.recommended && r.sources.includes('band'));
            const picks = { A: A?.key, B: B?.key, C: C?.key, D: D?.key };
            fs.writeFileSync(picksPath, JSON.stringify(picks));
            report.picks = Object.fromEntries(Object.entries({ A, B, C, D }).map(([k, v]) => [k, short(v)]));
            record('区間を選べた（A 推奨あり・B 推奨なし・C 伏図に無い・D 受けて外す）', A && B && D, { A: !!A, B: !!B, C: !!C, D: !!D });

            const { context, page } = await open(browser, 1920, 1080);
            const dialog = await openWallQuestions(page);
            const summary = await dialog.getByTestId('wall-questions-summary').innerText();
            record('「その他」から開き、要約に区間の数が出る', summary.includes(`区間 ${data.rows.length}`), summary.slice(0, 200));
            const look = data.rows.filter(r => LOOK.has(r.state) || r.differs).length;
            const shown = await dialog.getByTestId('wall-question-row').count();
            record('既定の絞り込み（目が要る区間）の行の数が GET と同じ', shown === look, { shown, look });
            record('絞り込みのボタンが 4 つ', await dialog.getByRole('group', { name: '絞り込み' }).getByRole('button').count() === 4);
            await shot(page, 'dialog-1920');
            const fit = await overflow(page);
            record('1920×1080 で画面からはみ出さない（横の送りなし）', fit.doc && fit.inside && fit.list !== false, fit);
            await dialog.getByRole('button', { name: /^全部（/ }).click();
            record('「全部」で全部の行が出る', await dialog.getByTestId('wall-question-row').count() === data.rows.length);

            const statuses = {};
            statuses.A = await save(page, () => rowOf(dialog, A.key).getByRole('button', { name: '推奨を受ける' }).click());
            await rowOf(dialog, B.key).getByRole('button', { name: '直して答える' }).click();
            const editor = dialog.getByTestId('wall-answer-editor');
            await editor.getByLabel('壁の種類').selectOption('tare');
            await editor.getByLabel('垂壁の高さ（mm）').fill('450');
            await editor.getByLabel('理由').fill('画面の確かめ（合成の答え）');
            statuses.B = await save(page, () => editor.getByRole('button', { name: 'この答えを保存' }).click());
            if (C) {
                await rowOf(dialog, C.key).getByRole('button', { name: '直して答える' }).click();
                const editorC = dialog.getByTestId('wall-answer-editor');
                await editorC.getByLabel('壁の種類').selectOption('full');
                await editorC.getByLabel('理由').fill('画面の確かめ（伏図の帯に無い区間）');
                statuses.C = await save(page, () => editorC.getByRole('button', { name: 'この答えを保存' }).click());
            }
            statuses.D1 = await save(page, () => rowOf(dialog, D.key).getByRole('button', { name: '推奨を受ける' }).click());
            statuses.D2 = await save(page, () => rowOf(dialog, D.key).getByRole('button', { name: '答えを外す' }).click());
            record('PUT がすべて 200', Object.values(statuses).every(s => s === 200), statuses);
            const strip = item => ({ ...item, floor_id: '{floor}' });
            report.put_bodies_public = report.put_bodies.map(body => body && body.answers.map(strip));
            const expectA = { kind: A.recommended.kind, reason: '軸組図の下書き（推奨の答え）を受けた' };
            const bodyA = report.put_bodies[0]?.answers?.[0] ?? {};
            record('推奨を受けた PUT は推奨の形と区間', bodyA.line === A.line && bodyA.start === A.start && bodyA.end === A.end
                && bodyA.kind === expectA.kind && bodyA.reason === expectA.reason
                && (A.recommended.koshi_mm == null || bodyA.koshi_mm === A.recommended.koshi_mm)
                && (A.recommended.tare_mm == null || bodyA.tare_mm === A.recommended.tare_mm), bodyA);
            const bodyB = report.put_bodies[1]?.answers?.[0] ?? {};
            record('直して答えた PUT は垂壁 450mm と理由だけ', bodyB.kind === 'tare' && bodyB.tare_mm === 450 && bodyB.koshi_mm === undefined
                && bodyB.reason === '画面の確かめ（合成の答え）' && bodyB.line === B.line, bodyB);
            const bodyRemove = report.put_bodies[report.put_bodies.length - 1]?.answers?.[0] ?? {};
            record('外した PUT は kind null', bodyRemove.kind === null && bodyRemove.line === D.line, bodyRemove);
            const toasts = await page.locator('[data-sonner-toast]').allInnerTexts();
            report.toasts = toasts;
            await page.getByTestId('recalc-badge').waitFor({ timeout: 60000 }).catch(() => {});
            record('要再計算の印が画面に出る', await page.getByTestId('recalc-badge').count() > 0);
            const after = (await call('GET', `/api/projects/${pid}/wall-questions`)).json;
            const find = key => after.rows.find(r => r.key === key);
            report.after_states = { A: short(find(A.key)), B: short(find(B.key)), C: C ? short(find(C.key)) : null, D: short(find(D.key)) };
            record('受けた区間は「次の計算で壁を作る」', find(A.key)?.state === 'will_build', find(A.key)?.state);
            record('直した区間は答えが残り、状態が付く', find(B.key)?.answer?.kind === 'tare' && find(B.key)?.state !== 'unanswered', find(B.key)?.state);
            record('外した区間は答えが無く未回答', find(D.key)?.answer === null && find(D.key)?.state === 'unanswered', find(D.key)?.state);
            const rowText = await rowOf(dialog, A.key).getByTestId('wall-state').innerText();
            record('画面の行の状態が読み直した状態', rowText.includes('次の計算で壁を作る'), rowText);
            const project = (await call('GET', `/api/projects/${pid}`)).json;
            record('案件が要再計算になった', !!project.calculation_stale_at, project.calculation_stale_reason);
            await shot(page, 'answered-1920');
            await context.close();

            const big = await open(browser, 2560, 1440);
            await openWallQuestions(big.page);
            const fitBig = await overflow(big.page);
            record('2560×1440 で崩れない（はみ出し・横の送りなし）', fitBig.doc && fitBig.inside && fitBig.list !== false, fitBig);
            await shot(big.page, 'dialog-2560');
            await big.context.close();
        } else {
            const find = key => data.rows.find(r => r.key === key);
            const { context, page } = await open(browser, 1920, 1080);
            if (phase === 'after') {
                const picks = JSON.parse(fs.readFileSync(picksPath, 'utf8'));
                report.after_states = Object.fromEntries(Object.entries(picks).map(([k, key]) => [k, key ? short(find(key)) : null]));
                record('再計算の後、受けた区間は「答えから壁を作った」', find(picks.A)?.state === 'built', find(picks.A)?.state);
                const dialog = await openWallQuestions(page);
                await dialog.getByRole('button', { name: /^全部（/ }).click();
                const text = await rowOf(dialog, picks.A).getByTestId('wall-state').innerText();
                record('画面の行も「答えから壁を作った」', text.includes('答えから壁を作った'), text);
                await shot(page, 'after-1920');
                await dialog.getByRole('button', { name: '壁の質問を閉じる' }).click();
                const watch = await openWatch(page);
                const buttons = watch.getByTestId('watch-open-wall-questions');
                const count = await buttons.count();
                report.wall_asks = await watch.locator('[data-testid="watch-suspicion"]', { has: buttons }).locator('h4').allInnerTexts();
                record('見落としの疑いに壁の答えの項目があり「壁の質問を開く」が付く', count > 0, { buttons: count });
                await shot(page, 'watch-1920');
                if (count > 0) {
                    await buttons.first().scrollIntoViewIfNeeded();
                    await buttons.first().click();
                    await page.getByTestId('wall-questions-dialog').waitFor();
                    record('「壁の質問を開く」で見張りが閉じ、壁の質問が開く', await page.getByTestId('watch-dialog').count() === 0);
                }
            } else {
                record('GET の読み直しが要る図面が 1 以上', data.summary.pending_drawings >= 1, data.summary.pending_drawings);
                const watch = await openWatch(page);
                const words = await watch.getByTestId('watch-words').innerText().catch(() => '');
                report.words_text = words;
                record('見張りに「壁の帯の読み直しが要る図面 N 件」', /壁の帯の読み直しが要る図面 \d+ 件/.test(words), words.slice(0, 200));
                await watch.getByTestId('watch-words').scrollIntoViewIfNeeded();
                await shot(page, 'watch-stale-1920');
                await page.getByRole('button', { name: '見落としの疑いを閉じる' }).click();
                const dialog = await openWallQuestions(page);
                const pending = await dialog.getByTestId('wall-questions-pending').innerText().catch(() => '');
                record('壁の質問に読み直しの知らせ', pending.includes(`壁の帯の読み直しが要る図面 ${data.summary.pending_drawings} 件`), pending.slice(0, 120));
                report.stale_states = data.summary.by_state;
                await shot(page, 'stale-1920');
            }
            await context.close();
        }
    } catch (error) {
        record('途中で止まらない', false, String(error && error.stack || error).slice(0, 800));
    } finally {
        await browser.close();
        record('page error 0', report.page_errors.length === 0, report.page_errors.slice(0, 3));
        record('意図しない書込 0', report.unexpected_writes.length === 0, report.unexpected_writes.slice(0, 5));
        report.finished_at = new Date().toISOString();
        fs.writeFileSync(outPath, JSON.stringify(report, null, 1));
        fs.chmodSync(outPath, 0o600);
        process.exit(report.checks.every(c => c.passed) ? 0 : 1);
    }
})().catch(error => { console.error(error); process.exit(2); });
