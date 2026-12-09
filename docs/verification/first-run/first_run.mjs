// 初回の通し: 画面の『次にすること』と取込の窓の主ボタンだけを押して、新しい案件から内訳書の Excel まで進める
// （Windows の node と Chrome で動かす・run_first_run.py が呼ぶ）。押す物はボタンの文字でなく置き場で選ぶ:
//   図面の欄の案内の ▶／サイドバーの案内の主ボタン／取込の窓の、末尾が ▶・→ の押せるボタン。
// 案内が壊れて同じ一手が続けば失敗にする。押した数・入れた数を数える。
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';

const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const { chromium } = createRequire(import.meta.url)(job.playwright);
const ExcelJS = createRequire(path.join(job.playwright, 'package.json'))('exceljs');
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const origin = new URL(job.origin);
if (!['localhost', '127.0.0.1'].includes(origin.hostname) || ['3800', '8800', '4041'].includes(origin.port)) throw new Error('手元の隔離環境だけ');
const report = { page_errors: [], bad_responses: [], writes: [], steps: [], clicks: 0, inputs: 0, seen: {} };
const started = Date.now();
const browser = await chromium.launch({ channel: process.platform === 'win32' ? 'chrome' : undefined, headless: true, args: ['--force-device-scale-factor=1'] });
const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, locale: 'ja-JP', timezoneId: 'Asia/Tokyo', acceptDownloads: true });
await context.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin.origin && url.protocol.startsWith('http')) return route.abort();
    if (route.request().method() !== 'GET') report.writes.push(`${route.request().method()} ${url.pathname.replace(/[0-9a-f-]{36}/g, '{id}')}`);
    return route.continue();
});
const page = await context.newPage();
page.setDefaultTimeout(60000);
page.on('response', response => { if (response.status() >= 400) report.bad_responses.push(`${response.status()} ${new URL(response.url()).pathname.replace(/[0-9a-f-]{36}/g, '{id}')}`); });
page.on('requestfailed', request => { const url = new URL(request.url()); if (url.origin === origin.origin) report.bad_responses.push(`${request.failure()?.errorText} ${request.method()} ${url.pathname.replace(/[0-9a-f-]{36}/g, '{id}')}`); });
page.on('pageerror', error => report.page_errors.push(String(error.message).slice(0, 300)));
page.on('dialog', async dialog => { report.clicks += 1; report.steps.push(`確認の窓: ${dialog.message().split('\n')[0]}`); await dialog.accept(); });
let photo = 0;
const shot = async name => { await sleep(900); photo += 1; await page.screenshot({ path: path.join(job.out, `${String(photo).padStart(2, '0')}-${name}.png`) }); };
const press = async locator => {
    const label = ((await locator.innerText()) || (await locator.getAttribute('aria-label')) || '').replace(/\s+/g, ' ').trim();
    await locator.click();
    report.clicks += 1;
    report.steps.push(label);
    return label;
};
const region = page.getByRole('region', { name: 'この案件で次にすること' });
const sidebar = page.getByTestId('next-action-guide');
const wizard = page.locator('div.fixed.inset-0').filter({ has: page.getByRole('button', { name: '図面一括取込を閉じる' }) });
const guideText = async () => (await sidebar.innerText()).replace(/\s+/g, ' ');
const waitFor = async (check, label, seconds) => {
    for (let i = 0; i < seconds * 2; i += 1) { if (await check()) return; await sleep(500); }
    throw new Error(`${label} を ${seconds} 秒待っても終わらない（案内: ${await guideText().catch(() => '')}）`);
};
/** 案内の主ボタンを 1 つだけ押す（図面の欄の案内があればそちら） */
const pressGuide = async () => {
    const big = region.getByRole('button').filter({ hasText: '▶' });
    return press(await big.count() ? big.first() : page.getByTestId('next-action-primary'));
};
/** 取込の窓の主ボタン（末尾が ▶・→ で、押せる物がただ 1 つになるまで待つ） */
const pressWizard = async () => {
    const primary = wizard.locator('button:enabled').filter({ hasText: /[▶→]\s*$/ });
    await waitFor(async () => await primary.count() === 1, '取込の窓の主ボタン', 90);
    return press(primary);
};
/** 取込の窓が閉じた後、読み取りが終わって案内が「待つ」でなくなるまで */
const waitReading = async () => {
    await waitFor(async () => {
        if (await sidebar.count() === 0) return false;
        return !/読み取っています/.test(await guideText()) && !(await region.getByText('図面を読み取っています').count());
    }, '読み取り', 240);
};

