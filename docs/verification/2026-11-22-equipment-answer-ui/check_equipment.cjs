/* 設備基礎の答えの欄（C5・2026-11-22）の実画面の確かめ。run_check.py が隔離環境（岐阜の読み直しの写し）を起こしてから呼ぶ。
 *
 *   node check_equipment.cjs <画面の URL> <資格の置き場> <結果 JSON> <案件 id>
 *
 * API へは画面の中継（<画面>/api）だけで行く。
 *   測り: GET /watch の「設備基礎がありません」の有無・推奨・注記の寸法（specs）の数
 *   1920×1080: 見落としの疑いを開く → 設備基礎の質問に答えの欄 → 最初の行が注記の寸法・階と個数を入れるまで作れない →
 *              寸法の札で行が増える → 作る（POST の中身が m・合計 3 個）→ 疑いが消え、直した記録に「作った 3 個」→
 *              GET で確かめた項目が「設備基礎の部材あり」→ 記録から取り消す → 疑いが戻る
 *   2560×1440: 開いてはみ出さない
 * 写しの図面の記録は注記の寸法を読む前の物（specs が空）なので、画面に渡る GET /watch の応答の specs だけを合成の値で
 * 埋める（指紋は変えない＝作る POST はそのまま通る）。埋めたかを結果に残す。
 * page error 0・意図しない書込 0（許すのはログイン・更新と、見張りの直す・取り消すだけ）。
 * 画面写真と結果は案件の名前が写るので、リポジトリの外（結果 JSON の置き場）に出す。
 */
'use strict';
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module');
const assert = require('node:assert/strict');

const req = Module.createRequire(path.join(process.env.FW_FRONT_MODULES || '/tmp/fw-c4ui/frontend', 'package.json'));
const { chromium } = req('@playwright/test');

