/* 同じ候補イメージで、案件の AGENTS.md「検証の入口」の UI 項に挙がる画面（CAD 画面の底受けタブ・入力確認・
 * 取込の画面、/admin）を、書込なしで通す確認（2026-11-11）。今回の変更が直接触らない画面の回帰の確認。
 *
 *   FWQO_STATE_DIR=<isolated_stack の状態> FWQO_UI_SOURCE=<元ソースの frontend/> FWQO_UI_COMMIT=<commit> \
 *     node check-ui-regression.cjs <fixture.json> <画面の URL> <結果 JSON>
 *
 * 許可する書込はログイン（POST /api/auth/login）だけ。ほかの非 GET 要求は止め（abort）、失敗として数える。
 * 外への要求は止める（Google Fonts の CSS は空で返す）。合成データだけ（ui_data.py seed の案件 P）。
 */
'use strict';
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module'), crypto = require('crypto');
const { execFileSync } = require('child_process');
const assert = require('node:assert/strict');

const root = path.resolve(__dirname, '../../../..'), front = path.join(root, 'frontend');
const req = Module.createRequire(path.join(front, 'package.json'));
const { chromium, expect: baseExpect } = req('@playwright/test');
const expect = baseExpect.configure({ timeout: 30000 });

const [fixturePath, baseUrl, outPath] = process.argv.slice(2);
const base = new URL(baseUrl);
assert(/^(127\.0\.0\.1|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|192\.168\.\d+\.\d+)$/.test(base.hostname),
    '画面の URL は手元・コンテナの内部アドレスだけ');
