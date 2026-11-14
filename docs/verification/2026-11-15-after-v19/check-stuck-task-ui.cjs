/* 止まった積算の処理を、利用者が画面から中止してやり直せるか・要再計算の時の帳票の文（2026-11-15・壁打ちの追加 1）。

 * 元にした道具: check-reason-names-ui.cjs（読み込み・ログイン・書込の見張りは同じ）。
 *   node check-stuck-task-ui.cjs <画面の URL> <API の URL> <状態ディレクトリ> <結果 JSON>
 * 隔離環境（../2026-11-11-quantity-options/isolated_stack.py）の API と処理担当、確かめる版の画面のイメージのコンテナが相手。
 * 合成の案件（柱 8×8・梁の格子）を API で作る。AI と顧客の図面は使わない。1920×900 で確かめる。
 *   A. 同じ画面で止まる: 「積算実行」→ 処理担当が計算を始めた（RUNNING）所で処理担当を強制終了（docker kill）→ 画面の時計を
 *      6 分進める → 「進捗が N 分間変わっていません…「積算を中止」で止められます」→「積算を中止」→「積算を中止しました」・
 *      処理の行は FAILED（cancelled）→ 処理担当を起こす → 「積算実行」で計算が終わる
 *   B. 開き直してからつながる: もう一度、計算の途中で処理担当を強制終了 → 画面を開き直す →「積算実行」で実行中の処理に
 *      つながり「積算を中止」が出る → 中止 → 処理担当を起こす →「積算実行」で計算が終わる
 *   C. 要再計算の帳票（b5 の終わりの状態: 形の計算は新しく積算式は前のまま・要再計算の印が立ったまま）: 隔離の DB で印を立て、
 *      画面の「要再計算」と、「内訳書Excelを保存」で出した帳票の状態の文（「再計算待ち（表示数量は変更前の保存値です）」）を見る
 *   D. page error 0・意図しない書込 0（積算実行・中止・帳票の保存の間だけ、その書込を許す）
 */
'use strict';
const fs = require('fs'), path = require('path'), Module = require('module');
const { execFileSync } = require('child_process');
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
const state = JSON.parse(fs.readFileSync(path.join(stateDir, 'state.json'), 'utf8'));
const names = state.names;
assert(/^fwqo-/.test(names.worker) && /^fwqo-/.test(names.db), '隔離環境のコンテナだけを止める');
const outDir = path.dirname(path.resolve(outPath));
const ALLOWED_WRITES = [[/^\/api\/auth\/(login|refresh)$/, 'POST']];
const INTERACTION_WRITES = [[/^\/api\/projects\/[0-9a-f-]+\/calculation\/recalc$/, 'POST'],
                            [/^\/api\/spatial-calc\/tasks\/[0-9a-f-]+\/cancel$/, 'POST']];
let interactive = false;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const report = { started_at: new Date().toISOString(), checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], screenshots: [], tasks: [] };
function record(name, passed, detail) { report.checks.push({ name, passed: !!passed, detail: detail ?? null }); }

