/* 見落としの疑いの画面の実画面確認（2026-11-12・計画の追記 9 の段 1）。
 *
 *   node check-watch-ui.cjs <画面の URL> <API の URL> <状態ディレクトリ> <結果 JSON>
 *
 * 隔離環境（../2026-11-11-quantity-options/isolated_stack.py）の API と、確かめる版の画面のイメージのコンテナを相手に、
 * 1366×900 と 1920×900 で確かめる。合成の案件（柱の格子の 2 階建て・1 階の床板が無い）を API で作る。AI は使わない。
 *   1. 積算準備のチップに「見落としの疑い 1 件」と見込みの合計が出て、「見落としの疑いを開く」で画面が開く。
 *   2. 画面は 1 画面に収まり（画面の外へはみ出さない）、左に疑い・右に確かめた項目が横に並ぶ。
 *      疑いには題・見込み・根拠・質問・選択肢（推奨の印）が出る。
 *   3. 「別途」を押すと答えが保存され（PUT .../watch/answers 200）、「答えたもの」へ移る。「答えを外す」で戻る。
 *   4. page error 0・意図しない書込 0（許すのは ログイン・更新、見張りの答え）。
 * 段 2（2026-11-12）: 合成の案件に外周の壁・階段・屋上のパラペットを足し、有るはずの物が気づかない形にする。最後に、
 *   合成の PDF（英数字の「EV PIT」と階の高さの注記だけ）を API で保管し、処理担当が文字を読んだ後（読むだけ・AI なし）に、
 *   5. 画面の右に「図面の文字の手がかり: 読んだ図面 1 件」が出て、EV のピット（見込み 約 15〜40㎡）と断面リストの疑いが出る。
 *      確かめた項目に「図面のそろい」「有るはずの物」が出る。
 * 括弧つきの梁（2026-11-13）: 合成の案件の 2 階に、図面の頁の記録を持つ小梁 2 本（括弧つき b9・括弧なし b8）と、図面の文字の
 *   手がかり（括弧つきの符号の位置と「【 】付き符号の梁天端は、2FL-500とする。」）を、隔離環境の API のコンテナの中で製品の
 *   部品を使って作る（合成の PDF に日本語の字を入れられないため。隔離環境だけ）。
 *   6. 見張りに「注記と違う梁の天端 1 本」が出て、根拠の内訳（【】付き・2FL-500・b9 1 本）が出る。「直す」で直り
 *      （POST .../watch/fixes 200・b9 の天端が -0.5）、右に「見張りで直した記録」が出る。「取り消す」で元に戻る
 *      （POST .../undo 200・天端 0）。1 画面に収まる。
 * 床板の天端（2026-11-13・反省の台帳 12）:
 *   6 の続き. b9 を直すと上の床板と上下に離れるので、梁の「直す」に推奨が付かず、「床板と上下に離れる梁 1 本」が出る。
 *      直した後に「梁と床板が上下に離れた区画」の質問（一部の梁だけ下の床板 3 枚・聞くだけ）が続く。取り消すと消える。
 *   7. 屋上の外に、4 辺の梁がすべて 2FL-500 相当（屋上の床から -0.5）の床板 S2 を API で作る。質問が推奨なしで出て、
 *      「梁がすべて下の床板だけ下げる」で S2 の天端が -0.5 になり疑いが消える。取り消すと戻る。「その他の値」に -450 を
 *      入れて直すと -0.45 になる。1366 と 1920 の両方で、質問・直した後の写真を残す（壁打ちが見る）。
 * 画面写真は合成の案件だけ。結果 JSON と同じ場所へ出す。
 */
'use strict';
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module');
const assert = require('node:assert/strict');

const root = path.resolve(__dirname, '../../..'), front = path.join(root, 'frontend');
const req = Module.createRequire(path.join(front, 'package.json'));
const { chromium } = req('@playwright/test');