assert(!['3800', '8800', '4041'].includes(base.port), '公開中の環境には送らない');
const origin = base.origin;
const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
const cred = JSON.parse(fs.readFileSync(path.join(process.env.FWQO_STATE_DIR, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const P = fixture.main.id;
const label = text => text.replace(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/g, id => (id === P ? '{P}' : '{id}'));
const sourceFront = path.resolve(process.env.FWQO_UI_SOURCE || front);
const sourceCommit = process.env.FWQO_UI_COMMIT || fixture.stack?.commit;
const targets = ['app/projects/[id]/page.tsx', 'app/admin/page.tsx', 'components/spreadsheet/BottomFormworkPanel.tsx',
    'components/SpreadsheetPanel.tsx', 'components/Sidebar.tsx', 'services/api.ts', 'middleware.ts'];
const sha = data => crypto.createHash('sha256').update(data).digest('hex');
const sourceHashes = () => Object.fromEntries(targets.map(name => [name, sha(fs.readFileSync(path.join(sourceFront, 'src', name)))]));
const committedHashes = () => Object.fromEntries(targets.map(name => [name,
    sha(execFileSync('git', ['-C', root, 'show', `${sourceCommit}:frontend/src/${name}`]))]));

const report = {
    started_at: new Date().toISOString(), source_commit: sourceCommit, source_hashes: sourceHashes(),
    checks: [], page_errors: [], console_errors: [], non_get_requests: [], unexpected_writes: [], external_blocked: [],
    intercepted_font_styles: 0, api_failures: [], api_response_count: 0, overflow: [], screenshots: [], customer_data_used: false,
};
let browser, page, width = 0, currentStep = 'start';

async function step(name, fn) {
    currentStep = name;
    const started = Date.now();
    try {
        const detail = await fn();
        report.checks.push({ width, name, passed: true, ms: Date.now() - started, detail: detail ?? null });
    } catch (error) {
        report.checks.push({ width, name, passed: false, ms: Date.now() - started, error: label(String(error?.message ?? error)).slice(0, 1500) });
        try { await shot(`regress-fail-${report.checks.length}`); } catch { /* 続ける */ }
    }
}
async function shot(name) {
    const file = `${name}-${width}.png`;
    await page.screenshot({ path: path.join(outDir, file) });
    report.screenshots.push(file);
}
async function overflow(scene) {
    const m = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
    m.ok = m.scrollWidth <= m.innerWidth;
    report.overflow.push({ width, scene, ...m });
    if (width === 1366) assert(m.ok, `横のはみ出し（${scene}）: ${m.scrollWidth} > ${m.innerWidth}`);
}

(async () => {
    browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
        headless: true, args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
    });
    for (const w of [1366, 1920]) {
        width = w;
        const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block', locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
        let loginAllowed = false;
        await context.route('**/*', route => {
            const request = route.request(), target = new URL(request.url()), method = request.method();
            if (target.hostname === 'fonts.googleapis.com' && target.pathname === '/css2' && method === 'GET') {
                report.intercepted_font_styles += 1;
                return route.fulfill({ status: 200, contentType: 'text/css', body: '' });
            }
            if (target.origin !== origin) {
                report.external_blocked.push({ width, step: currentStep, method, host: target.hostname, path: target.pathname });
                return route.abort();
            }
            if (method === 'GET') return route.continue();
            const entry = { width, step: currentStep, method, path: label(target.pathname) };
            if (loginAllowed && method === 'POST' && target.pathname === '/api/auth/login') {
                loginAllowed = false;
                report.non_get_requests.push({ ...entry, allowed: 'ログイン' });
                return route.continue();
            }
            report.non_get_requests.push({ ...entry, allowed: false });
            report.unexpected_writes.push(entry);
            return route.abort();
        });
        page = await context.newPage();
        page.setDefaultTimeout(60000);
        page.setDefaultNavigationTimeout(120000);
        page.on('pageerror', error => report.page_errors.push({ width, step: currentStep, message: String(error.message).slice(0, 500) }));
        page.on('console', message => { if (message.type() === 'error') report.console_errors.push({ width, step: currentStep, text: label(message.text()).slice(0, 300) }); });
        page.on('response', response => {
            const target = new URL(response.url());
            if (target.origin !== origin || !target.pathname.startsWith('/api/')) return;
            report.api_response_count += 1;
            if (response.status() >= 400) report.api_failures.push({ width, step: currentStep, method: response.request().method(), path: label(target.pathname), status: response.status() });
        });

        await step('ログインして CAD 画面（部材一覧・入力確認のボタン）', async () => {
            loginAllowed = true;
            await page.goto(`${origin}/login?redirect=${encodeURIComponent('/projects/' + P)}`, { waitUntil: 'domcontentloaded' });
            await page.locator('#email').fill(cred.email);
            await page.locator('#password').fill(cred.password);
            await page.getByRole('button', { name: 'ログイン', exact: true }).click();
            await page.waitForURL(`${origin}/projects/${P}`, { timeout: 60000 });
            await expect(page.getByText(fixture.main.name, { exact: true }).first()).toBeVisible({ timeout: 60000 });
            await expect(page.getByRole('tab', { name: /部材一覧 \(4\)/ })).toBeVisible();
            await expect(page.getByRole('button', { name: '選択中の0件の入力を確認', exact: true })).toBeDisabled();
            await shot('regress-cad');
            await overflow('CAD 画面');
        });

        await step('底受けタブ（数量を作らず、保存された計算の内訳を読む）', async () => {
            await page.getByRole('tab', { name: '底受け', exact: true }).click();
            const panel = page.getByLabel('底受け面積');
            await expect(panel).toContainText('底受け面積（㎡）', { timeout: 30000 });
            await expect(panel).toContainText('案件全体', { timeout: 30000 });
            const text = (await panel.innerText()).replace(/\s+/g, ' ').trim().slice(0, 300);
            await shot('regress-bottom');
            await overflow('底受けタブ');
            return { text };
        });

        await step('取込の画面を開いて閉じる（送らない）', async () => {
            await page.getByRole('button', { name: '図面ファイル取込を開く（JWW・PDF・画像・DXF）', exact: true }).click();
            await expect(page.getByRole('heading', { name: '📚 図面一括取込' })).toBeVisible();
            await shot('regress-import');
            await page.keyboard.press('Escape');
            await expect(page.getByRole('heading', { name: '📚 図面一括取込' })).toBeHidden();
        });

        await step('/admin の統計と AI の設定（読むだけ）', async () => {
            await page.goto(`${origin}/admin`);
            await expect(page.getByRole('heading', { name: '管理者ダッシュボード' })).toBeVisible({ timeout: 60000 });
            await page.getByRole('button', { name: '📊 統計', exact: true }).click();
            await expect(page.getByText('総プロジェクト', { exact: true })).toBeVisible();
            await shot('regress-admin');
            await page.getByRole('button', { name: '🤖 AI', exact: true }).click();
            await expect(page.getByRole('heading', { name: '図面AI読み取りの設定（APIキー）' })).toBeVisible();
            await shot('regress-admin-ai');
            await overflow('/admin');
        });
        await context.close();
    }
    report.source_unchanged = JSON.stringify(report.source_hashes) === JSON.stringify(sourceHashes());
    report.matches_commit = JSON.stringify(report.source_hashes) === JSON.stringify(committedHashes());
    const failed = report.checks.filter(c => !c.passed);
    report.exit_code = failed.length === 0 && report.page_errors.length === 0 && report.unexpected_writes.length === 0
        && report.source_unchanged && report.matches_commit ? 0 : 1;
})().catch(error => {
    report.exit_code = 1;
    report.failure = label(String(error?.stack ?? error)).slice(0, 2000);
}).finally(async () => {
    await browser?.close();
    report.finished_at = new Date().toISOString();
    fs.writeFileSync(outPath, JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify({ exit_code: report.exit_code, checks: report.checks.length,
        failed: report.checks.filter(c => !c.passed).map(c => `${c.width} ${c.name}`), page_errors: report.page_errors.length,
        unexpected_writes: report.unexpected_writes.length, api_failures: report.api_failures.length,
        source_unchanged: report.source_unchanged, matches_commit: report.matches_commit }));
    process.exitCode = report.exit_code;
});
