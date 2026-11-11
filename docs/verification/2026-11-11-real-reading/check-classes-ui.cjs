/* 型枠の区分（面ごと）の実画面確認（2026-11-11・計画の追記 2 の確認 3）。
 *
 *   FWQO_STATE_DIR=<live_stack の状態> node check-classes-ui.cjs <画面の URL> <案件 ID> <DB のコンテナ名> <結果 JSON>
 *
 * 区分と決まりが入っている案件（答え合わせ 2 回目の後の試用データ）を相手に、1366×900 と 1920×900 で確かめる。
 *   1. 内訳のタブに「型枠の区分と範囲」の入口があり、型枠合計の内訳（在来型枠の合計・別の行の区分）が出ている。
 *      その数字が、内訳の行の読み出し（API）と同じ。入口と内訳の行が、既定の配置で画面の中に見える（下端で切れない）。
 *   2. 「型枠の区分と範囲」の画面が 1 画面に収まる（画面の外へはみ出さない・横スクロールが出ない）。
 *      区分の一覧と決まりが並んで見える。
 *   3. 区分を 1 つ足して保存 → 一覧に入る → 消して保存 → 元に戻る（製品の API へ保存。要再計算の印は付かない）。
 *   4. 部材を選ぶと、プロパティに「側面の区分」「底面の区分」があり、選ぶと保存され、「指定なし」へ戻せる。
 *      確認済みの印・要再計算の印は変わらない。
 *   5. page error 0・意図しない書込 0。
 *
 * 画面は確かめる版のイメージのコンテナ、API・DB は live_stack.py の隔離環境。AI は使わない。
 * 許可する書込: ログイン・更新、区分の一覧と決まりの保存、部材 1 件の部分更新。ほかの非 GET は止めて失敗に数える。
 * 案件の名前と部材の名前が画面写真に写るので、画面写真は repo に置かず、結果 JSON と同じ非公開の場所へ出す。
 */
'use strict';
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module');
const { execFileSync } = require('child_process');
const assert = require('node:assert/strict');

const root = path.resolve(__dirname, '../../..'), front = path.join(root, 'frontend');
const req = Module.createRequire(path.join(front, 'package.json'));
const { chromium } = req('@playwright/test');