let headers;
async function call(method, pathName, body) {
    const response = await fetch(api.origin + pathName, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    let json = null;
    try { json = await response.json(); } catch { /* 本文なし */ }
    return { status: response.status, json };
}
const docker = args => execFileSync('docker', args, { encoding: 'utf8', timeout: 120000 }).trim();
const psql = sql => docker(['exec', names.db, 'psql', '-U', 'postgres', '-d', 'formwork_qo', '-Atc', sql]);

async function workerUp() {
    docker(['start', names.worker]);
    for (let i = 0; i < 60; i += 1) {
        try {
            const out = docker(['exec', names.api, 'celery', '-A', 'src.celery_app:celery_app', 'inspect', 'ping', '--json']);
            if (out.includes('pong')) return true;
        } catch { /* 起動中 */ }
        await sleep(2000);
    }
    return false;
}

async function waitRunningAndKill(projectId) {
    // 計算の行が RUNNING になった所で処理担当を強制終了する（行は RUNNING のまま残る）
    for (let i = 0; i < 240; i += 1) {
        const rows = psql(`select id, status from background_tasks where name = 'Calculate Quantities for Project ${projectId}' `
                          + `and status in ('PENDING','RUNNING') order by created_at desc limit 1`);
        if (rows.includes('|RUNNING')) {
            docker(['kill', names.worker]);
            return rows.split('|')[0];
        }
        await sleep(250);
    }
    return null;
}

async function open(browser, projectId) {
    const context = await browser.newContext({ viewport: { width: 1920, height: 900 }, serviceWorkers: 'block', locale: 'ja-JP',
                                               timezoneId: 'Asia/Tokyo', acceptDownloads: true });
    await context.route('**/*', route => {
        const request = route.request(), url = new URL(request.url()), method = request.method();
        if (url.origin !== ui.origin) {
            if (/fonts\.googleapis\.com/.test(url.hostname)) return route.fulfill({ status: 200, contentType: 'text/css', body: '' });
            return route.abort();
        }
        if (method === 'GET') return route.continue();
        const shown = url.pathname.replace(/[0-9a-f-]{36}/g, '{id}');
        report.non_get_requests.push({ method, path: shown });
        if (ALLOWED_WRITES.some(([pattern, allowed]) => allowed === method && pattern.test(url.pathname))) return route.continue();
        if (interactive && INTERACTION_WRITES.some(([pattern, allowed]) => allowed === method && pattern.test(url.pathname))) {
            return route.continue();
        }
        // 帳票の保存（Excel）は GET。ほかの書込は止める
        report.unexpected_writes.push({ method, path: shown });
        return route.abort();
    });
    const page = await context.newPage();
    // 積算前の確認（積算準備の注意の一覧・window.confirm）は「実行する」で受ける
    page.on('dialog', dialog => { report.dialogs = (report.dialogs || 0) + 1; dialog.accept().catch(() => {}); });
    // 画面の時計を差し替える（5 分の停滞を待たずに確かめる。時間は普段どおり流れ、必要な時だけ早送りする）
    await page.clock.install();
    page.on('pageerror', error => report.page_errors.push({ message: String(error.message).slice(0, 400) }));
    page.on('console', message => { if (message.type() === 'error') report.console_errors.push({ text: message.text().slice(0, 240) }); });
    await page.goto(`${ui.origin}/login?redirect=${encodeURIComponent('/projects/' + projectId)}`, { waitUntil: 'domcontentloaded' });
    await page.locator('#email').fill(cred.email);
    await page.locator('#password').fill(cred.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await page.waitForURL(`${ui.origin}/projects/${projectId}`, { timeout: 120000 });
    await page.waitForSelector('.spreadsheet-body', { timeout: 120000 });
    await sleep(1500);
    return { context, page };
}

async function shot(page, name) {
    await page.screenshot({ path: path.join(outDir, name) });
    report.screenshots.push(name);
}

async function bodyText(page) { return page.evaluate(() => document.body.innerText); }

async function waitText(page, pattern, timeout = 60000) {
    const end = Date.now() + timeout;
    while (Date.now() < end) {
        const text = await bodyText(page);
        const found = text.match(pattern);
        if (found) return found[0];
        await sleep(500);
    }
    return null;
}

function runButton(page) {
    return page.getByRole('button', { name: /^厳密積算を(再)?実行$/ }).first();
}

async function latestTask(projectId) {
    const row = psql(`select id, status, coalesce(result->>'status',''), coalesce(result->>'message','') from background_tasks `
                     + `where name = 'Calculate Quantities for Project ${projectId}' order by created_at desc limit 1`);
    const [id, status, resultStatus, message] = row.split('|');
    return { id, status, resultStatus, message };
}

async function runToEnd(page, projectId, label) {
    // 「積算実行」を押し、新しい処理（前の処理と違う行）が終わるのを待つ（処理担当が起きている事が前提）
    const before = (await latestTask(projectId)).id;
    await runButton(page).click();
    for (let i = 0; i < 240; i += 1) {
        const task = await latestTask(projectId);
        if (task.id && task.id !== before && ['COMPLETED', 'FAILED'].includes(task.status)) {
            report.tasks.push({ label, before, ...task });
            return task;
        }
        await sleep(1000);
    }
    report.tasks.push({ label, before, timeout: true, last: await latestTask(projectId) });
    return null;
}

async function main() {
    const login = await fetch(api.origin + '/api/auth/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cred.email, password: cred.password }) });
    assert.equal(login.status, 200);
    const cookie = (login.headers.getSetCookie?.() ?? []).map(c => c.split(';')[0]).join('; ');
    const token = (await login.json()).access_token;
    headers = { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(cookie ? { Cookie: cookie } : {}) };

    const project = await call('POST', '/api/projects', { name: '止まった処理の中止の確かめ（合成）' });
    assert.equal(project.status, 200, JSON.stringify(project.json));
    const projectId = project.json.id;
    const floor = (project.json.floors || []).find(item => item.name === '1F');
    assert(floor, '既定の階 1F が無い');
    const add = async body => {
        const made = await call('POST', `/api/floors/${floor.id}/members`, body);
        assert.equal(made.status, 200, JSON.stringify(made.json));
    };
    // 柱 8×8（6m の格子）と梁の格子。計算に十数秒かかる大きさ（途中で処理担当を止めるため）
    const N = 8, S = 6.0;
    for (let i = 0; i < N; i += 1) {
        for (let j = 0; j < N; j += 1) {
            await add({ type: 'COL', name: 'C1', width: 0.6, depth: 0.6, height: 4.0, pos_x: i * S, pos_y: j * S, pos_z: 2.0 });
            if (i + 1 < N) await add({ type: 'GIR', name: 'G1', width: S - 0.6, depth: 0.4, height: 0.7, pos_x: (i + 0.5) * S, pos_y: j * S, pos_z: 3.65 });
            if (j + 1 < N) await add({ type: 'GIR', name: 'G1', width: 0.4, depth: S - 0.6, height: 0.7, pos_x: i * S, pos_y: (j + 0.5) * S, pos_z: 3.65 });
        }
    }
    // この機械に入っているブラウザを使う時は PW_CHROMIUM_PATH で渡す（Playwright の版と合うブラウザを落とさずに済ませる）
    const browser = await chromium.launch(process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {});
    try {
        // A. 同じ画面で止まる
        let { context, page } = await open(browser, projectId);
        interactive = true;
        await runButton(page).click();
        const killedA = await waitRunningAndKill(projectId);
        record('A: 計算の途中（RUNNING）で処理担当を強制終了した', Boolean(killedA), { task: killedA });
        await sleep(4000);
        const cancelButton = page.getByRole('button', { name: '実行中の積算を中止' });
        record('A: 実行中は「積算を中止」が出ている', await cancelButton.isVisible(), null);
        await page.clock.fastForward('06:00');
        const stall = await waitText(page, /進捗が \d+ 分間変わっていません[^\n]*積算を中止[^\n]*/, 30000);
        record('A: 6 分進めると停滞の知らせ（「積算を中止」で止められる）が出る', Boolean(stall), { text: stall });
        await shot(page, 'stuck-a-stall-1920.png');
        await cancelButton.click();
        const cancelled = await waitText(page, /積算を中止しました/, 30000);
        const rowA = await latestTask(projectId);
        record('A: 「積算を中止」で「積算を中止しました」・処理の行は FAILED（cancelled）', Boolean(cancelled)
            && rowA.status === 'FAILED' && rowA.resultStatus === 'cancelled', { text: cancelled, row: rowA });
        await shot(page, 'stuck-a-cancelled-1920.png');
        const upA = await workerUp();
        const doneA = await runToEnd(page, projectId, 'A: 中止の後の積算実行');
        record('A: 処理担当を起こすと「積算実行」で計算が終わる', upA && doneA?.status === 'COMPLETED', { up: upA, task: doneA });
        await context.close();

        // B. 開き直してからつながる
        ({ context, page } = await open(browser, projectId));
        await runButton(page).click();
        const killedB = await waitRunningAndKill(projectId);
        await context.close();
        ({ context, page } = await open(browser, projectId));
        record('B: 開き直した直後は「積算を中止」が出ていない（実行中の積算はこの画面で始めていない）',
            !(await page.getByRole('button', { name: '実行中の積算を中止' }).isVisible()), { task: killedB });
        await runButton(page).click();
        await sleep(4000);
        const cancelB = page.getByRole('button', { name: '実行中の積算を中止' });
        const joined = await latestTask(projectId);
        record('B: 「積算実行」で実行中の処理につながり（新しい処理を作らない）「積算を中止」が出る',
            await cancelB.isVisible() && joined.id === killedB, { joined, killed: killedB });
        await shot(page, 'stuck-b-joined-1920.png');
        await cancelB.click();
        const cancelledB = await waitText(page, /積算を中止しました/, 30000);
        const rowB = await latestTask(projectId);
        record('B: 中止で処理の行は FAILED（cancelled）', Boolean(cancelledB) && rowB.status === 'FAILED'
            && rowB.resultStatus === 'cancelled', { row: rowB });
        const upB = await workerUp();
        const doneB = await runToEnd(page, projectId, 'B: 中止の後の積算実行');
        record('B: 処理担当を起こすと「積算実行」で計算が終わる', upB && doneB?.status === 'COMPLETED', { up: upB, task: doneB });
        await context.close();

        // C. 要再計算の帳票（b5 の終わりの状態を隔離の DB で作る: 形の計算の後に積算式が失敗し、印が「再計算開始」のまま）
        psql(`update projects set calculation_stale_at = now(), calculation_stale_reason = '再計算開始' where id = '${projectId}'`);
        ({ context, page } = await open(browser, projectId));
        const badge = page.getByTestId('recalc-badge').first();
        await badge.waitFor({ state: 'visible', timeout: 30000 }).catch(() => {});
        const badgeShown = await badge.isVisible();
        record('C: 画面に要再計算の印（再計算の印のバッジ）が出る', badgeShown,
            { text: badgeShown ? await badge.innerText() : null, title: badgeShown ? await badge.getAttribute('title') : null });
        await shot(page, 'stale-report-1920.png');
        const link = page.getByRole('link', { name: /内訳書Excelを保存/ }).first();
        const href = await link.getAttribute('href');
        const xlsx = await fetch(api.origin + href, { headers });
        const saved = path.join(outDir, 'stale-breakdown.xlsx');
        fs.writeFileSync(saved, Buffer.from(await xlsx.arrayBuffer()));
        // 帳票の文字はシートの中にじかに入る（openpyxl の書き出し）。全部のシートの XML から探す
        const sheets = execFileSync('unzip', ['-Z1', saved], { encoding: 'utf8' }).split('\n')
            .filter(name => /^xl\/(worksheets\/sheet\d+|sharedStrings)\.xml$/.test(name));
        const strings = sheets.map(name => execFileSync('unzip', ['-p', saved, name], { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 })).join('\n');
        const ruleNote = (strings.match(/前回の積算の後に[^<]{0,80}/) || [null])[0];
        const label = (strings.match(/未確定[^<]{0,20}/) || [null])[0];
        const notice = (strings.match(/[^<>]{0,80}再計算待ち（表示数量は変更前の保存値です）/) || [null])[0];
        record('C: 画面の「内訳書Excelを保存」と同じ URL の帳票に「未確定」と「再計算待ち（表示数量は変更前の保存値です）」',
            xlsx.status === 200 && Boolean(label) && Boolean(notice) && Boolean(ruleNote),
            { href: href.replace(/[0-9a-f-]{36}/g, '{id}'), status: xlsx.status, label, notice, rule_note: ruleNote });
        await context.close();
    } finally {
        await browser.close();
    }
    record('D: page error 0', report.page_errors.length === 0, report.page_errors);
    record('D: 意図しない書込 0', report.unexpected_writes.length === 0, report.unexpected_writes);
    report.finished_at = new Date().toISOString();
    report.passed = report.checks.every(check => check.passed);
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1));
    console.log(JSON.stringify({ passed: report.passed, checks: report.checks.length,
                                 failed: report.checks.filter(check => !check.passed).map(check => check.name) }, null, 1));
    process.exit(report.passed ? 0 : 1);
}

main().catch(error => {
    report.fatal = String(error && error.stack || error).slice(0, 2000);
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1));
    console.error(report.fatal);
    process.exit(2);
});