let failure = null;
try {
    const credentials = JSON.parse(fs.readFileSync(job.credentials, 'utf8'));
    // 入力欄に値を入れる前に、ログイン画面の操作を受け付ける処理を待つ。
    await page.goto(`${job.origin}/login?redirect=${encodeURIComponent('/projects')}`, { waitUntil: 'networkidle' });
    await page.locator('#email').fill(credentials.email);
    await page.locator('#password').fill(credentials.password);
    await page.locator('form button[type=submit]').click();
    await page.waitForURL(`${job.origin}/projects`, { timeout: 120000 });
    await page.getByPlaceholder(/現場名/).fill('初回の通し');
    report.inputs += 1;
    await press(page.getByRole('button', { name: '作成して開始' }));
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}/, { timeout: 120000 });
    const pid = page.url().match(/[0-9a-f-]{36}/)[0];
    await region.waitFor();
    report.seen.new_project = await guideText();
    await shot('new-project');

    // 1. 図面を選ぶ → 頁を確かめる（1 回目の読み取りは失敗させる）
    fs.writeFileSync(job.fail_flag, '1');
    await pressGuide();
    await wizard.locator('input[type=file]').setInputFiles(job.pdf);
    report.inputs += 1;
    await pressWizard();
    await page.getByLabel('p1 の役割').waitFor({ timeout: 90000 });
    await waitFor(async () => !(await page.getByText(/AIが頁の種類を判定中/).count()), '頁の判定', 90);
    report.seen.page_role = await page.getByLabel('p1 の役割').inputValue();
    report.seen.estimate = (await page.getByTestId('reading-estimate').innerText()).replace(/\s+/g, ' ');
    await shot('pages');
    // 頁の判定だけで窓を閉じ、開き直しても続きから始められる（判定はやり直さない）
    const classified = () => report.writes.filter(item => item.includes('classify-pages')).length;
    const before = classified();
    await page.getByRole('button', { name: '図面一括取込を閉じる' }).click();
    report.clicks += 1;
    await page.reload({ waitUntil: 'domcontentloaded' });
    await region.waitFor();
    await sleep(2000);
    report.seen.after_close = await guideText();
    await pressGuide();
    await page.getByLabel('p1 の役割').waitFor();
    if (classified() !== before) throw new Error('続きから開いたのに、頁の判定をやり直した');
    await pressWizard();
    await page.waitForTimeout(2500);
    if (await wizard.count()) { await page.keyboard.press('Escape'); if (await wizard.count()) await page.getByRole('button', { name: '図面一括取込を閉じる' }).click(); }
    await waitFor(async () => /失敗しました/.test(await guideText().catch(() => '')), '読み取りの失敗の案内', 120);
    report.seen.after_failure = await guideText();
    report.seen.failure_big = (await region.innerText()).replace(/\s+/g, ' ');
    if (/内部エラー/.test(report.seen.after_failure)) throw new Error('失敗の理由が「内部エラー」になっている');
    await shot('read-failed');

    // 2. もう一度（今度は読める）
    fs.unlinkSync(job.fail_flag);
    report.seen.retry_from = report.clicks;
    // 会社の上限を、伏図の 1 要求が入らない額に下げておく（管理画面の操作は、初回の通しの手数に数えない）
    const admin = await context.newPage();
    await admin.goto(`${job.origin}/admin?tab=ai`, { waitUntil: 'domcontentloaded' });
    const cost = admin.getByRole('region', { name: 'AI の費用と上限' });
    await cost.getByText(/今月/).first().waitFor({ timeout: 60000 });
    await cost.getByLabel('1 回の要求の上限（米ドル）').fill('4');
    await cost.getByRole('button', { name: '上限を保存' }).click();
    await cost.getByText('上限を保存しました').waitFor({ timeout: 30000 });
    report.seen.admin_cost = (await cost.innerText()).replace(/\s+/g, ' ');
    await admin.screenshot({ path: path.join(job.out, '00-admin-cost.png') });
    await admin.close();
    await pressGuide();
    await page.getByLabel('p1 の役割').waitFor();
    await pressWizard();
    await page.waitForTimeout(2500);
    if (await wizard.count()) await page.getByRole('button', { name: '図面一括取込を閉じる' }).click();
    // 費用の上限で止まる → 案内から、止めた頁の続きを読み取る（取込の画面は開かない）
    await waitFor(async () => /止めた頁の続きを読み取る（1頁）/.test(await guideText().catch(() => '')), '費用の上限で止めた案内', 120);
    report.seen.cost_stop = await guideText();
    report.seen.cost_stop_big = (await region.innerText()).replace(/\s+/g, ' ');
    if (!/1 回の要求 4 米ドル/.test(report.seen.cost_stop)) throw new Error('止めた段と額が案内に出ていない');
    await shot('cost-stopped');
    await pressGuide();
    await sleep(1500);
    if (await wizard.count()) throw new Error('続きの読み取りで取込の画面が開いた');
    if (!report.writes.some(item => item === 'POST /api/projects/{id}/imports/{id}/continue')) throw new Error('続きの要求が出ていない');
    report.seen.running = await guideText();
    await shot('reading');
    await waitReading();
    await waitFor(async () => !(await region.count()), '部材が入る', 120);
    await sleep(2500);
    report.seen.after_import = await guideText();
    await shot('imported');

    // 3. 案内のとおり、内訳書まで
    let last = null, same = 0;
    for (let turn = 0; turn < 12; turn += 1) {
        await sleep(1500);
        const text = await guideText();
        same = text === last ? same + 1 : 0;
        last = text;
        if (same >= 2) throw new Error(`同じ案内が続く: ${text}`);
        const primary = page.getByTestId('next-action-primary');
        await primary.waitFor();
        if (await primary.evaluate(node => node.tagName) === 'A') {
            // 読取確認: 赤い行（要修正）の空の寸法を入れて、確かめて、積算する
            report.seen.fix_members = text;
            await press(primary);
            await page.getByLabel('読取確認画面').waitFor();
            await sleep(4000);
            report.seen.review_rows = await page.locator('tr[data-review-row]').count();
            await shot('review');
            // 図面に無かった値（高さ 0.5・天端 -0.6）を、F2 の行に入れる
            const row = page.locator('tr[data-review-row]').filter({ hasText: 'F2' }).first();
            for (const [column, value] of [[2, '0.5'], [3, '-0.6']]) {
                const cell = row.locator('td[data-ss-cell]').nth(column);
                await cell.locator('[data-editable-cell]').click();
                report.clicks += 1;
                await cell.locator('input').waitFor({ timeout: 10000 });
                await page.keyboard.type(value);
                await page.keyboard.press('Tab');
                report.inputs += 1;
                await sleep(3000);
            }
            report.seen.review_after_fill = (await page.locator('header [role=status]').first().innerText()).replace(/\s+/g, ' ');
            await shot('review-filled');
            for (const name of [/符号を確認$/, /符号も確認$/]) {
                const button = page.getByRole('button', { name });
                if (await button.isEnabled()) { await press(button); await sleep(5000); }
            }
            // 寸法の候補が食い違う部材は、まとめての確認に入らない。群を開いて 1 つずつ確かめる
            const openSettle = page.getByRole('button', { name: /を開いて確かめる$/ });
            for (let k = 0; k < 5 && await openSettle.count(); k += 1) { await press(openSettle.first()); await sleep(800); }
            const settle = page.getByRole('button', { name: /を今の値で確かめた$/ });
            report.seen.settled = await settle.count();
            if (report.seen.settled !== 1) throw new Error(`食い違いの部材の数が違う: ${report.seen.settled}`);
            await press(settle.first());
            await waitFor(async () => !(await settle.count()), '食い違いの部材を確かめる', 60);
            await shot('review-confirmed');
            await press(page.getByRole('button', { name: '積算を実行' }));
            await waitFor(async () => (await page.getByRole('button', { name: '積算を実行' }).count()) === 1, '積算', 180);
            await sleep(3000);
            report.seen.review_status = (await page.locator('header [role=status]').first().innerText()).replace(/\s+/g, ' ');
            await shot('review-calculated');
            await page.goto(`${job.origin}/projects/${pid}`, { waitUntil: 'domcontentloaded' });
            await sidebar.waitFor();
            await sleep(3000);
            continue;
        }
        if (await page.getByTestId('next-action-breakdown').count()) {
            report.seen.at_breakdown = text;
            await press(primary);                      // 警告の一覧を見てから
            report.seen.warnings = (await page.getByTestId('next-action-warnings').innerText()).replace(/\s+/g, ' ');
            await shot('warnings');
            await press(page.getByTestId('next-action-breakdown'));
            break;
        }
        await press(primary);
        await waitFor(async () => (await guideText()) !== text, `「${text}」の後`, 180);
        await sleep(2500);
        report.seen[`after_${turn}`] = await guideText();
        await shot(`turn-${turn}`);
    }
    await waitFor(async () => await page.getByRole('tab', { name: /内訳書を見る/ }).getAttribute('aria-selected') === 'true', '内訳書の表', 20);
    await sleep(3000);
    await shot('breakdown');
    const download = page.waitForEvent('download', { timeout: 60000 });
    await press(page.getByRole('button', { name: /内訳書.*Excel|Excel.*内訳書|内訳書Excel/ }).or(page.getByRole('link', { name: /内訳書.*Excel|内訳書Excel/ })).first());
    const file = path.join(job.out, 'breakdown.xlsx');
    await (await download).saveAs(file);
    report.seen.excel_bytes = fs.statSync(file).size;
    report.seen.total = (await page.getByText(/計算済み小計/).first().locator('..').innerText()).replace(/\s+/g, ' ').slice(0, 160);
    // 案内のとおりに進んで着いた小計が 0 なら不合格（除外された部材を案内が拾えていない）
    const total = Number((report.seen.total.match(/小計[:：]?\s*([\d.,]+)/) ?? [])[1]?.replace(/,/g, ''));
    if (!(total > 0)) throw new Error(`内訳書に着いたが小計が 0 か読めない: ${report.seen.total}`);
    const workbook = new ExcelJS.Workbook();
    await workbook.xlsx.readFile(file);
    const sheet = workbook.getWorksheet('内訳書');
    if (!sheet) throw new Error('内訳書のシートがありません');
    // 合成図面にあるのは基礎と地中梁。諸経費にも同じ面積を掛ける行があるため、部位を指定する。
    const areas = new Map();
    sheet.eachRow(row => {
        const name = row.getCell(2).text;
        if (!['基礎', '地中梁'].includes(name)) return;
        const quantity = row.getCell(4).value;
        if (row.getCell(5).text !== 'm²' || typeof quantity !== 'number' || quantity <= 0) {
            throw new Error(`内訳書の「${name}」に有効な面積がありません`);
        }
        areas.set(name, (areas.get(name) ?? 0) + quantity);
    });
    // 独立基礎の側面は F1 が 4 個 × 4 面 × 1.5 × 0.6、F2 が 1 個 × 4 面 × 1.0 × 0.5。
    const foundationArea = 4 * 4 * 1.5 * 0.6 + 4 * 1.0 * 0.5;
    if (areas.size !== 2 || Math.abs(areas.get('基礎') - foundationArea) >= 0.005) {
        throw new Error('内訳書の基礎と地中梁の明細が合成図面と一致しません');
    }
    const sheetTotal = areas.get('基礎') + areas.get('地中梁');
    report.seen.excel_areas_m2 = Object.fromEntries(areas);
    if (Math.abs(sheetTotal - total) >= 0.005) {
        throw new Error(`内訳書の面積明細（${sheetTotal} m²）が画面（${total} m²）と一致しません`);
    }
    await shot('done');
} catch (error) {
    failure = String(error?.message ?? error).slice(0, 800);
    await page.screenshot({ path: path.join(job.out, 'failure.png') }).catch(() => null);
}
report.failure = failure;
report.seconds = Math.round((Date.now() - started) / 1000);
fs.writeFileSync(path.join(job.out, 'flow.json'), JSON.stringify(report, null, 1));
console.log(JSON.stringify(report, null, 1));
await browser.close();
process.exit(failure || report.page_errors.length ? 1 : 0);
