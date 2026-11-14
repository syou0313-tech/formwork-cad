/* 合成案件で実HTTP→Redis→処理担当の途中失敗→画面・Excel/PDF→再計算成功を確認する。
 * prepare_notice_ui.py の隔離環境専用。原図・外部AI・公開中のサービスは使わない。
 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');
const { execFileSync } = require('node:child_process');
const assert = require('node:assert/strict');
const req = createRequire('/tmp/formwork-cad-avnotice-frontend/package.json');
const { chromium } = req('@playwright/test');
const privateDir = '/home/syou/backups/formwork-cad/after-v19-notice';
const state = JSON.parse(fs.readFileSync(path.join(privateDir, 'stack/state.json')));
const cred = JSON.parse(fs.readFileSync(path.join(privateDir, 'stack/credentials.json')));
const api = 'http://127.0.0.1:8838', ui = 'http://127.0.0.1:3844';
assert.equal(state.base, api);
assert.match(state.names.db, /^fwqo-stack-/);
const out = path.join(privateDir, process.argv[2] || 'ui-dev');
fs.mkdirSync(out, { recursive: true, mode: 0o700 });
const result = { started_at: new Date().toISOString(), checks: [], page_errors: [], unexpected_writes: [], dev_diagnostics: [], screenshots: [] };
const record = (name, value, detail = null) => {
    result.checks.push({ name, passed: !!value, detail });
    assert(value, name);
};
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
let headers;
async function call(method, suffix, body) {
    const response = await fetch(api + suffix, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    assert(response.ok, `${method} ${suffix}: ${response.status} ${(await response.clone().text()).slice(0, 400)}`);
    return response.json();
}
async function waitTask(id) {
    for (let i = 0; i < 180; i++) {
        const row = await call('GET', `/api/spatial-calc/tasks/${id}`);
        if (['COMPLETED', 'FAILED'].includes(row.status)) return row;
        await sleep(1000);
    }
    throw new Error('積算が3分以内に終わらない');
}
async function clickRecalc(page) {
    const accepted = page.waitForResponse(r => r.url().endsWith('/calculation/recalc') && r.request().method() === 'POST');
    await page.getByRole('button', { name: /^厳密積算を(再)?実行$/ }).first().click();
    const response = await accepted;
    assert.equal(response.status(), 202);
    return waitTask((await response.json()).task_id);
}
function values(id) {
    assert.match(id, /^[a-f0-9-]{36}$/);
    const text = execFileSync('docker', ['exec', state.names.db, 'psql', '-U', 'postgres', '-d', 'formwork_qo', '-Atc',
        `select formwork_area,formwork_area_sfcgal,concrete_volume from members where id='${id}'`], { encoding: 'utf8' });
    return text.trim().split('|').map(Number);
}
const setFailure = (project, fail) => fs.writeFileSync(path.join(privateDir, 'probe-state/failure.json'), JSON.stringify({ project, fail }));
function workbookText(file) {
    const files = execFileSync('unzip', ['-Z1', file], { encoding: 'utf8' }).split('\n')
        .filter(f => /^xl\/(worksheets\/sheet\d+|sharedStrings)\.xml$/.test(f));
    return files.map(f => execFileSync('unzip', ['-p', file, f], { encoding: 'utf8' })).join('\n')
        .replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(Number(n)));
}
async function screenshot(page, name) {
    await page.screenshot({ path: path.join(out, name) });
    result.screenshots.push(name);
}

async function main() {
    const response = await fetch(api + '/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: cred.email, password: cred.password }) });
    assert.equal(response.status, 200);
    const cookie = response.headers.getSetCookie().map(value => value.split(';')[0]).join('; ');
    const token = (await response.json()).access_token;
    headers = { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}), Cookie: cookie };
    const project = await call('POST', '/api/projects', { name: '途中失敗の説明確認（合成）', settings: { lowest_column_bottom: 'floor' } });
    const pid = project.id, floor = project.floors.find(f => f.name === '1F');
    const member = await call('POST', `/api/floors/${floor.id}/members`, {
        type: 'COL', name: '合成柱1', width: .6, depth: .6, height: 3, pos_x: 0, pos_y: 0, pos_z: 1.5 });
    const first = await waitTask((await call('POST', `/api/projects/${pid}/calculation/recalc`)).task_id);
    record('初回の計算がHTTPから処理担当を通って完了', first.status === 'COMPLETED', first.result?.status);
    const before = values(member.id);
    await call('PATCH', `/api/members/${member.id}`, { changes: { height: 4 }, expected: { height: 3 } });
    setFailure(pid, true);
    const browser = await chromium.launch({ executablePath: '/home/syou/.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell' });
    try {
        const context = await browser.newContext({ viewport: { width: 1366, height: 900 }, locale: 'ja-JP', timezoneId: 'Asia/Tokyo', serviceWorkers: 'block' });
        await context.route('**/*', route => {
            const request = route.request(), url = new URL(request.url());
            if (url.origin !== ui) return route.abort();
            if ((process.argv[2] || 'ui-dev').startsWith('ui-dev') && url.pathname === '/__nextjs_original-stack-frames') {
                result.dev_diagnostics.push(url.pathname);
                return route.continue();
            }
            if (!['GET', 'HEAD'].includes(request.method()) && !/^\/api\/auth\/(login|refresh)$/.test(url.pathname)
                && !url.pathname.endsWith('/calculation/recalc')) {
                result.unexpected_writes.push({ method: request.method(), path: url.pathname });
                return route.abort();
            }
            return route.continue();
        });
        const page = await context.newPage();
        page.on('pageerror', e => result.page_errors.push(e.message));
        page.on('dialog', d => d.accept());
        await page.goto(`${ui}/login?redirect=${encodeURIComponent(`/projects/${pid}`)}`, { waitUntil: 'domcontentloaded' });
        await page.waitForFunction(() => Object.keys(document.querySelector('#email') || {})
            .some(key => key.startsWith('__reactProps')), { timeout: 60000 });
        await page.locator('#email').fill(cred.email);
        await page.locator('#password').fill(cred.password);
        await page.getByRole('button', { name: 'ログイン', exact: true }).click();
        await page.waitForURL(`${ui}/projects/${pid}`, { timeout: 120000 });
        await page.waitForSelector('.spreadsheet-body', { timeout: 120000 });
        const failed = await clickRecalc(page);
        record('形の計算後の実際の失敗が完了・注意になる', failed.status === 'COMPLETED' && failed.result?.status === 'warning', failed.result?.message);
        const mixed = values(member.id);
        record('新しい形の面積と以前の体積が実際に保存されている', mixed[1] !== before[1] && mixed[2] === before[2], { before, mixed });
        for (const width of [1366, 1920]) {
            await page.setViewportSize({ width, height: 900 });
            await page.reload({ waitUntil: 'domcontentloaded' });
            await page.waitForSelector('.spreadsheet-body', { timeout: 120000 });
            const badge = page.getByTestId('recalc-badge').first();
            await badge.waitFor({ timeout: 30000 });
            const title = await badge.getAttribute('title');
            record(`${width}: 要再計算の説明が途中更新を伝える`, title.includes('途中まで更新された値が含まれる場合') && !title.includes('変更前の数量'), title);
            record(`${width}: 面積列の見出しは要再計算`, await page.getByText('要再計算', { exact: true }).count() > 0);
            await screenshot(page, `notice-failed-${width}.png`);
        }
        for (const kind of ['internal-breakdown', 'excel', 'pdf']) {
            const downloaded = await context.request.get(`${ui}/api/projects/${pid}/export/${kind}`);
            assert.equal(downloaded.status(), 200);
            const file = path.join(out, `${kind}.${kind === 'pdf' ? 'pdf' : 'xlsx'}`);
            fs.writeFileSync(file, await downloaded.body());
            const printed = kind === 'pdf' ? execFileSync('pdftotext', ['-layout', file, '-'], { encoding: 'utf8' }) : workbookText(file);
            const compact = printed.replace(/\s/g, '');
            record(`${kind}: 実失敗後の帳票は未確定・再計算待ち・途中更新の可能性`,
                compact.includes('未確定') && compact.includes('再計算待ち') && compact.includes('更新途中の数量を含む場合があります')
                && !compact.includes('変更前の保存値') && !compact.includes('数量は前回の積算の値'));
        }
        await page.goto(`${ui}/projects`, { waitUntil: 'domcontentloaded' });
        const card = page.locator(`a[href="/projects/${pid}"]`);
        await card.waitFor({ timeout: 60000 });
        const listBadge = card.getByText('⚠ 再計算が必要です', { exact: true });
        record('案件一覧も途中更新を説明する', (await listBadge.getAttribute('title')).includes('途中まで更新された値'));
        await page.goto(`${ui}/projects/${pid}`, { waitUntil: 'domcontentloaded' });
        await page.waitForSelector('.spreadsheet-body', { timeout: 60000 });
        setFailure(pid, false);
        const success = await clickRecalc(page);
        record('失敗注入を解除して画面から再計算すると完了する', success.status === 'COMPLETED' && success.result?.status === 'success');
        for (const width of [1366, 1920]) {
            await page.setViewportSize({ width, height: 900 });
            await page.reload({ waitUntil: 'domcontentloaded' });
            await page.waitForSelector('.spreadsheet-body', { timeout: 60000 });
            record(`${width}: 成功後は要再計算の印が消える`, await page.getByTestId('recalc-badge').count() === 0);
            await screenshot(page, `notice-success-${width}.png`);
        }
        const after = values(member.id);
        record('再計算後は面積と体積の両方が新しい値', after[1] === mixed[1] && after[2] !== before[2], after);
        for (const width of [1366, 1920]) {
            await page.setViewportSize({ width, height: 900 });
            await page.goto(`${ui}/admin`, { waitUntil: 'domcontentloaded' });
            await page.getByText(/管理|アクセス権限/).first().waitFor({ timeout: 60000 });
            await screenshot(page, `notice-admin-${width}.png`);
        }
        await context.close();
    } finally {
        setFailure(pid, false);
        await browser.close();
    }
    record('ページの実行エラー0', result.page_errors.length === 0, result.page_errors);
    record('意図しない書込要求0', result.unexpected_writes.length === 0, result.unexpected_writes);
}
main().then(() => { result.passed = true; }).catch(error => { result.passed = false; result.error = String(error.stack); process.exitCode = 1; })
    .finally(() => { result.finished_at = new Date().toISOString(); fs.writeFileSync(path.join(out, 'result.json'), JSON.stringify(result, null, 2));
        console.log(JSON.stringify({ passed: result.passed, checks: result.checks.length, error: result.error })); });
