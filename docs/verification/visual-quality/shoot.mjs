// 段の前後で同じ構図を撮る（shoot.py が Windows の node で呼ぶ）。読むだけ（書込の要求は止めて記録する）
import fs from 'node:fs';
import path from 'node:path';
import { launch, shot, openThree, closeThree, sleep } from './lib.mjs';

const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const views = JSON.parse(fs.readFileSync(job.views, 'utf8'))[job.case];
const CANVAS = { x: 256, y: 48, width: 1344, height: 642 };
const { browser, context, page, report } = await launch(job);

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
// 拡大に合う細かい段が、読めて上に重なるまで待つ（段 4 から。細かい段を使わない表示では、すぐ戻る）
const settled = async () => {
    await sleep(600);
    await page.waitForFunction(() => [...document.querySelectorAll('[data-drawing-level]')].every(i => i.style.visibility !== 'hidden'), null, { timeout: 30000 });
    await sleep(400);
};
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

// 段 3 から: 部材を押した時／計測／動かした時の描く時間／合成の通り芯（2 案件とも通り芯が 0 本なので、応答に足して撮る。DB には書かない）
await section('2d-extra', async () => {
    const fit = async () => { await page.getByRole('button', { name: '画面にフィット' }).click(); await sleep(1200); };
    await fit();
    await page.mouse.click(...views.flat_point); await sleep(1200);
    await clip('2d-picked');
    // 中ボタンで動かし、1 コマの時間を測る（合成のマウスは実際の入力として送る）
    const drag = async name => {
        await page.mouse.move(700, 200); await page.mouse.down({ button: 'middle' });
        await page.evaluate(() => {
            window.__pan = []; let last = performance.now();
            const step = () => { if (!window.__pan) return; const now = performance.now(); window.__pan.push(now - last); last = now; requestAnimationFrame(step); };
            requestAnimationFrame(step);
        });
        for (let i = 0; i < 120; i += 1) await page.mouse.move(700 + (i % 40) * 4, 200 + (i % 30) * 4);
        report.measures[name] = await page.evaluate(() => {
            const f = window.__pan.slice(2); window.__pan = null; const sorted = [...f].sort((a, b) => a - b);
            return { frames: f.length, fps: +(1000 * f.length / f.reduce((a, b) => a + b, 0)).toFixed(1), p95_ms: +sorted[Math.floor(f.length * 0.95)].toFixed(1), worst_ms: Math.round(sorted.at(-1)) };
        });
        await page.mouse.up({ button: 'middle' });
    };
    await drag('flat_drag');
    await fit();
    const measure = async () => {
        await page.locator('summary[aria-label="その他の操作"]').click();
        await page.getByRole('button', { name: /長さをはかる/ }).first().click();
        const menu = page.locator('details:has(> summary[aria-label="その他の操作"])');
        if (await menu.evaluate(node => node.open)) await page.locator('summary[aria-label="その他の操作"]').click();
        await sleep(800);
    };
    await measure();
    await page.mouse.click(700, 300); await page.mouse.click(1100, 520); await sleep(800);
    await clip('2d-measure');
    await page.mouse.move(900, 410);
    for (let i = 0; i < 10; i += 1) { await page.mouse.wheel(0, -100); await sleep(120); }
    await sleep(800);
    await clip('2d-measure-zoomed');
    await measure();
    await fit();
    const floors = page.getByRole('button', { name: /全階層表示/ });
    await floors.click(); await sleep(2500); await fit();
    await clip('2d-all-floors'); await drag('flat_drag_all_floors');
    await floors.click(); await sleep(1500); await fit();
    // 画面の大きさを変えた時（視点が残るか）
    await page.setViewportSize({ width: 1600, height: 900 }); await sleep(2000);
    await clip('2d-resized', { x: 256, y: 48, width: 1024, height: 480 });
    report.measures.flat_resized = await page.evaluate(() => (document.body.innerText.match(/Zoom: \d+%/) || [null])[0]);
    await page.setViewportSize({ width: 1920, height: 1080 }); await sleep(2000);

    const project = url => /^\/api\/projects\/[0-9a-f-]{36}$/.test(url.pathname);
    await page.route(project, async route => {
        if (route.request().method() !== 'GET') return route.fallback();
        const response = await route.fetch();
        const body = await response.json();
        const boxes = body.floors.flatMap(f => f.members ?? []);
        const xs = boxes.map(m => m.pos_x), ys = boxes.map(m => m.pos_y);
        const axes = (type, values, name) => { const a = Math.min(...values), b = Math.max(...values);
            return Array.from({ length: Math.floor((b - a) / 8) + 1 }, (_, i) => ({ id: `${type}${i}`, axis_type: type, label: name(i), coordinate: a + i * 8 })); };
        for (const f of body.floors) f.grids = [...axes('X', xs, i => `X${i + 1}`), ...axes('Y', ys, i => `Y${i + 1}`)];
        return route.fulfill({ response, json: body });
    });
    await page.reload({ waitUntil: 'domcontentloaded' }); await page.waitForSelector('.spreadsheet-body', { timeout: 300000 }); await sleep(6000);
    await clip('2d-axes');
    await page.mouse.move(...views.flat_point);
    for (let i = 0; i < 15; i += 1) { await page.mouse.wheel(0, -100); await sleep(120); }
    await sleep(1200);
    await clip('2d-axes-x4');
    await page.unroute(project);
    await page.reload({ waitUntil: 'domcontentloaded' }); await page.waitForSelector('.spreadsheet-body', { timeout: 300000 }); await sleep(6000);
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
    await sleep(1500); await settled();
    report.measures.trace_zoomed = await images();
    await shot(page, job, report, 'trace-zoomed');
    const box = page.getByLabel('読取箇所を拡大');
    if (await box.count()) { await box.uncheck(); await sleep(1200); await settled(); report.measures.trace_whole = await images(); await shot(page, job, report, 'trace-whole'); }
    await page.getByRole('button', { name: '閉じる' }).first().click();
});

