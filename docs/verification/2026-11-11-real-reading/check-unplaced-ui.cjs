/* 読取確認の「部材になっていない符号」（受け皿）の実画面確認（2026-11-11・計画の追記 2 の確認 3-6）。
 *
 *   FWQO_STATE_DIR=<live_stack の状態> node check-unplaced-ui.cjs <画面の URL> <案件 ID> <階の名前> <DB のコンテナ名> <結果 JSON>
 *
 * 符号表のある案件（実務の構造図を読んだ試用データ）の 1 つの階を相手に、1366×900 と 1920×900 で確かめる。
 *   1. 帯は閉じた 1 行で出る（決めるもの・鉄骨・対象外にしたものの数が、読取確認の読み出し（API）と同じ）。画面の中に見える
 *   2. 開くと 3 つの表示。「決めるもの」に符号ごとの行が出る。帯が右の欄の 4 割ほどで止まり、下の部材の表が見えている
 *      原図の印の数が、選んでいる表示の符号の数と同じ
 *   3. 1 か所だけの符号を、理由つきで「対象外にする」→ 決めるものが 1 減り、対象外にしたものが 1 増える
 *   4. 複数ある符号を「同じ符号すべて」で対象外にする → その数だけ減る
 *   5. 「対象外にしたもの」から戻す → 元の数に戻り、案件の設定から印が消える
 *   6. 「鉄骨」の表示: 説明の 1 行があり、対象外にする操作は無い
 *   7. 「足す」: 種類に候補が入っていて、足すと部材ができ、決めるものが 1 減る
 *      複数ある符号を足すと、その符号の位置すべてを 1 回の通信（まとめて作る入口）で送り、その数だけ部材ができる
 *   8. 対象外にする・戻すでは、要再計算の印も確認済みの数も変わらない（足すと要再計算になるのは、今までどおり）
 *   9. page error 0・意図しない書込 0
 *
 * 画面は確かめる版のイメージのコンテナ、API・DB は live_stack.py の隔離環境。AI は使わない。
 * 許可する書込: ログイン・更新、対象外にする（POST）・戻す（DELETE）、部材をまとめて作る入口（POST …/members/bulk）。
 * ほかの非 GET は止めて失敗に数える（部材を 1 件ずつ作る入口 POST …/members も、画面が使わなくなったので止める）。
 * 足した部材は残る（試用データは、この確認の前に控えを取ってある）。
 * 図面と符号が画面写真に写るので、画面写真は repo に置かず、結果 JSON と同じ非公開の場所へ出す。
 */
'use strict';
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module');
const { execFileSync } = require('child_process');
const assert = require('node:assert/strict');

const root = path.resolve(__dirname, '../../..'), front = path.join(root, 'frontend');
const req = Module.createRequire(path.join(front, 'package.json'));
const { chromium } = req('@playwright/test');

