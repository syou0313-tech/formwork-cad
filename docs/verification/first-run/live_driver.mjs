// 実際の AI での初回の通し（live_run.py driver）: Chrome を開いたまま、<置き場>/steps/NN-*.mjs を順に 1 つずつ動かす。
// 段は export default async ({ page, press, fill, shot, guide, report, job }) => 値。押した数・入れた数はここで数える。
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const { chromium } = createRequire(import.meta.url)(job.playwright);
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const origin = new URL(job.origin);
if (origin.hostname !== 'localhost' || ['3800', '8800', '4041'].includes(origin.port)) throw new Error('手元の隔離環境だけ');
const report = { clicks: 0, inputs: 0, steps: [], dialogs: [], page_errors: [], bad_responses: [], started: Date.now() };
const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--force-device-scale-factor=1'] });
const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, locale: 'ja-JP', timezoneId: 'Asia/Tokyo', acceptDownloads: true });
await context.route('**/*', route => {
    const url = new URL(route.request().url());
    return url.origin !== origin.origin && url.protocol.startsWith('http') ? route.abort() : route.continue();
});
const page = await context.newPage();
page.setDefaultTimeout(30000);
const strip = url => new URL(url).pathname.replace(/[0-9a-f-]{36}/g, '{id}');
page.on('response', response => { if (response.status() >= 400) report.bad_responses.push(`${response.status()} ${strip(response.url())}`); });
page.on('pageerror', error => report.page_errors.push(String(error.message).slice(0, 300)));
page.on('dialog', async dialog => { report.clicks += 1; report.dialogs.push(dialog.message().slice(0, 600)); await dialog.accept(); });
const shot = async name => { await sleep(800); await page.screenshot({ path: path.join(job.out, 'shots', `${name}.png`) }); };
const label = async locator => ((await locator.innerText().catch(() => '')) || (await locator.getAttribute('aria-label')) || '').replace(/\s+/g, ' ').trim().slice(0, 80);
const press = async locator => { const text = await label(locator); await locator.click(); report.clicks += 1; report.steps.push(`押す: ${text}`); return text; };
const fill = async (locator, value) => { await locator.fill(String(value)); report.inputs += 1; report.steps.push(`入れる: ${value}`); };
/** 表の升を選んで打つ（押す 1・入れる 1） */
const cell = async (locator, value) => {
    await locator.click(); report.clicks += 1;
    await page.keyboard.type(String(value)); await page.keyboard.press('Enter');
    report.inputs += 1; report.steps.push(`升に入れる: ${value}`); await sleep(2500);
};
const guide = async () => (await page.getByTestId('next-action-guide').innerText().catch(() => '（案内なし）')).replace(/\s+/g, ' ');
const credentials = JSON.parse(fs.readFileSync(job.credentials, 'utf8'));
await page.goto(`${job.origin}/login?redirect=${encodeURIComponent('/projects')}`, { waitUntil: 'domcontentloaded' });
await page.locator('#email').fill(credentials.email);
await page.locator('#password').fill(credentials.password);
await page.locator('form button[type=submit]').click();
await page.waitForURL(`${job.origin}/projects`, { timeout: 60000 });
report.started = Date.now();
const dir = path.join(job.out, 'steps');
for (;;) {
    if (fs.existsSync(path.join(job.out, 'stop'))) break;
    const next = fs.readdirSync(dir).filter(f => f.endsWith('.mjs') && !fs.existsSync(path.join(dir, f.replace(/\.mjs$/, '.json')))).sort()[0];
    if (!next) { await sleep(500); continue; }
    await sleep(200);
    const out = {};
    const before = [report.clicks, report.inputs];
    try { out.value = await (await import(pathToFileURL(path.join(dir, next)).href)).default({ page, press, fill, cell, shot, guide, sleep, report, job }); }
    catch (error) { out.error = String(error?.message ?? error).slice(0, 600); await page.screenshot({ path: path.join(job.out, 'shots', `error-${next}.png`) }).catch(() => null); }
    Object.assign(out, { added: [report.clicks - before[0], report.inputs - before[1]], clicks: report.clicks, inputs: report.inputs, seconds: Math.round((Date.now() - report.started) / 1000), guide: await guide(), dialogs: report.dialogs.splice(0), page_errors: report.page_errors, bad_responses: report.bad_responses.slice(-6) });
    fs.writeFileSync(path.join(job.out, 'report.json'), JSON.stringify(report, null, 1));
    fs.writeFileSync(path.join(dir, next.replace(/\.mjs$/, '.json')), JSON.stringify(out, null, 1));
}
await browser.close();
