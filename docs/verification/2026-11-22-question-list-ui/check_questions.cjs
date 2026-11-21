/* 質問の一覧（C4・2026-11-22）の実画面の確かめ。run_check.py が隔離環境（岐阜の読み直しの写し）を起こしてから呼ぶ。
 *
 *   node check_questions.cjs <画面の URL> <資格の置き場> <結果 JSON> <案件 id>
 *
 * API へは画面の中継（<画面>/api）だけで行く。
 *   測り: GET /questions の秒・段ごとの数・行の出所ごとの数・推奨なしの数・読めなかった入口・段の表に無い見張りの種類
 *   1920×1080: 「その他」から開く → 7 段の見出しが聞く順 → 既定の絞り込みの行の数が GET の「済」以外と同じ・
 *              段 5 の部材の順が GET と同じ → はみ出さない → 「すべて」で全部の行 → 「壁の質問を開く」で一覧が閉じて壁の質問が開く
 *   2560×1440: 開いてはみ出さない
 * page error 0・意図しない書込 0（許すのはログイン・更新だけ。この画面は読むだけ）。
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
const ALLOWED = [[/^\/api\/auth\/(login|refresh)$/, 'POST']];
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const report = { started_at: new Date().toISOString(), checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], screenshots: [], public_measure: null };
function record(name, passed, detail) {
    report.checks.push({ name, passed: !!passed, detail: detail ?? null });
    console.log(`${passed ? 'PASS' : 'FAIL'} ${name} ${detail ? JSON.stringify(detail).slice(0, 300) : ''}`);
}

async function open(browser, width, height) {
    const context = await browser.newContext({ viewport: { width, height }, serviceWorkers: 'block', locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
    await context.route('**/*', route => {
        const request = route.request(), url = new URL(request.url()), method = request.method();
        if (url.origin !== ui.origin) {
            if (/fonts\.googleapis\.com/.test(url.hostname)) return route.fulfill({ status: 200, contentType: 'text/css', body: '' });
            return route.abort();
        }
        if (method === 'GET') return route.continue();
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
    // 案件が来る前に「その他」から開くと、案件が来た時に開いた画面が閉じられる（第 56 回）。案件の名前が出るまで待つ
    await page.waitForFunction(() => !document.body.innerText.includes('No Project'), null, { timeout: 300000 });
    await sleep(3000);
    return { context, page };
}

async function shot(page, name) {
    const file = path.join(outDir, `questions-${name}.png`);
    await page.screenshot({ path: file });
    report.screenshots.push(file);
}

async function openList(page) {
    const wait = page.waitForResponse(r => r.request().method() === 'GET' && /\/questions$/.test(new URL(r.url()).pathname), { timeout: 900000 });
    wait.catch(() => {});
    await page.getByLabel('その他の操作').click();
    await page.getByRole('button', { name: '📋 質問の一覧（聞く順）' }).click();
    const dialog = page.getByTestId('question-list-dialog');
    await dialog.waitFor();
    const response = await wait;
    await dialog.getByTestId('question-list-summary').waitFor({ timeout: 900000 });
    return { dialog, status: response.status() };
}

async function overflow(page) {
    return page.evaluate(() => {
        const dialog = document.querySelector('[data-testid="question-list-dialog"]');
        const box = dialog.getBoundingClientRect();
        const items = [...dialog.querySelectorAll('li[data-testid^="question-"]')];
        return { doc: document.documentElement.scrollWidth <= window.innerWidth,
            inside: box.left >= 0 && box.top >= 0 && box.right <= window.innerWidth && box.bottom <= window.innerHeight,
            rows: items.every(li => li.scrollWidth <= li.clientWidth + 1), width: Math.round(box.width), height: Math.round(box.height) };
    });
}

