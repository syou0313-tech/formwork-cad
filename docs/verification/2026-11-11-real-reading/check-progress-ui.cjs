/* 取込の進捗カードの実画面確認（2026-11-11）。1366 と 1920 の 2 つの幅を同時に確かめる。
 *
 *   FWQO_STATE_DIR=<live_stack の状態> node check-progress-ui.cjs <画面の URL> <案件 ID> <DB のコンテナ名> <結果 JSON>
 *
 * 確かめること:
 *   1. AI の応答待ちの間の実況（result.ai_note。処理担当が 30 秒ごとに書く「AIが図面を読んでいます（◯分◯秒経過）…」）が
 *      進捗カードに出ること。
 *   2. 実況が変わり続けている間は、5 分を過ぎても「進捗が5分間更新されていません」の警告が出ないこと。
 *   3. 実況が止まって 5 分を過ぎたら、警告が出ること（本当に止まった時の知らせは残っている）。
 *   4. page error 0・意図しない書込 0・横のはみ出しなし（1366）。
 *
 * 進捗の行（background_tasks）は、このスクリプトが隔離環境の DB に合成で 1 行入れ、時間を進めながら実況だけを書き換える。
 * 処理担当が実際の AI の応答待ちの間に実況を 30 秒ごとに書くことは、read_trial.py の実測の時に別に確かめた。
 * 画面は反映候補のイメージのコンテナ、API・DB は live_stack.py の隔離環境。顧客の環境・公開中の環境には送らない。
 * 許可する書込は POST /api/auth/login と POST /api/auth/refresh だけ。ほかの非 GET は止めて失敗として数える。
 */
'use strict';
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module'), crypto = require('crypto');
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
const WIDTHS = [1366, 1920];
const MESSAGE = 'AIが図面を解析しています（1頁に10〜20分かかることがあります）';
const STALL = '進捗が5分間更新されていません';
const taskId = crypto.randomUUID();
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

function psql(sql) {
    return execFileSync('docker', ['exec', '-i', dbContainer, 'psql', '-U', 'postgres', '-d', 'formwork_rr', '-At', '-v', 'ON_ERROR_STOP=1'],
        { input: sql, encoding: 'utf8' }).trim();
}
function note(seconds) {  // 製品の _waiting_note と同じ形
    const m = Math.floor(seconds / 60), s = seconds % 60;
    const elapsed = m ? `${m}分${String(s).padStart(2, '0')}秒` : `${s}秒`;
    return `AIが図面を読んでいます（${elapsed}経過）。1頁に10〜20分かかることがあります。このままお待ちください`;
}
function setNote(seconds) {
    psql(`update background_tasks set result = result || jsonb_build_object('ai_note', $$${note(seconds)}$$), updated_at = now() where id = '${taskId}';`);
}

const report = { started_at: new Date().toISOString(), widths: WIDTHS, checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], external_blocked: [], overflow: [], screenshots: [],
    // 開く案件が、実測で読ませた図面の部材を含む時は true（画面写真は repo に置かず、非公開の場所へ出す）
    customer_data_used: process.env.FWRR_UI_CUSTOMER_DATA === '1' };
const pages = {};

async function check(name, fn) {
    const started = Date.now();
    try {
        const detail = await fn();
        report.checks.push({ name, passed: true, ms: Date.now() - started, detail: detail ?? null });
    } catch (error) {
        report.checks.push({ name, passed: false, ms: Date.now() - started, error: String(error?.message ?? error).slice(0, 1200) });
        for (const width of WIDTHS) { try { await shot(width, `fail-${report.checks.length}`); } catch { /* 続ける */ } }
    }
}
async function shot(width, name) {
    const file = `progress-${name}-${width}.png`;
    await pages[width].screenshot({ path: path.join(outDir, file) });
    report.screenshots.push(file);
}
async function eachWidth(fn) {
    const out = {};
    for (const width of WIDTHS) out[width] = await fn(pages[width], width);
    return out;
}

