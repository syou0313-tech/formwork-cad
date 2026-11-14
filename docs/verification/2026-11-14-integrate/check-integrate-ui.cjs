/* 反映 1 回目（統合の枝）の画面の実画面確認（2026-11-14）。
 *
 *   node check-integrate-ui.cjs <画面の URL> <API の URL> <状態ディレクトリ> <結果 JSON> <API のコンテナ名>
 *
 * 隔離環境（../2026-11-11-quantity-options/isolated_stack.py）の API と、確かめる版の画面のイメージのコンテナを相手に、
 * 1366×900 と 1920×900 で確かめる。合成の案件（1 階の柱 4 本・RF の大梁 2 本・基礎の未計算の床板 FS50・FS40）を API で作り、
 * 図面の文字の記録（図名「R階伏図・PHR階伏図」の頁・RF からの高さの注記・伏図の符号 W15 ×2）と符号の表の W15（壁）を、
 * 隔離環境の API のコンテナの中で製品の部品を使って足す（合成の PDF に日本語を入れられないため）。AI と顧客の図面は使わない。
 *   1. 積算準備の「底盤の可能性がある床板」: 量を 0 と出さず「2 枚とも底面の量が分かりません」・候補ごとに「底面の量は分かりません」
 *   2. 見張りの「数えすぎの恐れの側（未回答）: 量の分からない底盤の候補 2 枚」（区切りの「・」から始めない・0〜0㎡ と出さない）
 *   3. 見張りの「図面に有る PHRF の階が案件にありません」（部材のある案件なので階ごと・高さの注記 RFL+4,000 を添える）
 *   4. 見張りの「RFの部材にならない符号」に W15 ×2 と「この頁には PHRF の伏図もあり」
 *   5. 見張りの欄が 1 画面に収まる・page error 0・意図しない書込 0（許すのはログイン・更新だけ）
 * 画面写真は合成の案件だけ。結果 JSON と同じ場所へ出す。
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
    // 手元の隔離環境だけ。公開中の環境のポートには送らない
    assert(url.hostname === '127.0.0.1', '手元の隔離環境だけ');
    assert(!['3800', '8800', '4041'].includes(url.port), '公開中の環境には送らない');
}
assert(apiContainer && !/-dev$/.test(apiContainer), '公開中のコンテナには入らない');
const cred = JSON.parse(fs.readFileSync(path.join(stateDir, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const ALLOWED_WRITES = [[/^\/api\/auth\/(login|refresh)$/, 'POST']];
// 図面の文字の記録と符号の表（隔離環境の API のコンテナの中で、製品の部品を使って作る）
const WORDS_SETUP = String.raw`
import asyncio, json
from uuid import UUID, uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.db.models import Drawing, MemberSchedule
from src.services.watches.drawing_words import record_drawing
args = json.loads('ARGS_JSON')
async def main():
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        drawing = Drawing(id=uuid4(), project_id=UUID(args["project"]), filename="合成の構造図.pdf", mime="application/pdf",
                          size_bytes=1, page_count=3, path="/nonexistent", content_sha256="synthetic-integrate-1114")
        db.add(drawing)
        db.add(MemberSchedule(project_id=UUID(args["project"]), floor_scope="共通", symbol="W15", member_type="WAL", width=0.15))
        await db.commit()
        await record_drawing(db, UUID(args["project"]), drawing.id, drawing.content_sha256, {"pages": {
            "3": {"title": "R階伏図・PHR階伏図", "plan_extras": 1, "title_floors": ["RF", "PHRF"], "symbols": {"W15": 2},
                  "level_offsets": [{"datum": "RF", "offset_m": 4.0, "text": "スラブ天端レベルは、RFL+4,000"}]}},
            "unreadable": []})
        await db.commit()
    await engine.dispose()
    print(json.dumps({"drawing": str(drawing.id)}))
asyncio.run(main())
`;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const report = { started_at: new Date().toISOString(), checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], screenshots: [] };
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
    await page.goto(`${ui.origin}/login?redirect=${encodeURIComponent('/projects/' + projectId)}`, { waitUntil: 'domcontentloaded' });
    await page.locator('#email').fill(cred.email);
    await page.locator('#password').fill(cred.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await page.waitForURL(`${ui.origin}/projects/${projectId}`, { timeout: 120000 });
    await page.waitForSelector('.spreadsheet-body', { timeout: 120000 });
    await sleep(1500);
    return { context, page };
}

async function fits(page, box, width) {
    const rect = await box.boundingBox();
    return Boolean(rect && rect.y >= 0 && rect.y + rect.height <= 900 && rect.x + rect.width <= width
        && !(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)));
}

async function main() {
    const login = await fetch(api.origin + '/api/auth/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cred.email, password: cred.password }) });
    assert.equal(login.status, 200);
    const cookie = (login.headers.getSetCookie?.() ?? []).map(c => c.split(';')[0]).join('; ');
    const token = (await login.json()).access_token;
    headers = { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(cookie ? { Cookie: cookie } : {}) };

    const project = await call('POST', '/api/projects', { name: '反映 1 回目の画面の確かめ（合成）' });
    assert.equal(project.status, 200, JSON.stringify(project.json));
    const projectId = project.json.id;
    const floors = {};
    for (const floor of project.json.floors || []) floors[floor.name] = floor.id;
    for (const [name, elevation] of [['基礎', -1.0], ['RF', 3.5]]) {
        if (floors[name]) continue;
        const created = await call('POST', `/api/projects/${projectId}/floors`, { name, elevation });
        assert.equal(created.status, 200, JSON.stringify(created.json));
        floors[name] = created.json.id;
    }
    assert(floors['1F'], '既定の階 1F が無い');
    const add = async (floor, body) => {
        const made = await call('POST', `/api/floors/${floors[floor]}/members`, body);
        assert.equal(made.status, 200, JSON.stringify(made.json));
    };
    for (const [x, y] of [[0, 0], [6, 0], [0, 6], [6, 6]]) {
        await add('1F', { type: 'COL', name: 'C1', width: 0.6, depth: 0.6, height: 3.5, pos_x: x, pos_y: y, pos_z: 1.75 });
    }
    for (const y of [0, 6]) {
        await add('RF', { type: 'GIR', name: 'G1', width: 6.0, depth: 0.4, height: 0.7, pos_x: 3, pos_y: y, pos_z: -0.35 });
    }
    for (const [name, x] of [['FS50', 3], ['FS40', 12]]) {   // 未計算の底盤の候補（名前に FS・最も低い）
        await add('基礎', { type: 'SLB', name, width: 6.0, depth: 6.0, height: 0.5, pos_x: x, pos_y: 3, pos_z: -0.25 });
    }
    const setup = WORDS_SETUP.replace('ARGS_JSON', JSON.stringify({ project: projectId }));
    const made = JSON.parse(execFileSync('docker', ['exec', '-i', apiContainer, 'python', '-B', '-'], { input: setup })
        .toString().trim().split('\n').pop() || '{}');
    record('合成の図面の文字の記録（R階伏図・PHR階伏図・W15 ×2）と符号の表の W15 を作る（隔離環境の中）', Boolean(made.drawing), made);

    // API の答え（画面の前提）
    const watch = (await call('GET', `/api/projects/${projectId}/watch`)).json;
    const floorQuestion = watch.suspicions.find(row => row.key === 'drawing_set:drawing_floor:PH');
    const discard = watch.suspicions.find(row => row.key === `discard_symbols:${floors.RF}`);
    const over = watch.overcount || {};
    record('API: 図面に有る PHRF の階の問い（階ごと・量は不明）', floorQuestion && floorQuestion.high_m2 === null
        && floorQuestion.title === '図面に有る PHRF の階が案件にありません', floorQuestion ? floorQuestion.title : watch.suspicions.map(r => r.key));
    record('API: RF の部材にならない符号に W15 ×2 と PHRF の伏図の添え書き', discard && discard.evidence.includes('W15 ×2')
        && discard.evidence.includes('この頁には PHRF の伏図もあり'), discard ? discard.evidence.slice(0, 300) : null);
    record('API: 数えすぎの恐れの側が 1 項目・量は不明・量の分からない候補 2 枚', (over.items || []).length === 1
        && over.items[0].over_high_m2 === null && over.items[0].unknown_count === 2 && over.totals.unknown === 2,
        over.items ? over.items.map(i => ({ kind: i.kind, high: i.over_high_m2, unknown: i.unknown_count })) : over);
    const readiness = (await call('GET', `/api/projects/${projectId}/readiness`)).json;
    const base = (readiness.items || []).find(item => item.key === 'base_slab_candidates');
    record('API: 積算準備の底盤の候補は量を 0 にせず「2 枚とも底面の量が分かりません」', base && base.bottom_m2 === null
        && base.overcount_ja.includes('2 枚とも底面の量が分かりません'), base ? { bottom_m2: base.bottom_m2, text: base.overcount_ja } : null);

    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        for (const width of [1366, 1920]) {
            const { context, page } = await open(browser, width, projectId);
            await page.getByTitle('積算準備の状態（クリックで詳細）').first().click();
            const baseItem = page.locator('[data-readiness-key="base_slab_candidates"]').first();
            await baseItem.waitFor({ state: 'visible', timeout: 60000 });
            await baseItem.scrollIntoViewIfNeeded();
            const baseText = (await baseItem.textContent()) ?? '';
            const unknownLines = await baseItem.getByText('底面の量は分かりません').count();
            record(`画面: 積算準備の底盤の候補が「2 枚とも底面の量が分かりません」・候補ごとに「底面の量は分かりません」（${width}）`,
                baseText.includes('2 枚とも底面の量が分かりません') && unknownLines === 2 && !/約\s*0\s*㎡/.test(baseText),
                { unknownLines, text: baseText.slice(0, 300) });
            await page.screenshot({ path: path.join(outDir, `readiness-base-slab-${width}.png`) });
            report.screenshots.push(`readiness-base-slab-${width}.png`);

            const watchItem = page.locator('[data-readiness-key="watch_suspicions"]').first();
            await watchItem.waitFor({ state: 'visible', timeout: 60000 });
            await watchItem.getByRole('button', { name: '見落としの疑いを開く' }).click();
            const dialog = page.getByTestId('watch-dialog');
            await dialog.waitFor({ state: 'visible', timeout: 30000 });
            await sleep(800);
            const overText = (await dialog.getByTestId('watch-overcount').textContent()) ?? '';
            record(`画面: 数えすぎの恐れの側「量の分からない底盤の候補 2 枚」（区切りから始めない・0〜0㎡ と出さない）（${width}）`,
                overText.includes('数えすぎの恐れの側（未回答）: 量の分からない底盤の候補 2 枚') && !overText.includes(':・')
                && !overText.includes('0〜0'), overText.slice(0, 300));
            const floorCard = dialog.locator('[data-testid="watch-suspicion"][data-key="drawing_set:drawing_floor:PH"]').first();
            await floorCard.waitFor({ state: 'visible', timeout: 30000 });
            const floorText = (await floorCard.textContent()) ?? '';
            record(`画面: 図面に有る PHRF の階の問いと高さの注記（${width}）`,
                floorText.includes('図面に有る PHRF の階が案件にありません') && floorText.includes('RFL+4,000'), floorText.slice(0, 400));
            const discardCard = dialog.locator(`[data-testid="watch-suspicion"][data-key="discard_symbols:${floors.RF}"]`).first();
            await discardCard.waitFor({ state: 'visible', timeout: 30000 });
            const discardText = (await discardCard.textContent()) ?? '';
            record(`画面: RF の部材にならない符号に W15 ×2 と PHRF の伏図の添え書き（${width}）`,
                discardText.includes('W15 ×2') && discardText.includes('この頁には PHRF の伏図もあり'), discardText.slice(0, 400));
            record(`画面: 見張りの欄が 1 画面に収まる（${width}）`, await fits(page, dialog, width), null);
            await page.screenshot({ path: path.join(outDir, `watch-dialog-${width}.png`) });
            report.screenshots.push(`watch-dialog-${width}.png`);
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
