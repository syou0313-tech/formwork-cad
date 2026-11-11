/* 伏図 1 枚の読み方で読んだ部材を、読取確認の画面だけで確認できることの実画面確認（2026-11-12・計画の追記 3 の確認 C）。
 *
 *   FWQO_STATE_DIR=<live_stack の状態> node check-confirm-ui.cjs <画面の URL> <案件 ID> <階の名前> <DB のコンテナ名> <結果 JSON>
 *
 * 相手は、実際の AI で読んだ伏図 1 枚の結果（69 部材）を入れた隔離環境の案件。人がする操作を、そのまま画面で行う:
 *   1. 読取確認を開く（1366×900）。天端が「未入力」の基礎梁の行に、天端 0 を入れる
 *      （「他の基礎梁 N 符号にも 0 を入れますか」が出たら「入れる」）
 *   2. 「問題のない N 符号を確認」「注意の N 符号も確認」を押す
 *   3. 確かめる: 天端を入れた基礎梁のうち、寸法がそろっている部材がすべて確認済みになり、原図の根拠の登録が要る項目が
 *      0 で、数量を止めていない（API の部材の状態と DB）。寸法が足りない部材は確認済みにならない。
 *      「原図の根拠を登録する項目があるので、ここでは確認していません」の知らせは出ない（この図面には登録が要る項目が無い）
 *   4. 1920×900 でも開いて、表と確認のボタンが画面の中にあり、横のはみ出しが無い
 *   検査（読取確認の知らせ）を読み込んでいる間は、確認のボタンが止まり「検査を読み込んでいます…」が出る（2026-11-12 の直し）。
 *   数を読む前に、その知らせが消えるのを待つ
 *   page error 0・意図しない書込 0（許すのは、ログイン・更新と、部材のまとめての保存 PATCH …/members/batch だけ）
 *
 * 画面は確かめる版のイメージのコンテナ、API・DB は live_stack.py の隔離環境。AI は使わない。
 * 図面が画面写真に写るので、画面写真は repo に置かず、結果 JSON と同じ非公開の場所へ出す。
 */
'use strict';
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module');
const { execFileSync } = require('child_process');
const assert = require('node:assert/strict');

const root = path.resolve(__dirname, '../../..'), front = path.join(root, 'frontend');
const req = Module.createRequire(path.join(front, 'package.json'));
const { chromium } = req('@playwright/test');

const [baseUrl, projectId, floorName, dbContainer, outPath] = process.argv.slice(2);
const base = new URL(baseUrl);
assert(/^(127\.0\.0\.1|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|192\.168\.\d+\.\d+)$/.test(base.hostname), '画面の URL は手元・コンテナの内部アドレスだけ');
assert(!['3800', '8800', '4041'].includes(base.port), '公開中の環境には送らない');
assert(/^fwrr-stack-[0-9a-f]{8}-db$/.test(dbContainer), 'DB は隔離環境のコンテナだけ');
assert(/^[0-9a-f-]{36}$/.test(projectId));
const origin = base.origin;
const cred = JSON.parse(fs.readFileSync(path.join(process.env.FWQO_STATE_DIR, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const BATCH = /^\/api\/floors\/[0-9a-f-]{36}\/members\/batch$/;
const ALLOWED_WRITES = [
    [/^\/api\/auth\/(login|refresh)$/, 'POST'],
    [BATCH, 'PATCH'],
];

function psql(sql) {
    return execFileSync('docker', ['exec', '-i', dbContainer, 'psql', '-U', 'postgres', '-d', 'formwork_rr', '-At', '-F', '|', '-v', 'ON_ERROR_STOP=1'],
        { input: sql, encoding: 'utf8' }).trim();
}
const report = { started_at: new Date().toISOString(), floor: floorName, checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], responses: [], screenshots: [], toasts: [] };
function record(name, passed, detail) { report.checks.push({ name, passed, detail: detail ?? null }); }
async function shot(page, name) {
    await page.screenshot({ path: path.join(outDir, name) });
    report.screenshots.push(name);
}
async function inViewport(page, locator) {
    const box = await locator.boundingBox();
    const view = page.viewportSize();
    return { ok: !!box && box.x >= 0 && box.y >= 0 && box.x + box.width <= view.width + 0.5 && box.y + box.height <= view.height + 0.5, box };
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
            report.responses.push({ width, method: response.request().method(),
                path: url.pathname.replace(/[0-9a-f-]{36}/g, '{id}'), status: response.status() });
        }
    });
    await page.goto(`${origin}/login?redirect=${encodeURIComponent('/projects/' + projectId)}`, { waitUntil: 'domcontentloaded' });
    await page.locator('#email').fill(cred.email);
    await page.locator('#password').fill(cred.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await page.waitForURL(`${origin}/projects/${projectId}`, { timeout: 120000 });
    await page.goto(`${origin}/projects/${projectId}/review`, { waitUntil: 'domcontentloaded' });
    // 階が 1 つだけの案件には、階の選択が出ない（その階を開く）
    await page.locator('tr[data-review-row]').first().waitFor({ state: 'visible', timeout: 180000 });
    const floorSelect = page.getByRole('combobox', { name: '階' });
    if (await floorSelect.count()) {
        await floorSelect.selectOption({ label: floorName });
        await page.locator('tr[data-review-row]').first().waitFor({ state: 'visible', timeout: 180000 });
    }
    return { context, page };
}

