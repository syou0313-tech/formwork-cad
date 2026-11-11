/* 積算の待ち方の実画面確認（2026-11-11・計画の追記 2 の確認 2-1・2-2）。
 *
 *   FWQO_STATE_DIR=<live_stack の状態> node check-calc-ui.cjs <画面の URL> <案件 ID> <DB のコンテナ名> <結果 JSON> [最長の分]
 *
 * 画面（1366×900）で「厳密積算を実行」を押し、終わるまで待ちながら、進捗の欄に出る文を記録する。
 * 実際の積算（実 HTTP → Redis → 処理担当）を画面から起動するので、部材の多い案件では数十分かかる。
 * 確かめること:
 *   1. 進捗の欄に、今の段（処理担当が書く文）と経過が出る（「積算を実行中...」だけで止まらない）。
 *      それが画面の見える所に出ていること（進捗の欄はサイドバーの下にあり、階や要確認の多い案件では
 *      画面の外へ押し出される。1 回目の実行では文の中身だけを見ていて、見えていないことに気づけなかった。
 *      いつも見える通知に同じ文が出ることを、表示の位置で確かめる）。
 *   2. 35 分を超えても画面が打ち切らない（中止の要求を送らない・「タイムアウト」を出さない）。
 *      35 分に届かずに終わった時は、この項目は「該当なし」と記録する。
 *   3. 進んでいる間は「止まっている可能性」を出さない。
 *   4. 終わった時、成功か、警告（立体計算できなかった部材など）の文が出る。失敗の文ではない。
 *   5. 終わった後に 1920×900 でも開き、横のはみ出しが無い。page error 0・意図しない書込 0。
 *
 * 画面は確かめる版のイメージのコンテナ、API・DB・処理担当は live_stack.py の隔離環境。AI は使わない。
 * 許可する書込: ログイン・更新、積算の開始。ほかの非 GET（中止を含む）は止めて、失敗として数える。
 * 案件の名前と部材の名前が画面写真に写るので、画面写真は repo に置かず、結果 JSON と同じ非公開の場所へ出す。
 */
'use strict';
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module');
const { execFileSync } = require('child_process');
const assert = require('node:assert/strict');

const root = path.resolve(__dirname, '../../..'), front = path.join(root, 'frontend');
const req = Module.createRequire(path.join(front, 'package.json'));
const { chromium } = req('@playwright/test');

