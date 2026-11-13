/* 床の候補の画面の実画面確認（2026-11-13・1 階の床の段）。
 *
 *   node check-floor-fill-ui.cjs <画面の URL> <API の URL> <状態ディレクトリ> <結果 JSON> <API のコンテナ名>
 *
 * 隔離環境（../2026-11-11-quantity-options/isolated_stack.py）の API と、確かめる版の画面のイメージのコンテナを相手に、
 * 1366×900 と 1920×900 で確かめる。合成の案件（柱の格子の 2 階建て・1 階の床板が無い・基礎梁で閉じた 3 区画）を API で作り、
 * 図面の頁の記録を持つ 1 階の小梁・符号表の S15・図面の文字の手がかり（1 階伏図の「スラブは、S15 とする」と軸組図の
 * 「4. 印は、増打ちを示す」）を、隔離環境の API のコンテナの中で製品の部品を使って足す（合成の PDF に日本語を入れられないため）。
 * AI は使わない。顧客の図面は使わない。
 *   1. 見張りに「1Fの床板の候補（3 区画）」が推奨つきで出て、「作る区画を選ぶ」に 3 区画が並ぶ。1 画面に収まる。
 *   2. 1 区画のチェックを外して「床板を足す」→ POST .../watch/fixes 200・1 階の床板が 2 枚（S15・厚さ 150）。
 *      右に「見張りで直した記録」と「取り消す（作った 2 枚を消す）」。続けて「基礎梁と床板の間」の質問が出て、
 *      確かめる頁（軸組図）が名指しされ、「つながる」が推奨。
 *   3. 「つながる」→ 増打ちの部材（基礎梁の上・高さ 0.25m）が作られ、質問が消える。
 *   4. 増打ちの記録と床板の記録を取り消すと、作った部材が消え、床板の候補（3 区画）が戻る。
 *   5. page error 0・意図しない書込 0（許すのは ログイン・更新、見張りの答え・直す・取り消す）。
 * 画面写真は合成の案件だけ。結果 JSON と同じ場所へ出す（候補・作った後・基礎梁と床板の間・取り消した後）。
 */
'use strict';
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module');
const assert = require('node:assert/strict');
const { execFileSync } = require('child_process');

const root = path.resolve(__dirname, '../../..'), front = path.join(root, 'frontend');
const req = Module.createRequire(path.join(front, 'package.json'));
const { chromium } = req('@playwright/test');

