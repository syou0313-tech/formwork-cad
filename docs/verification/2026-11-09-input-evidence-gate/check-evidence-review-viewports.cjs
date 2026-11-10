// Saved actual TSX DOM + project CSS, isolated headless Chrome, file URLs only.
const fs = require('fs'), path = require('path'), Module = require('module'), assert = require('node:assert/strict');
const { pathToFileURL } = require('url');
const root = path.resolve(__dirname, '../../..'), frontend = path.join(root, 'frontend');
const req = Module.createRequire(path.join(frontend, 'package.json'));
const { chromium } = req('@playwright/test'), postcss = req('postcss'), tailwind = req('tailwindcss');
const names = ['dirty','saved','partial','resolved','stale','conflict'];
const wrapper = 'fixed inset-0 bg-black/70 flex items-center justify-center p-4';
const modal = 'bg-zinc-900 border border-zinc-700 rounded-lg w-full max-w-[1400px] h-[88vh] flex flex-col';
const body = 'flex-1 flex min-h-0';
const panel = 'w-[420px] max-w-[50vw] border-l border-zinc-700 overflow-auto shrink-0';
(async () => {
    const snapshots = names.map(name => ({ name, html: fs.readFileSync(path.join(__dirname, 'evidence-' + name + '-dom.html'), 'utf8') }));
    const raw = snapshots.map(snapshot => snapshot.html).join('\n') + '<div class="' + [wrapper,modal,body,panel,'flex-1 min-w-0 bg-zinc-950 flex items-center justify-center text-zinc-500 text-sm p-4 px-4 py-2 border-b border-zinc-700 shrink-0'].join(' ') + '"></div>';
    const config = require(path.join(frontend, 'tailwind.config.js'));
    const cssInput = fs.readFileSync(path.join(frontend, 'src/app/globals.css'), 'utf8').replace(/^@import[^\n]*(?:\n|$)/gm, '');
    const css = (await postcss([tailwind({ ...config, content: [{ raw, extension: 'html' }] })]).process(cssInput, { from: undefined })).css;
    fs.writeFileSync(path.join(__dirname, 'isolated-evidence-review.css'), css);
    for (const snapshot of snapshots) {
        snapshot.url = pathToFileURL(path.join(__dirname, 'isolated-evidence-' + snapshot.name + '.html')).href;
        const content = '<main class="' + wrapper + '"><div class="' + modal + '"><header class="px-4 py-2 border-b border-zinc-700 shrink-0">図面と照合: 合成部材F2（隔離表示検証）</header><div class="' + body + '"><div class="flex-1 min-w-0 bg-zinc-950 flex items-center justify-center text-zinc-500 text-sm p-4">原図の表示領域（顧客図面は使用しない）</div><div data-fixture-panel class="' + panel + '">' + snapshot.html + '</div></div></div></main>';
        fs.writeFileSync(path.join(__dirname, 'isolated-evidence-' + snapshot.name + '.html'), '<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>項目別根拠の隔離表示検証</title><style>' + css + '</style></head><body>' + content + '</body></html>');
    }
    const browser = await chromium.launch({ executablePath: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe', headless: true });
    const checks = [];
    try {
        for (const width of [1366,1920]) for (const snapshot of snapshots) {
            const context = await browser.newContext({ viewport: { width, height: 900 } });
            let external = 0; const errors = [];
            await context.route('**/*', route => { if (route.request().url().startsWith('file:')) return route.continue(); external++; return route.abort(); });
            const page = await context.newPage(); page.on('pageerror', error => errors.push(error.message));
            await page.goto(snapshot.url, { waitUntil: 'load' });
            const metrics = await page.evaluate(() => {
                const panel = document.querySelector('[data-fixture-panel]');
                return { viewport: innerWidth, documentWidth: document.documentElement.scrollWidth,
                    panel: { width: panel.clientWidth, scrollWidth: panel.scrollWidth, height: panel.clientHeight, scrollHeight: panel.scrollHeight },
                    controls: [...panel.querySelectorAll('select,input,textarea,button')].map(element => {
                        const rect = element.getBoundingClientRect(), parent = panel.getBoundingClientRect();
                        return { label: element.getAttribute('aria-label') || element.textContent, width: rect.width,
                            withinPanel: rect.left >= parent.left && rect.right <= parent.right };
                    }),
                    pendingText: document.querySelector('[aria-label="保存済み入力の項目別根拠"]').textContent,
                    confirmDisabled: [...document.querySelectorAll('button')].find(button => button.textContent === '照合して確認済みにする').disabled,
                };
            });
            assert(metrics.documentWidth <= width, snapshot.name + ': document overflow');
            assert(metrics.panel.scrollWidth <= metrics.panel.width, snapshot.name + ': panel overflow');
            assert(metrics.controls.every(control => control.withinPanel), snapshot.name + ': control outside panel');
            assert.equal(metrics.confirmDisabled, snapshot.name !== 'resolved');
            const screenshots = ['isolated-evidence-' + snapshot.name + '-' + width + 'x900.png'];
            await page.screenshot({ path: path.join(__dirname, screenshots[0]), fullPage: true });
            await page.locator('[aria-label="保存済み入力の項目別根拠"]').scrollIntoViewIfNeeded();
            screenshots.push('isolated-evidence-' + snapshot.name + '-items-' + width + 'x900.png');
            await page.screenshot({ path: path.join(__dirname, screenshots[1]), fullPage: true });
            const buttons = page.locator('[data-fixture-panel] button');
            for (let index = 0; index < await buttons.count(); index++) {
                await buttons.nth(index).scrollIntoViewIfNeeded();
                const box = await buttons.nth(index).boundingBox();
                assert(box && box.y >= 0 && box.y + box.height <= 900, snapshot.name + ': unreachable action');
            }
            assert.equal(errors.length, 0); assert.equal(external, 0);
            checks.push({ state: snapshot.name, viewport: [width,900], metrics, screenshots, page_errors: errors, external_requests: external });
            await context.close();
        }
    } finally { await browser.close(); }
    const result = { passed: true, checks, mode: 'Actual TSX snapshots + project Tailwind/global CSS; isolated Chrome, file URLs only',
        limitations: ['Static browser layout, not hydrated React/Next', '420px sidebar and modal dimensions match DrawingTraceModal; unrelated modal sections omitted', 'No real drawings, API, auth, database or network; external font import removed'] };
    fs.writeFileSync(path.join(__dirname, 'frontend-evidence-review-viewports.json'), JSON.stringify(result, null, 2) + '\n');
    console.log(JSON.stringify({ passed: true, cases: checks.length, screenshots: checks.length * 2, document_overflow: 0, page_errors: 0, external_requests: 0 }));
})().catch(error => { console.error(error); process.exitCode = 1; });