const [baseUrl, projectId, floorName, dbContainer, outPath] = process.argv.slice(2);
const base = new URL(baseUrl);
assert(/^(127\.0\.0\.1|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|192\.168\.\d+\.\d+)$/.test(base.hostname), '画面の URL は手元・コンテナの内部アドレスだけ');
assert(!['3800', '8800', '4041'].includes(base.port), '公開中の環境には送らない');
assert(/^fwrr-stack-[0-9a-f]{8}-db$/.test(dbContainer), 'DB は隔離環境のコンテナだけ');
assert(/^[0-9a-f-]{36}$/.test(projectId));
const origin = base.origin;
const cred = JSON.parse(fs.readFileSync(path.join(process.env.FWQO_STATE_DIR, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const ALLOWED_WRITES = [
    [/^\/api\/auth\/(login|refresh)$/, 'POST'],
    [/^\/api\/floors\/[0-9a-f-]{36}\/reading-review\/dismissed$/, 'POST'],
    [/^\/api\/floors\/[0-9a-f-]{36}\/reading-review\/dismissed\/[0-9a-f]{32}$/, 'DELETE'],
    [/^\/api\/floors\/[0-9a-f-]{36}\/members\/bulk$/, 'POST'],
];

function psql(sql) {
    return execFileSync('docker', ['exec', '-i', dbContainer, 'psql', '-U', 'postgres', '-d', 'formwork_rr', '-At', '-F', '|', '-v', 'ON_ERROR_STOP=1'],
        { input: sql, encoding: 'utf8' }).trim();
}
const report = { started_at: new Date().toISOString(), floor: floorName, checks: [], page_errors: [], console_errors: [],
    non_get_requests: [], unexpected_writes: [], responses: [], screenshots: [] };
function record(name, passed, detail) { report.checks.push({ name, passed, detail: detail ?? null }); }
async function shot(page, name) {
    await page.screenshot({ path: path.join(outDir, name) });
    report.screenshots.push(name);
}
async function inViewport(page, locator) {
    const box = await locator.boundingBox();
    const view = page.viewportSize();
    return { ok: !!box && box.x >= 0 && box.y >= 0 && box.x + box.width <= view.width + 0.5 && box.y + box.height <= view.height + 0.5, box };
}
const state = () => psql(`select coalesce(calculation_stale_at::text, ''), (select count(*) from members m join floors f on f.id = m.floor_id where f.project_id = p.id and m.is_confirmed and not coalesce(m.is_deleted, false)), coalesce(jsonb_array_length(settings->'dismissed_labels'), 0) from projects p where p.id = '${projectId}';`);

async function open(browser, width) {
    const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block', locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
    await context.route('**/*', route => {
        const request = route.request(), url = new URL(request.url()), method = request.method();
        if (url.origin !== origin) {
            if (/fonts\.googleapis\.com/.test(url.hostname)) return route.fulfill({ status: 200, contentType: 'text/css', body: '' });
            return route.abort();
        }
        if (method === 'GET') return route.continue();
        const shown = url.pathname.replace(/[0-9a-f-]{36}/g, '{id}').replace(/[0-9a-f]{32}/g, '{印}');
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
        if (response.request().method() !== 'GET' && url.origin === origin) {
            report.responses.push({ width, method: response.request().method(),
                path: url.pathname.replace(/[0-9a-f-]{36}/g, '{id}').replace(/[0-9a-f]{32}/g, '{印}'), status: response.status() });
        }
    });
    await page.goto(`${origin}/login?redirect=${encodeURIComponent('/projects/' + projectId)}`, { waitUntil: 'domcontentloaded' });
    await page.locator('#email').fill(cred.email);
    await page.locator('#password').fill(cred.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await page.waitForURL(`${origin}/projects/${projectId}`, { timeout: 120000 });
    await page.goto(`${origin}/projects/${projectId}/review`, { waitUntil: 'domcontentloaded' });
    const floorSelect = page.getByRole('combobox', { name: '階' });
    await floorSelect.waitFor({ state: 'visible', timeout: 120000 });
    await floorSelect.selectOption({ label: floorName });
    return { context, page };
}

async function reviewData(page, floorId) {
    return page.evaluate(async url => {
        const response = await fetch(url, { credentials: 'include' });
        return response.ok ? response.json() : { __error: response.status };
    }, `/api/floors/${floorId}/reading-review`);
}
// 見出しの 3 つの数（開いた時の切り替えの名前から読む）
async function tabCounts(band) {
    const names = await band.getByRole('tab').evaluateAll(tabs => tabs.map(tab => tab.textContent.replace(/\s+/g, ' ').trim()));
    const pick = label => { const hit = names.find(name => name.startsWith(label)); const m = hit && hit.match(/(\d+)\s*か所/); return m ? Number(m[1]) : null; };
    return { decide: pick('決めるもの'), steel: pick('鉄骨'), dismissed: pick('対象外にしたもの'), names };
}
const waitWrite = (page, method, pattern) => page.waitForResponse(r => r.request().method() === method && pattern.test(new URL(r.url()).pathname), { timeout: 60000 });

(async () => {
    const floorId = psql(`select id from floors where project_id = '${projectId}' and name = '${floorName.replace(/'/g, "''")}';`);
    assert(/^[0-9a-f-]{36}$/.test(floorId), '階が見つかりません');
    const before = state();
    const browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
    });
    try {
        const { context, page } = await open(browser, 1366);
        const band = page.getByRole('region', { name: '部材になっていない符号' });
        await band.waitFor({ state: 'visible', timeout: 180000 });
        const api = await reviewData(page, floorId);
        const groups = {};
        for (const item of api.missing_symbols || []) (groups[item.reason] = groups[item.reason] || []).push(item);
        const decide = (groups.NOT_READ || []).concat(groups.NOT_IN_SCHEDULE || []), steel = groups.STEEL || [];
        const bySymbol = items => items.reduce((acc, item) => (acc[item.symbol] = (acc[item.symbol] || 0) + 1, acc), {});
        const decideBySymbol = bySymbol(decide);
        const single = Object.keys(decideBySymbol).find(symbol => decideBySymbol[symbol] === 1);
        const multi = Object.keys(decideBySymbol).find(symbol => decideBySymbol[symbol] > 1);
        const toAdd = Object.keys(decideBySymbol).find(symbol => decideBySymbol[symbol] === 1 && symbol !== single);
        report.api = { decide: decide.length, steel: steel.length, dismissed: (api.dismissed_symbols || []).length,
            checked: api.missing_summary && api.missing_summary.checked, decide_by_symbol: decideBySymbol, single, multi, to_add: toAdd };
        assert(single && multi && toAdd, 'この階には、1 か所だけの符号 2 つと、複数ある符号 1 つが要ります');

        // 1. 閉じた 1 行
        const closedText = (await band.textContent()).replace(/\s+/g, ' ');
        const closedFit = await inViewport(page, band);
        record('帯は閉じた 1 行で、数が読取確認の読み出しと同じ（1366×900）',
            closedText.includes(`決めるもの ${decide.length} か所`) && closedText.includes(`鉄骨 ${steel.length} か所`)
            && closedText.includes('対象外にしたもの 0 か所') && closedFit.ok && closedFit.box.height <= 44,
            { text: closedText.slice(0, 160), box: closedFit.box });
        await shot(page, 'unplaced-closed-1366.png');

        // 2. 開く
        await band.getByRole('button', { name: '部材になっていない符号を開く' }).click();
        await band.getByRole('tablist', { name: '部材になっていない符号の表示' }).waitFor({ state: 'visible', timeout: 30000 });
        let counts = await tabCounts(band);
        const pane = page.getByRole('region', { name: '部材の表' }).or(page.locator('section[aria-label="部材の表"]')).first();
        const paneBox = await pane.boundingBox(), bandBox = await band.boundingBox();
        const tableHead = page.locator('section[aria-label="部材の表"] thead').last();
        const headFit = await inViewport(page, tableHead);
        const rowNames = await band.getByRole('button', { name: /を足す$/ }).evaluateAll(buttons => buttons.map(b => b.getAttribute('aria-label')));
        record('開くと「決めるもの」に符号ごとの行が出て、数が合う',
            counts.decide === decide.length && counts.steel === steel.length && counts.dismissed === 0
            && Object.keys(decideBySymbol).every(symbol => rowNames.includes(`${symbol} を足す`)), { counts, rows: rowNames });
        record('開いた帯が右の欄の 4 割ほどで止まり、下の部材の表の見出しが画面の中に見える（1366×900）',
            !!paneBox && !!bandBox && bandBox.height <= paneBox.height * 0.45 && headFit.ok,
            { band_height: bandBox && Math.round(bandBox.height), pane_height: paneBox && Math.round(paneBox.height), table_head: headFit.box });
        const marks = await page.locator('svg[aria-label="部材の枠"] rect[data-label-mark]').count();
        record('原図の印の数が「決めるもの」の符号の数と同じ', marks === decide.length, { marks, decide: decide.length });
        await shot(page, 'unplaced-open-1366.png');

        // 3. 1 か所だけの符号を対象外にする
        await band.getByRole('button', { name: `${single} を対象外にする`, exact: true }).click();
        const reasonBox = band.getByRole('textbox', { name: `${single} を対象外にする理由` });
        await reasonBox.waitFor({ state: 'visible', timeout: 30000 });
        const defaultReason = await reasonBox.inputValue();
        const rangeChoices = await band.getByRole('combobox', { name: `${single} を対象外にする範囲` }).count();
        await shot(page, 'unplaced-dismiss-form-1366.png');
        let posted = waitWrite(page, 'POST', /\/reading-review\/dismissed$/);
        await band.getByRole('button', { name: 'この 1 か所を対象外にする', exact: true }).click();
        const first = await posted;
        const firstBody = first.request().postDataJSON();
        await band.getByRole('tab', { name: new RegExp(`^決めるもの ${decide.length - 1} か所`) }).waitFor({ state: 'visible', timeout: 60000 });
        counts = await tabCounts(band);
        record('1 か所だけの符号を理由つきで対象外にすると、決めるものが 1 減る（理由の欄には既定の文が入っている）',
            first.status() === 200 && defaultReason.trim().length > 0 && rangeChoices === 0 && firstBody.all_same_symbol === false
            && typeof firstBody.page_x === 'number' && counts.decide === decide.length - 1 && counts.dismissed === 1,
            { status: first.status(), default_reason: defaultReason, sent: { ...firstBody, page_x: '…', page_y: '…' }, counts });

        // 4. 複数ある符号をまとめて対象外にする
        await band.getByRole('button', { name: `${multi} を対象外にする`, exact: true }).click();
        const range = band.getByRole('combobox', { name: `${multi} を対象外にする範囲` });
        await range.waitFor({ state: 'visible', timeout: 30000 });
        const rangeDefault = await range.evaluate(select => select.options[select.selectedIndex].textContent);
        posted = waitWrite(page, 'POST', /\/reading-review\/dismissed$/);
        await band.getByRole('button', { name: `${decideBySymbol[multi]} か所とも対象外にする`, exact: true }).click();
        const second = await posted;
        const secondBody = second.request().postDataJSON();
        const afterBulk = decide.length - 1 - decideBySymbol[multi];
        await band.getByRole('tab', { name: new RegExp(`^決めるもの ${afterBulk} か所`) }).waitFor({ state: 'visible', timeout: 60000 });
        counts = await tabCounts(band);
        const midState = state();
        record('複数ある符号を「同じ符号すべて」で対象外にすると、その数だけ減る',
            second.status() === 200 && secondBody.all_same_symbol === true && /すべて/.test(rangeDefault)
            && counts.decide === afterBulk && counts.dismissed === 1 + decideBySymbol[multi],
            { status: second.status(), range_default: rangeDefault, sent: secondBody, counts });
        record('対象外にしても、要再計算の印と確認済みの数は変わらない（案件の設定に印が 2 つ残る）',
            midState === before.replace(/\|0$/, '|2'), { before: before.replace(/^[^|]+/, v => v ? '(印あり)' : ''), after_dismiss: midState.replace(/^[^|]+/, v => v ? '(印あり)' : '') });

        // 5. 対象外にしたもの → 戻す
        await band.getByRole('tab', { name: /^対象外にしたもの/ }).click();
        await band.getByRole('button', { name: new RegExp(`^${multi}.*を戻す$`) }).first().waitFor({ state: 'visible', timeout: 30000 });
        const dismissedText = (await band.getByRole('tabpanel').textContent()).replace(/\s+/g, ' ');
        const dismissedMarks = await page.locator('svg[aria-label="部材の枠"] rect[data-label-mark]').count();
        await shot(page, 'unplaced-dismissed-1366.png');
        for (const symbol of [multi, single]) {
            const restored = waitWrite(page, 'DELETE', /\/reading-review\/dismissed\/[0-9a-f]{32}$/);
            await band.getByRole('button', { name: new RegExp(`^${symbol}.*を戻す$`) }).first().click();
            const response = await restored;
            assert.equal(response.status(), 200);
            await page.waitForTimeout(800);
        }
        await band.getByRole('tab', { name: new RegExp(`^決めるもの ${decide.length} か所`) }).waitFor({ state: 'visible', timeout: 60000 });
        counts = await tabCounts(band);
        const restoredState = state();
        record('「対象外にしたもの」に理由が出て、戻すと元の数に戻り、案件の設定から印が消える',
            dismissedText.includes(defaultReason.trim()) && dismissedMarks === 1 + decideBySymbol[multi]
            && counts.decide === decide.length && counts.dismissed === 0 && restoredState === before,
            { dismissed_view: dismissedText.slice(0, 200), marks: dismissedMarks, counts, before, after_restore: restoredState });

        // 6. 鉄骨
        await band.getByRole('tab', { name: /^鉄骨/ }).click();
        await page.waitForTimeout(500);
        const steelText = (await band.getByRole('tabpanel').textContent()).replace(/\s+/g, ' ');
        const steelDismiss = await band.getByRole('button', { name: /を対象外にする$/ }).count();
        const steelAdd = await band.getByRole('button', { name: /を足す$/ }).count();
        const steelMarks = await page.locator('svg[aria-label="部材の枠"] rect[data-label-mark]').count();
        record('「鉄骨」の表示に説明があり、操作は「足す」だけ。原図の印は鉄骨の符号の数',
            steelText.includes('型枠の対象外') && steelDismiss === 0 && steelAdd === Object.keys(bySymbol(steel)).length && steelMarks === steel.length,
            { text: steelText.slice(0, 120), add_buttons: steelAdd, dismiss_buttons: steelDismiss, marks: steelMarks, steel: steel.length });
        await shot(page, 'unplaced-steel-1366.png');

        // 7. 足す
        await band.getByRole('tab', { name: /^決めるもの/ }).click();
        await band.getByRole('button', { name: `${toAdd} を足す`, exact: true }).click();
        const addGroup = band.getByRole('group', { name: `${toAdd} を部材として足す` });
        await addGroup.waitFor({ state: 'visible', timeout: 30000 });
        const typeSelect = addGroup.getByRole('combobox', { name: `${toAdd} の種類` });
        const typeValue = await typeSelect.inputValue();
        const wantType = decide.find(item => item.symbol === toAdd).type;
        // 区分の選択肢は、欄を開いた時に読み込む（少し後に入る）。入るまで待ってから見る
        const sideSelect = addGroup.getByRole('combobox', { name: `${toAdd} の側面の区分` });
        await sideSelect.locator('option', { hasText: '普通型枠' }).waitFor({ state: 'attached', timeout: 30000 }).catch(() => {});
        const sideOptions = await sideSelect.locator('option').allTextContents();
        // 欄は、開いた時に帯の中の見える所へ送られる（下の方の行でも見える）
        const addFit = await inViewport(page, addGroup);
        const bandNow = await band.boundingBox(), addBox = addFit.box;
        const addInsideBand = !!addBox && !!bandNow && addBox.y >= bandNow.y - 0.5 && addBox.y + addBox.height <= bandNow.y + bandNow.height + 0.5;
        record('「足す」の欄が、帯の中の見える所に出る', addFit.ok && addInsideBand, { form: addBox, band: bandNow });
        await shot(page, 'unplaced-add-form-1366.png');
        const countSql = `select count(*) from members where floor_id = '${floorId}' and name = '${toAdd}' and not coalesce(is_deleted, false);`;
        const membersBefore = Number(psql(countSql));
        const BULK = /\/api\/floors\/[0-9a-f-]{36}\/members\/bulk$/;
        const created = waitWrite(page, 'POST', BULK);
        await addGroup.getByRole('button', { name: '1 か所を足す', exact: true }).click();
        const createdResponse = await created;
        // 送る本文は並び（位置ごとに 1 件）。1 か所だけの符号なら長さ 1
        const createdBodies = createdResponse.request().postDataJSON();
        const createdBody = Array.isArray(createdBodies) && createdBodies.length === 1 ? createdBodies[0] : {};
        await band.getByRole('tab', { name: new RegExp(`^決めるもの ${decide.length - 1} か所`) }).waitFor({ state: 'visible', timeout: 120000 });
        const membersAfter = Number(psql(countSql));
        const newest = psql(`select type, coalesce(is_confirmed, false), side_class is null, bottom_class is null from members where floor_id = '${floorId}' and name = '${toAdd}' and not coalesce(is_deleted, false) and source_drawing_id is null;`);
        const staleAfterAdd = psql(`select calculation_stale_at is not null from projects where id = '${projectId}';`);
        record('「足す」は種類に候補が入っていて、足すと部材ができ、決めるものが 1 減る（数量の入力が増えるので要再計算の印が付く）',
            [200, 201].includes(createdResponse.status()) && typeValue === wantType && Array.isArray(createdBodies) && createdBodies.length === 1
            && createdBody.type === wantType
            && createdBody.name === toAdd && !('side_class' in createdBody) && membersAfter === membersBefore + 1
            && newest.split('\n').some(line => line === `${wantType}|f|t|t`) && staleAfterAdd === 't'
            && sideOptions.some(option => option.includes('指定なし')) && sideOptions.some(option => option.includes('フェローデッキ')),
            { status: createdResponse.status(), type_shown: typeValue, type_wanted: wantType, sent_count: Array.isArray(createdBodies) ? createdBodies.length : null, sent: { type: createdBody.type, name: createdBody.name, keys: Object.keys(createdBody).sort() }, members_before: membersBefore, members_after: membersAfter, added_rows: newest, stale_after_add: staleAfterAdd, side_options: sideOptions });

        // 7b. 複数ある符号を足す: その符号の位置すべてを、1 回の通信で送る（位置ごとに分けて送らない）
        const multiCount = decideBySymbol[multi];
        const multiSql = `select count(*) from members where floor_id = '${floorId}' and name = '${multi}' and not coalesce(is_deleted, false);`;
        const multiBefore = Number(psql(multiSql));
        const bulkBefore = report.responses.filter(r => r.method === 'POST' && /\/members\/bulk$/.test(r.path)).length;
        await band.getByRole('button', { name: `${multi} を足す`, exact: true }).click();
        const multiGroup = band.getByRole('group', { name: `${multi} を部材として足す` });
        await multiGroup.waitFor({ state: 'visible', timeout: 30000 });
        const multiType = await multiGroup.getByRole('combobox', { name: `${multi} の種類` }).inputValue();
        const multiCreated = waitWrite(page, 'POST', BULK);
        await multiGroup.getByRole('button', { name: `${multiCount} か所とも足す`, exact: true }).click();
        const multiResponse = await multiCreated;
        const multiBodies = multiResponse.request().postDataJSON();
        const multiReturned = await multiResponse.json().catch(() => null);
        await band.getByRole('tab', { name: new RegExp(`^決めるもの ${decide.length - 1 - multiCount} か所`) }).waitFor({ state: 'visible', timeout: 120000 });
        const multiAfter = Number(psql(multiSql));
        const bulkAfter = report.responses.filter(r => r.method === 'POST' && /\/members\/bulk$/.test(r.path)).length;
        const places = Array.isArray(multiBodies) ? new Set(multiBodies.map(body => `${body.pos_x}|${body.pos_y}`)).size : 0;
        const multiGone = await band.getByRole('button', { name: `${multi} を足す`, exact: true }).count();
        record('複数ある符号を足すと、位置すべてを 1 回の通信で送り、その数だけ部材ができて、行が一覧から無くなる',
            [200, 201].includes(multiResponse.status()) && Array.isArray(multiBodies) && multiBodies.length === multiCount
            && multiBodies.every(body => body.name === multi && body.type === multiType) && places === multiCount
            && Array.isArray(multiReturned) && multiReturned.length === multiCount
            && multiAfter === multiBefore + multiCount && bulkAfter === bulkBefore + 1 && multiGone === 0,
            { status: multiResponse.status(), symbol: multi, positions: multiCount, sent_count: Array.isArray(multiBodies) ? multiBodies.length : null,
                distinct_places: places, returned: Array.isArray(multiReturned) ? multiReturned.length : null, type: multiType,
                members_before: multiBefore, members_after: multiAfter, bulk_requests: bulkAfter - bulkBefore, row_left: multiGone });
        await shot(page, 'unplaced-after-add-1366.png');
        await context.close();

        // 1920×900
        const wide = await open(browser, 1920);
        const wideBand = wide.page.getByRole('region', { name: '部材になっていない符号' });
        await wideBand.waitFor({ state: 'visible', timeout: 180000 });
        const wideClosed = await inViewport(wide.page, wideBand);
        await shot(wide.page, 'unplaced-closed-1920.png');
        await wideBand.getByRole('button', { name: '部材になっていない符号を開く' }).click();
        await wideBand.getByRole('tablist', { name: '部材になっていない符号の表示' }).waitFor({ state: 'visible', timeout: 30000 });
        const wideOpen = await inViewport(wide.page, wideBand);
        const wideHead = await inViewport(wide.page, wide.page.locator('section[aria-label="部材の表"] thead').last());
        const wideScroll = await wide.page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
        record('1920×900 でも、閉じた帯は 1 行・開いた帯と部材の表の見出しが画面の中に見え、横のはみ出しが無い',
            wideClosed.ok && wideClosed.box.height <= 44 && wideOpen.ok && wideHead.ok && wideScroll.scrollWidth <= wideScroll.innerWidth,
            { closed: wideClosed.box, open: wideOpen.box, table_head: wideHead.box, scroll: wideScroll });
        await shot(wide.page, 'unplaced-open-1920.png');
        await wide.context.close();
    } finally {
        await browser.close();
    }
    report.finished_at = new Date().toISOString();
    report.passed = report.checks.every(c => c.passed !== false) && !report.page_errors.length && !report.unexpected_writes.length
        && report.responses.every(r => r.status < 400);
    fs.writeFileSync(outPath, JSON.stringify(report, null, 1) + '\n');
    console.log(JSON.stringify({ passed: report.passed, checks: report.checks.map(c => [c.name, c.passed]),
        responses: report.responses, page_errors: report.page_errors, unexpected_writes: report.unexpected_writes,
        console_errors: report.console_errors.length }, null, 1));
    process.exit(report.passed ? 0 : 1);
})().catch(error => {
    report.error = String(error && error.stack || error).slice(0, 1500);
    try { fs.writeFileSync(outPath, JSON.stringify(report, null, 1) + '\n'); } catch (_) { /* 書けなくても終わる */ }
    console.error(error); process.exit(2);
});
