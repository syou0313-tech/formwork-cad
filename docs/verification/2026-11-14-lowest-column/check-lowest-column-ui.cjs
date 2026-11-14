/* 最下階の柱・基礎柱（v19）の画面の実画面確認（2026-11-14）。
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

async function interact(page, projectId) {
    interactive = true;
    try {
        // a. 「基礎柱は数えない」と答える → 要再計算 → 再計算で 17.60（延ばすのは基礎梁上面 -0.4 まで）
        const totalsBefore = await projectTotals(projectId);
        let dialog = await openWatch(page);
        let card = dialog.locator(`[data-testid="watch-suspicion"][data-key="${NO_FOUNDATION_KEY}"]`).first();
        const answerHttp = await clickAndWait(page, card.getByRole('button', { name: /基礎柱は数えない/ }), isAnswer);
        const sentAnswer = lastWrite?.body ?? null;
        const toastText = (await page.locator('[data-sonner-toast]').allTextContents().catch(() => [])).join(' / ');
        record('操作: 答えると知らせは「要再計算です」（数量が変わる問いで「面積は変わりません」と言わない）',
            toastText.includes('要再計算です') && !toastText.includes('面積は変わりません'), toastText.slice(0, 200));
        const afterAnswer = (await call('GET', `/api/projects/${projectId}`)).json;
        const savedAnswers = Object.fromEntries(Object.entries(afterAnswer?.settings?.watch_answers || {})
            .map(([key, value]) => [key, value?.answer ?? null]));
        const staleAfterAnswer = await staleReason(projectId);
        const answeredStatus = await recalculate(projectId);
        const answeredArea = await columnArea(projectId);
        const answeredReason = ((await call('GET', `/api/projects/${projectId}/calculation-reasons?calculation_type=lowest_column`)).json?.reasons || [])[0];
        record('操作: 「基礎柱は数えない」と答えると要再計算になり、再計算で柱 C1 は 17.60㎡',
            staleAfterAnswer === '最下階の柱の答え' && answeredArea !== null && Math.abs(answeredArea - 17.60) < 0.005,
            { answerHttp, sentAnswer, savedAnswers, staleAt: afterAnswer?.calculation_stale_at ?? null, staleAfterAnswer,
              answeredStatus, answeredArea, choice: answeredReason?.input_values?.choice ?? null,
              state: answeredReason?.input_values?.state ?? null });
        // 選択肢の「柱 −7.0㎡・−1.75m³」は柱の分。基礎梁は柱に当たる小口が戻るので、案件の型枠の合計の減りは 7.0㎡ 以下
        const totalsAfter = await projectTotals(projectId);
        const formworkDrop = Math.round((totalsBefore.formwork - totalsAfter.formwork) * 1000) / 1000;
        const columnDrop = Math.round((totalsBefore.column - totalsAfter.column) * 1000) / 1000;
        record('操作: 「基礎柱は数えない」で柱は 7.00㎡ 減り、案件の型枠の合計の減りはそれ以下（基礎梁の小口が戻る）',
            Math.abs(columnDrop - 7.0) < 0.005 && formworkDrop > 0 && formworkDrop <= 7.0 + 0.005
            && totalsAfter.beams > totalsBefore.beams,
            { totalsBefore, totalsAfter, formworkDrop, columnDrop,
              concreteDrop: Math.round((totalsBefore.concrete - totalsAfter.concrete) * 1000) / 1000 });
        // b. 「答えを外す」→ 要再計算 → 24.60 に戻る
        dialog = await openWatch(page);
        card = dialog.locator(`[data-testid="watch-suspicion"][data-key="${NO_FOUNDATION_KEY}"]`).first();
        const undoHttp = await clickAndWait(page, card.getByRole('button', { name: '答えを外す' }), isAnswer);
        const staleAfterUndo = await staleReason(projectId);
        await recalculate(projectId);
        const undoneArea = await columnArea(projectId);
        record('操作: 「答えを外す」と要再計算になり、再計算で柱 C1 は 24.60㎡ に戻る',
            staleAfterUndo === '最下階の柱の答え' && undoneArea !== null && Math.abs(undoneArea - 24.60) < 0.005,
            { undoHttp, staleAfterUndo, undoneArea });
        await page.keyboard.press('Escape');
        await sleep(500);
        // c. 積算の設定を「柱は階の床から」で保存 → 要再計算 → 16.00 → 「既定に戻す」→ 24.60
        await page.getByLabel('その他の操作').click();
        await page.getByRole('button', { name: '⚙ 積算の設定を変える' }).click();
        let settings = page.getByTestId('calculation-settings-dialog');
        await settings.waitFor({ state: 'visible', timeout: 30000 });
        await settings.locator('input[name="calculation-setting-lowest_column_bottom"][value="floor"]').check();
        const saveHttp = await clickAndWait(page, settings.getByRole('button', { name: '保存する' }), isProjectUpdate(projectId));
        const staleAfterSetting = await staleReason(projectId);
        await recalculate(projectId);
        const floorArea = await columnArea(projectId);
        const floorReason = ((await call('GET', `/api/projects/${projectId}/calculation-reasons?calculation_type=lowest_column`)).json?.reasons || [])[0];
        record('操作: 設定を「柱は階の床から」で保存すると要再計算になり、再計算で柱 C1 は 16.00㎡・根拠の行は「階の床から」',
            Boolean(staleAfterSetting) && floorArea !== null && Math.abs(floorArea - 16.00) < 0.005
            && floorReason?.input_values?.state === 'floor', { saveHttp, staleAfterSetting, floorArea, state: floorReason?.input_values?.state });
        await shot(page, 'settings-floor-saved-1920.png');
        if (await settings.isVisible()) await settings.getByRole('button', { name: '積算の設定を閉じる' }).click();
        await page.getByLabel('その他の操作').click();
        await page.getByRole('button', { name: '⚙ 積算の設定を変える' }).click();
        settings = page.getByTestId('calculation-settings-dialog');
        await settings.waitFor({ state: 'visible', timeout: 30000 });
        const resetHttp = await clickAndWait(page, settings.getByRole('button', { name: '既定に戻す' }), isProjectUpdate(projectId));
        const staleAfterReset = await staleReason(projectId);
        await recalculate(projectId);
        const restoredArea = await columnArea(projectId);
        record('操作: 「既定に戻す」で保存し、再計算で柱 C1 は 24.60㎡ に戻る',
            Boolean(staleAfterReset) && restoredArea !== null && Math.abs(restoredArea - 24.60) < 0.005,
            { resetHttp, staleAfterReset, restoredArea });
    } finally {
        interactive = false;
    }
}

async function main() {
    const login = await fetch(api.origin + '/api/auth/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cred.email, password: cred.password }) });
    assert.equal(login.status, 200);
    const cookie = (login.headers.getSetCookie?.() ?? []).map(c => c.split(';')[0]).join('; ');
    const token = (await login.json()).access_token;
    headers = { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(cookie ? { Cookie: cookie } : {}) };

    const project = await call('POST', '/api/projects', { name: '最下階の柱・基礎柱の画面の確かめ（合成）' });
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
    // 柱の 4 面で終わる基礎梁（幅 0.5・成 1.5・長さ 3.0）。東だけ天端 -0.65（ほかは -0.40）
    const beams = [['FG-E', 2.0, 0, 3.0, 0.5, -0.65], ['FG-W', -2.0, 0, 3.0, 0.5, -0.40],
                   ['FG-N', 0, 2.0, 0.5, 3.0, -0.40], ['FG-S', 0, -2.0, 0.5, 3.0, -0.40]];
    for (const [name, x, y, width, depth, top] of beams) {
        await add({ type: 'FGB', name, width, depth, height: 1.5, pos_x: x, pos_y: y, pos_z: top - 0.75 });
    }

    // HTTP → 処理担当で計算する
    const started = await call('POST', `/api/projects/${projectId}/calculation/recalc`);
    assert([200, 202].includes(started.status), JSON.stringify(started.json));
    const taskId = started.json.task_id;
    let task = null;
    for (let i = 0; i < 150; i += 1) {
        task = (await call('GET', `/api/spatial-calc/tasks/${taskId}`)).json;
        if (task && ['COMPLETED', 'FAILED'].includes(String(task.status).toUpperCase())) break;
        await sleep(2000);
    }
    record('HTTP → 処理担当の計算が終わる', task && String(task.status).toUpperCase() === 'COMPLETED', task && { status: task.status });

    // API の答え（画面の前提）
    const calc = (await call('GET', `/api/projects/${projectId}/calculation`)).json;
    const column = (calc?.details || []).find(row => row.type === 'COL' && row.name === 'C1');
    record('API: 柱 C1 の採用値は 24.60㎡・6.150m³（基礎梁上面 -0.400 から・基礎柱は基礎梁の一番低い下端 -2.150 まで）',
        column && Math.abs(column.formwork_area - 24.60) < 0.005 && Math.abs(column.concrete_volume - 6.15) < 0.0005,
        column ? { formwork_area: column.formwork_area, concrete_volume: column.concrete_volume } : null);
    const reasons = (await call('GET', `/api/projects/${projectId}/calculation-reasons?calculation_type=lowest_column`)).json;
    const reasonRow = (reasons?.reasons || [])[0];
    const reasonLines = reasonRow ? reasonRow.reasoning.split('\n') : [];
    record('API: 計算の根拠に lowest_column の行（理由・最下階の柱・基礎柱の 3 行・高さとコンクリート・基礎が入力に無いので）',
        reasonRow && reasonLines.length === 3 && reasonLines[0].startsWith('基礎梁上面から')
        && reasonLines[1] === '最下階の柱: 下端 +0.000m → -0.400m（0.400m 延ばした・コンクリート 0.400m³）'
        && reasonLines[2] === '基礎柱: -0.400m → -2.150m（1.750m・基礎が入力に無いので、柱に接する基礎梁の一番低い下端まで・コンクリート 1.750m³）'
        && reasonRow.input_values.solid_bottom === -2.15 && reasonRow.input_values.bottom === -0.4,
        reasonRow ? { reasoning: reasonRow.reasoning, bottom: reasonRow.input_values.bottom,
                      solid_bottom: reasonRow.input_values.solid_bottom } : reasons);
    const watch = (await call('GET', `/api/projects/${projectId}/watch`)).json;
    const mixed = watch.suspicions.find(row => row.key === MIXED_KEY);
    const noFoundation = watch.suspicions.find(row => row.key === NO_FOUNDATION_KEY);
    record('API: 見張りの問い「天端が 2 通り以上の柱 1 本（1F）」と「基礎が入力に無い柱 1 本（1F）」',
        mixed && mixed.title === '柱のまわりの基礎梁の天端が 2 通り以上の柱 1 本（1F）'
        && noFoundation && noFoundation.title === '基礎（独立基礎・杭の頭の基礎）が入力に無い柱 1 本（1F）',
        { mixed: mixed?.title ?? null, no_foundation: noFoundation?.title ?? null,
          keys: watch.suspicions.map(row => row.key).filter(key => key.startsWith('lowest_column:')) });

    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        for (const width of [1366, 1920]) {
            const { context, page } = await open(browser, width, projectId);

            // 積算の設定の「最下階の柱と基礎柱」
            await page.getByLabel('その他の操作').click();
            await page.getByRole('button', { name: '⚙ 積算の設定を変える' }).click();
            const settings = page.getByTestId('calculation-settings-dialog');
            await settings.waitFor({ state: 'visible', timeout: 30000 });
            const section = settings.locator('section', { has: page.getByRole('heading', { name: '最下階の柱と基礎柱' }) });
            await section.waitFor({ state: 'visible', timeout: 30000 });
            await section.scrollIntoViewIfNeeded();
            await sleep(500);
            const radios = section.locator('input[name="calculation-setting-lowest_column_bottom"]');
            const standardChecked = await section.locator('input[value="standard"]').isChecked();
            const sectionText = (await section.textContent()) ?? '';
            record(`画面: 積算の設定に「最下階の柱と基礎柱」・選択肢 3 つ・既定の基準どおり・言葉の 1 行の説明（${width}）`,
                (await radios.count()) === 3 && standardChecked && sectionText.includes('基礎柱は数えない')
                && sectionText.includes('最下階の柱（一番下の階の柱）') && sectionText.includes('基礎柱（基礎梁の高さの中の柱）'),
                { count: await radios.count(), standardChecked, text: sectionText.slice(0, 300) });
            await shot(page, `settings-lowest-column-${width}.png`);
            await settings.getByRole('button', { name: '積算の設定を閉じる' }).click();
            await settings.waitFor({ state: 'hidden', timeout: 30000 });

            // 見張りの問い
            await page.getByTitle('積算準備の状態（クリックで詳細）').first().click();
            const watchItem = page.locator('[data-readiness-key="watch_suspicions"]').first();
            await watchItem.waitFor({ state: 'visible', timeout: 60000 });
            await watchItem.getByRole('button', { name: '見落としの疑いを開く' }).click();
            const dialog = page.getByTestId('watch-dialog');
            await dialog.waitFor({ state: 'visible', timeout: 30000 });
            await sleep(800);
            const lead = (await dialog.locator('header').textContent()) ?? '';
            record(`画面: 見張りの欄の冒頭の文が「答えの多くは面積を変えません」（答えで数量が変わる問いがある）（${width}）`,
                lead.includes('答えの多くは面積を変えません') && !lead.includes('答えは面積を変えません'), lead.slice(0, 200));
            for (const [key, title, question, options, amount] of [
                [MIXED_KEY, '柱のまわりの基礎梁の天端が 2 通り以上の柱 1 本（1F）', 'どの天端まで柱を数えますか',
                 ['一番低い天端まで延ばす（合計は同じ）', '延ばさない・階の床から（柱 −8.6㎡）'],
                 'どの天端を選んでも型枠の合計は変わりません（階の床からにすると柱 −8.6㎡）'],
                [NO_FOUNDATION_KEY, '基礎（独立基礎・杭の頭の基礎）が入力に無い柱 1 本（1F）', 'この柱の下に基礎（独立基礎・杭の頭の基礎）はありますか',
                 ['基礎は無い（今のまま・基礎梁の下端まで数える）', '基礎がある（独立基礎の部材を足す → 基礎柱は基礎の上面までになります）',
                  '基礎柱は数えない（柱 −7.0㎡・−1.75m³）'],
                 '（基礎柱 計 7.0㎡・1.75m³）'],
            ]) {
                const card = dialog.locator(`[data-testid="watch-suspicion"][data-key="${key}"]`).first();
                await card.waitFor({ state: 'visible', timeout: 30000 });
                await card.scrollIntoViewIfNeeded();
                const text = (await card.textContent()) ?? '';
                const evidence = (await card.getByTestId('watch-evidence').innerText()) ?? '';
                const lines = evidence.split('\n').filter(line => line.trim());
                record(`画面: 見張りの問い「${title}」と問いの文・選択肢の効き目・量・答えると要再計算（${width}）`,
                    text.includes(title) && text.includes(question) && options.every(option => text.includes(option))
                    && text.includes(amount) && text.includes('要再計算'), text.slice(0, 600));
                record(`画面: 問いの本文は 3 行で最後に基準の条文・言葉の説明は 1 回（${title}・${width}）`,
                    lines.length === 3 && lines[2].endsWith('（基準 第4編第1章第2節(2)）')
                    && ['最下階の柱（一番下の階の柱）', '基礎柱（基礎梁の高さの中の柱）'].every(term => evidence.split(term).length <= 2),
                    lines);
            }
            const dialogText = (await dialog.textContent()) ?? '';
            record(`画面: 見張りの欄に「0〜0」が無く、合計は「量の分かる不足はありません」の文（${width}）`,
                !dialogText.includes('0〜0') && dialogText.includes('量の分かる不足はありません'),
                { flagged: await dialog.getByTestId('watch-flagged').textContent(),
                  unresolved: await dialog.getByTestId('watch-unresolved').textContent() });
            record(`画面: 見張りの欄が 1 画面に収まる（${width}）`, await fits(page, dialog, width), null);
            await shot(page, `watch-lowest-column-${width}.png`);
            await page.keyboard.press('Escape');
            await dialog.waitFor({ state: 'hidden', timeout: 30000 }).catch(() => null);
            await sleep(500);

            // 計算詳細の計算根拠
            await page.getByLabel('計算詳細を開く').first().click();
            const reasonText = page.getByTestId('calculation-reason-text').filter({ hasText: '最下階の柱: 下端 +0.000m → -0.400m' }).first();
            await reasonText.waitFor({ state: 'visible', timeout: 60000 });
            await reasonText.scrollIntoViewIfNeeded();
            const shown = (await reasonText.innerText()) ?? '';
            const zones = (await page.getByTestId('calculation-reason-zones').first().textContent().catch(() => '')) ?? '';
            record(`画面: 計算詳細の計算根拠に「最下階の柱・基礎柱」の行（区分ごとの行・高さとコンクリート・区分の型枠）（${width}）`,
                shown.split('\n').filter(line => line.trim()).length === 3 && shown.includes('基礎梁上面から')
                && shown.includes('最下階の柱: 下端 +0.000m → -0.400m（0.400m 延ばした・コンクリート 0.400m³）')
                && shown.includes('基礎柱: -0.400m → -2.150m（1.750m・基礎が入力に無いので、柱に接する基礎梁の一番低い下端まで・コンクリート 1.750m³）')
                && zones === '型枠（柱の側面・控除の後・形の計算）: 最下階の柱の延びた分 1.60㎡・基礎柱 7.00㎡'
                && (await page.getByText('最下階の柱・基礎柱', { exact: true }).count()) >= 1
                && (await page.getByText('lowest_column', { exact: true }).count()) === 0,
                { text: shown.slice(0, 400), zones });
            await shot(page, `calculation-detail-lowest-column-${width}.png`);
            if (width === 1920) await interact(page, projectId);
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
