// 見た目の前後の写真を撮る道具の部品（Windows の node で動かす。shoot.mjs と explore.mjs が使う）
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';

export const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

// 3D の描画を写真の構図に固定する。three.js は初期化の時に描画器を __THREE_DEVTOOLS__ へ知らせるので、
// 製品のコードを変えずに描画器を受け取り、描く直前にカメラの位置だけを決めた値にする
const HOOK = `
(() => {
  const target = new EventTarget();
  window.__vq = { view: null, frames: 0, scene: null, camera: null, renderer: null };
  window.__THREE_DEVTOOLS__ = target;
  target.addEventListener('observe', event => {
    const r = event.detail;
    if (!r || typeof r.render !== 'function') return;
    const original = r.render;
    window.__vq.renderer = r;
    r.render = function (scene, camera, ...rest) {
      if (camera && camera.isPerspectiveCamera) {
        window.__vq.scene = scene; window.__vq.camera = camera; window.__vq.frames += 1;
        const v = window.__vq.view;
        if (v) { camera.position.set(...v.position); camera.lookAt(...v.target); camera.updateMatrixWorld(true); }
      }
      return original.call(this, scene, camera, ...rest);
    };
  });
})();`;

export async function launch(job) {
    const { chromium } = createRequire(import.meta.url)(job.playwright);
    const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--force-device-scale-factor=1', '--ignore-gpu-blocklist'] });
    const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
    await context.addInitScript(HOOK);
    const report = { case: job.case, stage: job.stage, started: new Date().toISOString(), browser: browser.version(),
        page_errors: [], unexpected_writes: [], images: [], shots: [], measures: {} };
    const origin = new URL(job.origin);
    if (origin.hostname !== 'localhost' || ['3800', '8800', '4041'].includes(origin.port)) throw new Error('手元の隔離環境だけ');
    await context.route('**/*', route => {
        const request = route.request(), url = new URL(request.url());
        if (url.origin !== origin.origin && url.protocol.startsWith('http')) return route.abort();
        if (request.method() !== 'GET' && !/^\/api\/auth\/(login|refresh)$/.test(url.pathname)) {
            report.unexpected_writes.push(`${request.method()} ${url.pathname.replace(/[0-9a-f-]{36}/g, '{id}')}`);
            return route.abort();
        }
        return route.continue();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(120000);
    page.on('pageerror', error => report.page_errors.push(String(error.message).slice(0, 300)));
    const credentials = JSON.parse(fs.readFileSync(job.credentials, 'utf8'));
    await page.goto(`${job.origin}/login?redirect=${encodeURIComponent('/projects/' + job.pid)}`, { waitUntil: 'domcontentloaded' });
    await page.locator('#email').fill(credentials.email);
    await page.locator('#password').fill(credentials.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await page.waitForURL(`${job.origin}/projects/${job.pid}`, { timeout: 180000 });
    await page.waitForSelector('.spreadsheet-body', { timeout: 300000 });
    await sleep(6000);
    return { browser, context, page, report };
}

export async function shot(page, job, report, name, locator) {
    fs.mkdirSync(job.out, { recursive: true });
    const file = path.join(job.out, `${job.case}-${name}.png`);
    await (locator ?? page).screenshot({ path: file });
    report.shots.push(`${job.case}-${name}.png`);
    console.log('shot', name);
}

// 2D と 3D の切り替え（「その他」の中のボタン）
async function toggle(page, name) {
    await page.locator('summary[aria-label="その他の操作"]').click();
    await page.getByRole('button', { name }).first().click();
    const menu = page.locator('details:has(> summary[aria-label="その他の操作"])');
    if (await menu.evaluate(node => node.open)) await page.locator('summary[aria-label="その他の操作"]').click();
}

export async function openThree(page) {
    await toggle(page, /3D表示に切り替える/);
    await page.waitForFunction(() => window.__vq.frames > 30, null, { timeout: 60000 });
    await sleep(3000);
}

export async function closeThree(page) {
    await toggle(page, /2D表示に切り替える/);
    await page.waitForSelector('canvas.upper-canvas', { timeout: 60000 });
    await sleep(4000);
}