(async () => {
    const login = await fetch(ui.origin + '/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cred.email, password: cred.password }) });
    assert.equal(login.status, 200, 'ログインできない');
    const headers = { 'Content-Type': 'application/json', Cookie: login.headers.getSetCookie().map(c => c.split(';')[0]).join('; ') };
    const started = Date.now();
    const response = await fetch(`${ui.origin}/api/projects/${pid}/questions`, { headers });
    const seconds = (Date.now() - started) / 1000;
    assert.equal(response.status, 200, 'GET /questions');
    const data = await response.json();
    const count = (rows, key) => rows.reduce((acc, r) => { acc[r[key]] = (acc[r[key]] || 0) + 1; return acc; }, {});
    const notDone = data.questions.filter(r => r.state !== 'done');
    report.public_measure = { seconds, total: data.questions.length, summary: data.summary, stages: data.stages,
        by_source: count(data.questions, 'source'), by_state: count(data.questions, 'state'),
        stage5_members: data.questions.filter(r => r.stage === 5).map(r => r.member),
        unmapped_kinds: data.unmapped_kinds, failed_sources: data.failed_sources };
    console.log('measure', JSON.stringify(report.public_measure).slice(0, 600));
    record('GET の段が 1〜7 の順', JSON.stringify(data.stages.map(s => s.stage)) === '[1,2,3,4,5,6,7]');
    record('GET の行が段の順', data.questions.every((r, i, a) => i === 0 || a[i - 1].stage <= r.stage));
    const order = { null: 0, foundation: 1, foundation_beam: 2, column: 3, beam: 4, slab: 5, wall: 6, other: 7 };
    const s5 = report.public_measure.stage5_members.map(m => order[m]);
    record('段 5 の部材の順（基礎 → 壁 → そのほか）', s5.every((v, i) => i === 0 || s5[i - 1] <= v), report.public_measure.stage5_members);
    record('読めなかった入口 0', data.failed_sources.length === 0, data.failed_sources);

    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        {
            const { context, page } = await open(browser, 1920, 1080);
            const { dialog, status } = await openList(page);
            record('「その他」から開く（GET 200）', status === 200, status);
            const headings = await dialog.locator('h3').allTextContents();
            record('7 段の見出しが聞く順', headings.map(h => (h.match(/段 (\d)/) || [])[1]).join('') === '1234567', headings);
            const shown = await dialog.locator('li[data-testid^="question-"]').evaluateAll(els => els.map(e => e.dataset.testid.slice('question-'.length)));
            record('既定の絞り込みの行が GET の「済」以外と同じ（並びも）', JSON.stringify(shown) === JSON.stringify(notDone.map(r => r.id)),
                { shown: shown.length, expected: notDone.length });
            const summary = await dialog.getByTestId('question-list-summary').textContent();
            record('答えが要る問いの数と推奨なしの数が出る',
                summary.includes(`答えが要る問い ${data.summary.open}（うち推奨なし ${data.summary.open_without_recommended}）`), summary.slice(0, 120));
            const box = await overflow(page);
            record('1920×1080 ではみ出さない', box.doc && box.inside && box.rows, box);
            await shot(page, '1920');
            await dialog.getByRole('button', { name: 'すべて' }).click();
            const all = await dialog.locator('li[data-testid^="question-"]').count();
            record('「すべて」で全部の行', all === data.questions.length, { all, expected: data.questions.length });
            const wall = dialog.getByTestId('question-walls:sections');
            if (await wall.count()) {
                await wall.getByRole('button', { name: '壁の質問を開く' }).click();
                await page.getByTestId('wall-questions-dialog').waitFor({ timeout: 600000 });
                record('「壁の質問を開く」で一覧が閉じて壁の質問が開く', (await page.getByTestId('question-list-dialog').count()) === 0);
            } else {
                record('壁の質問の行がある', false);
            }
            await context.close();
        }
        {
            const { context, page } = await open(browser, 2560, 1440);
            await openList(page);
            const box = await overflow(page);
            record('2560×1440 ではみ出さない', box.doc && box.inside && box.rows, box);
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
