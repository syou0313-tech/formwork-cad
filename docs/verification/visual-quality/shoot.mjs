// 段の前後で同じ構図を撮る（shoot.py が Windows の node で呼ぶ）。読むだけ（書込の要求は止めて記録する）
import fs from 'node:fs';
import path from 'node:path';
import { launch, shot, openThree, closeThree, sleep } from './lib.mjs';

const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const views = JSON.parse(fs.readFileSync(job.views, 'utf8'))[job.case];
const CANVAS = { x: 256, y: 48, width: 1344, height: 642 };
const { browser, page, report } = await launch(job);

const clip = async (name, area = CANVAS) => {
    const file = path.join(job.out, `${job.case}-${name}.png`);
    await page.screenshot({ path: file, clip: area });
    report.shots.push(path.basename(file));
    console.log('shot', name);
};
// 画面に出ている図面の画像の、もとの画素数と表示の大きさ（何倍に引き伸ばしているか）
const images = () => page.evaluate(() => [...document.querySelectorAll('img')].filter(i => /\/pages\/\d+\/image/.test(i.src)).map(i => {
    const r = i.getBoundingClientRect();
    return { natural: [i.naturalWidth, i.naturalHeight], shown: [Math.round(r.width), Math.round(r.height)], stretch: +(r.width / i.naturalWidth).toFixed(2) };
}));
const section = async (name, run) => {
    try { await run(); } catch (error) { (report.failed ??= []).push(`${name}: ${String(error.message).slice(0, 300)}`); console.log('FAILED', name, error.message); }
};

page.on('response', async response => {
    if (!/\/pages\/\d+\/image/.test(response.url())) return;
    const body = await response.body().catch(() => null);
    report.images.push({ type: response.headers()['content-type'], cache: response.headers()['cache-control'], bytes: body?.length, status: response.status() });
});

await section('2d', async () => {
    await shot(page, job, report, '2d-page');
    await clip('2d-fit');
    await page.mouse.move(...views.flat_point);
    for (let i = 0; i < 15; i += 1) { await page.mouse.wheel(0, -100); await sleep(120); }  // 1.1 の 15 乗＝約 4.18 倍
    await sleep(1500);
    await clip('2d-x4');
    report.measures.flat_text = await page.evaluate(() => (document.body.innerText.match(/Zoom: \d+%/) || [null])[0]);
    await page.mouse.move(700, 120); await page.mouse.down({ button: 'middle' });
    report.measures.flat_pan = await page.evaluate(() => new Promise(resolve => {
        let n = 0; const t = performance.now();
        const step = () => { n += 1; if (performance.now() - t < 2000) requestAnimationFrame(step); else resolve({ frames: n, fps: +(n / 2).toFixed(1) }); };
        requestAnimationFrame(step);
        let k = 0;
        const id = setInterval(() => { k += 1; document.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: 700 + (k % 40), clientY: 120 + (k % 30), button: 1, buttons: 4 })); if (k > 100) clearInterval(id); }, 16);
    }));
    await page.mouse.up({ button: 'middle' });
});

