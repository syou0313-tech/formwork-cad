// 工区の反映の前の実画面の確かめ（第 183 回）。visual-quality/shoot.py --hold が起こした隔離環境（fwvq-）に、
// Windows の node（Chrome）から入り、質問の一覧の最初の 1 問 → 拾う工区の窓を 1366×900 と 1920×1080 で撮る。
// 1920 の回だけ 2 つ目の選択肢（B 工区だけ）を選んで「この範囲で拾う」を押す（許す書込は PUT /work-zones だけ・ほかは止めて数える）。
//   node.exe screen.mjs <job.json>   （job は shoot.py が scratch に書いた物）
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const { chromium } = createRequire(import.meta.url)(job.playwright);
const origin = new URL(job.origin);
if (origin.hostname !== 'localhost' || ['3800', '8800', '4041'].includes(origin.port)) throw new Error('手元の隔離環境だけ');
const credentials = JSON.parse(fs.readFileSync(job.credentials, 'utf8'));
const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--force-device-scale-factor=1'] });
const report = { started: new Date().toISOString(), browser: browser.version(), passes: [] };

async function pass(width, height, choose) {
    const r = { viewport: `${width}x${height}`, page_errors: [], unexpected_writes: [], allowed_writes: [], shots: [], checks: {} };
    const context = await browser.newContext({ viewport: { width, height }, locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
    await context.route('**/*', route => {
        const request = route.request(), url = new URL(request.url());
        if (url.origin !== origin.origin && url.protocol.startsWith('http')) return route.abort();
        const where = `${request.method()} ${url.pathname.replace(/[0-9a-f-]{36}/g, '{id}')}`;
        if (request.method() === 'GET' || /^\/api\/auth\/(login|refresh)$/.test(url.pathname)) return route.continue();
        if (choose && request.method() === 'PUT' && /\/work-zones$/.test(url.pathname)) { r.allowed_writes.push(where); return route.continue(); }
        r.unexpected_writes.push(where);
        return route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(120000);
    page.on('pageerror', error => r.page_errors.push(String(error.message).slice(0, 300)));
    const shot = async name => {
        const file = path.join(job.out, `${width}-${name}.png`);
        await page.screenshot({ path: file });
        r.shots.push(path.basename(file));
    };
    // メニューの項目を押して、開くはずの窓（dialogName）が出るまで待つ。15 秒で出なければメニューの写真を撮って 1 回だけ押し直し、押し直した事を記録する
    const menu = async (label, dialogName) => {
        for (let attempt = 0; attempt < 2; attempt += 1) {
            await page.locator('summary[aria-label="その他の操作"]').click();
            await sleep(500);
            if (attempt > 0) await shot(`menu-retry-${dialogName}`);
            await page.getByRole('button', { name: label }).first().click();
            const opened = await page.getByRole('dialog', { name: dialogName }).waitFor({ timeout: 15000 }).then(() => true, () => false);
            if (opened) { await sleep(1500); return; }
            (r.checks.menu_retries ??= []).push(dialogName);
        }
        throw new Error(`メニューから ${dialogName} が開かない`);
    };
    try {
        await page.goto(`${job.origin}/login?redirect=${encodeURIComponent('/projects/' + job.pid)}`, { waitUntil: 'domcontentloaded' });
        await page.locator('#email').fill(credentials.email);
        await page.locator('#password').fill(credentials.password);
        await page.getByRole('button', { name: 'ログイン', exact: true }).click();
        await page.waitForURL(`${job.origin}/projects/${job.pid}`, { timeout: 180000 });
        await page.waitForSelector('.spreadsheet-body', { timeout: 300000 });
        await sleep(5000);
        await menu(/質問の一覧（聞く順）/, '質問の一覧（聞く順）');
        const stage1 = page.locator('[data-testid="question-stage-1"] li').first();
        await stage1.waitFor();
        r.checks.first_question = (await stage1.innerText()).replace(/\s+/g, ' ').slice(0, 300);
        await shot('1-question-list');
        await stage1.getByRole('button').first().click();
        const dialog = page.getByRole('dialog', { name: '拾う工区（施工の範囲）' });
        await dialog.waitFor();
        await page.locator('[data-testid="work-zone-subtotals"]').waitFor({ timeout: 60000 }).catch(() => null);
        await sleep(1000);
        r.checks.question_text = await page.locator('[data-testid="work-zone-question"]').innerText().catch(() => null);
        r.checks.subtotals = await page.locator('[data-testid="work-zone-subtotals"]').innerText().catch(() => null);
        const box = await dialog.boundingBox();
        r.checks.dialog_box = box && { x: Math.round(box.x), y: Math.round(box.y), w: Math.round(box.width), h: Math.round(box.height) };
        r.checks.dialog_fits = !!box && box.y >= 0 && box.y + box.height <= height && box.x >= 0 && box.x + box.width <= width;
        r.checks.dialog_scroll = await page.evaluate(() => {
            const d = document.querySelector('[role="dialog"][aria-modal="true"]');
            return d ? { scroll: d.scrollHeight, client: d.clientHeight } : null;
        });
        await shot('2-work-zone-dialog');
        if (choose) {
            await page.locator('input[name="work-zone-selected"]').nth(1).check();
            r.checks.selected_label = (await page.locator('input[name="work-zone-selected"]:checked').locator('xpath=..').innerText()).trim();
            await page.getByRole('button', { name: 'この範囲で拾う' }).click();
            await page.locator('[data-testid="work-zone-notice"]').waitFor({ timeout: 60000 });
            r.checks.notice = await page.locator('[data-testid="work-zone-notice"]').innerText();
            await sleep(1500);
            await shot('3-after-save');
            await page.getByRole('button', { name: '拾う工区の画面を閉じる' }).click();
            await sleep(1000);
            await menu(/質問の一覧（聞く順）/, '質問の一覧（聞く順）');
            const again = page.locator('[data-testid="question-stage-1"] li').first();
            await again.waitFor();
            r.checks.first_question_after = (await again.innerText()).replace(/\s+/g, ' ').slice(0, 300);
            await shot('4-question-list-after');
        }
    } catch (error) {
        r.failed = String(error.message).slice(0, 400);
        await shot('failed').catch(() => null);
    }
    await context.close();
    report.passes.push(r);
}

await pass(1366, 900, false);
await pass(1920, 1080, true);
await browser.close();
report.finished = new Date().toISOString();
fs.writeFileSync(path.join(job.out, 'screen-result.json'), JSON.stringify(report, null, 1));
const bad = report.passes.some(p => p.failed || p.page_errors.length || p.unexpected_writes.length);
console.log(JSON.stringify(report.passes.map(p => ({ v: p.viewport, failed: p.failed, errors: p.page_errors.length, writes: p.unexpected_writes.length }))));
process.exit(bad ? 1 : 0);