const [uiUrl, apiUrl, stateDir, outPath, apiContainer] = process.argv.slice(2);
const ui = new URL(uiUrl), api = new URL(apiUrl);
for (const url of [ui, api]) {
    // 手元の隔離環境だけ（手元の 127.0.0.1 か、隔離の網の中の住所）。公開中の環境のポートには送らない
    assert(url.hostname === '127.0.0.1' || /^172\.(1[6-9]|2\d|3[01])\./.test(url.hostname)
        || /^192\.168\./.test(url.hostname), '手元の隔離環境だけ');
    assert(!['3800', '8800', '4041'].includes(url.port), '公開中の環境には送らない');
}
assert(apiContainer && !/-dev$/.test(apiContainer), '公開中のコンテナには入らない');
const cred = JSON.parse(fs.readFileSync(path.join(stateDir, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const ALLOWED_WRITES = [
    [/^\/api\/auth\/(login|refresh)$/, 'POST'],
    [/^\/api\/projects\/[0-9a-f-]{36}\/watch\/answers$/, 'PUT'],
    [/^\/api\/projects\/[0-9a-f-]{36}\/watch\/fixes$/, 'POST'],
    [/^\/api\/projects\/[0-9a-f-]{36}\/watch\/fixes\/[0-9a-f-]{36}\/undo$/, 'POST'],
];
// 図面の頁の記録を持つ 1 階の小梁・符号表・図面の文字の手がかり（隔離環境の API のコンテナの中で、製品の部品を使って作る）
const FILL_SETUP = String.raw`
import asyncio, json
from uuid import UUID, uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.db.models import Drawing, Member, MemberSchedule
from src.services.watches.drawing_words import record_drawing
args = json.loads('ARGS_JSON')
def page_of(x, y):
    return 0.1 + x / 100.0, 0.9 - y / 100.0
async def main():
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        drawing = Drawing(id=uuid4(), project_id=UUID(args["project"]), filename="合成の構造図.pdf", mime="application/pdf",
                          size_bytes=1, page_count=5, path="/nonexistent", content_sha256="synthetic-floor-fill")
        db.add(drawing)
        db.add(MemberSchedule(project_id=UUID(args["project"]), floor_scope="共通", symbol="S15", member_type="SLB", width=0.15))
        await db.commit()
        for x, y, along in [(3, 0, "x"), (9, 0, "x"), (15, 0, "x"), (3, 6, "x"), (9, 6, "x"), (15, 6, "x"), (0, 3, "y"), (18, 3, "y")]:
            px, py = page_of(x, y)
            width, depth = (6.0, 0.35) if along == "x" else (0.35, 6.0)
            db.add(Member(id=uuid4(), floor_id=UUID(args["floor"]), name="b70", type="BEM", width=width, depth=depth,
                          height=0.7, pos_x=x, pos_y=y, pos_z=-0.51, offset_z=-0.51, source_drawing_id=drawing.id,
                          source_page=1, ai_extracted={"plan_read": {"input_evidence": {
                              "label": {"x": px + 0.003, "y": py - 0.002, "text": "b70"}}}},
                          properties={"input_review": {"basis": "design", "note": "合成", "level_datum": "floor",
                                                       "level_value_m": -0.16, "level_reference": "top",
                                                       "dimensions_checked": True, "position_checked": True}}))
        await db.commit()
        await record_drawing(db, UUID(args["project"]), drawing.id, drawing.content_sha256, {"pages": {
            "1": {"title": "1階伏図", "slab_default": {"symbol": "S15", "text": "スラブは、S15とする。"}},
            "5": {"title": "軸組図（1）", "upstand_notes": ["4.印は、増打ちを示す。"]}}, "unreadable": []})
        await db.commit()
    await engine.dispose()
    print(json.dumps({"drawing": str(drawing.id)}))
asyncio.run(main())
`;
const SPAN = 6.0;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const report = { started_at: new Date().toISOString(), checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], responses: [], screenshots: [] };
function record(name, passed, detail) { report.checks.push({ name, passed: !!passed, detail: detail ?? null }); }

let headers;
async function call(method, pathName, body) {
    const response = await fetch(api.origin + pathName, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    let json = null;
    try { json = await response.json(); } catch { /* 本文なし */ }
    return { status: response.status, json };
}

async function open(browser, width, projectId) {
    const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block', locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
    await context.route('**/*', route => {
        const request = route.request(), url = new URL(request.url()), method = request.method();
        if (url.origin !== ui.origin) {
            if (/fonts\.googleapis\.com/.test(url.hostname)) return route.fulfill({ status: 200, contentType: 'text/css', body: '' });
            return route.abort();
        }
        if (method === 'GET') return route.continue();
        const shown = url.pathname.replace(/[0-9a-f-]{36}/g, '{id}');
        report.non_get_requests.push({ width, method, path: shown });
        if (ALLOWED_WRITES.some(([pattern, allowed]) => allowed === method && pattern.test(url.pathname))) return route.continue();
        report.unexpected_writes.push({ width, method, path: shown });
        return route.abort();
    });
    const page = await context.newPage();
    page.on('pageerror', error => report.page_errors.push({ width, message: String(error.message).slice(0, 400) }));
    page.on('console', message => { if (message.type() === 'error') report.console_errors.push({ width, text: message.text().slice(0, 240) }); });
    page.on('response', response => {
        const url = new URL(response.url());
        if (response.request().method() !== 'GET' && url.origin === ui.origin) {
            report.responses.push({ width, method: response.request().method(), path: url.pathname.replace(/[0-9a-f-]{36}/g, '{id}'), status: response.status() });
        }
    });
    await page.goto(`${ui.origin}/login?redirect=${encodeURIComponent('/projects/' + projectId)}`, { waitUntil: 'domcontentloaded' });
    await page.locator('#email').fill(cred.email);
    await page.locator('#password').fill(cred.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await page.waitForURL(`${ui.origin}/projects/${projectId}`, { timeout: 120000 });
    await page.waitForSelector('.spreadsheet-body', { timeout: 120000 });
    await sleep(1500);
    return { context, page };
}

async function openDialog(page) {
    await page.getByTitle('積算準備の状態（クリックで詳細）').first().click();
    const item = page.locator('[data-readiness-key="watch_suspicions"]').first();
    await item.waitFor({ state: 'visible', timeout: 60000 });
    await item.getByRole('button', { name: '見落としの疑いを開く' }).click();
    const dialog = page.getByTestId('watch-dialog');
    await dialog.waitFor({ state: 'visible', timeout: 30000 });
    return dialog;
}

async function fits(page, dialog, width) {
    const box = await dialog.boundingBox();
    return Boolean(box && box.y >= 0 && box.y + box.height <= 900 && box.x + box.width <= width
        && !(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)));
}

async function membersOf(floorId) {
    return (await call('GET', `/api/floors/${floorId}/members`)).json.members;
}

async function main() {
    const login = await fetch(api.origin + '/api/auth/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cred.email, password: cred.password }) });
    assert.equal(login.status, 200);
    const cookie = (login.headers.getSetCookie?.() ?? []).map(c => c.split(';')[0]).join('; ');
    const token = (await login.json()).access_token;
    headers = { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(cookie ? { Cookie: cookie } : {}) };

    const project = await call('POST', '/api/projects', { name: '床の候補の確かめ（合成）' });
    assert.equal(project.status, 200, JSON.stringify(project.json));
    const projectId = project.json.id;
    // 案件を作ると既定の階「1F」（0m）が作られる（api/projects.py）。ある階は使い、無い階だけ作る（2026-11-14 の初回の流しで
    // 「階「1F」は既に存在します」で止まった）
    const floors = {};
    for (const floor of project.json.floors || []) floors[floor.name] = floor.id;
    for (const [name, elevation] of [['基礎', -0.4], ['1F', 0.0], ['2F', 3.5], ['RF', 7.0]]) {
        const existing = (project.json.floors || []).find(floor => floor.name === name);
        if (existing) {
            assert.equal(Number(existing.elevation), elevation, `既定の階 ${name} の高さが想定と違う`);
            continue;
        }
        const created = await call('POST', `/api/projects/${projectId}/floors`, { name, elevation });
        assert.equal(created.status, 200, JSON.stringify(created.json));
        floors[name] = created.json.id;
    }
    const add = async (floor, body) => {
        const made = await call('POST', `/api/floors/${floors[floor]}/members`, body);
        assert.equal(made.status, 200, JSON.stringify(made.json));
    };
    for (const [name, h] of [['1F', 3.5], ['2F', 3.5]]) {
        for (let i = 0; i < 4; i += 1) for (let j = 0; j < 2; j += 1) {
            await add(name, { type: 'COL', name: 'C1', width: 0.8, depth: 0.8, height: h, pos_x: i * SPAN, pos_y: j * SPAN, pos_z: h / 2 });
        }
    }
    for (const name of ['2F', 'RF']) {
        for (let i = 0; i < 3; i += 1) {
            await add(name, { type: 'SLB', name: 'S15', width: SPAN, depth: SPAN, height: 0.15, pos_x: (i + 0.5) * SPAN, pos_y: 3.0, pos_z: -0.085 });
        }
        for (let j = 0; j < 2; j += 1) {
            await add(name, { type: 'GIR', name: 'G1', width: 3 * SPAN, depth: 0.4, height: 0.7, pos_x: 1.5 * SPAN, pos_y: j * SPAN, pos_z: -0.36 });
        }
    }
    for (let j = 0; j < 2; j += 1) {
        await add('基礎', { type: 'FGB', name: 'FG1', width: 3 * SPAN, depth: 0.6, height: 2.0, pos_x: 1.5 * SPAN, pos_y: j * SPAN, pos_z: -1.0 });
    }
    for (let i = 0; i < 4; i += 1) {
        await add('基礎', { type: 'FGB', name: 'FG2', width: 0.6, depth: SPAN, height: 2.0, pos_x: i * SPAN, pos_y: 3.0, pos_z: -1.0 });
    }
    assert(/^[0-9a-f-]{36}$/.test(projectId) && /^[0-9a-f-]{36}$/.test(floors['1F']));
    const setup = FILL_SETUP.replace('ARGS_JSON', JSON.stringify({ project: projectId, floor: floors['1F'] }));
    const made = JSON.parse(execFileSync('docker', ['exec', '-i', apiContainer, 'python', '-B', '-'], { input: setup })
        .toString().trim().split('\n').pop() || '{}');
    record('合成の 1 階の小梁（符号の文字つき）・符号表の S15・図面の文字の手がかりを作る（隔離環境の中）', Boolean(made.drawing), made);
    const watch = (await call('GET', `/api/projects/${projectId}/watch`)).json;
    const fill = watch.suspicions.find(row => row.key === 'floor_fill:0.000');
    record('API: 床の候補の質問が 3 区画・推奨つきで出る', fill && fill.fix.create.length === 3 && fill.recommended === 'fix',
        fill ? { title: fill.title, count: fill.fix.create.length } : watch.suspicions.map(r => r.key));

    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        for (const width of [1366, 1920]) {
            const { context, page } = await open(browser, width, projectId);
            const dialog = await openDialog(page);
            const card = dialog.locator('[data-testid="watch-suspicion"][data-key="floor_fill:0.000"]').first();
            await card.waitFor({ state: 'visible', timeout: 30000 });
            const text = (await card.textContent()) ?? '';
            await card.getByTestId('watch-create-choose').locator('summary').click();
            const items = card.getByTestId('watch-create-item');
            record(`画面: 床の候補（3 区画）と推奨・厚さ S15 150mm・作る区画を選ぶ 3 区画が出る（${width}）`,
                text.includes('1Fの床板の候補（3 区画') && text.includes('推奨') && text.includes('S15 150mm')
                && (await items.count()) === 3, text.slice(0, 400));
            record(`画面: 区画の一覧を開いても 1 画面に収まる（${width}）`, await fits(page, dialog, width), null);
            await page.screenshot({ path: path.join(outDir, `floor-fill-question-${width}.png`) });
            report.screenshots.push(`floor-fill-question-${width}.png`);
            if (width === 1366) {
                await items.nth(1).uncheck();
                let wrote = page.waitForResponse(r => r.request().method() === 'POST' && /\/watch\/fixes$/.test(new URL(r.url()).pathname), { timeout: 60000 });
                await card.getByTestId('watch-fix-button').click();
                const status = (await wrote).status();
                const fixes = dialog.getByTestId('watch-fixes');
                await fixes.waitFor({ state: 'visible', timeout: 30000 });
                await sleep(800);
                const slabs = (await membersOf(floors['1F'])).filter(m => m.type === 'SLB');
                record('作る: 1 区画を外して「床板を足す」で、1 階に床板が 2 枚（S15・厚さ 150）できる（1366）',
                    status === 200 && slabs.length === 2 && slabs.every(s => s.name === 'S15' && Math.abs(s.height - 0.15) < 1e-6),
                    { status, slabs: slabs.length });
                record('作る: 右に「取り消す（作った 2 枚を消す）」が出る（1366）',
                    (await fixes.getByRole('button', { name: '取り消す（作った 2 枚を消す）' }).count()) === 1, null);
                const relation = dialog.locator('[data-testid="watch-suspicion"][data-key="floor_fill:relation:0.000"]').first();
                await relation.waitFor({ state: 'visible', timeout: 30000 });
                const relationText = (await relation.textContent()) ?? '';
                record('続く質問: 「基礎梁と床板の間」が出て、確かめる頁（軸組図）が名指しされ、「つながる」が推奨（1366）',
                    relationText.includes('基礎梁と床板の間') && relationText.includes('確かめる頁: 5 頁')
                    && relationText.includes('推奨') && relationText.includes('幅は基礎梁と同じ'), relationText.slice(0, 500));
                await page.screenshot({ path: path.join(outDir, 'floor-fill-made-1366.png') });
                report.screenshots.push('floor-fill-made-1366.png');
                wrote = page.waitForResponse(r => r.request().method() === 'POST' && /\/watch\/fixes$/.test(new URL(r.url()).pathname), { timeout: 60000 });
                await relation.getByTestId('watch-fix-button').click();
                const relationStatus = (await wrote).status();
                await sleep(1200);
                const upstands = (await membersOf(floors['基礎'])).filter(m => m.name === '増打ち');
                record('つながる: 増打ちの部材（基礎梁の上・高さ 0.25m）ができ、質問が消える（1366）',
                    relationStatus === 200 && upstands.length > 0 && upstands.every(u => Math.abs(u.height - 0.25) < 1e-6)
                    && (await dialog.locator('[data-key="floor_fill:relation:0.000"]').count()) === 0,
                    { status: relationStatus, upstands: upstands.length });
                await page.screenshot({ path: path.join(outDir, 'floor-fill-upstand-1366.png') });
                report.screenshots.push('floor-fill-upstand-1366.png');
                for (let k = 0; k < 2; k += 1) {
                    const undo = fixes.getByRole('button', { name: /取り消す/ }).first();
                    wrote = page.waitForResponse(r => r.request().method() === 'POST' && /\/undo$/.test(new URL(r.url()).pathname), { timeout: 60000 });
                    await undo.click();
                    record(`取り消す: ${k === 0 ? '増打ち' : '床板'}の記録を取り消す（POST .../undo 200）（1366）`, (await wrote).status() === 200, null);
                    await sleep(1200);
                }
                const after = await membersOf(floors['1F']);
                const back = dialog.locator('[data-testid="watch-suspicion"][data-key="floor_fill:0.000"]').first();
                await back.waitFor({ state: 'visible', timeout: 30000 });
                record('取り消す: 作った床板と増打ちが消え、床板の候補（3 区画）が戻る（1366）',
                    after.filter(m => m.type === 'SLB').length === 0
                    && (await membersOf(floors['基礎'])).filter(m => m.name === '増打ち').length === 0
                    && ((await back.textContent()) ?? '').includes('3 区画'), null);
                await page.screenshot({ path: path.join(outDir, 'floor-fill-undone-1366.png') });
                report.screenshots.push('floor-fill-undone-1366.png');
            }
            await context.close();
        }
    } finally {
        await browser.close();
    }
    record('page error 0', report.page_errors.length === 0, report.page_errors);
    record('意図しない書込 0', report.unexpected_writes.length === 0, report.unexpected_writes);
    report.finished_at = new Date().toISOString();
    report.passed = report.checks.every(check => check.passed);
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1));
    console.log(JSON.stringify({ passed: report.passed, checks: report.checks.length,
        failed: report.checks.filter(c => !c.passed).map(c => c.name) }, null, 1));
}

main().catch(error => { console.error(error); process.exit(1); });