await section('3d', async () => {
    await openThree(page);
    report.measures.three = await page.evaluate(() => {
        const { scene, renderer } = window.__vq, gl = renderer.getContext(), ext = gl.getExtension('WEBGL_debug_renderer_info');
        const out = { gpu: gl.getParameter(ext.UNMASKED_RENDERER_WEBGL), antialias: gl.getContextAttributes().antialias, pixelRatio: renderer.getPixelRatio(),
            instanced: 0, meshes: 0, cylinders: 0, transparent: 0, lineSegments: 0, lines: 0, sprites: 0 };
        scene.traverse(o => {
            if (o.isInstancedMesh) out.instanced += o.count;
            else if (o.isMesh) { out.meshes += 1; if (/Cylinder/.test(o.geometry.type)) out.cylinders += 1; if (o.material.transparent) out.transparent += 1; }
            else if (o.isLineSegments) out.lineSegments += 1; else if (o.isLine) out.lines += 1; else if (o.isSprite) out.sprites += 1;
        });
        out.calls = renderer.info.render.calls; out.triangles = renderer.info.render.triangles;
        return out;
    });
    await shot(page, job, report, '3d-page');
    for (const [name, view] of Object.entries(views.three)) {
        await page.evaluate(v => { window.__vq.view = v; }, view);
        await sleep(1500);
        await clip(`3d-${name}`);
    }
    // 部材を 1 つ選んだ時（段 1 から。選んだ部材だけが半透明＋白い輪郭になる）
    if (views.three_pick) {
        await page.mouse.click(CANVAS.x + views.three_pick[0], CANVAS.y + views.three_pick[1]);
        await sleep(1500);
        await clip('3d-picked');
        report.measures.three_picked = await page.evaluate(() => {
            const out = [];
            window.__vq.scene.traverse(o => { if (o.isMesh && !o.isInstancedMesh && o.userData.memberId) out.push({ type: o.userData.type, transparent: o.material.transparent }); });
            return out;
        });
        await page.mouse.click(CANVAS.x + 200, CANVAS.y + 20);  // 何も無い所を押すと選びが外れる
        await sleep(500);
        report.measures.three_unpicked = await page.evaluate(() => { let n = 0; window.__vq.scene.traverse(o => { if (o.isMesh && !o.isInstancedMesh && o.userData.memberId) n += 1; }); return n; });
    }
    // 回した時の速さ（建物のまわりを 4 秒で 1 周。1 コマごとに描くので、画面の更新の数＝描けた数）
    report.measures.three_orbit = await page.evaluate(v => new Promise(resolve => {
        const r = Math.hypot(v.position[0] - v.target[0], v.position[2] - v.target[2]);
        const t0 = performance.now(), f0 = window.__vq.frames; let worst = 0, last = t0;
        const step = () => {
            const now = performance.now(); worst = Math.max(worst, now - last); last = now;
            const a = (now - t0) / 4000 * 2 * Math.PI;
            window.__vq.view = { position: [v.target[0] + r * Math.cos(a), v.position[1], v.target[2] + r * Math.sin(a)], target: v.target };
            if (now - t0 < 4000) requestAnimationFrame(step);
            else resolve({ fps: +((window.__vq.frames - f0) / ((now - t0) / 1000)).toFixed(1), worst_ms: Math.round(worst) });
        };
        requestAnimationFrame(step);
    }), views.three.whole);
    await page.evaluate(() => { window.__vq.view = null; });
    // 画面の大きさを変えても部材が消えないか（段 1 で直した）
    await page.setViewportSize({ width: 1600, height: 900 }); await sleep(2000);
    report.measures.three_after_resize = await page.evaluate(() => {
        let instanced = 0; window.__vq.scene.traverse(o => { if (o.isInstancedMesh) instanced += o.count; });
        const c = window.__vq.renderer.domElement;
        return { instanced, canvas: [c.clientWidth, c.clientHeight], aspect: +window.__vq.camera.aspect.toFixed(3) };
    });
    await clip('3d-resized', { x: 256, y: 48, width: 1024, height: 480 });
    await page.setViewportSize({ width: 1920, height: 1080 }); await sleep(2000);
    await closeThree(page);
});

await section('trace', async () => {
    await page.getByPlaceholder('名称で検索...').fill(views.trace_symbol);
    await sleep(1500);
    await page.locator('.spreadsheet-body').getByText(views.trace_symbol, { exact: true }).first().click();
    await sleep(2500);
    await clip('property', { x: 1600, y: 48, width: 320, height: 1032 });
    await page.getByRole('button', { name: /原図と照合/ }).first().click();
    await page.waitForFunction(() => [...document.querySelectorAll('[role=dialog] img')].some(i => i.complete && i.naturalWidth > 0), null, { timeout: 60000 });
    await sleep(1500);
    report.measures.trace_zoomed = await images();
    await shot(page, job, report, 'trace-zoomed');
    const box = page.getByLabel('読取箇所を拡大');
    if (await box.count()) { await box.uncheck(); await sleep(1200); report.measures.trace_whole = await images(); await shot(page, job, report, 'trace-whole'); }
    await page.getByRole('button', { name: '閉じる' }).first().click();
});

await section('review', async () => {
    await page.goto(`${job.origin}/projects/${job.pid}/review`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => [...document.querySelectorAll('img')].some(i => /\/pages\/\d+\/image/.test(i.src) && i.complete && i.naturalWidth > 0), null, { timeout: 120000 });
    await sleep(3000);
    report.measures.review_fit = await images();
    await shot(page, job, report, 'review-fit');
    const row = page.locator('tr[data-review-row]').first();
    if (await row.count()) { await row.click(); await sleep(2500); report.measures.review_row = await images(); await shot(page, job, report, 'review-row'); }
    await page.mouse.move(...views.review_point);
    for (let i = 0; i < 8; i += 1) { await page.mouse.wheel(0, -120); await sleep(150); }
    await sleep(1000);
    report.measures.review_wheel = await images();
    await shot(page, job, report, 'review-wheel');
});

report.finished = new Date().toISOString();
fs.writeFileSync(path.join(job.out, `report-${job.case}.json`), JSON.stringify(report, null, 1));
await browser.close();
process.exit(report.failed?.length || report.page_errors.length ? 1 : 0);