(async () => {
    const organizationId = psql(`select organization_id from projects where id = '${projectId}';`);
    assert(/^[0-9a-f-]{36}$/.test(organizationId), '案件が隔離環境に無い');
    assert.equal(psql(`select count(*) from background_tasks where status in ('PENDING','RUNNING');`), '0', '実行中の処理が残っている');
    psql(`insert into background_tasks (id, organization_id, name, status, result) values ('${taskId}', '${organizationId}',
        'ai-import-batch-${projectId}', 'RUNNING',
        jsonb_build_object('progress', 15, 'phase', 'AI_EXTRACT', 'message', $$${MESSAGE}$$, 'ai_note', $$${note(30)}$$,
                           'total_pages', 1, 'current_page', 1, 'celery_task_id', '${crypto.randomUUID()}'));`);
    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        for (const width of WIDTHS) {
            const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block', locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
            await context.route('**/*', route => {
                const request = route.request(), url = new URL(request.url()), method = request.method();
                if (url.origin !== origin) {
                    if (/fonts\.googleapis\.com/.test(url.hostname)) return route.fulfill({ status: 200, contentType: 'text/css', body: '' });
                    report.external_blocked.push({ width, host: url.hostname });
                    return route.abort();
                }
                if (method === 'GET') return route.continue();
                report.non_get_requests.push({ width, method, path: url.pathname.replace(/[0-9a-f-]{36}/g, '{id}') });
                if (method === 'POST' && ['/api/auth/login', '/api/auth/refresh'].includes(url.pathname)) return route.continue();
                report.unexpected_writes.push({ width, method, path: url.pathname.replace(/[0-9a-f-]{36}/g, '{id}') });
                return route.abort();
            });
            const page = await context.newPage();
            page.on('pageerror', error => report.page_errors.push({ width, message: String(error.message).slice(0, 400) }));
            page.on('console', message => { if (message.type() === 'error') report.console_errors.push({ width, text: message.text().slice(0, 240) }); });
            pages[width] = page;
        }
        await check('ログインして案件を開く', () => eachWidth(async (page) => {
            await page.goto(`${origin}/login?redirect=${encodeURIComponent('/projects/' + projectId)}`, { waitUntil: 'domcontentloaded' });
            await page.locator('#email').fill(cred.email);
            await page.locator('#password').fill(cred.password);
            await page.getByRole('button', { name: 'ログイン', exact: true }).click();
            await page.waitForURL(`${origin}/projects/${projectId}`, { timeout: 90000 });
            return 'ok';
        }));
        await check('進捗カードに、取込の案内と経過の実況が出る', () => eachWidth(async (page, width) => {
            await page.getByText(MESSAGE).first().waitFor({ state: 'visible', timeout: 60000 });
            await page.getByText('（30秒経過）').first().waitFor({ state: 'visible', timeout: 30000 });
            assert.equal(await page.getByText(STALL).count(), 0);
            await shot(width, 'start');
            const m = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
            report.overflow.push({ width, scene: 'start', ...m });
            if (width === 1366) assert(m.scrollWidth <= m.innerWidth, `横のはみ出し: ${m.scrollWidth} > ${m.innerWidth}`);
            return (await page.getByText('経過）').first().textContent()).slice(0, 60);
        }));
        // 5 分 40 秒のあいだ、処理担当と同じ 30 秒ごとに実況を進める
        let elapsed = 30;
        const phaseStart = Date.now();
        while (Date.now() - phaseStart < 340000) {
            await sleep(30000);
            elapsed += 30;
            setNote(elapsed);
        }
        await check('実況が変わり続けている間は、5 分を過ぎても「詰まっている可能性」の警告が出ない', () => eachWidth(async (page, width) => {
            await page.getByText(note(elapsed).slice(0, 22)).first().waitFor({ state: 'visible', timeout: 20000 });
            assert.equal(await page.getByText(STALL).count(), 0, '警告が出ている');
            assert(await page.getByRole('button', { name: '中止する' }).count() >= 1, '中止のボタンが無い');
            await shot(width, 'after-5min-with-notes');
            return `${Math.round((Date.now() - phaseStart) / 1000)}秒 経過・実況「${note(elapsed).slice(0, 24)}」`;
        }));
        // ここから実況を止める（本当に止まった場合）。5 分 20 秒待つ
        const stallStart = Date.now();
        await sleep(320000);
        await check('実況が止まって 5 分を過ぎたら、警告が出る', () => eachWidth(async (page, width) => {
            await page.getByText(STALL).first().waitFor({ state: 'visible', timeout: 20000 });
            await shot(width, 'stalled');
            return `${Math.round((Date.now() - stallStart) / 1000)}秒 変化なし`;
        }));
        psql(`update background_tasks set status = 'FAILED', result = result - 'ai_note' || jsonb_build_object('progress', 100, 'phase', 'DONE',
              'status', 'cancelled', 'message', '中止しました（画面の確認用の合成の行）') where id = '${taskId}';`);
        await check('終わった行は、警告ではなく結果として表示される', () => eachWidth(async (page) => {
            await page.getByText('取込を中止しました').first().waitFor({ state: 'visible', timeout: 30000 });
            return 'ok';
        }));
    } finally {
        await browser.close();
        psql(`delete from background_tasks where id = '${taskId}';`);
    }
    report.finished_at = new Date().toISOString();
    report.passed = report.checks.every(c => c.passed) && !report.page_errors.length && !report.unexpected_writes.length;
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1) + '\n');
    console.log(JSON.stringify({ passed: report.passed, checks: report.checks.map(c => [c.name, c.passed]), page_errors: report.page_errors.length,
        unexpected_writes: report.unexpected_writes.length, console_errors: report.console_errors.length, overflow: report.overflow }, null, 1));
    process.exit(report.passed ? 0 : 1);
})().catch(error => { console.error(error); try { psql(`delete from background_tasks where id = '${taskId}';`); } catch { /* 片付けだけ */ } process.exit(2); });