const [baseUrl, projectId, dbContainer, outPath, maxMinutesArg] = process.argv.slice(2);
const base = new URL(baseUrl);
assert(/^(127\.0\.0\.1|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|192\.168\.\d+\.\d+)$/.test(base.hostname), '画面の URL は手元・コンテナの内部アドレスだけ');
assert(!['3800', '8800', '4041'].includes(base.port), '公開中の環境には送らない');
assert(/^fwrr-stack-[0-9a-f]{8}-db$/.test(dbContainer), 'DB は隔離環境のコンテナだけ');
assert(/^[0-9a-f-]{36}$/.test(projectId));
const origin = base.origin;
const cred = JSON.parse(fs.readFileSync(path.join(process.env.FWQO_STATE_DIR, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const MAX_MS = Number(maxMinutesArg || 240) * 60 * 1000;
const CUTOFF_MS = 35 * 60 * 1000;      // それまでの画面が打ち切っていた時間
const SAMPLE_MS = 10 * 1000;
const ALLOWED_WRITES = [
    /^\/api\/auth\/(login|refresh)$/,
    /^\/api\/projects\/[0-9a-f-]{36}\/calculation\/recalc$/,
];

function psql(sql) {
    return execFileSync('docker', ['exec', '-i', dbContainer, 'psql', '-U', 'postgres', '-d', 'formwork_rr', '-At', '-F', '|', '-v', 'ON_ERROR_STOP=1'],
        { input: sql, encoding: 'utf8' }).trim();
}
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

const report = { started_at: new Date().toISOString(), checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], dialogs: [], messages: [], toasts: [], overflow: [], screenshots: [],
    visible_progress: [], sidebar_progress_samples: { in_viewport: 0, outside: 0 } };
const STAGE_TEXT = /差分計算中|型枠面積を計算中|積算式の数量を計算中|計算結果を検証中|立体を生成中|体積/;
// 「厳密積算を実行」。入力の変更の後は「厳密積算を再実行」に変わる（どちらも同じボタン）
const START_BUTTON = /^厳密積算を(再)?実行$/;
let calcStartedAt = null;

function record(name, passed, detail) { report.checks.push({ name, passed, detail: detail ?? null }); }

/** その要素が、今の画面（スクロールなし）の中に全部入っているか */
async function inViewport(page, locator) {
    if (!(await locator.count()) || !(await locator.first().isVisible())) return false;
    const box = await locator.first().boundingBox();
    const view = page.viewportSize();
    return !!box && box.x >= 0 && box.y >= 0 && box.x + box.width <= view.width && box.y + box.height <= view.height;
}

function noteToast(text) {
    const value = String(text ?? '').trim().slice(0, 400);
    if (!value || report.toasts.some(item => item.text === value)) return;
    report.toasts.push({ at_seconds: calcStartedAt ? Math.round((Date.now() - calcStartedAt) / 1000) : null, text: value });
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
        report.non_get_requests.push({ width, method, path: shown, at: new Date().toISOString() });
        if (method === 'POST' && ALLOWED_WRITES.some(pattern => pattern.test(url.pathname))) return route.continue();
        report.unexpected_writes.push({ width, method, path: shown });
        return route.abort();
    });
    // 通知は数秒で消えるので、出た時に画面の中で拾う（一定の間隔で見に行くだけでは取りこぼす）
    await context.exposeFunction('__fwrrToast', noteToast);
    await context.addInitScript(() => {
        const seen = new Set();
        const scan = () => {
            for (const node of document.querySelectorAll('[data-sonner-toast]')) {
                const text = (node.textContent || '').trim();
                if (text && !seen.has(text)) { seen.add(text); window.__fwrrToast(text); }
            }
        };
        new MutationObserver(scan).observe(document, { childList: true, subtree: true, characterData: true });
    });
    const page = await context.newPage();
    page.on('pageerror', error => report.page_errors.push({ width, message: String(error.message).slice(0, 400) }));
    page.on('console', message => { if (message.type() === 'error') report.console_errors.push({ width, text: message.text().slice(0, 240) }); });
    // 積算の前の確認（確認が必要な項目がある時の window.confirm）は、内容を記録して進める
    page.on('dialog', async dialog => { report.dialogs.push({ width, message: dialog.message().slice(0, 600) }); await dialog.accept(); });
    await page.goto(`${origin}/login?redirect=${encodeURIComponent('/projects/' + projectId)}`, { waitUntil: 'domcontentloaded' });
    await page.locator('#email').fill(cred.email);
    await page.locator('#password').fill(cred.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await page.waitForURL(`${origin}/projects/${projectId}`, { timeout: 120000 });
    return { context, page };
}

(async () => {
    assert.equal(psql(`select count(*) from background_tasks where status in ('PENDING','RUNNING');`), '0', '実行中の処理が残っている');
    report.members = Number(psql(`select count(*) from members m join floors f on f.id = m.floor_id where f.project_id = '${projectId}' and not coalesce(m.is_deleted, false);`));
    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        const { context, page } = await open(browser, 1366);
        const button = page.getByRole('button', { name: START_BUTTON });
        await button.waitFor({ state: 'visible', timeout: 120000 });
        report.start_button = await button.getAttribute('aria-label');
        const startedAt = calcStartedAt = Date.now();
        await button.click();
        const recalcSent = () => report.non_get_requests.some(r => /\/calculation\/recalc$/.test(r.path));
        const progress = page.locator('span.font-medium.animate-pulse').first();   // 進捗の欄の文（Sidebar）
        let last = '', finished = false, lastShot = 0;
        while (Date.now() - startedAt < MAX_MS) {
            await sleep(SAMPLE_MS);
            const elapsed = Date.now() - startedAt;
            const text = await progress.count() ? ((await progress.textContent()) ?? '').trim() : '';
            if (text && text !== last) {
                last = text;
                report.messages.push({ at_seconds: Math.round(elapsed / 1000), text: text.slice(0, 200) });
            }
            // 通知（成功・警告・失敗）。画面の中でも拾っているが、ここでも見る
            for (const toast of await page.locator('[data-sonner-toast]').allTextContents()) noteToast(toast);
            // 見える所に出ている文（通知）と、進捗の欄が画面の中にあるか
            const toastNode = page.locator('[data-sonner-toast]');
            if (await toastNode.count()) {
                const shown = ((await toastNode.first().textContent()) ?? '').trim().slice(0, 200);
                const visible = await inViewport(page, toastNode);
                const previous = report.visible_progress[report.visible_progress.length - 1];
                if (shown && (!previous || previous.text !== shown || previous.in_viewport !== visible)) {
                    report.visible_progress.push({ at_seconds: Math.round(elapsed / 1000), text: shown, in_viewport: visible });
                }
            }
            if (await progress.count()) {
                report.sidebar_progress_samples[(await inViewport(page, progress)) ? 'in_viewport' : 'outside'] += 1;
            }
            if (elapsed - lastShot > 10 * 60 * 1000) {
                lastShot = elapsed;
                const file = `calc-running-${Math.round(elapsed / 60000)}min-1366.png`;
                await page.screenshot({ path: path.join(outDir, file) });
                report.screenshots.push(file);
            }
            const running = await page.getByRole('button', { name: '実行中の積算を中止' }).count();
            // 積算の前の点検で止められた時（開始の要求が出ない）は、待たずに終える
            if (!recalcSent() && elapsed > 60000) break;
            if (recalcSent() && !running && elapsed > 20000 && !(await progress.count())) { finished = true; break; }
        }
        const durationMs = Date.now() - startedAt;
        report.duration_seconds = Math.round(durationMs / 1000);
        await sleep(3000);
        for (const toast of await page.locator('[data-sonner-toast]').allTextContents()) noteToast(toast);
        await page.screenshot({ path: path.join(outDir, 'calc-finished-1366.png') });
        report.screenshots.push('calc-finished-1366.png');
        report.task = psql(`select status || '|' || coalesce(result->>'status','') || '|' || coalesce(result->>'message','') from background_tasks order by created_at desc limit 1;`);

        record('積算が画面から始まった', recalcSent(), { start_button: report.start_button, dialogs: report.dialogs.length });
        record('終わるまで待てた', finished, { duration_seconds: report.duration_seconds });
        const staged = report.messages.filter(m => !/^積算を実行中\.\.\.(（経過 \d+ 分）)?$/.test(m.text) && !/^計算ジョブを初期化中/.test(m.text));
        // 数秒で終わる小さい案件では、段の文を見に行く前に終わる（10 秒ごとに見ている）。その時は該当なし
        const tooShort = durationMs < 30000;
        record('進捗の欄に、今の段が出る', tooShort && !staged.length ? null : staged.length > 0,
            tooShort && !staged.length ? '30 秒未満で終わった（該当なし）' : staged.slice(0, 8));
        const withElapsed = report.messages.filter(m => /（経過 \d+ 分）/.test(m.text));
        record('1 分を超えたら経過が出る', durationMs < 70000 || withElapsed.length > 0, withElapsed.slice(0, 3));
        const seen = report.visible_progress.filter(m => m.in_viewport);
        const seenStage = seen.filter(m => STAGE_TEXT.test(m.text));
        const seenElapsed = seen.filter(m => /（経過 \d+ 分）/.test(m.text));
        record('今の段と経過が、画面の見える所（通知）に出る',
            tooShort && !seenStage.length ? null : seenStage.length > 0 && (durationMs < 70000 || seenElapsed.length > 0),
            tooShort && !seenStage.length ? '30 秒未満で終わった（該当なし）'
                : { visible_stage_texts: seenStage.length, visible_elapsed_texts: seenElapsed.length,
                    first: seenStage.slice(0, 3), last: seen.slice(-2), sidebar_progress_samples: report.sidebar_progress_samples });
        const cancels = report.non_get_requests.filter(r => /\/cancel$/.test(r.path));
        const timeoutSeen = report.toasts.some(t => /タイムアウト/.test(t.text));
        record('35 分を超えても打ち切らない', durationMs > CUTOFF_MS ? cancels.length === 0 && !timeoutSeen : null,
            durationMs > CUTOFF_MS
                ? { after_cutoff_messages: report.messages.filter(m => m.at_seconds * 1000 > CUTOFF_MS).length, cancels: cancels.length }
                : '35 分に届かずに終わった（該当なし）');
        const stalled = report.messages.filter(m => /止まっている可能性/.test(m.text));
        record('進んでいる間は「止まっている可能性」を出さない', stalled.length === 0, stalled.slice(0, 3));
        const failed = report.toasts.filter(t => /エラーが発生しました|失敗/.test(t.text));
        const done = report.toasts.filter(t => /積算が完了しました|立体計算できなかった部材|要再計算|警告/.test(t.text));
        record('終わった時、成功か警告の文が出る（失敗の文ではない）', done.length > 0 && failed.length === 0,
            { done: done.map(t => t.text.slice(0, 200)), failed: failed.map(t => t.text.slice(0, 200)) });
        const m1366 = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
        report.overflow.push({ width: 1366, ...m1366 });
        await context.close();

        const wide = await open(browser, 1920);
        await wide.page.getByRole('button', { name: START_BUTTON }).waitFor({ state: 'visible', timeout: 120000 });
        const m1920 = await wide.page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
        report.overflow.push({ width: 1920, ...m1920 });
        await wide.page.screenshot({ path: path.join(outDir, 'calc-finished-1920.png') });
        report.screenshots.push('calc-finished-1920.png');
        record('横のはみ出しが無い（1366・1920）', report.overflow.every(m => m.scrollWidth <= m.innerWidth), report.overflow);
        await wide.context.close();
    } finally {
        await browser.close();
    }
    report.finished_at = new Date().toISOString();
    report.passed = report.checks.every(c => c.passed !== false) && !report.page_errors.length && !report.unexpected_writes.length;
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1) + '\n');
    console.log(JSON.stringify({ passed: report.passed, duration_seconds: report.duration_seconds, members: report.members,
        checks: report.checks.map(c => [c.name, c.passed]), messages: report.messages.length,
        sample_messages: report.messages.slice(0, 6).concat(report.messages.slice(-4)), toasts: report.toasts,
        task: report.task, page_errors: report.page_errors.length, unexpected_writes: report.unexpected_writes,
        dialogs: report.dialogs.length }, null, 1));
    process.exit(report.passed ? 0 : 1);
})().catch(error => { console.error(error); process.exit(2); });