const CHECKS_LOADING = '検査を読み込んでいます…（読み込むまで確認できません）';
async function checksLoaded(page) {
    await page.getByText(CHECKS_LOADING).waitFor({ state: 'detached', timeout: 120000 });
    await page.waitForTimeout(300);
}

async function members(page, floorId) {
    return page.evaluate(async url => {
        const response = await fetch(url, { credentials: 'include' });
        return response.ok ? (await response.json()).members : { __error: response.status };
    }, `/api/floors/${floorId}/members`);
}
async function summary(page) {
    // 見出しの「要修正 N ／ 注意 N ／ 確認待ち N ／ 確認済み N」（表の行の状態の文字には数が続かない）
    const text = (await page.locator('main[aria-label="読取確認画面"]').textContent()).replace(/\s+/g, ' ');
    const pick = label => { const m = text.match(new RegExp(`${label} (\\d+)`)); return m ? Number(m[1]) : null; };
    const buttons = await page.getByRole('button', { name: /符号を確認$|符号も確認$/ }).allTextContents();
    return { fix: pick('要修正'), warn: pick('注意'), waiting: pick('確認待ち'), confirmed: pick('確認済み'), buttons };
}
const positive = value => typeof value === 'number' && Number.isFinite(value) && value > 0;
const waitBatch = page => page.waitForResponse(r => r.request().method() === 'PATCH' && BATCH.test(new URL(r.url()).pathname), { timeout: 120000 });

