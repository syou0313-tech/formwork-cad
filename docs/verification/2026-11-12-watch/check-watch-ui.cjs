/* 見落としの疑いの画面の実画面確認（2026-11-12・計画の追記 9 の段 1）。
 *
 *   node check-watch-ui.cjs <画面の URL> <API の URL> <状態ディレクトリ> <結果 JSON>
 *
 * 隔離環境（../2026-11-11-quantity-options/isolated_stack.py）の API と、確かめる版の画面のイメージのコンテナを相手に、
 * 1366×900 と 1920×900 で確かめる。合成の案件（柱の格子の 2 階建て・1 階の床板が無い）を API で作る。AI は使わない。
 *   1. 積算準備のチップに「見落としの疑い 1 件」と見込みの合計が出て、「見落としの疑いを開く」で画面が開く。
 *   2. 画面は 1 画面に収まり（画面の外へはみ出さない）、左に疑い・右に確かめた項目が横に並ぶ。
 *      疑いには題・見込み・根拠・質問・選択肢（推奨の印）が出る。
 *   3. 「別途」を押すと答えが保存され（PUT .../watch/answers 200）、「答えたもの」へ移る。「答えを外す」で戻る。
 *   4. page error 0・意図しない書込 0（許すのは ログイン・更新、見張りの答え）。
 * 画面写真は合成の案件だけ。結果 JSON と同じ場所へ出す。
 */
'use strict';
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module');
const assert = require('node:assert/strict');

const root = path.resolve(__dirname, '../../..'), front = path.join(root, 'frontend');
const req = Module.createRequire(path.join(front, 'package.json'));
const { chromium } = req('@playwright/test');

