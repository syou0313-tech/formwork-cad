/* 図面一括取込の案内画面の実画面確認（2026-11-11・段階 2）。1366 と 1920 の 2 つの幅で確かめる。
 *
 *   FWQO_STATE_DIR=<live_stack の状態> node check-wizard-ui.cjs <画面の URL> <案件 ID> <DB のコンテナ名> <結果 JSON>
 *
 * 案件は「1F だけ」の新しい案件（read_trial.py setup --plain。利用者の初期状態）に、実務の構造図 71 頁を保管したもの。
 * 確かめること:
 *   1. 頁の判定の後、役割が最初から入っている（伏図 6・断面リスト 7・柱の符号の図 1。梁スリーブ図は対象外）。
 *      71 頁のうち対象外の 57 頁は畳まれ、内訳が 1 行で出る。
 *   2. 伏図の階: 案件にある階（1F）は自動で割り当て、無い階は「未選択（図面は 2F）」。今見ている階へ入れない。
 *   3. 案件に無い階の一覧に、注記から読めた高さ（2F=5・3F=9.5・4F=14・RF=18.5）が入り、読めない階（基礎）は空。
 *      階が決まっていない伏図がある間は、次へ進めない。
 *   4. （1366）高さを入れて「この階を作って割り当てる」→ 階ができ、伏図に割り当たり、次へ進める。
 *      実行内容の確認に、柱の符号の図が出る。取込の実行はしない（AI の費用をかけない）。
 *   5. （1920）開き直して判定し直すと、作った階へ自動で割り当たり、一覧は出ない。
 *   6. page error 0・意図しない書込 0・横のはみ出しなし（1366）。
 *
 * 画面は反映候補のイメージのコンテナ、API・DB・処理担当は live_stack.py の隔離環境。頁の判定で、図名から役割が
 * 決まらない頁だけ、ページ画像が外部の AI へ送られる（送ってよいと判断された図面だけを使う）。
 * 許可する書込: ログイン・更新、頁の判定の開始、階の作成。ほかの非 GET は止めて失敗として数える。
 * 図面の名前と縮小画像が画面写真に写るので、画面写真は repo に置かず、結果 JSON と同じ非公開の場所へ出す。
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
    /^\/api\/projects\/[0-9a-f-]{36}\/floors$/,
];

function psql(sql) {
    return execFileSync('docker', ['exec', '-i', dbContainer, 'psql', '-U', 'postgres', '-d', 'formwork_rr', '-At', '-F', '|', '-v', 'ON_ERROR_STOP=1'],
        { input: sql, encoding: 'utf8' }).trim();
}

const report = { started_at: new Date().toISOString(), widths: WIDTHS, checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], external_blocked: [], overflow: [], screenshots: [], customer_data_used: true };
const pages = {};

async function check(name, fn) {
    const started = Date.now();
    try {
        const detail = await fn();
        report.checks.push({ name, passed: true, ms: Date.now() - started, detail: detail ?? null });
    } catch (error) {
        report.checks.push({ name, passed: false, ms: Date.now() - started, error: String(error?.message ?? error).slice(0, 1500) });
        for (const width of WIDTHS) { try { await shot(width, `fail-${report.checks.length}`); } catch { /* 続ける */ } }
    }
}
async function shot(width, name) {
    const file = `wizard-${name}-${width}.png`;
    await pages[width].screenshot({ path: path.join(outDir, file) });
    report.screenshots.push(file);
}
const value = (page, label) => page.getByLabel(label, { exact: true }).inputValue();
const selectedText = (page, label) => page.getByLabel(label, { exact: true }).evaluate(el => el.options[el.selectedIndex]?.textContent ?? '');

async function openAndClassify(page) {
    await page.getByRole('button', { name: OPEN_WIZARD }).click();
    await page.getByText(/全71頁/).first().click();
    await page.getByText('選択した図面の頁を判定する →').click();
    await page.getByLabel('p42 の役割', { exact: true }).waitFor({ state: 'visible', timeout: 600000 });
    await page.getByText(/AIが頁の種類を判定中/).waitFor({ state: 'detached', timeout: 900000 });
}

