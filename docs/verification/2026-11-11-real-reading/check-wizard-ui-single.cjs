/* 図面一括取込の案内画面の実画面確認・小さい図面 1 枚の流れ（2026-11-11・段階 2 の反映前の確認）。
 *
 *   FWQO_STATE_DIR=<live_stack の状態> node check-wizard-ui-single.cjs <画面の URL> <案件 ID> <DB のコンテナ名> <結果 JSON>
 *
 * 案件は「1F だけ」の新しい案件（read_trial.py setup --plain）に、伏図 1 頁だけの PDF（符号表なし）を保管したもの。
 * 試用中の利用者が今使っている流れ。段階 2 で案内画面の初期値を変えたので、この流れが変わっていないことを確かめる。
 *   1. 頁の判定の後、1 頁が伏図になり、階は今見ている階（1F）が最初から入っている。
 *   2. 「案件に無い階」の一覧は出ない。そのまま次へ進める。
 *   3. 実行内容の確認に「p1 → 1F」が出て、実行のボタンが押せる（実行はしない＝AI の費用をかけない）。
 *   4. page error 0・意図しない書込 0・横のはみ出しなし。部材は増えない。階も増えない。
 *
 * 画面は反映候補のイメージのコンテナ、API・DB・処理担当は live_stack.py の隔離環境。頁の判定で、図名から役割が
 * 決まらない頁は、ページ画像が外部の AI へ送られる（送ってよいと判断された図面だけを使う）。
 * 許可する書込: ログイン・更新、頁の判定の開始。ほかの非 GET は止めて失敗として数える。
 * 画面写真には図面の名前と縮小画像が写るので repo に置かず、結果 JSON と同じ非公開の場所へ出す。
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
const WIDTHS = [1366, 1920];
const OPEN_WIZARD = '図面ファイル取込を開く（JWW・PDF・画像・DXF）';
const NEXT = '実行内容の確認 →';
const ALLOWED_WRITES = [
    /^\/api\/auth\/(login|refresh)$/,
    /^\/api\/projects\/[0-9a-f-]{36}\/drawings\/[0-9a-f-]{36}\/classify-pages$/,
];

function psql(sql) {
    return execFileSync('docker', ['exec', '-i', dbContainer, 'psql', '-U', 'postgres', '-d', 'formwork_rr', '-At', '-F', '|', '-v', 'ON_ERROR_STOP=1'],
        { input: sql, encoding: 'utf8' }).trim();
}

const report = { started_at: new Date().toISOString(), widths: WIDTHS, checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], external_blocked: [], overflow: [], screenshots: [], customer_data_used: true };

(async () => {
    assert.equal(psql(`select name from floors where project_id = '${projectId}' order by name;`), '1F', '案件の階が 1F だけではない');
    assert.equal(psql(`select count(*) from background_tasks where status in ('PENDING','RUNNING');`), '0', '実行中の処理が残っている');
    assert.equal(psql(`select coalesce(sum(page_count), 0) from drawings where project_id = '${projectId}';`), '1', '図面が 1 頁ではない');
    const floor1 = psql(`select id from floors where project_id = '${projectId}' and name = '1F';`);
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
                const shown = url.pathname.replace(/[0-9a-f-]{36}/g, '{id}');
                report.non_get_requests.push({ width, method, path: shown });
                if (method === 'POST' && ALLOWED_WRITES.some(pattern => pattern.test(url.pathname))) return route.continue();
                report.unexpected_writes.push({ width, method, path: shown });
                return route.abort();
            });
            const page = await context.newPage();
            page.on('pageerror', error => report.page_errors.push({ width, message: String(error.message).slice(0, 400) }));
            page.on('console', message => { if (message.type() === 'error') report.console_errors.push({ width, text: message.text().slice(0, 240) }); });
            const shot = async name => {
                const file = `wizard-single-${name}-${width}.png`;
                await page.screenshot({ path: path.join(outDir, file) });
                report.screenshots.push(file);
            };
            const check = async (name, fn) => {
                const started = Date.now();
                try {
                    report.checks.push({ name: `[${width}] ${name}`, passed: true, ms: Date.now() - started, detail: (await fn()) ?? null });
                } catch (error) {
                    report.checks.push({ name: `[${width}] ${name}`, passed: false, ms: Date.now() - started, error: String(error?.message ?? error).slice(0, 1500) });
                    try { await shot(`fail-${report.checks.length}`); } catch { /* 続ける */ }
                }
            };
            await check('ログインして案件を開く', async () => {
                await page.goto(`${origin}/login?redirect=${encodeURIComponent('/projects/' + projectId)}`, { waitUntil: 'domcontentloaded' });
                await page.locator('#email').fill(cred.email);
                await page.locator('#password').fill(cred.password);
                await page.getByRole('button', { name: 'ログイン', exact: true }).click();
                await page.waitForURL(`${origin}/projects/${projectId}`, { timeout: 90000 });
                return 'ok';
            });
            await check('頁の判定の後、1 頁が伏図になり、階は今見ている階（1F）が入っている', async () => {
                await page.getByRole('button', { name: OPEN_WIZARD }).click();
                await page.getByText(/全1頁/).first().click();
                await page.getByText('選択した図面の頁を判定する →').click();
                const role = page.getByLabel('p1 の役割', { exact: true });
                await role.waitFor({ state: 'visible', timeout: 600000 });
                await page.getByText(/AIが頁の種類を判定中/).waitFor({ state: 'detached', timeout: 900000 });
                assert.equal(await role.inputValue(), 'FLOOR_PLAN', 'p1 が伏図になっていない');
                const floor = page.getByLabel('p1 の階', { exact: true });
                assert.equal(await floor.inputValue(), floor1, '階が今見ている階（1F）になっていない');
                const text = await floor.evaluate(el => el.options[el.selectedIndex]?.textContent ?? '');
                assert.match(text, /1F/);
                await shot('classified');
                return { role: 'FLOOR_PLAN', floor: text };
            });
            await check('「案件に無い階」の一覧は出ず、そのまま次へ進める', async () => {
                assert.equal(await page.getByLabel('案件に無い階', { exact: true }).count(), 0, '案件に無い階の一覧が出ている');
                assert(await page.getByText(NEXT).isEnabled(), '次へ進めない');
                return 'ok';
            });
            await check('実行内容の確認に「p1 → 1F」が出て、実行のボタンが押せる（実行はしない）', async () => {
                await page.getByText(NEXT).click();
                await page.getByText('この内容で実行します').waitFor({ state: 'visible', timeout: 10000 });
                assert(await page.getByText('p1 → 1F').isVisible(), '「p1 → 1F」が出ていない');
                assert(await page.getByText('🚀 一括取込を実行').isEnabled(), '実行のボタンが押せない');
                await shot('confirm');
                const m = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
                report.overflow.push({ width, scene: 'confirm', ...m });
                assert(m.scrollWidth <= m.innerWidth, `横のはみ出し: ${m.scrollWidth} > ${m.innerWidth}`);
                return 'ok';
            });
            await context.close();
        }
    } finally {
        await browser.close();
    }
    report.floors_after = psql(`select name, elevation from floors where project_id = '${projectId}' order by elevation;`).split('\n');
    report.members_after = Number(psql(`select count(*) from members m join floors f on f.id = m.floor_id where f.project_id = '${projectId}';`));
    report.finished_at = new Date().toISOString();
    report.passed = report.checks.every(c => c.passed) && !report.page_errors.length && !report.unexpected_writes.length
        && report.members_after === 0 && report.floors_after.length === 1;
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1) + '\n');
    console.log(JSON.stringify({ passed: report.passed, checks: report.checks.map(c => [c.name, c.passed, c.error ?? c.detail ?? null]),
        page_errors: report.page_errors.length, unexpected_writes: report.unexpected_writes, console_errors: report.console_errors.length,
        overflow: report.overflow, floors_after: report.floors_after, members_after: report.members_after }, null, 1));
    process.exit(report.passed ? 0 : 1);
})().catch(error => { console.error(error); process.exit(2); });