const [baseUrl, projectId, dbContainer, outPath] = process.argv.slice(2);
const base = new URL(baseUrl);
assert(/^(127\.0\.0\.1|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|192\.168\.\d+\.\d+)$/.test(base.hostname), '画面の URL は手元・コンテナの内部アドレスだけ');
assert(!['3800', '8800', '4041'].includes(base.port), '公開中の環境には送らない');
assert(/^fwrr-stack-[0-9a-f]{8}-db$/.test(dbContainer), 'DB は隔離環境のコンテナだけ');
assert(/^[0-9a-f-]{36}$/.test(projectId));
const origin = base.origin;
const cred = JSON.parse(fs.readFileSync(path.join(process.env.FWQO_STATE_DIR, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const ALLOWED_WRITES = [
    [/^\/api\/auth\/(login|refresh)$/, 'POST'],
    [/^\/api\/projects\/[0-9a-f-]{36}\/face-classes$/, 'PUT'],
    [/^\/api\/members\/[0-9a-f-]{36}$/, 'PATCH'],
];
const TEST_CLASS = '画面確認用の区分';

function psql(sql) {
    return execFileSync('docker', ['exec', '-i', dbContainer, 'psql', '-U', 'postgres', '-d', 'formwork_rr', '-At', '-F', '|', '-v', 'ON_ERROR_STOP=1'],
        { input: sql, encoding: 'utf8' }).trim();
}
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const report = { started_at: new Date().toISOString(), checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], responses: [], overflow: [], screenshots: [] };
function record(name, passed, detail) { report.checks.push({ name, passed, detail: detail ?? null }); }
async function shot(page, name) {
    await page.screenshot({ path: path.join(outDir, name) });
    report.screenshots.push(name);
}
async function inViewport(page, locator) {
    const box = await locator.boundingBox();
    const view = page.viewportSize();
    return !!box && box.x >= 0 && box.y >= 0 && box.x + box.width <= view.width + 0.5 && box.y + box.height <= view.height + 0.5
        ? { ok: true, box } : { ok: false, box };
}

async function open(browser, width) {
    const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block', locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
    await context.route('**/*', route => {
        const request = route.request(), url = new URL(request.url()), method = request.method();
        if (url.origin !== origin) {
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
        if (response.request().method() !== 'GET' && url.origin === origin) {
            report.responses.push({ width, method: response.request().method(), path: url.pathname.replace(/[0-9a-f-]{36}/g, '{id}'), status: response.status() });
        }
    });
    await page.goto(`${origin}/login?redirect=${encodeURIComponent('/projects/' + projectId)}`, { waitUntil: 'domcontentloaded' });
    await page.locator('#email').fill(cred.email);
    await page.locator('#password').fill(cred.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await page.waitForURL(`${origin}/projects/${projectId}`, { timeout: 120000 });
    return { context, page };
}

// 画面と同じ認証（Cookie）で API を読む。応答が 200 でなければ、その状態と本文の頭を返す（数字の比較に使わない）。
async function apiJson(page, pathName) {
    return page.evaluate(async url => {
        const response = await fetch(url, { credentials: 'include' });
        const text = await response.text();
        if (!response.ok) return { __error: { status: response.status, body: text.slice(0, 200) } };
        return JSON.parse(text);
    }, pathName);
}

async function openBreakdown(page) {
    await page.getByRole('tab', { name: /内訳書を見る/ }).first().click();
    const entry = page.getByRole('button', { name: '型枠の区分と範囲', exact: true });
    await entry.waitFor({ state: 'visible', timeout: 180000 });
    return entry;
}

(async () => {
    const before = psql(`select coalesce(calculation_stale_at::text, ''), (select count(*) from members m join floors f on f.id = m.floor_id where f.project_id = p.id and m.is_confirmed and not coalesce(m.is_deleted, false)) from projects p where p.id = '${projectId}';`);
    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        const { context, page } = await open(browser, 1366);

        // 1. 内訳のタブ: 入口と、型枠合計の内訳
        const entry = await openBreakdown(page);
        const split = page.getByRole('group', { name: '型枠合計の内訳' });
        await split.waitFor({ state: 'visible', timeout: 120000 });
        const splitText = (await split.textContent()).replace(/\s+/g, ' ');
        // 比べる相手の数字は、画面が出そろってから API で読む（画面の読み込みと同時に読むと、大きい案件で打ち切られる）
        const rows = await apiJson(page, `/api/projects/${projectId}/export/internal-breakdown/rows`);
        const readable = !rows.__error && Number.isFinite(Number(rows.conventional_total));
        const wanted = !readable ? [] : [`在来型枠の合計 ${Number(rows.conventional_total).toFixed(2)}`]
            .concat((rows.separate_classes || []).map(item => `${item.name} ${Number(item.formwork_area).toFixed(2)}`));
        record('内訳のタブに、型枠合計の内訳（在来型枠の合計・別の行の区分）が API と同じ数字で出る',
            readable && wanted.length >= 2 && wanted.every(text => splitText.includes(text)),
            { shown: splitText.slice(0, 300), wanted, api_error: rows.__error ?? null });
        // 既定の配置（表を広げていない）で、入口のボタンと内訳の行が画面の中に見えている（下端で切れていない）
        const entryFit = await inViewport(page, entry), splitFit = await inViewport(page, split);
        record('入口のボタンと型枠合計の内訳が、既定の配置で画面の中に見える（1366×900）', entryFit.ok && splitFit.ok,
            { entry: entryFit.box, split: splitFit.box });
        await shot(page, 'classes-breakdown-1366.png');
        const m1366 = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
        report.overflow.push({ where: 'breakdown', width: 1366, ...m1366 });

        // 2. 画面が 1 画面に収まる
        await entry.click();
        const dialog = page.getByRole('dialog', { name: '型枠の区分と範囲' });
        await dialog.waitFor({ state: 'visible', timeout: 60000 });
        // 読み込みが終わるまで待つ（画面の中の区分の行で待つ。後ろの内訳にも同じ名前が出ているので、文字では待たない）
        await dialog.locator('li[aria-label]').first().waitFor({ state: 'visible', timeout: 180000 });
        await dialog.getByText('読み込んでいます').first().waitFor({ state: 'hidden', timeout: 180000 });
        const fit = await inViewport(page, dialog);
        const classCount = await dialog.locator('li[aria-label]').count();
        record('「型枠の区分と範囲」の画面が 1 画面に収まる（1366×900）', fit.ok, fit.box);
        await shot(page, 'classes-dialog-1366.png');
        const dialogText = (await dialog.textContent()).replace(/\s+/g, ' ');
        // 区分 6（普通・打放・足した 4）と決まり 3 が、行として出ている（名前は入力欄の中なので、行の名前で見る）
        const rowLabels = await dialog.locator('li[aria-label]').evaluateAll(items => items.map(item => item.getAttribute('aria-label')));
        record('区分の一覧と決まりが出る',
            ['普通型枠', '打放型枠', 'フェローデッキ', 'フラットデッキ', '断熱兼用型枠', '化粧打放型枠', '決まり 1', '決まり 2', '決まり 3'].every(t => rowLabels.includes(t))
            && dialogText.includes('底面'), { rows: rowLabels });

        // 3. 区分を 1 つ足して保存 → 消して保存
        await dialog.getByRole('button', { name: '区分を足す', exact: true }).click();
        const nameInput = dialog.getByRole('textbox', { name: /の名前$/ }).last();
        await nameInput.fill(TEST_CLASS);
        await dialog.getByRole('button', { name: '保存', exact: true }).click();
        await page.waitForResponse(r => r.request().method() === 'PUT' && /\/face-classes$/.test(new URL(r.url()).pathname), { timeout: 60000 });
        await sleep(1500);
        const saved = psql(`select settings->'formwork_classes' from projects where id = '${projectId}';`);
        record('足した区分が保存される', saved.includes(TEST_CLASS), { put: report.responses.filter(r => r.method === 'PUT').map(r => r.status) });
        await shot(page, 'classes-dialog-saved-1366.png');
        // 消して保存（元に戻す）
        const reopened = page.getByRole('dialog', { name: '型枠の区分と範囲' });
        if (!(await reopened.count())) { await page.getByRole('button', { name: '型枠の区分と範囲', exact: true }).click(); await reopened.waitFor({ state: 'visible' }); }
        await reopened.getByRole('button', { name: new RegExp(`${TEST_CLASS}.*を削除`) }).click();
        await reopened.getByRole('button', { name: '保存', exact: true }).click();
        await page.waitForResponse(r => r.request().method() === 'PUT' && /\/face-classes$/.test(new URL(r.url()).pathname), { timeout: 60000 });
        await sleep(1500);
        const cleaned = psql(`select settings->'formwork_classes' from projects where id = '${projectId}';`);
        record('足した区分を消して保存すると、元に戻る', !cleaned.includes(TEST_CLASS) && cleaned.includes('フェローデッキ'), null);
        const stillOpen = page.getByRole('dialog', { name: '型枠の区分と範囲' });
        if (await stillOpen.count()) await stillOpen.getByRole('button', { name: '型枠の区分と範囲を閉じる' }).click();

        // 4. 部材の指定（プロパティ）。底受けのタブの表の符号のボタンで、部材を 1 つ選ぶ
        await page.getByRole('tab', { name: '底受け', exact: true }).click();
        const memberButton = page.locator('table tbody tr td button.underline').first();
        await memberButton.waitFor({ state: 'visible', timeout: 180000 });
        await memberButton.click();
        const bottomSelect = page.getByRole('combobox', { name: '底面の区分' });
        await bottomSelect.waitFor({ state: 'visible', timeout: 60000 });
        const sideSelect = page.getByRole('combobox', { name: '側面の区分' });
        const options = await bottomSelect.locator('option').allTextContents();
        record('部材を選ぶと「側面の区分」「底面の区分」があり、案件の区分が選べる',
            (await sideSelect.count()) === 1 && ['普通型枠', '打放型枠', 'フェローデッキ'].every(t => options.some(o => o.includes(t))), options);
        const originalValue = await bottomSelect.inputValue();
        await bottomSelect.selectOption({ label: options.find(o => o.includes('化粧打放')) || options.find(o => o.includes('打放型枠')) });
        await page.waitForResponse(r => r.request().method() === 'PATCH' && /\/api\/members\//.test(new URL(r.url()).pathname), { timeout: 60000 });
        await sleep(1000);
        const withChoice = psql(`select count(*) from members m join floors f on f.id = m.floor_id where f.project_id = '${projectId}' and m.bottom_class is not null;`);
        await shot(page, 'classes-property-1366.png');
        await bottomSelect.selectOption(originalValue);
        await page.waitForResponse(r => r.request().method() === 'PATCH' && /\/api\/members\//.test(new URL(r.url()).pathname), { timeout: 60000 });
        await sleep(1000);
        const withoutChoice = psql(`select count(*) from members m join floors f on f.id = m.floor_id where f.project_id = '${projectId}' and m.bottom_class is not null;`);
        record('底面の区分を選ぶと保存され、「指定なし」へ戻せる', withChoice === '1' && withoutChoice === '0',
            { with_choice: withChoice, after_reset: withoutChoice, patch: report.responses.filter(r => r.method === 'PATCH').map(r => r.status) });
        await context.close();

        // 1920×900
        const wide = await open(browser, 1920);
        const wideEntry = await openBreakdown(wide.page);
        const wideSplit = wide.page.getByRole('group', { name: '型枠合計の内訳' });
        await wideSplit.waitFor({ state: 'visible', timeout: 120000 });
        const wideEntryFit = await inViewport(wide.page, wideEntry), wideSplitFit = await inViewport(wide.page, wideSplit);
        record('入口のボタンと型枠合計の内訳が、既定の配置で画面の中に見える（1920×900）', wideEntryFit.ok && wideSplitFit.ok,
            { entry: wideEntryFit.box, split: wideSplitFit.box });
        await shot(wide.page, 'classes-breakdown-1920.png');
        await wideEntry.click();
        const wideDialog = wide.page.getByRole('dialog', { name: '型枠の区分と範囲' });
        await wideDialog.waitFor({ state: 'visible', timeout: 60000 });
        await wideDialog.locator('li[aria-label]').first().waitFor({ state: 'visible', timeout: 180000 });
        await wideDialog.getByText('読み込んでいます').first().waitFor({ state: 'hidden', timeout: 180000 });
        const wideFit = await inViewport(wide.page, wideDialog);
        record('「型枠の区分と範囲」の画面が 1 画面に収まる（1920×900）', wideFit.ok, wideFit.box);
        await shot(wide.page, 'classes-dialog-1920.png');
        const m1920 = await wide.page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
        report.overflow.push({ where: 'dialog', width: 1920, ...m1920 });
        const mDialog1366 = report.overflow[0];
        record('横のはみ出しが無い（1366・1920）', report.overflow.every(m => m.scrollWidth <= m.innerWidth), [mDialog1366, m1920]);
        await wide.context.close();
    } finally {
        await browser.close();
    }
    const after = psql(`select coalesce(calculation_stale_at::text, ''), (select count(*) from members m join floors f on f.id = m.floor_id where f.project_id = p.id and m.is_confirmed and not coalesce(m.is_deleted, false)) from projects p where p.id = '${projectId}';`);
    record('区分の保存と部材の指定で、要再計算の印も確認済みの数も変わらない', before === after, { before, after });
    report.finished_at = new Date().toISOString();
    report.passed = report.checks.every(c => c.passed !== false) && !report.page_errors.length && !report.unexpected_writes.length
        && report.responses.every(r => r.status < 400);
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1) + '\n');
    console.log(JSON.stringify({ passed: report.passed, checks: report.checks.map(c => [c.name, c.passed]),
        responses: report.responses, page_errors: report.page_errors, unexpected_writes: report.unexpected_writes,
        console_errors: report.console_errors.length }, null, 1));
    process.exit(report.passed ? 0 : 1);
})().catch(error => {
    report.error = String(error && error.stack || error).slice(0, 1500);
    try { fs.writeFileSync(outPath, JSON.stringify(report, null, 1) + '\n'); } catch (_) { /* 書けなくても終わる */ }
    console.error(error); process.exit(2);
});
