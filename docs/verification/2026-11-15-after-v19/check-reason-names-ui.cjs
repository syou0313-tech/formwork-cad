/* 計算詳細の根拠の種類の名前と、同じ種類の行のまとまりの実画面確認（2026-11-15・反映の後すぐの小さな段）。

 * 元にした道具: ../2026-11-14-lowest-column/check-lowest-column-ui.cjs（読み込み・ログイン・書込の見張りは同じ）。
 * 合成の案件（柱 C1 と基礎梁 4 本）を API で作り、HTTP → 処理担当で計算し、計算詳細の計算根拠を 1366・1920 で見る:
 *   1. API: 計算根拠の行ごとに type_label（日本語の名前）があり、英語の種類の名前を名前に使っていない
 *   2. 画面: 種類の名前が日本語（formwork_b・geometry_volume_before_openings などが見えない）
 *   3. 画面: 同じ種類が続く行は「型枠（形の計算） N 件」のように 1 つにまとまり、開くと中身が見える
 *   4. page error 0・意図しない書込 0
 *
 * 以下は元の道具の説明（流用した部分の前提）:
 *
 *   node check-lowest-column-ui.cjs <画面の URL> <API の URL> <状態ディレクトリ> <結果 JSON>
 *
 * 隔離環境（../2026-11-11-quantity-options/isolated_stack.py）の API と処理担当、確かめる版の画面のイメージのコンテナを相手に、
 * 1366×900 と 1920×900 で確かめる。合成の案件（1F の柱 C1 1.0×1.0・高さ 4.0 と、柱の 4 面で終わる基礎梁 4 本。
 * 東の FG-E だけ天端 1FL-650・ほかは 1FL-400・成 1.5・独立基礎は無い）を API で作り、HTTP → 処理担当で計算する。
 * AI と顧客の図面は使わない。
 *   1. 計算の後の採用値: 柱 C1 は基礎梁上面 -0.400 から、基礎柱は基礎梁の一番低い下端 -2.150 まで（6.15m × 周長 4.0＝24.60㎡・6.150m³。
 *      基礎梁の端 0.75㎡ ずつは 1.0㎡ 以下なので引かない）
 *   2. 計算の根拠に lowest_column の行（「基礎梁上面から（基準 第4編第1章第2節(2)）・基礎柱: 基礎が入力に無い…」）
 *   3. 見張りの問い「柱のまわりの基礎梁の天端が 2 通り以上の柱 1 本（1F）」「基礎（独立基礎・杭の頭の基礎）が入力に無い柱 1 本（1F）」
 *   4. 画面: 積算の設定の「最下階の柱と基礎柱」（選択肢 3 つ・既定の基準どおり・「最下階の柱」「基礎柱」の 1 行の説明）
 *   5. 画面: 見張りの欄に 3 の 2 つの問いと選択肢・答えると何㎡ 変わるか・答えると要再計算になる事・1 画面に収まる
 *      （基準どおりの設定では、天端が 2 通りの答えは合計を変えないので「推奨で進めたもの」の欄に出る）
 *   6. 画面: 計算詳細の計算根拠に「最下階の柱・基礎柱」の行（区分ごとの行: 最下階の柱・基礎柱の高さとコンクリート、
 *      同じ柱の形の計算の根拠から区分ごとの型枠 1.60㎡・7.00㎡）
 *   6b. 画面の文（壁打ち 2026-11-14 の 4 点）: 「約 0〜0㎡」がどこにも無い・見込みが 0 の問いは文・選択肢に効き目（柱の量）・
 *      問いの本文は 3 行で最後に基準の条文・言葉の説明は 1 回
 *   7. 操作（1920 だけ・壁打ち 2026-11-14）: 「基礎柱は数えない」と答える（知らせは「要再計算です」・「面積は変わりません」と
 *      言わない）→ 要再計算 → 再計算で 17.60㎡（案件の型枠の合計の減りは柱の 7.00㎡ 以下＝基礎梁の小口が戻る）→ 「答えを外す」→
 *      要再計算 → 24.60㎡ に戻る。積算の設定を「柱は階の床から」で保存 → 要再計算 → 16.00㎡ → 「既定に戻す」→ 24.60㎡
 *   8. page error 0・意図しない書込 0（表示の確かめはログイン・更新だけ。7 の操作の間だけ答えと設定の保存を許す）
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
    // 手元の隔離環境だけ。公開中の環境のポートには送らない
    assert(url.hostname === '127.0.0.1', '手元の隔離環境だけ');
    assert(!['3800', '8800', '4041'].includes(url.port), '公開中の環境には送らない');
}
const cred = JSON.parse(fs.readFileSync(path.join(stateDir, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const ALLOWED_WRITES = [[/^\/api\/auth\/(login|refresh)$/, 'POST']];
// 7 の操作の間だけ許す書込（見張りの答えの保存・積算の設定の保存）
const INTERACTION_WRITES = [[/^\/api\/projects\/[0-9a-f-]+\/watch\/answers$/, 'PUT'], [/^\/api\/projects\/[0-9a-f-]+$/, 'PUT']];
let interactive = false;
const MIXED_KEY = 'lowest_column:mixed_tops:1F', NO_FOUNDATION_KEY = 'lowest_column:no_foundation:1F';
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const report = { started_at: new Date().toISOString(), checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], screenshots: [] };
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
        if (interactive && INTERACTION_WRITES.some(([pattern, allowed]) => allowed === method && pattern.test(url.pathname))) {
            return route.continue();
        }
        report.unexpected_writes.push({ width, method, path: shown });
        return route.abort();
    });
    const page = await context.newPage();
    page.on('pageerror', error => report.page_errors.push({ width, message: String(error.message).slice(0, 400) }));
    page.on('console', message => { if (message.type() === 'error') report.console_errors.push({ width, text: message.text().slice(0, 240) }); });
    await page.goto(`${ui.origin}/login?redirect=${encodeURIComponent('/projects/' + projectId)}`, { waitUntil: 'domcontentloaded' });
    await page.locator('#email').fill(cred.email);
    await page.locator('#password').fill(cred.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await page.waitForURL(`${ui.origin}/projects/${projectId}`, { timeout: 120000 });
    await page.waitForSelector('.spreadsheet-body', { timeout: 120000 });
    await sleep(1500);
    return { context, page };
}

async function fits(page, box, width) {
    const rect = await box.boundingBox();
    return Boolean(rect && rect.y >= 0 && rect.y + rect.height <= 900 && rect.x + rect.width <= width
        && !(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)));
}

async function recalculate(projectId) {
    const started = await call('POST', `/api/projects/${projectId}/calculation/recalc`);
    assert([200, 202].includes(started.status), JSON.stringify(started.json));
    let task = null;
    for (let i = 0; i < 150; i += 1) {
        task = (await call('GET', `/api/spatial-calc/tasks/${started.json.task_id}`)).json;
        if (task && ['COMPLETED', 'FAILED'].includes(String(task.status).toUpperCase())) break;
        await sleep(2000);
    }
    return task?.status;
}

async function columnArea(projectId) {
    const calc = (await call('GET', `/api/projects/${projectId}/calculation`)).json;
    // 計算の結果は details（部材ごと・formwork_area は採用値）。backend/src/services/calculation_service.py の get_formwork_report
    return (calc?.details || []).find(row => row.type === 'COL' && row.name === 'C1')?.formwork_area ?? null;
}

// 案件の型枠とコンクリートの合計（部材ごとの採用値の和）と、種類ごとの型枠（選択肢の量が「柱の分」で、合計の変わりは
// それ以下であることを確かめる）
async function projectTotals(projectId) {
    const calc = (await call('GET', `/api/projects/${projectId}/calculation`)).json;
    const rows = calc?.details || [];
    const sum = (list, field) => Math.round(list.reduce((total, row) => total + (Number(row[field]) || 0), 0) * 1000) / 1000;
    return { formwork: sum(rows, 'formwork_area'), concrete: sum(rows, 'concrete_volume'),
             column: sum(rows.filter(row => row.type === 'COL'), 'formwork_area'),
             beams: sum(rows.filter(row => row.type === 'FGB'), 'formwork_area') };
}

async function staleReason(projectId) {
    return (await call('GET', `/api/projects/${projectId}`)).json?.calculation_stale_reason ?? null;
}

// 押して、その書き込みの応答が返るまで待つ（見張りの答えは見張りを 2 回流すので、決まった秒数の待ちでは間に合わない
// ことがある・2026-11-14 の 1 回目の流しで要再計算の理由を空で読んだ）
async function clickAndWait(page, locator, test) {
    const [response] = await Promise.all([
        page.waitForResponse(test, { timeout: 120000 }),
        locator.click(),
    ]);
    await sleep(500);
    lastWrite = { status: response.status(), body: (() => { try { return response.request().postDataJSON(); } catch { return null; } })() };
    return response.status();
}
let lastWrite = null;
const isAnswer = r => r.url().includes('/watch/answers') && r.request().method() === 'PUT';
const isProjectUpdate = projectId => r => new URL(r.url()).pathname === `/api/projects/${projectId}`
    && ['PUT', 'PATCH'].includes(r.request().method());

async function shot(page, name) {
    await page.screenshot({ path: path.join(outDir, name) });
    report.screenshots.push(name);
}

async function openWatch(page) {
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.waitForSelector('.spreadsheet-body', { timeout: 120000 });
    await sleep(1000);
    await page.getByTitle('積算準備の状態（クリックで詳細）').first().click();
    const watchItem = page.locator('[data-readiness-key="watch_suspicions"]').first();
    await watchItem.waitFor({ state: 'visible', timeout: 60000 });
    await watchItem.getByRole('button', { name: '見落としの疑いを開く' }).click();
    const dialog = page.getByTestId('watch-dialog');
    await dialog.waitFor({ state: 'visible', timeout: 30000 });
    await sleep(800);
    return dialog;
}


const ENGLISH = ['formwork_b', 'formwork_b_error', 'geometry_volume_before_openings', 'opening_deduction', 'lowest_column'];

async function main() {
    const login = await fetch(api.origin + '/api/auth/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cred.email, password: cred.password }) });
    assert.equal(login.status, 200);
    const cookie = (login.headers.getSetCookie?.() ?? []).map(c => c.split(';')[0]).join('; ');
    const token = (await login.json()).access_token;
    headers = { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(cookie ? { Cookie: cookie } : {}) };

    const project = await call('POST', '/api/projects', { name: '計算根拠の名前の確かめ（合成）' });
    assert.equal(project.status, 200, JSON.stringify(project.json));
    const projectId = project.json.id;
    const floor = (project.json.floors || []).find(item => item.name === '1F');
    assert(floor, '既定の階 1F が無い');
    const add = async body => {
        const made = await call('POST', `/api/floors/${floor.id}/members`, body);
        assert.equal(made.status, 200, JSON.stringify(made.json));
        return made.json;
    };
    await add({ type: 'COL', name: 'C1', width: 1.0, depth: 1.0, height: 4.0, pos_x: 0, pos_y: 0, pos_z: 2.0 });
    const beams = [['FG-E', 2.0, 0, 3.0, 0.5, -0.65], ['FG-W', -2.0, 0, 3.0, 0.5, -0.40],
                   ['FG-N', 0, 2.0, 0.5, 3.0, -0.40], ['FG-S', 0, -2.0, 0.5, 3.0, -0.40]];
    for (const [name, x, y, width, depth, top] of beams) {
        await add({ type: 'FGB', name, width, depth, height: 1.5, pos_x: x, pos_y: y, pos_z: top - 0.75 });
    }
    const status = await recalculate(projectId);
    record('HTTP → 処理担当の計算が終わる', String(status).toUpperCase() === 'COMPLETED', { status });

    const reasons = (await call('GET', `/api/projects/${projectId}/calculation-reasons`)).json?.reasons || [];
    const types = [...new Set(reasons.map(r => r.calculation_type))].sort();
    const labels = Object.fromEntries(reasons.map(r => [r.calculation_type, r.type_label]));
    record('API: 計算根拠の行ごとに日本語の名前（type_label）があり、英語の種類の名前を名前に使わない',
        reasons.length > 0 && reasons.every(r => r.type_label && !/[A-Za-z]/.test(r.type_label)), { types, labels });

    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        for (const width of [1366, 1920]) {
            const { context, page } = await open(browser, width, projectId);
            await page.getByLabel('計算詳細を開く').first().click();
            await page.getByText('最下階の柱・基礎柱', { exact: true }).first().waitFor({ state: 'visible', timeout: 60000 });
            await sleep(500);
            const badges = await page.locator('[data-testid="calculation-reason"] span.rounded').allTextContents();
            const groupSummaries = await page.locator('[data-testid="calculation-reason-group"] summary').allTextContents();
            record(`画面: 計算根拠の種類の名前が日本語で、英語の種類の名前が見えない（${width}）`,
                badges.length > 0 && ENGLISH.every(name => !badges.includes(name))
                && badges.some(text => text === '最下階の柱・基礎柱'),
                { badges: [...new Set(badges)] });
            record(`画面: 同じ種類が続く行は件数つきの 1 つにまとまる（${width}）`,
                groupSummaries.length > 0 && groupSummaries.every(text => /^\S.* \d+ 件$/.test(text.trim())),
                { groupSummaries });
            await shot(page, `calculation-detail-names-${width}.png`);
            if (groupSummaries.length > 0) {
                const group = page.locator('[data-testid="calculation-reason-group"]').first();
                await group.locator('summary').click();
                await sleep(300);
                const opened = await group.locator('[data-testid="calculation-reason"]').count();
                record(`画面: まとまりを開くと中身の行が見える（${width}）`, opened >= 2, { opened });
                await shot(page, `calculation-detail-names-open-${width}.png`);
            }
            await context.close();
        }
    } finally {
        await browser.close();
    }
    record('page error 0', report.page_errors.length === 0, report.page_errors);
    record('意図しない書込 0', report.unexpected_writes.length === 0, report.unexpected_writes);
    report.finished_at = new Date().toISOString();
    report.passed = report.checks.every(check => check.passed);
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1));
    console.log(JSON.stringify({ passed: report.passed, checks: report.checks.length,
        failed: report.checks.filter(c => !c.passed).map(c => c.name) }, null, 1));
}

main().catch(error => { console.error(error); process.exit(1); });