(async () => {
    const floorsBefore = psql(`select name from floors where project_id = '${projectId}' order by name;`);
    assert.equal(floorsBefore, '1F', '案件の階が 1F だけではない（利用者の初期状態の案件で確かめる）');
    assert.equal(psql(`select count(*) from background_tasks where status in ('PENDING','RUNNING');`), '0', '実行中の処理が残っている');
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
            pages[width] = page;
            await check(`[${width}] ログインして案件を開く`, async () => {
                await page.goto(`${origin}/login?redirect=${encodeURIComponent('/projects/' + projectId)}`, { waitUntil: 'domcontentloaded' });
                await page.locator('#email').fill(cred.email);
                await page.locator('#password').fill(cred.password);
                await page.getByRole('button', { name: 'ログイン', exact: true }).click();
                await page.waitForURL(`${origin}/projects/${projectId}`, { timeout: 90000 });
                return 'ok';
            });
        }

        const small = pages[1366], wide = pages[1920];
        await check('[1366] 頁の判定の後、役割と階が最初から入っている', async () => {
            await openAndClassify(small);
            const summary = await small.getByLabel('頁の内訳', { exact: true }).textContent();
            assert.match(summary, /伏図 6 頁/); assert.match(summary, /断面リスト 7 頁/);
            assert.match(summary, /柱の符号の図 1 頁/); assert.match(summary, /対象外 57 頁/);
            // 対象外の頁は畳まれている（取り込む 14 頁だけが並ぶ）。表示に切り替えて役割を確かめ、畳み直す
            assert.equal(await small.getByLabel('p68 の役割', { exact: true }).count(), 0, '対象外の頁が畳まれていない');
            await small.getByText('対象外の頁も表示する').click();
            const roles = {};
            for (const n of [37, 38, 39, 40, 41, 42, 48, 49, 50, 58, 67, 68, 71]) roles[n] = await value(small, `p${n} の役割`);
            await small.getByText('対象外の頁を畳む').click();
            roles.summary = summary.replace(/\s+/g, ' ').slice(0, 120);
            for (const n of [37, 38, 39, 40, 41, 42]) assert.equal(roles[n], 'FLOOR_PLAN', `p${n} が伏図になっていない`);
            assert.equal(roles[49], 'COLUMN_KEY', '柱芯線図が柱の符号の図になっていない');
            assert.equal(roles[50], 'SCHEDULE'); assert.equal(roles[58], 'SCHEDULE');
            assert.equal(roles[67], 'SKIP'); assert.equal(roles[68], 'SKIP', '梁スリーブ図が伏図になっている');
            // 階: 1F は案件にあるので自動で入る。2F は案件に無いので未選択（今見ている 1F へ入れない）
            assert.equal(await value(small, 'p38 の階'), floor1);
            assert.equal(await value(small, 'p39 の階'), '');
            assert.match(await selectedText(small, 'p39 の階'), /未選択（図面は 2F）/);
            await shot(1366, 'classified');
            return roles;
        });
        await check('[1366] 案件に無い階の一覧に、注記から読めた高さが入っている。決まるまで次へ進めない', async () => {
            const banner = small.getByLabel('案件に無い階', { exact: true });
            await banner.waitFor({ state: 'visible', timeout: 10000 });
            assert.match(await banner.textContent(), /案件にまだ 5 件ありません/);
            const heights = {};
            for (const name of ['基礎', '2F', '3F', '4F', 'RF']) heights[name] = await value(small, `${name} の高さ（m）`);
            assert.deepEqual(heights, { '基礎': '', '2F': '5', '3F': '9.5', '4F': '14', 'RF': '18.5' });
            assert(await small.getByText(NEXT).isDisabled(), '階が決まっていないのに次へ進める');
            assert(await small.getByText(/階が決まっていない伏図の頁があります（p37, p39, p40, p41, p42）/).isVisible());
            await banner.scrollIntoViewIfNeeded();
            await shot(1366, 'missing-floors');
            const m = await small.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
            report.overflow.push({ width: 1366, scene: 'missing-floors', ...m });
            assert(m.scrollWidth <= m.innerWidth, `横のはみ出し: ${m.scrollWidth} > ${m.innerWidth}`);
            const box = await banner.boundingBox();
            assert(box && box.x >= 0 && box.x + box.width <= 1366, '一覧が画面の幅に収まっていない');
            return heights;
        });
        await check('[1366] 高さを入れて階を作ると、伏図に割り当たり、次へ進める', async () => {
            await small.getByText('この階を作って割り当てる').click();          // 基礎の高さが空のまま → 作らない
            await small.getByText(/高さが入っていない階があります/).first().waitFor({ state: 'visible', timeout: 10000 });
            assert.equal(psql(`select count(*) from floors where project_id = '${projectId}';`), '1', '高さが空のまま階が作られた');
            await small.getByLabel('基礎 の高さ（m）', { exact: true }).fill('-1.5');
            await small.getByText('この階を作って割り当てる').click();
            await small.getByLabel('案件に無い階', { exact: true }).waitFor({ state: 'detached', timeout: 60000 });
            const floors = psql(`select name, elevation from floors where project_id = '${projectId}' order by elevation;`).split('\n');
            assert.deepEqual(floors, ['基礎|-1.5', '1F|0', '2F|5', '3F|9.5', '4F|14', 'RF|18.5']);
            assert.match(await selectedText(small, 'p39 の階'), /^階: 2F$/);
            assert.match(await selectedText(small, 'p37 の階'), /^階: 基礎$/);
            assert.match(await selectedText(small, 'p42 の階'), /^階: RF$/);
            assert(await small.getByText(NEXT).isEnabled(), '階を割り当てたのに次へ進めない');
            await shot(1366, 'floors-created');
            return floors;
        });
        await check('[1366] 実行内容の確認に、柱の符号の図と伏図の階が出る（実行はしない）', async () => {
            await small.getByText(NEXT).click();
            await small.getByText('この内容で実行します').waitFor({ state: 'visible', timeout: 10000 });
            const keyLine = await small.getByText(/続けて、柱の符号の図から柱の符号を読取/).locator('..').textContent();
            assert.match(keyLine, /p49/);
            assert(await small.getByText('p39 → 2F').isVisible());
            assert(await small.getByText('🚀 一括取込を実行').isEnabled());
            await shot(1366, 'confirm');
            const m = await small.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
            report.overflow.push({ width: 1366, scene: 'confirm', ...m });
            assert(m.scrollWidth <= m.innerWidth, `横のはみ出し: ${m.scrollWidth} > ${m.innerWidth}`);
            return keyLine.slice(0, 60);
        });
        await check('[1920] 開き直して判定し直すと、作った階へ自動で割り当たり、一覧は出ない', async () => {
            await wide.reload({ waitUntil: 'domcontentloaded' });
            await openAndClassify(wide);
            assert.equal(await wide.getByLabel('案件に無い階', { exact: true }).count(), 0);
            for (const [n, name] of [[37, '基礎'], [38, '1F'], [39, '2F'], [40, '3F'], [41, '4F'], [42, 'RF']]) {
                assert.match(await selectedText(wide, `p${n} の階`), new RegExp(`^階: ${name}$`), `p${n} の階`);
            }
            assert.equal(await value(wide, 'p49 の役割'), 'COLUMN_KEY');
            assert(await wide.getByText(NEXT).isEnabled());
            await shot(1920, 'reopened');
            const m = await wide.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
            report.overflow.push({ width: 1920, scene: 'reopened', ...m });
            return 'ok';
        });
    } finally {
        await browser.close();
    }
    report.floors_after = psql(`select name, elevation from floors where project_id = '${projectId}' order by elevation;`).split('\n');
    report.members_after = Number(psql(`select count(*) from members m join floors f on f.id = m.floor_id where f.project_id = '${projectId}';`));
    report.finished_at = new Date().toISOString();
    report.passed = report.checks.every(c => c.passed) && !report.page_errors.length && !report.unexpected_writes.length
        && report.members_after === 0;
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1) + '\n');
    console.log(JSON.stringify({ passed: report.passed, checks: report.checks.map(c => [c.name, c.passed, c.error ?? null]),
        page_errors: report.page_errors.length, unexpected_writes: report.unexpected_writes, console_errors: report.console_errors.length,
        overflow: report.overflow, floors_after: report.floors_after }, null, 1));
    process.exit(report.passed ? 0 : 1);
})().catch(error => { console.error(error); process.exit(2); });