const [uiUrl, apiUrl, stateDir, outPath] = process.argv.slice(2);
const ui = new URL(uiUrl), api = new URL(apiUrl);
for (const url of [ui, api]) {
    // 手元の隔離環境だけ（手元の 127.0.0.1 か、隔離の網の中の住所）。公開中の環境のポートには送らない
    assert(url.hostname === '127.0.0.1' || /^172\.(1[6-9]|2\d|3[01])\./.test(url.hostname)
        || /^192\.168\./.test(url.hostname), '手元の隔離環境だけ');
    assert(!['3800', '8800', '4041'].includes(url.port), '公開中の環境には送らない');
}
const cred = JSON.parse(fs.readFileSync(path.join(stateDir, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const ALLOWED_WRITES = [
    [/^\/api\/auth\/(login|refresh)$/, 'POST'],
    [/^\/api\/projects\/[0-9a-f-]{36}\/watch\/answers$/, 'PUT'],
];
const SPAN = 6.0;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const report = { started_at: new Date().toISOString(), checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], responses: [], screenshots: [] };
function record(name, passed, detail) { report.checks.push({ name, passed: !!passed, detail: detail ?? null }); }

let headers;
async function call(method, pathName, body) {
    const response = await fetch(api.origin + pathName, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    let json = null;
    try { json = await response.json(); } catch { /* 本文なし */ }
    return { status: response.status, json };
}

async function open(browser, width, projectId) {
    const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block', locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
    await context.route('**/*', route => {
        const request = route.request(), url = new URL(request.url()), method = request.method();
        if (url.origin !== ui.origin) {
            if (/fonts\.googleapis\.com/.test(url.hostname)) return route.fulfill({ status: 200, contentType: 'text/css', body: '' });
            return route.abort();
        }
        if (method === 'GET') return route.continue();
        const shown = url.pathname.replace(/[0-9a-f-]{36}/g, '{id}');
        report.non_get_requests.push({ width, method, path: shown });
        if (ALLOWED_WRITES.some(([pattern, allowed]) => allowed === method && pattern.test(url.pathname))) return route.continue();
        report.unexpected_writes.push({ width, method, path: shown });
        return route.abort();
    });
    const page = await context.newPage();
    page.on('pageerror', error => report.page_errors.push({ width, message: String(error.message).slice(0, 400) }));
    page.on('console', message => { if (message.type() === 'error') report.console_errors.push({ width, text: message.text().slice(0, 240) }); });
    page.on('response', response => {
        const url = new URL(response.url());
        if (response.request().method() !== 'GET' && url.origin === ui.origin) {
            report.responses.push({ width, method: response.request().method(), path: url.pathname.replace(/[0-9a-f-]{36}/g, '{id}'), status: response.status() });
        }
    });
    await page.goto(`${ui.origin}/login?redirect=${encodeURIComponent('/projects/' + projectId)}`, { waitUntil: 'domcontentloaded' });
    await page.locator('#email').fill(cred.email);
    await page.locator('#password').fill(cred.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await page.waitForURL(`${ui.origin}/projects/${projectId}`, { timeout: 120000 });
    await page.waitForSelector('.spreadsheet-body', { timeout: 120000 });
    await sleep(1500);
    return { context, page };
}

async function watchState(projectId) {
    const data = (await call('GET', `/api/projects/${projectId}/watch`)).json;
    return data.suspicions.map(row => `${row.title}:${row.state}:${row.chosen ?? '-'}`);
}

(async () => {
    const login = await fetch(api.origin + '/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cred.email, password: cred.password }) });
    assert.equal(login.status, 200);
    headers = { 'Content-Type': 'application/json', Cookie: login.headers.getSetCookie().map(c => c.split(';')[0]).join('; ') };
    const project = (await call('POST', '/api/projects', { name: '見落としの疑いの画面確認' })).json;
    const projectId = project.id;
    // 階: 最初の階を 1F（高さ 0）にし、2F（4m）・RF（8m）を足す
    const first = project.floors[0].id;
    assert.equal((await call('PATCH', `/api/floors/${first}`, { name: '1F', elevation: 0 })).status, 200);
    const floors = { '1F': first };
    for (const [name, elevation] of [['2F', 4.0], ['RF', 8.0]]) {
        const created = await call('POST', `/api/projects/${projectId}/floors`, { name, elevation });
        assert.equal(created.status, 200, JSON.stringify(created.json));
        floors[name] = created.json.id;
    }
    // 柱（1 階と 2 階・4×3 の通り）と床板（2 階と屋上だけ。1 階の床板は無い＝見張りが気づく形）
    let count = 0;
    for (const name of ['1F', '2F']) {
        for (let i = 0; i < 4; i += 1) for (let j = 0; j < 3; j += 1) {
            const made = await call('POST', `/api/floors/${floors[name]}/members`, { type: 'COL', name: 'C1', width: 0.6, depth: 0.6,
                height: 4.0, pos_x: i * SPAN, pos_y: j * SPAN, pos_z: 2.0 });
            assert.equal(made.status, 200, JSON.stringify(made.json));
            count += 1;
        }
    }
    for (const name of ['2F', 'RF']) {
        for (let i = 0; i < 3; i += 1) for (let j = 0; j < 2; j += 1) {
            const made = await call('POST', `/api/floors/${floors[name]}/members`, { type: 'SLB', name: 'S1', width: SPAN, depth: SPAN,
                height: 0.15, pos_x: (i + 0.5) * SPAN, pos_y: (j + 0.5) * SPAN, pos_z: -0.075 });
            assert.equal(made.status, 200, JSON.stringify(made.json));
            count += 1;
        }
    }
    // 床を受ける大梁（天端が階の高さ）。梁も床板も無い高さは見張りが比べないため、1 階にも置く
    for (const name of ['1F', '2F', 'RF']) {
        for (let j = 0; j < 3; j += 1) {
            const made = await call('POST', `/api/floors/${floors[name]}/members`, { type: 'GIR', name: 'G1', width: 3 * SPAN,
                depth: 0.4, height: 0.7, pos_x: 1.5 * SPAN, pos_y: j * SPAN, pos_z: -0.35 });
            assert.equal(made.status, 200, JSON.stringify(made.json));
            count += 1;
        }
    }
    report.project = { members: count, floors: Object.keys(floors) };
    const before = await watchState(projectId);
    record('合成の案件で、見張りが 1 階の床の疑いを 1 件出す（API）', before.length === 1 && before[0].startsWith('1Fの床が足りない疑い:unanswered'), before);

    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        for (const width of [1366, 1920]) {
            const { context, page } = await open(browser, width, projectId);

            // 1. 積算準備のチップから開く
            await page.getByTitle('積算準備の状態（クリックで詳細）').first().click();
            const item = page.locator('[data-readiness-key="watch_suspicions"]').first();
            await item.waitFor({ state: 'visible', timeout: 60000 });
            const itemText = (await item.textContent()) ?? '';
            record(`積算準備: 「見落としの疑い 1 件」と見込みの合計が出る（${width}）`,
                itemText.includes('見落としの疑い 1 件') && itemText.includes('㎡'), itemText.slice(0, 200));
            await page.screenshot({ path: path.join(outDir, `watch-readiness-${width}.png`) });
            report.screenshots.push(`watch-readiness-${width}.png`);
            await item.getByRole('button', { name: '見落としの疑いを開く' }).click();
            const dialog = page.getByTestId('watch-dialog');
            await dialog.waitFor({ state: 'visible', timeout: 30000 });
            const card = dialog.getByTestId('watch-suspicion').first();
            await card.waitFor({ state: 'visible', timeout: 30000 });

            // 2. 1 画面に収まり、左右に並ぶ
            const box = await dialog.boundingBox();
            const left = await dialog.getByTestId('watch-suspicions').boundingBox();
            const right = await dialog.getByTestId('watch-checks').boundingBox();
            const fits = box && box.y >= 0 && box.y + box.height <= 900 && box.x >= 0 && box.x + box.width <= width;
            const sideBySide = left && right && left.x + left.width <= right.x + 1 && Math.abs(left.y - right.y) < 2;
            const pageScroll = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
            record(`画面: 1 画面に収まり、疑いと確かめた項目が横に並ぶ（${width}）`, fits && sideBySide && !pageScroll,
                { box, left, right, pageScroll });
            const cardText = (await card.textContent()) ?? '';
            const recommended = await card.getByText('推奨', { exact: true }).count();
            record(`画面: 疑いに題・見込み・根拠・質問・推奨の印が出る（${width}）`,
                cardText.includes('1Fの床が足りない疑い') && cardText.includes('見込み 約') && cardText.includes('範囲')
                && cardText.includes('どう扱いますか') && recommended === 1, cardText.slice(0, 300));
            const checksText = (await dialog.getByTestId('watch-checks').textContent()) ?? '';
            record(`画面: 確かめた項目に床の網羅の結果（疑い・問題なし）が出る（${width}）`,
                checksText.includes('床の網羅') && checksText.includes('疑い') && checksText.includes('問題なし'), checksText.slice(0, 300));
            await page.screenshot({ path: path.join(outDir, `watch-dialog-${width}.png`) });
            report.screenshots.push(`watch-dialog-${width}.png`);

            // 3. 答える・外す
            let wrote = page.waitForResponse(r => r.request().method() === 'PUT' && /\/watch\/answers$/.test(new URL(r.url()).pathname), { timeout: 60000 });
            await card.getByRole('button', { name: /別途/ }).click();
            const answerStatus = (await wrote).status();
            await dialog.getByText('答えたもの').waitFor({ state: 'visible', timeout: 30000 });
            const afterAnswer = await watchState(projectId);
            record(`答え: 「別途」で保存され、「答えたもの」へ移る（${width}）`,
                answerStatus === 200 && afterAnswer[0] === '1Fの床が足りない疑い:answered:separate', { status: answerStatus, afterAnswer });
            await page.screenshot({ path: path.join(outDir, `watch-answered-${width}.png`) });
            report.screenshots.push(`watch-answered-${width}.png`);
            wrote = page.waitForResponse(r => r.request().method() === 'PUT' && /\/watch\/answers$/.test(new URL(r.url()).pathname), { timeout: 60000 });
            await dialog.getByRole('button', { name: '答えを外す' }).click();
            const clearStatus = (await wrote).status();
            await sleep(800);
            const afterClear = await watchState(projectId);
            record(`答え: 「答えを外す」で未回答に戻る（${width}）`,
                clearStatus === 200 && afterClear[0].startsWith('1Fの床が足りない疑い:unanswered'), { status: clearStatus, afterClear });
            await page.keyboard.press('Escape');
            await sleep(500);
            record(`画面: Esc で閉じる（${width}）`, (await page.getByTestId('watch-dialog').count()) === 0, null);
            await context.close();
        }
    } finally {
        await browser.close();
    }
    record('page error 0', report.page_errors.length === 0, report.page_errors);
    record('意図しない書込 0', report.unexpected_writes.length === 0, report.unexpected_writes);
    report.finished_at = new Date().toISOString();
    report.all_passed = report.checks.every(check => check.passed);
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1));
    console.log(JSON.stringify({ all_passed: report.all_passed, failed: report.checks.filter(c => !c.passed).map(c => c.name) }, null, 1));
    process.exit(report.all_passed ? 0 : 1);
})().catch(error => {
    report.fatal = String(error && error.stack || error).slice(0, 2000);
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1));
    console.error(report.fatal);
    process.exit(2);
});