const [uiUrl, credDir, outPath, pid] = process.argv.slice(2);
const ui = new URL(uiUrl);
assert(ui.hostname === '127.0.0.1', '手元の隔離環境だけ');
assert(!['3800', '8800', '4041'].includes(ui.port), '公開中の環境には送らない');
const cred = JSON.parse(fs.readFileSync(path.join(credDir, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const KEY = 'expected_equipment';
const SPECS = [{ width_mm: 600, depth_mm: 600, height_mm: 600, notes: 24 }, { width_mm: null, depth_mm: null, height_mm: 200, notes: 6 }];
const ALLOWED = [[/^\/api\/auth\/(login|refresh)$/, 'POST'], [/^\/api\/projects\/[0-9a-f-]{36}\/watch\/fixes$/, 'POST'],
    [/^\/api\/projects\/[0-9a-f-]{36}\/watch\/fixes\/[0-9a-f-]{36}\/undo$/, 'POST']];
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const report = { started_at: new Date().toISOString(), checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], screenshots: [], public_measure: null, specs_injected: false, sent: null };
function record(name, passed, detail) {
    report.checks.push({ name, passed: !!passed, detail: detail ?? null });
    console.log(`${passed ? 'PASS' : 'FAIL'} ${name} ${detail ? JSON.stringify(detail).slice(0, 300) : ''}`);
}

async function open(browser, width, height) {
    const context = await browser.newContext({ viewport: { width, height }, serviceWorkers: 'block', locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
    await context.route('**/*', async route => {
        const request = route.request(), url = new URL(request.url()), method = request.method();
        if (url.origin !== ui.origin) {
            if (/fonts\.googleapis\.com/.test(url.hostname)) return route.fulfill({ status: 200, contentType: 'text/css', body: '' });
            return route.abort();
        }
        if (method === 'GET') {
            if (!/\/watch$/.test(url.pathname)) return route.continue();
            // 写しの記録に注記の寸法が無ければ、画面に渡る応答の specs だけを合成の値で埋める
            const response = await route.fetch();
            const body = await response.json();
            const row = (body.suspicions || []).find(r => r.key === KEY);
            if (row && row.fix && row.fix.equipment && !(row.fix.specs || []).length) {
                row.fix.specs = SPECS;
                report.specs_injected = true;
            }
            return route.fulfill({ response, json: body });
        }
        const shown = url.pathname.replace(/[0-9a-f-]{36}/g, '{id}');
        report.non_get_requests.push({ width, method, path: shown });
        if (ALLOWED.some(([pattern, allowed]) => allowed === method && pattern.test(url.pathname))) return route.continue();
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
    await page.waitForFunction(() => !document.body.innerText.includes('No Project'), null, { timeout: 300000 });
    await sleep(3000);
    return { context, page };
}

async function shot(page, name) {
    const file = path.join(outDir, `equipment-${name}.png`);
    await page.screenshot({ path: file });
    report.screenshots.push(file);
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

async function overflow(page) {
    return page.evaluate(key => {
        const dialog = document.querySelector('[data-testid="watch-dialog"]');
        const box = dialog.getBoundingClientRect();
        const card = document.querySelector(`[data-testid="watch-suspicion"][data-key="${key}"]`);
        const form = card && card.querySelector('[data-testid="watch-equipment"]');
        return { doc: document.documentElement.scrollWidth <= window.innerWidth,
            inside: box.left >= 0 && box.top >= 0 && box.right <= window.innerWidth && box.bottom <= window.innerHeight,
            form: !!form && form.scrollWidth <= form.clientWidth + 1 && card.scrollWidth <= card.clientWidth + 1,
            form_width: form ? Math.round(form.getBoundingClientRect().width) : null, width: Math.round(box.width) };
    }, KEY);
}

(async () => {
    const login = await fetch(ui.origin + '/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cred.email, password: cred.password }) });
    assert.equal(login.status, 200, 'ログインできない');
    const headers = { 'Content-Type': 'application/json', Cookie: login.headers.getSetCookie().map(c => c.split(';')[0]).join('; ') };
    const watchNow = async () => {
        const started = Date.now();
        const response = await fetch(`${ui.origin}/api/projects/${pid}/watch`, { headers });
        assert.equal(response.status, 200, 'GET /watch');
        return { data: await response.json(), seconds: (Date.now() - started) / 1000 };
    };
    const before = await watchNow();
    const row = before.data.suspicions.find(r => r.key === KEY);
    report.public_measure = { seconds: before.seconds, suspicions: before.data.suspicions.length, equipment: row ? {
        state: row.state, recommended: row.recommended, fix_equipment: !!(row.fix && row.fix.equipment),
        specs: ((row.fix && row.fix.specs) || []).length, details: (row.details || []).length } : null };
    console.log('measure', JSON.stringify(report.public_measure));
    record('GET に「設備基礎がありません」があり、寸法を答えて作れる', !!row && !!(row.fix && row.fix.equipment), report.public_measure.equipment);

    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        {
            const { context, page } = await open(browser, 1920, 1080);
            const dialog = await openWatch(page);
            const card = dialog.locator(`[data-testid="watch-suspicion"][data-key="${KEY}"]`);
            const form = card.getByTestId('watch-equipment');
            await form.scrollIntoViewIfNeeded();
            record('設備基礎の質問に答えの欄がある', await form.count() === 1);
            const box = await overflow(page);
            record('1920×1080 ではみ出さない', box.doc && box.inside && box.form, box);
            const width1 = await form.getByLabel('1 行目の幅（mm）').inputValue();
            const height1 = await form.getByLabel('1 行目の高さ（mm）').inputValue();
            record('最初の行が注記の一番多い寸法', width1 === '600' && height1 === '600', { width1, height1, injected: report.specs_injected });
            await shot(page, '1920-before');
            const create = form.getByTestId('watch-equipment-create');
            record('階と個数を入れるまで作れない', await create.isDisabled());
            const floors = await form.getByLabel('1 行目の階').locator('option').allTextContents();
            const first = floors.includes('1F') ? '1F' : floors[1];
            await form.getByLabel('1 行目の階').selectOption({ label: first });
            await form.getByLabel('1 行目の個数').fill('2');
            await form.getByTestId('watch-equipment-spec').nth(1).click();
            record('寸法の札で行が増える', await form.getByTestId('watch-equipment-row').count() === 2);
            await form.getByLabel('2 行目の階').selectOption({ label: first });
            await form.getByLabel('2 行目の幅（mm）').fill('1200');
            await form.getByLabel('2 行目の奥行（mm）').fill('800');
            await form.getByLabel('2 行目の個数').fill('1');
            const label = await create.textContent();
            record('合計の個数が出て作れる', !(await create.isDisabled()) && label.includes('合計 3 個'), label);
            await shot(page, '1920-filled');
            const posted = page.waitForResponse(r => r.request().method() === 'POST' && /\/watch\/fixes$/.test(new URL(r.url()).pathname),
                { timeout: 900000 });
            await create.click();
            const response = await posted;
            const sent = JSON.parse(response.request().postData() || '{}');
            report.sent = { key: sent.key, equipment: (sent.equipment || []).map(e => ({ ...e, floor_id: e.floor_id ? '{floor}' : null })) };
            const values = (sent.equipment || []).map(e => [e.width_m, e.depth_m, e.height_m, e.count].join(','));
            record('作る POST が 200・中身が m', response.status() === 200
                && JSON.stringify(values) === JSON.stringify(['0.6,0.6,0.6,2', '1.2,0.8,0.2,1']), { status: response.status(), values });
            const toast = page.locator('[data-sonner-toast]').filter({ hasText: '3 個を作りました' });
            await toast.first().waitFor({ timeout: 60000 }).catch(() => {});
            record('作ったと知らせる（3 個）', await toast.count() > 0);
            const fixes = dialog.getByTestId('watch-fixes');
            await fixes.waitFor({ timeout: 60000 }).catch(() => {});
            const undoButton = fixes.getByRole('button', { name: '取り消す（作った 3 個を消す）' });
            record('疑いが消え、直した記録に「作った 3 個」', await card.count() === 0 && await undoButton.count() === 1,
                { card: await card.count(), undo: await undoButton.count() });
            const after = await watchNow();
            const check = (after.data.checks || []).find(c => c.watch === KEY);
            record('GET の確かめた項目が「設備基礎の部材あり」', !after.data.suspicions.some(r => r.key === KEY)
                && check && check.result === 'ok', check);
            await fixes.scrollIntoViewIfNeeded();
            await shot(page, '1920-created');
            const undone = page.waitForResponse(r => r.request().method() === 'POST' && /\/undo$/.test(new URL(r.url()).pathname),
                { timeout: 900000 });
            await undoButton.click();
            const undoResponse = await undone;
            await card.waitFor({ timeout: 120000 }).catch(() => {});
            record('取り消すと疑いが戻る', undoResponse.status() === 200 && await card.count() === 1, { status: undoResponse.status() });
            const back = await watchNow();
            record('取り消した後の GET に疑いが戻る', back.data.suspicions.some(r => r.key === KEY));
            await context.close();
        }
        {
            const { context, page } = await open(browser, 2560, 1440);
            const dialog = await openWatch(page);
            await dialog.locator(`[data-testid="watch-suspicion"][data-key="${KEY}"]`).getByTestId('watch-equipment').scrollIntoViewIfNeeded();
            const box = await overflow(page);
            record('2560×1440 ではみ出さない', box.doc && box.inside && box.form, box);
            await shot(page, '2560');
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