const [uiUrl, apiUrl, stateDir, outPath] = process.argv.slice(2);
const ui = new URL(uiUrl), api = new URL(apiUrl);
for (const url of [ui, api]) {
    // 手元の隔離環境だけ（手元の 127.0.0.1 か、隔離の網の中の住所）。公開中の環境のポートには送らない
    assert(url.hostname === '127.0.0.1' || /^172\.(1[6-9]|2\d|3[01])\./.test(url.hostname)
        || /^192\.168\./.test(url.hostname), '手元の隔離環境だけ');
    assert(!['3800', '8800', '4041'].includes(url.port), '公開中の環境には送らない');
}
const cred = JSON.parse(fs.readFileSync(path.join(stateDir, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const ALLOWED_WRITES = [
    [/^\/api\/auth\/(login|refresh)$/, 'POST'],
    [/^\/api\/projects\/[0-9a-f-]{36}\/watch\/answers$/, 'PUT'],
    [/^\/api\/projects\/[0-9a-f-]{36}\/watch\/fixes$/, 'POST'],
    [/^\/api\/projects\/[0-9a-f-]{36}\/watch\/fixes\/[0-9a-f-]{36}\/undo$/, 'POST'],
];
const { execFileSync } = require('child_process');
// 括弧つきの梁の合成の材料（隔離環境の API のコンテナの中で、製品の部品を使って作る）
const BEAM_SETUP = String.raw`
import asyncio, json, sys
from uuid import UUID, uuid4
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.db.models import Drawing, Member
from src.services.watches.drawing_words import page_record, record_drawing
args = json.loads('ARGS_JSON')
def word(text, x0, y0, x1, y1):
    return {"text": text, "bbox_2d": [x0, y0, x1, y1]}
def vertical(symbol, x, y, bracket):
    words = [word(symbol, x, y, x + 0.0046, y + 0.0131)]
    if bracket:
        words += [word("】", x, y - 0.0066, x + 0.0046, y), word("【", x, y + 0.0131, x + 0.0046, y + 0.0197)]
    return words, {"x": round(x + 0.0023, 5), "y": round(y + 0.00655, 5), "text": symbol}
async def main():
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        drawing = (await db.execute(select(Drawing).where(Drawing.project_id == UUID(args["project"])))).scalars().first()
        b9, at9 = vertical("b9", 0.50, 0.50, True)
        b8, at8 = vertical("b8", 0.60, 0.50, False)
        note = word("【 】付き符号の梁天端は、2FL-500とする。", 0.70, 0.10, 0.90, 0.106)
        ids = {}
        for name, at, y in (("b9", at9, 3.0), ("b8", at8, 9.0)):
            member = Member(id=uuid4(), floor_id=UUID(args["floor"]), name=name, type="BEM", width=18.0, depth=0.3,
                            height=0.6, pos_x=9.0, pos_y=y, pos_z=-0.3, offset_z=-0.3, source_drawing_id=drawing.id,
                            source_page=1, ai_extracted={"plan_read": {"input_evidence": {
                                "label": at, "level": {"datum": "floor", "value_m": 0.0, "reference": "top",
                                                       "source_text": "既定: 梁の天端は、階の床の高さ"},
                                "unresolved_fields": ["level.assumed"]}}},
                            properties={"input_review": {"basis": "design", "note": "合成", "level_datum": "floor",
                                                         "level_value_m": 0.0, "level_reference": "top",
                                                         "dimensions_checked": True, "position_checked": True}})
            db.add(member)
            ids[name] = str(member.id)
        await db.commit()
        await record_drawing(db, UUID(args["project"]), drawing.id, drawing.content_sha256,
                             {"pages": {"1": page_record(b9 + b8 + [note])}, "unreadable": []})
        await db.commit()
    await engine.dispose()
    print(json.dumps(ids))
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

/** 英数字だけの 1 頁の PDF（Helvetica）。文字の層に「EV PIT」と階の高さの注記がある。顧客の図面は使わない */
function syntheticPdf() {
    const text = 'BT /F1 24 Tf 60 500 Td (EV PIT) Tj 0 -40 Td (2FL=1FL+4,000) Tj ET';
    const objects = [
        '<< /Type /Catalog /Pages 2 0 R >>',
        '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
        `<< /Length ${text.length} >>\nstream\n${text}\nendstream`,
        '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    ];
    let body = '%PDF-1.4\n';
    const offsets = [];
    objects.forEach((object, index) => { offsets.push(body.length); body += `${index + 1} 0 obj\n${object}\nendobj\n`; });
    const xref = body.length;
    body += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`
        + offsets.map(offset => `${String(offset).padStart(10, '0')} 00000 n \n`).join('')
        + `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
    return Buffer.from(body, 'latin1');
}

async function watchState(projectId) {
    const data = (await call('GET', `/api/projects/${projectId}/watch`)).json;
    return data.suspicions.map(row => `${row.title}:${row.state}:${row.chosen ?? '-'}`);
}

(async () => {
    const login = await fetch(api.origin + '/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cred.email, password: cred.password }) });
    assert.equal(login.status, 200);
    headers = { 'Content-Type': 'application/json', Cookie: login.headers.getSetCookie().map(c => c.split(';')[0]).join('; ') };
    const project = (await call('POST', '/api/projects', { name: '見落としの疑いの画面確認' })).json;
    const projectId = project.id;
    // 階: 最初の階を 1F（高さ 0）にし、2F（4m）・RF（8m）を足す
    const first = project.floors[0].id;
    assert.equal((await call('PATCH', `/api/floors/${first}`, { name: '1F', elevation: 0 })).status, 200);
    const floors = { '1F': first };
    for (const [name, elevation] of [['2F', 4.0], ['RF', 8.0]]) {
        const created = await call('POST', `/api/projects/${projectId}/floors`, { name, elevation });
        assert.equal(created.status, 200, JSON.stringify(created.json));
        floors[name] = created.json.id;
    }
    // 柱（1 階と 2 階・4×3 の通り）と床板（2 階と屋上だけ。1 階の床板は無い＝見張りが気づく形）
    let count = 0;
    for (const name of ['1F', '2F']) {
        for (let i = 0; i < 4; i += 1) for (let j = 0; j < 3; j += 1) {
            const made = await call('POST', `/api/floors/${floors[name]}/members`, { type: 'COL', name: 'C1', width: 0.6, depth: 0.6,
                height: 4.0, pos_x: i * SPAN, pos_y: j * SPAN, pos_z: 2.0 });
            assert.equal(made.status, 200, JSON.stringify(made.json));
            count += 1;
        }
    }
    for (const name of ['2F', 'RF']) {
        for (let i = 0; i < 3; i += 1) for (let j = 0; j < 2; j += 1) {
            const made = await call('POST', `/api/floors/${floors[name]}/members`, { type: 'SLB', name: 'S1', width: SPAN, depth: SPAN,
                height: 0.15, pos_x: (i + 0.5) * SPAN, pos_y: (j + 0.5) * SPAN, pos_z: -0.075 });
            assert.equal(made.status, 200, JSON.stringify(made.json));
            count += 1;
        }
    }
    // 床を受ける大梁（天端が階の高さ）。梁も床板も無い高さは見張りが比べないため、1 階にも置く
    for (const name of ['1F', '2F', 'RF']) {
        for (let j = 0; j < 3; j += 1) {
            const made = await call('POST', `/api/floors/${floors[name]}/members`, { type: 'GIR', name: 'G1', width: 3 * SPAN,
                depth: 0.4, height: 0.7, pos_x: 1.5 * SPAN, pos_y: j * SPAN, pos_z: -0.35 });
            assert.equal(made.status, 200, JSON.stringify(made.json));
            count += 1;
        }
    }
    // 有るはずの物（段 2）: 外周の壁（柱の間・梁の下まで）・階段・屋上のパラペット。そろった建物にしておく
    for (const [name, z, zNext] of [['1F', 0.0, 4.0], ['2F', 4.0, 8.0]]) {
        const h = zNext - z - 0.7, length = SPAN - 0.6;
        const bays = [];
        for (let i = 0; i < 3; i += 1) for (const y of [0, 2 * SPAN]) bays.push([(i + 0.5) * SPAN, y, length, 0.2]);
        for (let j = 0; j < 2; j += 1) for (const x of [0, 3 * SPAN]) bays.push([x, (j + 0.5) * SPAN, 0.2, length]);
        for (const [x, y, w, d] of bays) {
            const made = await call('POST', `/api/floors/${floors[name]}/members`, { type: 'WAL', name: 'W1', width: w, depth: d,
                height: h, pos_x: x, pos_y: y, pos_z: h / 2 });
            assert.equal(made.status, 200, JSON.stringify(made.json));
            count += 1;
        }
        const stair = await call('POST', `/api/floors/${floors[name]}/members`, { type: 'STR', name: 'ST', width: 1.2, depth: 5.0,
            height: zNext - z, pos_x: 3.0, pos_y: 3.0, pos_z: (zNext - z) / 2 });
        assert.equal(stair.status, 200, JSON.stringify(stair.json));
        count += 1;
    }
    const parapet = await call('POST', `/api/floors/${floors.RF}/members`, { type: 'PAR', name: 'PA', width: 3 * SPAN, depth: 0.15,
        height: 0.6, pos_x: 1.5 * SPAN, pos_y: 0, pos_z: 0.3 });
    assert.equal(parapet.status, 200, JSON.stringify(parapet.json));
    count += 1;
    report.project = { members: count, floors: Object.keys(floors) };
    const before = await watchState(projectId);
    record('合成の案件で、見張りが 1 階の床の疑いを 1 件出す（API）', before.length === 1 && before[0].startsWith('1Fの床が足りない疑い:unanswered'), before);

    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        for (const width of [1366, 1920]) {
            const { context, page } = await open(browser, width, projectId);

            // 1. 積算準備のチップから開く
            await page.getByTitle('積算準備の状態（クリックで詳細）').first().click();
            const item = page.locator('[data-readiness-key="watch_suspicions"]').first();
            await item.waitFor({ state: 'visible', timeout: 60000 });
            const itemText = (await item.textContent()) ?? '';
            record(`積算準備: 「見落としの疑い 1 件」と見込みの合計が出る（${width}）`,
                itemText.includes('見落としの疑い 1 件') && itemText.includes('㎡'), itemText.slice(0, 200));
            await page.screenshot({ path: path.join(outDir, `watch-readiness-${width}.png`) });
            report.screenshots.push(`watch-readiness-${width}.png`);
            await item.getByRole('button', { name: '見落としの疑いを開く' }).click();
            const dialog = page.getByTestId('watch-dialog');
            await dialog.waitFor({ state: 'visible', timeout: 30000 });
            const card = dialog.getByTestId('watch-suspicion').first();
            await card.waitFor({ state: 'visible', timeout: 30000 });

            // 2. 1 画面に収まり、左右に並ぶ
            const box = await dialog.boundingBox();
            const left = await dialog.getByTestId('watch-suspicions').boundingBox();
            const right = await dialog.getByTestId('watch-checks').boundingBox();
            const fits = box && box.y >= 0 && box.y + box.height <= 900 && box.x >= 0 && box.x + box.width <= width;
            const sideBySide = left && right && left.x + left.width <= right.x + 1 && Math.abs(left.y - right.y) < 2;
            const pageScroll = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
            record(`画面: 1 画面に収まり、疑いと確かめた項目が横に並ぶ（${width}）`, fits && sideBySide && !pageScroll,
                { box, left, right, pageScroll });
            const cardText = (await card.textContent()) ?? '';
            const recommended = await card.getByText('推奨', { exact: true }).count();
            record(`画面: 疑いに題・見込み・根拠・質問・推奨の印が出る（${width}）`,
                cardText.includes('1Fの床が足りない疑い') && cardText.includes('見込み 約') && cardText.includes('範囲')
                && cardText.includes('どう扱いますか') && recommended === 1, cardText.slice(0, 300));
            const checksText = (await dialog.getByTestId('watch-checks').textContent()) ?? '';
            record(`画面: 確かめた項目に床の網羅の結果（疑い・問題なし）が出る（${width}）`,
                checksText.includes('床の網羅') && checksText.includes('疑い') && checksText.includes('問題なし'), checksText.slice(0, 300));
            await page.screenshot({ path: path.join(outDir, `watch-dialog-${width}.png`) });
            report.screenshots.push(`watch-dialog-${width}.png`);

            // 3. 答える・外す
            let wrote = page.waitForResponse(r => r.request().method() === 'PUT' && /\/watch\/answers$/.test(new URL(r.url()).pathname), { timeout: 60000 });
            await card.getByRole('button', { name: /別途/ }).click();
            const answerStatus = (await wrote).status();
            await dialog.getByText('答えたもの').waitFor({ state: 'visible', timeout: 30000 });
            const afterAnswer = await watchState(projectId);
            record(`答え: 「別途」で保存され、「答えたもの」へ移る（${width}）`,
                answerStatus === 200 && afterAnswer[0] === '1Fの床が足りない疑い:answered:separate', { status: answerStatus, afterAnswer });
            await page.screenshot({ path: path.join(outDir, `watch-answered-${width}.png`) });
            report.screenshots.push(`watch-answered-${width}.png`);
            wrote = page.waitForResponse(r => r.request().method() === 'PUT' && /\/watch\/answers$/.test(new URL(r.url()).pathname), { timeout: 60000 });
            await dialog.getByRole('button', { name: '答えを外す' }).click();
            const clearStatus = (await wrote).status();
            await sleep(800);
            const afterClear = await watchState(projectId);
            record(`答え: 「答えを外す」で未回答に戻る（${width}）`,
                clearStatus === 200 && afterClear[0].startsWith('1Fの床が足りない疑い:unanswered'), { status: clearStatus, afterClear });
            await page.keyboard.press('Escape');
            await sleep(500);
            record(`画面: Esc で閉じる（${width}）`, (await page.getByTestId('watch-dialog').count()) === 0, null);
            await context.close();
        }
        // 5. 図面の文字の手がかり（段 2）: 合成の PDF を保管すると、処理担当が文字を読み（AI なし）、見張りが使う
        const upload = new FormData();
        upload.append('file', new Blob([syntheticPdf()], { type: 'application/pdf' }), 'synthetic-set.pdf');
        const stored = await fetch(api.origin + `/api/projects/${projectId}/drawings`, { method: 'POST', body: upload,
            headers: { Cookie: headers.Cookie } });
        assert.equal(stored.status, 200, await stored.text());
        let words = null;
        for (let i = 0; i < 90; i += 1) {
            words = (await call('GET', `/api/projects/${projectId}/watch`)).json.words;
            if (words && words.read === 1) break;
            await sleep(1000);
        }
        record('図面を保管すると、処理担当が文字を読む（API・AI なし）', words && words.read === 1 && words.unread === 0, words);
        for (const width of [1366, 1920]) {
            const { context, page } = await open(browser, width, projectId);
            await page.getByTitle('積算準備の状態（クリックで詳細）').first().click();
            const item = page.locator('[data-readiness-key="watch_suspicions"]').first();
            await item.waitFor({ state: 'visible', timeout: 60000 });
            await item.getByRole('button', { name: '見落としの疑いを開く' }).click();
            const dialog = page.getByTestId('watch-dialog');
            await dialog.waitFor({ state: 'visible', timeout: 30000 });
            await dialog.getByTestId('watch-suspicion').first().waitFor({ state: 'visible', timeout: 30000 });
            const wordsText = (await dialog.getByTestId('watch-words').textContent()) ?? '';
            const listText = (await dialog.getByTestId('watch-suspicions').textContent()) ?? '';
            const checksText = (await dialog.getByTestId('watch-checks').textContent()) ?? '';
            record(`画面: 図面の文字の手がかり（読んだ図面 1 件）が出て、読むボタンは出ない（${width}）`,
                wordsText.includes('読んだ図面 1 件') && (await dialog.getByTestId('watch-words').getByRole('button').count()) === 0,
                wordsText.slice(0, 200));
            record(`画面: 段 2 の疑い（EV のピット・断面リスト）と確かめた項目（図面のそろい・有るはずの物）が出る（${width}）`,
                listText.includes('EV のピットがありません') && listText.includes('見込み 約 15〜40㎡')
                && listText.includes('断面リスト') && listText.includes('量は不明')
                && checksText.includes('図面のそろい') && checksText.includes('有るはずの物'),
                { list: listText.slice(0, 300), checks: checksText.slice(0, 300) });
            const box = await dialog.boundingBox();
            record(`画面: 段 2 の疑いが増えても 1 画面に収まる（${width}）`,
                box && box.y >= 0 && box.y + box.height <= 900 && box.x + box.width <= width
                && !(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)), box);
            await page.screenshot({ path: path.join(outDir, `watch-stage2-${width}.png`) });
            report.screenshots.push(`watch-stage2-${width}.png`);
            await context.close();
        }
        // 6. 括弧つきの梁（2026-11-13）: 見張りの「直す」で直り、直した記録から取り消せる
        const apiContainer = execFileSync('docker', ['ps', '--format', '{{.Names}}']).toString().split('\n')
            .find(name => /^fwqo-stack-[0-9a-f]{8}-api$/.test(name));
        assert(apiContainer, '隔離環境の API のコンテナが見つからない');
        // コードは標準入力で渡すので、案件と階の番号はコードに埋め込む（番号は UUID だけ）
        const setup = BEAM_SETUP.replace('ARGS_JSON', JSON.stringify({ project: projectId, floor: floors['2F'] }));
        assert(/^[0-9a-f-]{36}$/.test(projectId) && /^[0-9a-f-]{36}$/.test(floors['2F']));
        const beams = JSON.parse(execFileSync('docker', ['exec', '-i', apiContainer, 'python', '-B', '-'], {
            input: setup }).toString().trim().split('\n').pop() || '{}');
        record('合成の梁 2 本（括弧つき b9・括弧なし b8）と図面の文字の手がかりを作る（隔離環境の中）',
            Boolean(beams.b9 && beams.b8), beams);
        const topOf = async name => {
            const list = (await call('GET', `/api/floors/${floors['2F']}/members`)).json.members;
            const beam = list.find(m => m.name === name && m.type === 'BEM');
            return beam ? Math.round((beam.pos_z + beam.height / 2) * 1000) / 1000 : null;
        };
        for (const width of [1366, 1920]) {
            const { context, page } = await open(browser, width, projectId);
            await page.getByTitle('積算準備の状態（クリックで詳細）').first().click();
            const item = page.locator('[data-readiness-key="watch_suspicions"]').first();
            await item.waitFor({ state: 'visible', timeout: 60000 });
            await item.getByRole('button', { name: '見落としの疑いを開く' }).click();
            const dialog = page.getByTestId('watch-dialog');
            await dialog.waitFor({ state: 'visible', timeout: 30000 });
            const card = dialog.locator('[data-testid="watch-suspicion"][data-key^="beam_tops:fix:"]').first();
            await card.waitFor({ state: 'visible', timeout: 30000 });
            const cardText = (await card.textContent()) ?? '';
            record(`画面: 「注記と違う梁の天端 1 本」と根拠の内訳（【】付き・2FL-500・b9 1 本）が出る（${width}）`,
                cardText.includes('注記と違う梁の天端 1 本') && cardText.includes('【】付き') && cardText.includes('2FL-500')
                && cardText.includes('b9 1 本') && !cardText.includes('b8'), cardText.slice(0, 400));
            record(`画面: 直すと床板と離れるので推奨が付かず、「床板と上下に離れる梁 1 本」と続く質問が出る（${width}）`,
                cardText.includes('直すと床板と上下に離れる梁 1 本') && cardText.includes('質問が続きます')
                && (await card.getByText('推奨', { exact: true }).count()) === 0, cardText.slice(0, 600));
            const box = await dialog.boundingBox();
            record(`画面: 梁の天端の疑いが増えても 1 画面に収まる（${width}）`,
                box && box.y >= 0 && box.y + box.height <= 900 && box.x + box.width <= width
                && !(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)), box);
            await page.screenshot({ path: path.join(outDir, `watch-beam-tops-${width}.png`) });
            report.screenshots.push(`watch-beam-tops-${width}.png`);
            if (width === 1366) {
                let wrote = page.waitForResponse(r => r.request().method() === 'POST' && /\/watch\/fixes$/.test(new URL(r.url()).pathname), { timeout: 60000 });
                await card.getByTestId('watch-fix-button').click();
                const fixStatus = (await wrote).status();
                const fixes = dialog.getByTestId('watch-fixes');
                await fixes.waitFor({ state: 'visible', timeout: 30000 });
                await sleep(800);
                const fixedTop = await topOf('b9');
                const plainTop = await topOf('b8');
                record('直す: 「直す」で b9 の天端が -0.5 になり、括弧なしの b8 は変わらない（1366）',
                    fixStatus === 200 && fixedTop === -0.5 && plainTop === 0,
                    { status: fixStatus, fixedTop, plainTop });
                record('直す: 右に「見張りで直した記録」と「取り消す」が出て、直した疑いは消える（1366）',
                    (await fixes.getByRole('button', { name: /取り消す/ }).count()) === 1
                    && (await dialog.locator('[data-key^="beam_tops:fix:"]').count()) === 0, null);
                const follow = dialog.locator('[data-testid="watch-suspicion"][data-key^="slab_tops:"]').first();
                await follow.waitFor({ state: 'visible', timeout: 30000 });
                const followText = (await follow.textContent()) ?? '';
                record('直した後: 「梁と床板が上下に離れた区画」の質問が続き、一部の梁だけ下の床板 3 枚を聞く（直す釦は無い・1366）',
                    followText.includes('梁と床板が上下に離れた区画') && followText.includes('一部の梁だけ下の床板 3 枚')
                    && (await follow.getByTestId('watch-fix-button').count()) === 0
                    && (await follow.getByText('推奨', { exact: true }).count()) === 0, followText.slice(0, 500));
                await page.screenshot({ path: path.join(outDir, `watch-beam-tops-fixed-1366.png`) });
                report.screenshots.push('watch-beam-tops-fixed-1366.png');
                wrote = page.waitForResponse(r => r.request().method() === 'POST' && /\/undo$/.test(new URL(r.url()).pathname), { timeout: 60000 });
                await fixes.getByRole('button', { name: /取り消す/ }).click();
                const undoStatus = (await wrote).status();
                await dialog.locator('[data-key^="beam_tops:fix:"]').first().waitFor({ state: 'visible', timeout: 30000 });
                const undoneTop = await topOf('b9');
                record('取り消す: 「取り消す」で b9 の天端が 0 に戻り、疑いがまた出て、記録は取り消し済みになる（1366）',
                    undoStatus === 200 && undoneTop === 0 && (await fixes.getByText('取り消し済み').count()) === 1,
                    { status: undoStatus, undoneTop });
                record('取り消す: 続いていた床板の質問も消える（1366）',
                    (await dialog.locator('[data-key^="slab_tops:"]').count()) === 0, null);
            }
            await context.close();
        }
        // 7. 床板の天端（2026-11-13）: 4 辺の梁がすべて下の床板 S2 を屋上の外に作り、質問 → 下げる → 取り消す → その他の値
        for (const [name, type, x, y, w, d, h, top] of [
            ['S2', 'SLB', 23.0, 3.0, 6.0, 6.0, 0.15, 0.0],
            ['G9', 'GIR', 23.0, 0.0, 6.0, 0.4, 0.7, -0.5], ['G9', 'GIR', 23.0, 6.0, 6.0, 0.4, 0.7, -0.5],
            ['G9', 'GIR', 20.0, 3.0, 0.4, 6.0, 0.7, -0.5], ['G9', 'GIR', 26.0, 3.0, 0.4, 6.0, 0.7, -0.5]]) {
            const made = await call('POST', `/api/floors/${floors.RF}/members`, { type, name, width: w, depth: d, height: h,
                pos_x: x, pos_y: y, pos_z: top - h / 2 });
            assert.equal(made.status, 200, JSON.stringify(made.json));
        }
        const slabTop = async () => {
            const list = (await call('GET', `/api/floors/${floors.RF}/members`)).json.members;
            const slab = list.find(m => m.name === 'S2' && m.type === 'SLB');
            return slab ? Math.round((slab.pos_z + slab.height / 2) * 1000) / 1000 : null;
        };
        for (const width of [1366, 1920]) {
            const { context, page } = await open(browser, width, projectId);
            await page.getByTitle('積算準備の状態（クリックで詳細）').first().click();
            const item = page.locator('[data-readiness-key="watch_suspicions"]').first();
            await item.waitFor({ state: 'visible', timeout: 60000 });
            await item.getByRole('button', { name: '見落としの疑いを開く' }).click();
            const dialog = page.getByTestId('watch-dialog');
            await dialog.waitFor({ state: 'visible', timeout: 30000 });
            // 床板の質問（区画の鍵は slab_tops:region:…）のうち、「下げる」を持つ物
            const slabCards = dialog.locator('[data-testid="watch-suspicion"][data-key^="slab_tops:region:"]')
                .filter({ has: page.getByTestId('watch-fix-button') });
            const card = slabCards.first();
            await card.waitFor({ state: 'visible', timeout: 30000 });
            const cardText = (await card.textContent()) ?? '';
            record(`床板の質問: 「梁と床板が上下に離れた区画」と内訳（梁がすべて下の床板 1 枚）・3 つの答えが推奨なしで出る（${width}）`,
                cardText.includes('梁と床板が上下に離れた区画') && cardText.includes('梁がすべて下の床板 1 枚')
                && cardText.includes('梁がすべて下の床板だけ、梁の天端に合わせて下げる') && cardText.includes('その他の値')
                && cardText.includes('このまま') && (await card.getByText('推奨', { exact: true }).count()) === 0,
                cardText.slice(0, 600));
            const box = await dialog.boundingBox();
            record(`床板の質問: 1 画面に収まる（${width}）`,
                box && box.y >= 0 && box.y + box.height <= 900 && box.x + box.width <= width
                && !(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)), box);
            await card.scrollIntoViewIfNeeded();
            await page.screenshot({ path: path.join(outDir, `watch-slab-tops-question-${width}.png`) });
            report.screenshots.push(`watch-slab-tops-question-${width}.png`);
            let wrote = page.waitForResponse(r => r.request().method() === 'POST' && /\/watch\/fixes$/.test(new URL(r.url()).pathname), { timeout: 60000 });
            await card.getByTestId('watch-fix-button').click();
            const fixStatus = (await wrote).status();
            const fixes = dialog.getByTestId('watch-fixes');
            await fixes.waitFor({ state: 'visible', timeout: 30000 });
            await sleep(800);
            const lowered = await slabTop();
            record(`床板の質問: 「下げる」で S2 の天端が -0.5 になり、質問が消え、直した記録に「取り消す（1 枚を元に戻す）」が出る（${width}）`,
                fixStatus === 200 && lowered === -0.5 && (await dialog.locator('[data-key^="slab_tops:"]').count()) === 0
                && (await fixes.getByRole('button', { name: '取り消す（1 枚を元に戻す）' }).count()) === 1,
                { status: fixStatus, lowered });
            await page.screenshot({ path: path.join(outDir, `watch-slab-tops-fixed-${width}.png`) });
            report.screenshots.push(`watch-slab-tops-fixed-${width}.png`);
            wrote = page.waitForResponse(r => r.request().method() === 'POST' && /\/undo$/.test(new URL(r.url()).pathname), { timeout: 60000 });
            await fixes.getByRole('button', { name: '取り消す（1 枚を元に戻す）' }).click();
            const undoStatus = (await wrote).status();
            const again = slabCards.first();
            await again.waitFor({ state: 'visible', timeout: 30000 });
            const restored = await slabTop();
            record(`床板の質問: 「取り消す」で天端が 0 に戻り、質問がまた出る（${width}）`,
                undoStatus === 200 && restored === 0, { status: undoStatus, restored });
            if (width === 1366) {
                await again.getByTestId('watch-fix-value-input').fill('-450');
                wrote = page.waitForResponse(r => r.request().method() === 'POST' && /\/watch\/fixes$/.test(new URL(r.url()).pathname), { timeout: 60000 });
                await again.getByTestId('watch-fix-value-button').click();
                const valueStatus = (await wrote).status();
                await sleep(800);
                const valued = await slabTop();
                record('床板の質問: 「その他の値」に -450 を入れて直すと、天端が -0.45 になり、記録に入れた値が残る（1366）',
                    valueStatus === 200 && valued === -0.45
                    && ((await dialog.getByTestId('watch-fixes').textContent()) ?? '').includes('その他の値'),
                    { status: valueStatus, valued });
                await page.screenshot({ path: path.join(outDir, 'watch-slab-tops-value-1366.png') });
                report.screenshots.push('watch-slab-tops-value-1366.png');
                const latest = dialog.getByTestId('watch-fix').first();
                wrote = page.waitForResponse(r => r.request().method() === 'POST' && /\/undo$/.test(new URL(r.url()).pathname), { timeout: 60000 });
                await latest.getByRole('button', { name: /取り消す/ }).click();
                await wrote;
                await slabCards.first().waitFor({ state: 'visible', timeout: 30000 });
            }
            await context.close();
        }
    } finally {
        await browser.close();
    }
    record('page error 0', report.page_errors.length === 0, report.page_errors);
    record('意図しない書込 0', report.unexpected_writes.length === 0, report.unexpected_writes);
    report.finished_at = new Date().toISOString();
    report.all_passed = report.checks.every(check => check.passed);
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1));
    console.log(JSON.stringify({ all_passed: report.all_passed, failed: report.checks.filter(c => !c.passed).map(c => c.name) }, null, 1));
    process.exit(report.all_passed ? 0 : 1);
})().catch(error => {
    report.fatal = String(error && error.stack || error).slice(0, 2000);
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1));
    console.error(report.fatal);
    process.exit(2);
});
