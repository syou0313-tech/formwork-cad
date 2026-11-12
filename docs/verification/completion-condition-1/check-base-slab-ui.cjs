/* 底盤の選択肢の実画面確認（2026-11-12・計画の追記 6 の確認 F2）。
 *
 *   node check-base-slab-ui.cjs <画面の URL> <API の URL> <状態ディレクトリ> <結果 JSON>
 *
 * 隔離環境（isolated_stack.py）の API と、確かめる版の画面のイメージのコンテナを相手に、1366×900 と 1920×900 で確かめる。
 * 合成の案件（耐圧盤 FS1・床板 S2・大梁 G1）を API で作る。AI は使わない。
 *   1. 積算準備のチップの「底盤の可能性がある床板」に、FS1 の 3 つの選択（底盤・床板・土間）が出る。
 *      「底盤として扱う」で base、「土間として扱う」で exclude が保存される。
 *   2. 床板 S2 を選ぶと、プロパティ欄の「底面型枠」に 4 つの選択肢があり、「底盤」を選ぶと base が保存され、
 *      その値のまま見える。「自動」に戻すと null。
 *   3. 表の一括変更の「底面型枠」に「底盤」があり、大梁を含めて選ぶと止まる（部分更新のまとめ送り・全部か無か。
 *      422・何も変わらない）。
 *   4. page error 0・意図しない書込 0（許すのは ログイン・更新、部材の部分更新、階の一括変更、部分更新のまとめ送り）。
 * 画面写真は案件の名前が写るので、結果 JSON と同じ非公開の場所へ出す。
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
    assert(url.hostname === '127.0.0.1', '手元の隔離環境だけ');
    assert(!['3800', '8800', '4041'].includes(url.port), '公開中の環境には送らない');
}
const cred = JSON.parse(fs.readFileSync(path.join(stateDir, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const ALLOWED_WRITES = [
    [/^\/api\/auth\/(login|refresh)$/, 'POST'],
    [/^\/api\/members\/[0-9a-f-]{36}$/, 'PATCH'],
    [/^\/api\/floors\/[0-9a-f-]{36}\/members\/bulk-update$/, 'PATCH'],
    [/^\/api\/floors\/[0-9a-f-]{36}\/members\/batch$/, 'PATCH'],
];
const BASE_LABEL = '底盤として扱う（基礎として先に計る・底面型枠を計上しない）';
const GROUND_LABEL = '土間として扱う（底面型枠を計上しない）';
const SLAB_LABEL = '床板として扱う（底面型枠を計上する）';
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
async function policies(projectId) {
    const project = (await call('GET', `/api/projects/${projectId}`)).json;
    return Object.fromEntries(project.floors.flatMap(floor => floor.members).map(member => [member.name, member.bottom_face_policy ?? null]));
}
async function resetPolicies(floorId, ids) {
    const result = await call('PATCH', `/api/floors/${floorId}/members/bulk-update`, { member_ids: ids, updates: { bottom_face_policy: null } });
    assert.equal(result.status, 200, JSON.stringify(result.json));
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

async function waitWrite(page, pattern) {
    return page.waitForResponse(r => r.request().method() === 'PATCH' && pattern.test(new URL(r.url()).pathname), { timeout: 60000 });
}

(async () => {
    const login = await fetch(api.origin + '/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cred.email, password: cred.password }) });
    assert.equal(login.status, 200);
    headers = { 'Content-Type': 'application/json', Cookie: login.headers.getSetCookie().map(c => c.split(';')[0]).join('; ') };
    const project = (await call('POST', '/api/projects', { name: '底盤の選択肢の画面確認' })).json;
    const projectId = project.id, floorId = project.floors[0].id;
    const ids = {};
    for (const spec of [
        { type: 'SLB', name: 'FS1', width: 4, depth: 4, height: .3, pos_x: 2, pos_y: 2, pos_z: -.15 },
        { type: 'SLB', name: 'S2', width: 4, depth: 4, height: .2, pos_x: 2, pos_y: 2, pos_z: 3.1 },
        { type: 'GIR', name: 'G1', width: 4, depth: .4, height: .6, pos_x: 2, pos_y: 4.2, pos_z: 2.9 },
    ]) {
        const created = await call('POST', `/api/floors/${floorId}/members`, spec);
        assert.equal(created.status, 200, JSON.stringify(created.json));
        ids[spec.name] = created.json.id;
    }
    report.project = { members: Object.keys(ids) };

    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        for (const width of [1366, 1920]) {
            const { context, page } = await open(browser, width, projectId);

            // 1. 積算準備のチップの底盤の候補
            await page.getByTitle('積算準備の状態（クリックで詳細）').first().click();
            const list = page.getByTestId('base-slab-candidates');
            await list.waitFor({ state: 'visible', timeout: 60000 });
            const buttons = (await list.getByRole('button').allTextContents()).map(text => text.trim());
            record(`積算準備: FS1 に 3 つの選択（底盤・床板・土間）が出る（${width}）`,
                JSON.stringify(buttons) === JSON.stringify([BASE_LABEL, SLAB_LABEL, GROUND_LABEL]), buttons);
            await page.screenshot({ path: path.join(outDir, `base-slab-readiness-${width}.png`) });
            report.screenshots.push(`base-slab-readiness-${width}.png`);
            let wrote = waitWrite(page, /\/members\/bulk-update$/);
            await list.getByRole('button', { name: BASE_LABEL }).click();
            const baseStatus = (await wrote).status();
            await sleep(800);
            record(`積算準備: 「底盤として扱う」で base が保存される（${width}）`, baseStatus === 200 && (await policies(projectId)).FS1 === 'base',
                { status: baseStatus, saved: (await policies(projectId)).FS1 });
            await resetPolicies(floorId, [ids.FS1]);
            await page.reload({ waitUntil: 'domcontentloaded' });
            await page.waitForSelector('.spreadsheet-body', { timeout: 120000 });
            await sleep(1500);
            await page.getByTitle('積算準備の状態（クリックで詳細）').first().click();
            await page.getByTestId('base-slab-candidates').waitFor({ state: 'visible', timeout: 60000 });
            wrote = waitWrite(page, /\/members\/bulk-update$/);
            await page.getByTestId('base-slab-candidates').getByRole('button', { name: GROUND_LABEL }).click();
            const groundStatus = (await wrote).status();
            await sleep(800);
            record(`積算準備: 「土間として扱う」で exclude が保存される（${width}）`, groundStatus === 200 && (await policies(projectId)).FS1 === 'exclude',
                { status: groundStatus, saved: (await policies(projectId)).FS1 });
            await resetPolicies(floorId, [ids.FS1]);
            await page.keyboard.press('Escape');
            await page.reload({ waitUntil: 'domcontentloaded' });
            await page.waitForSelector('.spreadsheet-body', { timeout: 120000 });
            await sleep(1500);

            // 2. プロパティ欄の 4 つ目の選択肢
            await page.locator(`[data-ss-row][data-row-id="${ids.S2}"]`).first().click();
            const select = page.getByLabel('底面型枠', { exact: true });
            await select.waitFor({ state: 'visible', timeout: 60000 });
            const options = (await select.locator('option').allTextContents()).map(text => text.trim());
            record(`プロパティ欄: 床板の「底面型枠」に 4 つの選択肢（${width}）`, JSON.stringify(options) === JSON.stringify([
                '自動（床板として計上）', '計上する（床板として確認済み）', '計上しない（土間など地面に打つ床）', '底盤（基礎として先に計る・計上しない）',
            ]), options);
            wrote = waitWrite(page, /\/api\/members\/[0-9a-f-]{36}$/);
            await select.selectOption('base');
            const panelStatus = (await wrote).status();
            await sleep(800);
            const shown = await select.evaluate(element => element.selectedOptions[0].textContent);
            record(`プロパティ欄: 「底盤」を選ぶと base が保存され、そのまま見える（${width}）`,
                panelStatus === 200 && (await policies(projectId)).S2 === 'base' && shown === '底盤（基礎として先に計る・計上しない）',
                { status: panelStatus, saved: (await policies(projectId)).S2, shown });
            await page.screenshot({ path: path.join(outDir, `base-slab-property-${width}.png`) });
            report.screenshots.push(`base-slab-property-${width}.png`);
            wrote = waitWrite(page, /\/api\/members\/[0-9a-f-]{36}$/);
            await select.selectOption('auto');
            await wrote;
            await sleep(800);
            record(`プロパティ欄: 「自動」に戻すと null（${width}）`, (await policies(projectId)).S2 === null, (await policies(projectId)).S2);

            // 3. 表の一括変更: 大梁を含めて「底盤」を選ぶと止まる
            await page.keyboard.press('Escape');
            // 部材を選んでいる間、同じボタンは「選択を全て解除」になる。いったん解除してから全てを選ぶ
            const clearAll = page.getByRole('button', { name: '選択を全て解除' });
            if (await clearAll.count()) {
                await clearAll.click();
                await sleep(300);
            }
            await page.getByRole('button', { name: '全て選択' }).click();
            await sleep(300);
            await page.getByRole('button', { name: /一括編集/ }).click();
            const bulkSelect = page.locator('select').filter({ has: page.locator('option', { hasText: '底盤（床板だけ・基礎として先に計る・計上しない）' }) });
            await bulkSelect.waitFor({ state: 'visible', timeout: 30000 });
            record(`一括変更: 「底面型枠」に「底盤」がある（${width}）`, (await bulkSelect.count()) === 1, null);
            await bulkSelect.selectOption('base');
            wrote = waitWrite(page, /\/members\/batch$/);
            await page.getByRole('button', { name: /^(適用|変更する|更新|保存)/ }).last().click();
            const bulkStatus = (await wrote).status();
            await sleep(1200);
            const after = await policies(projectId);
            const toasts = (await page.locator('[data-sonner-toast]').allInnerTexts()).map(text => text.replace(/\s+/g, ' '));
            record(`一括変更: 大梁を含めて「底盤」を選ぶと 422 で止まり、何も変わらない（${width}）`,
                bulkStatus === 422 && after.FS1 === null && after.S2 === null && after.G1 === null,
                { status: bulkStatus, after, toasts: toasts.slice(0, 3) });
            await page.screenshot({ path: path.join(outDir, `base-slab-bulk-${width}.png`) });
            report.screenshots.push(`base-slab-bulk-${width}.png`);
            await context.close();
        }
    } finally {
        await browser.close();
    }
    const expectedRejects = report.responses.filter(r => r.status >= 400);
    record('page error 0', report.page_errors.length === 0, report.page_errors.slice(0, 3));
    record('意図しない書込 0', report.unexpected_writes.length === 0, report.unexpected_writes);
    record('400 以上の応答は、一括変更の止まる確かめの 422 だけ（各幅 1 件）',
        expectedRejects.length === 2 && expectedRejects.every(r => r.status === 422 && /\/members\/batch$/.test(r.path)), expectedRejects);
    report.finished_at = new Date().toISOString();
    report.all_passed = report.checks.every(check => check.passed);
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1));
    console.log(JSON.stringify({ all_passed: report.all_passed, checks: report.checks.map(c => [c.passed, c.name]) }, null, 1));
    process.exit(report.all_passed ? 0 : 1);
})().catch(error => {
    console.error(error);
    report.error = String(error && error.stack || error).slice(0, 2000);
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1));
    process.exit(2);
});