await section('review', async () => {
    await page.goto(`${job.origin}/projects/${job.pid}/review`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => [...document.querySelectorAll('img')].some(i => /\/pages\/\d+\/image/.test(i.src) && i.complete && i.naturalWidth > 0), null, { timeout: 120000 });
    await sleep(3000); await settled();
    report.measures.review_fit = await images();
    await shot(page, job, report, 'review-fit');
    const row = page.locator('tr[data-review-row]').first();
    if (await row.count()) { await row.click(); await sleep(2500); await settled(); report.measures.review_row = await images(); await shot(page, job, report, 'review-row'); }
    await page.mouse.move(...views.review_point);
    for (let i = 0; i < 8; i += 1) { await page.mouse.wheel(0, -120); await sleep(150); }
    await sleep(1000); await settled();
    report.measures.review_wheel = await images();
    await shot(page, job, report, 'review-wheel');
});

// 同じ図面を開き直した時に、画像を送り直していないか（書込を止める仕組みは画面の持ち越しを切るので、止めない別の窓で GET だけを測る）
await section('image-cache', async () => {
    const url = await page.evaluate(() => [...document.querySelectorAll('img')].map(i => i.src).filter(s => /\/pages\/\d+\/image/.test(s)).pop());
    const other = await browser.newContext({ storageState: await context.storageState(), viewport: { width: 1920, height: 1080 } });
    const tab = await other.newPage();
    const cdp = await other.newCDPSession(tab);
    await cdp.send('Network.enable');
    const seen = {}; const rows = [];
    cdp.on('Network.requestWillBeSent', e => { if (e.request.url === url) seen[e.requestId] = {}; });
    cdp.on('Network.responseReceivedExtraInfo', e => { if (seen[e.requestId]) Object.assign(seen[e.requestId], { status: e.statusCode, cache: e.headers['cache-control'] ?? e.headers['Cache-Control'] }); });
    cdp.on('Network.loadingFinished', e => { if (seen[e.requestId]) { seen[e.requestId].bytes = e.encodedDataLength; rows.push(seen[e.requestId]); } });
    for (let i = 0; i < 2; i += 1) {
        await tab.goto(`${job.origin}/api/health`).catch(() => {});
        const ms = await tab.evaluate(src => new Promise((done, fail) => {
            const t = performance.now(); const i = new Image();
            i.onload = () => done(Math.round(performance.now() - t)); i.onerror = () => fail(new Error('image')); i.src = src; document.body.append(i);
        }), url);
        await sleep(800);
        if (rows[i]) rows[i].ms = ms;
    }
    report.measures.image_cache = rows;
    await other.close();
});

report.finished = new Date().toISOString();
fs.writeFileSync(path.join(job.out, `report-${job.case}.json`), JSON.stringify(report, null, 1));
await browser.close();
process.exit(report.failed?.length || report.page_errors.length ? 1 : 0);