(async () => {
    const floorId = psql(`select id from floors where project_id = '${projectId}' and name = '${floorName.replace(/'/g, "''")}';`);
    assert(/^[0-9a-f-]{36}$/.test(floorId), '階が見つかりません');
    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        const { context, page } = await open(browser, 1366);
        page.on('console', message => { if (/確認しました|確認していません|入れますか/.test(message.text())) report.toasts.push(message.text().slice(0, 200)); });
        const loadingSeen = await page.getByText(CHECKS_LOADING).isVisible().catch(() => false);
        const loadingButtonDisabled = loadingSeen
            ? await page.getByRole('button', { name: /符号を確認$/ }).isDisabled().catch(() => null) : null;
        await checksLoaded(page);
        report.loading = { seen: loadingSeen, bulk_button_disabled_while_loading: loadingButtonDisabled };
        const before = await members(page, floorId);
        assert(Array.isArray(before), '部材を読めません');
        const startSummary = await summary(page);
        report.before = { members: before.length, confirmed: before.filter(m => m.input_status && m.input_status.is_confirmed).length,
            blocking: before.filter(m => m.input_status && m.input_status.quantity_blocking).length,
            registration_items: before.reduce((n, m) => n + (((m.input_status || {}).evidence_review || {}).issues || [])
                .filter(i => i.resolution_kind !== 'typed_input' && !i.resolved).length, 0), summary: startSummary };
        await shot(page, 'confirm-before-1366.png');

        // 1. 天端が未入力の基礎梁の行（寸法がそろっている符号）に、天端 0 を入れる
        const beams = before.filter(m => m.type === 'FGB' && !m.is_deleted);
        const complete = beams.filter(m => ['width', 'depth', 'height'].every(k => positive(m[k])));
        const byName = {};
        for (const m of beams) (byName[m.name] = byName[m.name] || []).push(m);
        const target = Object.keys(byName).find(name => byName[name].every(m => ['width', 'depth', 'height'].every(k => positive(m[k]))));
        assert(target, '寸法のそろった基礎梁の符号がありません');
        const rowId = await page.evaluate(name => {
            for (const row of document.querySelectorAll('tr[data-review-row]')) {
                const label = row.querySelector('span.font-semibold');
                if (label && label.textContent.trim() === name && row.textContent.includes('基礎梁')) return row.getAttribute('data-review-row');
            }
            return null;
        }, target);
        assert(rowId, `行が見つかりません: ${target}`);
        const row = page.locator(`tr[data-review-row="${rowId}"]`);
        const topCell = row.locator('td[data-ss-cell]').nth(3);
        const topBefore = (await topCell.textContent()).trim();
        let saved = waitBatch(page);
        await topCell.click();
        await page.keyboard.type('0');
        await page.keyboard.press('Enter');
        const firstSave = await saved;
        // 同じ種類の、天端が空いている符号にも入れる（画面の知らせの「入れる」）
        const fillOthers = page.getByRole('button', { name: '入れる', exact: true });
        let othersFilled = false;
        if (await fillOthers.isVisible({ timeout: 8000 }).catch(() => false)) {
            saved = waitBatch(page);
            await fillOthers.click();
            const secondSave = await saved;
            othersFilled = secondSave.status() === 200;
        }
        await page.waitForTimeout(1500);
        await checksLoaded(page);
        const afterTop = await summary(page);
        record('天端が「未入力」の基礎梁の行に天端を入れると保存され（同じ種類の空いている符号にも入れられる）、確認のボタンに数が出る',
            topBefore === '未入力' && firstSave.status() === 200 && othersFilled
            && afterTop.buttons.some(text => /[1-9]\d* 符号/.test(text)),
            { target, top_before: topBefore, first_save: firstSave.status(), others_filled: othersFilled, summary: afterTop });
        await shot(page, 'confirm-after-top-1366.png');

        // 2. まとめて確認する
        const confirmations = [];
        for (const label of [/^問題のない [1-9]\d* 符号を確認$/, /^注意の [1-9]\d* 符号も確認$/]) {
            const button = page.getByRole('button', { name: label });
            if (await button.count() === 0 || !(await button.isEnabled())) continue;
            saved = waitBatch(page);
            await button.click();
            const response = await saved;
            confirmations.push({ label: String(label), status: response.status(), sent: (response.request().postDataJSON().items || []).length });
            await page.waitForTimeout(1500);
            await checksLoaded(page);
        }
        await page.waitForTimeout(1500);
        await checksLoaded(page);
        const after = await members(page, floorId);
        const afterSummary = await summary(page);
        const beamsAfter = after.filter(m => m.type === 'FGB' && !m.is_deleted);
        const completeIds = new Set(complete.map(m => m.id));
        const confirmedBeams = beamsAfter.filter(m => m.input_status && m.input_status.is_confirmed);
        const unexpected = confirmedBeams.filter(m => !completeIds.has(m.id));
        const notConfirmed = beamsAfter.filter(m => completeIds.has(m.id) && !(m.input_status && m.input_status.is_confirmed));
        const leftover = confirmedBeams.flatMap(m => ((m.input_status.evidence_review || {}).issues || []).filter(i => !i.resolved));
        const dbConfirmed = Number(psql(`select count(*) from members where floor_id = '${floorId}' and type = 'FGB' and is_confirmed and not coalesce(is_deleted, false);`));
        record('寸法のそろった基礎梁がすべて画面の確認で確認済みになり、AI が読めなかった項目も解決して数量を止めていない（寸法が足りない基礎梁は確認済みにならない）',
            confirmations.length > 0 && confirmations.every(c => c.status === 200)
            && notConfirmed.length === 0 && unexpected.length === 0 && leftover.length === 0 && dbConfirmed === complete.length
            && confirmedBeams.every(m => m.input_status.quantity_blocking === false && m.input_status.evidence_review.pending_count === 0),
            { confirmations, complete_beams: complete.length, confirmed_beams: confirmedBeams.length, db_confirmed: dbConfirmed,
                not_confirmed: notConfirmed.map(m => m.name), unexpected: unexpected.map(m => m.name), leftover_items: leftover.length,
                beams_missing_dimensions: beams.length - complete.length, summary: afterSummary });
        const needsEvidenceToast = await page.getByText(/原図の根拠を登録する項目があるので、ここでは確認していません/).count();
        record('検査を読み込んでいる間は「検査を読み込んでいます…」が出て、確認のボタンが止まっている（見えた時だけ。読み込みが速いと見えない）',
            !report.loading.seen || report.loading.bulk_button_disabled_while_loading === true, report.loading);
        record('「原図の根拠を登録する項目があるので、ここでは確認していません」の知らせは出ない（この図面には登録が要る項目が無い）', needsEvidenceToast === 0,
            { count: needsEvidenceToast, registration_items_before: report.before.registration_items });
        await shot(page, 'confirm-after-1366.png');
        const scroll = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
        const bar = await inViewport(page, page.getByRole('button', { name: /符号を確認$/ }));
        record('1366×900 で、確認のボタンが画面の中にあり、横のはみ出しが無い', bar.ok && scroll.scrollWidth <= scroll.innerWidth, { bar: bar.box, scroll });
        await context.close();

        // 4. 1920×900
        const wide = await open(browser, 1920);
        await checksLoaded(wide.page);
        const wideSummary = await summary(wide.page);
        const wideBar = await inViewport(wide.page, wide.page.getByRole('button', { name: /符号を確認$/ }));
        const wideHead = await inViewport(wide.page, wide.page.locator('section[aria-label="部材の表"] thead').last());
        const wideScroll = await wide.page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
        record('1920×900 でも、検査を読んだ後の数（要修正・注意・確認待ち・確認済み）が同じで、確認のボタンと表の見出しが画面の中にあり、横のはみ出しが無い',
            ['fix', 'warn', 'waiting', 'confirmed'].every(key => wideSummary[key] === afterSummary[key]) && wideBar.ok && wideHead.ok && wideScroll.scrollWidth <= wideScroll.innerWidth,
            { summary: wideSummary, bar: wideBar.box, head: wideHead.box, scroll: wideScroll });
        await shot(wide.page, 'confirm-after-1920.png');
        await wide.context.close();
    } finally {
        await browser.close();
    }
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
