// 基礎伏図 1 枚の新しい案件を、画面の案内だけに従って読み取りの開始まで進める（Windows の node で動かす・run_flow.py が呼ぶ）
// 押した回数を数え、書き込みの要求と画面の誤りを残す。前（before）と後（after）で押す物の名前だけが違う
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';

const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const { chromium } = createRequire(import.meta.url)(job.playwright);
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const report = { stage: job.stage, page_errors: [], writes: [], steps: [], seen: {} };
const origin = new URL(job.origin);
if (origin.hostname !== 'localhost' || ['3800', '8800', '4041'].includes(origin.port)) throw new Error('手元の隔離環境だけ');
const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--force-device-scale-factor=1'] });
const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
await context.route('**/*', route => {
    const request = route.request(), url = new URL(request.url());
    if (url.origin !== origin.origin && url.protocol.startsWith('http')) return route.abort();
    if (request.method() !== 'GET' && !/^\/api\/auth\//.test(url.pathname)) {
        report.writes.push(`${request.method()} ${url.pathname.replace(/[0-9a-f-]{36}/g, '{id}')}`);
    }
    return route.continue();
});
const page = await context.newPage();
page.setDefaultTimeout(60000);
page.on('pageerror', error => report.page_errors.push(String(error.message).slice(0, 300)));
const shot = async name => { await sleep(1200); await page.screenshot({ path: path.join(job.out, `${name}.png`) }); };
const press = async (locator, label) => { await locator.click(); report.steps.push(label); };
const guide = async () => (await page.getByTestId('next-action-guide').innerText()).replace(/\s+/g, ' ');
const wide = () => page.setViewportSize({ width: 1920, height: 1080 });
const narrow = () => page.setViewportSize({ width: 1366, height: 900 });

let failure = null;
try {
    const credentials = JSON.parse(fs.readFileSync(job.credentials, 'utf8'));
    await page.goto(`${job.origin}/login?redirect=${encodeURIComponent('/projects')}`, { waitUntil: 'domcontentloaded' });
    await page.locator('#email').fill(credentials.email);
    await page.locator('#password').fill(credentials.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await page.waitForURL(`${job.origin}/projects`, { timeout: 120000 });
    await page.getByPlaceholder(/現場名/).fill('確かめの現場');
    await press(page.getByRole('button', { name: '作成して開始' }), '作成して開始');
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}/, { timeout: 120000 });
    await page.getByTestId('next-action-guide').waitFor();
    report.seen.new_project = await guide();
    await shot('1-new-project');
    await narrow(); await shot('1-new-project-1366'); await wide();

    const start = job.stage === 'after'
        ? page.getByRole('region', { name: 'この案件で次にすること' }).getByRole('button', { name: /図面を保管する/ })
        : page.getByTestId('next-action-guide').getByRole('button', { name: '図面を保管する' });
    await press(start, '図面を保管する');
    await page.locator('input[type=file]').last().setInputFiles(job.pdf);
    report.steps.push('ファイルを選ぶ');
    const classify = page.getByRole('button', { name: '選択した図面の頁を判定する →' });
    await classify.waitFor();
    for (let i = 0; i < 60 && await classify.isDisabled(); i += 1) await sleep(500);
    await press(classify, '選択した図面の頁を判定する');
    const next = page.getByRole('button', { name: job.stage === 'after' ? '読み取りを始める ▶' : '実行内容の確認 →' });
    await page.getByLabel('p1 の役割').waitFor();
    await page.getByText(/AIが頁の種類を判定中/).waitFor({ state: 'detached' });
    await sleep(1000);
    report.seen.role = await page.getByLabel('p1 の役割').inputValue();
    report.seen.floor = await page.getByLabel('p1 の階').evaluate(node => node.selectedOptions[0].textContent.trim());
    report.seen.next_enabled = await next.isEnabled();
    await shot('2-pages');
    await narrow(); await shot('2-pages-1366'); await wide();

    // 頁の判定だけ済んだ所で窓を閉じる → 案件の画面の案内（社長が止まった所）
    if (job.stage === 'after') await page.getByRole('button', { name: '図面一括取込を閉じる' }).click();
    else await page.getByRole('button', { name: '✕' }).click();
    await sleep(2500);
    report.seen.after_close = await guide();
    await shot('3-closed');
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.getByTestId('next-action-guide').waitFor();
    await sleep(2500);
    report.seen.after_reload = await guide();
    await shot('4-reloaded');
    await narrow(); await shot('4-reloaded-1366'); await wide();

    if (job.stage === 'after') {
        // 続きから: AI をもう一度使わずに、頁の確認から開く
        const classifyCalls = report.writes.filter(w => w.includes('classify-pages')).length;
        await page.getByRole('region', { name: 'この案件で次にすること' }).getByRole('button', { name: /読み取りを始める/ }).click();
        await page.getByLabel('p1 の役割').waitFor();
        report.seen.resumed_without_classify = report.writes.filter(w => w.includes('classify-pages')).length === classifyCalls;
        await sleep(1000);
        await press(page.getByRole('button', { name: '読み取りを始める ▶' }), '読み取りを始める');
    } else {
        await page.getByRole('button', { name: /図面ファイル取込を開く/ }).click();
        await page.locator('button', { hasText: 'foundation-plan.pdf' }).first().click();
        await page.getByRole('button', { name: '選択した図面の頁を判定する →' }).click();
        await page.getByLabel('p1 の役割').waitFor();
        await page.getByText(/AIが頁の種類を判定中/).waitFor({ state: 'detached' });
        await press(page.getByRole('button', { name: '実行内容の確認 →' }), '実行内容の確認');
        await shot('5-confirm');
        await press(page.getByRole('button', { name: '🚀 一括取込を実行' }), '一括取込を実行');
    }
    await page.waitForResponse(r => r.url().includes('/import/ai/batch') && r.status() === 202, { timeout: 30000 }).catch(() => null);
    await sleep(1500);
    report.seen.batch_started = report.writes.filter(w => w.includes('/import/ai/batch')).length;
    await shot('6-started');
    await page.keyboard.press('Escape');
    await sleep(1500);
    report.seen.running = await guide();
    await shot('7-running');
    // AI に届かず失敗した後の案内（失敗も「取り込んだ」と言わない）
    await sleep(60000);
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.getByTestId('next-action-guide').waitFor();
    await sleep(2500);
    report.seen.after_failure = await guide();
    await shot('8-after-failure');

    // 読取確認（部材のある前からの案件）の上の欄
    await page.goto(`${job.origin}/projects/${job.pid}/review`, { waitUntil: 'domcontentloaded' });
    await page.getByLabel('読取確認画面').waitFor();
    await sleep(6000);
    const text = await page.locator('body').innerText();
    report.seen.review_developer_words = ['実送信不可', '実承認未取得', '費用上限未検証', '局所試験', '局所領域'].filter(w => text.includes(w));
    report.seen.review_table_top = await page.locator('section[aria-label="部材の表"]').evaluate(node => Math.round(node.getBoundingClientRect().top));
    await shot('9-review');
} catch (error) {
    failure = String(error?.message ?? error).slice(0, 800);
    await page.screenshot({ path: path.join(job.out, 'failure.png') }).catch(() => null);
}
report.failure = failure;
fs.writeFileSync(path.join(job.out, 'flow.json'), JSON.stringify(report, null, 1));
console.log(JSON.stringify(report, null, 1));
await browser.close();
process.exit(failure || report.page_errors.length ? 1 : 0);
