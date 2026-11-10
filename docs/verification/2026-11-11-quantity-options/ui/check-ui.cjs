/* 積算の設定・底盤の提案の実画面確認（2026-11-11）。1 回の実行で 1 つの幅を確かめる。
 *
 *   FWQO_STATE_DIR=<isolated_stack の状態> FWQO_UI_SOURCE=<イメージの元ソースの frontend/> FWQO_UI_COMMIT=<commit> \
 *     node check-ui.cjs <fixture.json> <画面の URL> <1366|1920> <結果 JSON>
 *
 * 画面は反映候補のイメージ（formwork-cad-frontend:quantity-options-<commit>）のコンテナ、API・処理担当・DB は
 * isolated_stack.py の隔離環境（同じ commit）。合成データは ui_data.py が HTTP API で作る（顧客のデータは使わない）。
 * 許可する書込（その操作の間だけ。方法・パス・本文を照合する）:
 *   POST  /api/auth/login                          ログイン（本文は記録しない）
 *   PUT   /api/projects/{P}                        {"settings":{"same_type_order":"ns_first"}}・{"settings":{"same_type_order":null}}
 *   PUT   /api/projects/{R}                        {"settings":{"structure_type":"wall"}}・{"settings":{"structure_type":null}}
 *   PATCH /api/floors/{1F}/members/bulk-update     {"member_ids":[FS1],"updates":{"bottom_face_policy":"exclude"}}
 *   PATCH /api/floors/{1F-B}/members/bulk-update   {"member_ids":[S1B],"updates":{"bottom_face_policy":"include"}}
 *   PATCH /api/members/{FS1}・/api/members/{S1B}   changes が {"bottom_face_policy":null} だけ（プロパティ欄）
 * それ以外の非 GET 要求は止め（abort）、失敗として数える。外への要求は止める（Google Fonts の CSS は空で返す）。
 * ログインは isolated_stack.py の合成アカウント。パスワード・トークン・Cookie の値は書き出さない。
 * 終了値: すべての確認が成功・page error 0・意図しない書込 0・元ソースが commit と一致なら 0、ほかは 1。
 */
'use strict';
const fs = require('fs'), path = require('path'), os = require('os'), Module = require('module'), crypto = require('crypto');
const { execFileSync } = require('child_process');
const assert = require('node:assert/strict');

const root = path.resolve(__dirname, '../../../..'), front = path.join(root, 'frontend');
const req = Module.createRequire(path.join(front, 'package.json'));
const { chromium, expect: baseExpect } = req('@playwright/test');
// 同じ機械でサーバーの全体試験が並行して動くため、待ちを長めにする（既定 5 秒 → 30 秒）
const expect = baseExpect.configure({ timeout: 30000 });

const [fixturePath, baseUrl, widthArg, outPath] = process.argv.slice(2);
const width = Number(widthArg);
assert([1366, 1920].includes(width), '幅は 1366 か 1920');
const base = new URL(baseUrl);
assert(/^(127\.0\.0\.1|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|192\.168\.\d+\.\d+)$/.test(base.hostname),
    '画面の URL は手元・コンテナの内部アドレスだけ');
assert(!['3800', '8800', '4041'].includes(base.port), '公開中の環境には送らない');
const origin = base.origin;
const fixture = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
const cred = JSON.parse(fs.readFileSync(path.join(process.env.FWQO_STATE_DIR, 'credentials.json'), 'utf8'));
const outDir = path.dirname(path.resolve(outPath));
const P = fixture.main.id, Q = fixture.approved.id, R = fixture.no_column.id;
const M = fixture.main.members, FLOOR = fixture.main.floors;
const NAMES = new Map([[P, '{P}'], [Q, '{Q}'], [R, '{R}'],
    ...Object.entries(M).map(([name, id]) => [id, `{${name}}`]),
    ...Object.entries(FLOOR).map(([name, id]) => [id, `{${name}}`])]);
const label = text => text.replace(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/g, id => NAMES.get(id) ?? '{id}');

const targets = ['app/projects/[id]/page.tsx', 'app/projects/[id]/review/page.tsx',
    'features/calculation-settings/calculationSettings.ts', 'features/calculation-settings/CalculationSettingsDialog.tsx',
    'features/readiness/ReadinessChips.tsx', 'features/readiness/ReadinessItemDetails.tsx',
    'features/readiness/NextActionGuide.tsx', 'features/readiness/useBaseSlabActions.ts',
    'components/properties/ClassificationSection.tsx', 'features/reading-review/ReadingReview.tsx',
    'store/useProjectStore.ts', 'services/api.ts', 'constants/calculation.ts'];
// 画面イメージを作った元ソース（git archive で取り出した frontend/）と、その commit。
// worktree には作業中の変更が入ることがあるので、指紋は元ソースと commit の中身で取る
const sourceFront = path.resolve(process.env.FWQO_UI_SOURCE || front);
const sourceCommit = process.env.FWQO_UI_COMMIT || fixture.stack?.commit;
assert(sourceCommit, '元ソースの commit が要る');
const sha = data => crypto.createHash('sha256').update(data).digest('hex');
const git = args => execFileSync('git', ['-C', root, ...args], { encoding: 'utf8' }).trim();
const sourceHashes = () => Object.fromEntries(targets.map(name => [name, sha(fs.readFileSync(path.join(sourceFront, 'src', name)))]));
const committedHashes = () => Object.fromEntries(targets.map(name => [name,
    sha(execFileSync('git', ['-C', root, 'show', `${sourceCommit}:frontend/src/${name}`]))]));

// 帳票の文言（backend の QUANTITY_OPTION_TITLES・_LABELS）。画面と同じであることを確かめる 3 つ
const REPORT_PHRASES = ['柱を通す（基礎梁は柱の面から面まで）', '基礎梁を通す（柱を基礎梁で切る）', '別の階に登録した部材との重なり・接続'];
const constantsText = git(['show', `${sourceCommit}:backend/src/services/calculation_constants.py`]);
const EXPECTED_SECTIONS = [
    { title: '構造の種類', reference: '（基準 第4編第1章第2節・通則(2)2)）',
        choices: ['ラーメン構造（柱・梁で支える）', '壁式構造（壁で支える）'] },
    { title: '同じ種類の部材が交わる所', reference: '（基準 第4編第2章第2節 4)）',
        choices: ['東西方向の部材を先に計る', '南北方向の部材を先に計る'] },
    { title: '基礎梁と柱の取り合い', reference: '（第4編第1章第2節）',
        choices: ['柱を通す（基礎梁は柱の面から面まで）', '基礎梁を通す（柱を基礎梁で切る）'] },
    { title: '別の階に登録した部材との重なり・接続', reference: '（基準に階で区切る定めはありません）',
        choices: ['判定する', '判定しない（階ごとに独立）'] },
];
const STALE_TEXT = '数字が古くなっています';  // TERMS.stale（要再計算の印の文言）
const BASE = '底盤として扱う（底面型枠を計上しない）';   // BASE_SLAB_ACTION_LABEL
const SLAB = '床板として扱う（底面型枠を計上する）';     // SLAB_ACTION_LABEL
const SLAB_OPTIONS = ['自動（床板として計上）', '計上する（床板として確認済み）', '計上しない（底盤など地面に打つもの）'];
const COLUMN_HINT = '「積算の設定」で壁式構造を選んでください';

const report = {
    width, started_at: new Date().toISOString(), url_kind: base.hostname === '127.0.0.1' ? 'loopback' : 'container-ip',
    image_source: { commit: git(['rev-parse', sourceCommit]), frontend_tree: git(['rev-parse', `${sourceCommit}:frontend`]),
        dir: sourceFront === front ? 'worktree' : 'clean-export' },
    worktree: { head: git(['rev-parse', 'HEAD']),
        uncommitted_frontend: git(['status', '--porcelain', '--', 'frontend']).split('\n').filter(Boolean) },
    source_hashes: sourceHashes(), project_ids: { main: '{P}', approved: fixture.approved_ok ? '{Q}' : null, no_column: '{R}' },
    checks: [], page_errors: [], console_errors: [], non_get_requests: [], unexpected_writes: [], unused_allowed_writes: [],
    external_blocked: [], intercepted_font_styles: 0, api_failures: [], api_response_count: 0, verification_reads: [],
    measurements: { overflow: [] }, screenshots: [], customer_data_used: false,
};

let browser, context, page, currentStep = 'start', pending = [];
function allow(name, method, pathname, check, redact = false) {
    const spec = { name, method, pathname, check, redact, used: false };
    pending.push(spec);
    return spec;
}
const jsonEq = expected => text => { try { assert.deepEqual(JSON.parse(text), expected); return true; } catch { return false; } };
const changesEq = expected => text => { try { assert.deepEqual(JSON.parse(text).changes, expected); return true; } catch { return false; } };
function bodySummary(text) {
    if (!text) return null;
    try {
        return label(JSON.stringify(JSON.parse(text), (k, v) => /password|token|secret|cookie/i.test(k) ? '(記録しない)' : v)).slice(0, 600);
    } catch { return `(JSON でない本文 ${text.length} 文字)`; }
}

async function step(name, fn) {
    currentStep = name;
    const started = Date.now();
    try {
        const detail = await fn();
        report.checks.push({ width, name, passed: true, ms: Date.now() - started, detail: detail ?? null });
    } catch (error) {
        report.checks.push({ width, name, passed: false, ms: Date.now() - started, error: label(String(error?.message ?? error)).slice(0, 1500) });
        try { await shot(`fail-${report.checks.length}`); } catch { /* 写真が撮れなくても続ける */ }
    } finally {
        for (const spec of pending) if (!spec.used) report.unused_allowed_writes.push({ step: name, write: spec.name });
        pending = [];
    }
}
async function shot(name) {
    const file = `${name}-${width}.png`;
    await page.screenshot({ path: path.join(outDir, file) });
    report.screenshots.push(file);
    return file;
}
async function overflow(scene) {
    const m = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
    m.ok = m.scrollWidth <= m.innerWidth;
    report.measurements.overflow.push({ scene, ...m });
    if (width === 1366) assert(m.ok, `横のはみ出し（${scene}）: ${m.scrollWidth} > ${m.innerWidth}`);
    return m;
}
/** 文字の入った末端の要素のうち、自分の箱から横にはみ出しているもの（切れ・重なりの手がかり） */
async function clippedTexts(locator) {
    return locator.evaluate(rootEl => {
        const out = [];
        for (const el of rootEl.querySelectorAll('*')) {
            if (el.childElementCount || !el.textContent.trim() || !el.clientWidth) continue;
            if (el.scrollWidth > el.clientWidth + 1) out.push({ text: el.textContent.trim().slice(0, 60), scrollWidth: el.scrollWidth, clientWidth: el.clientWidth });
        }
        return out;
    });
}
async function apiRead(pathname) {
    const response = await context.request.get(origin + pathname);
    report.verification_reads.push({ step: currentStep, path: label(pathname), status: response.status() });
    assert.equal(response.status(), 200, `${label(pathname)} が ${response.status()}`);
    return response.json();
}
async function memberPolicy(name) {
    const project = await apiRead(`/api/projects/${P}`);
    const member = project.floors.flatMap(floor => floor.members).find(m => m.name === name);
    return member?.bottom_face_policy ?? null;
}
const waitWrite = (method, pathname) => page.waitForResponse(r => r.request().method() === method && new URL(r.url()).pathname === pathname, { timeout: 90000 });

async function dialogContents(dialog) {
    return dialog.evaluate(el => Array.from(el.querySelectorAll('section')).map(section => ({
        title: section.querySelector('h3')?.textContent.trim(),
        explanation: section.querySelector('p')?.textContent.trim(),
        tags: Array.from(section.querySelectorAll('h3 ~ span')).map(s => s.textContent.trim()),
        choices: Array.from(section.querySelectorAll('label')).map(item => ({
            label: item.querySelector('span.min-w-0')?.textContent.trim(),
            default_mark: Array.from(item.querySelectorAll('span')).some(s => s.textContent.trim() === '既定（基準どおり）'),
            checked: item.querySelector('input').checked, disabled: item.querySelector('input').disabled,
        })),
    })));
}

(async () => {
    browser = await chromium.launch({
        executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'),
        headless: true, args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
    });
    context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block', locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
    await context.route('**/*', route => {
        const request = route.request(), target = new URL(request.url()), method = request.method();
        if (target.hostname === 'fonts.googleapis.com' && target.pathname === '/css2' && method === 'GET') {
            report.intercepted_font_styles += 1;
            return route.fulfill({ status: 200, contentType: 'text/css', body: '' });
        }
        if (target.origin !== origin) {
            report.external_blocked.push({ step: currentStep, method, host: target.hostname, path: target.pathname });
            return route.abort();
        }
        if (method === 'GET') return route.continue();
        const body = request.postData() ?? '';
        const spec = pending.find(s => !s.used && s.method === method && s.pathname === target.pathname && s.check(body));
        const entry = { step: currentStep, method, path: label(target.pathname) };
        if (spec) {
            spec.used = true;
            report.non_get_requests.push({ ...entry, allowed: spec.name, body: spec.redact ? '(ログインの本文は記録しない)' : bodySummary(body) });
            return route.continue();
        }
        const unexpected = { ...entry, allowed: false, body: target.pathname.startsWith('/api/auth') ? '(認証の本文は記録しない)' : bodySummary(body) };
        report.non_get_requests.push(unexpected);
        report.unexpected_writes.push(unexpected);
        return route.abort();
    });
    page = await context.newPage();
    page.setDefaultTimeout(60000);
    page.setDefaultNavigationTimeout(120000);
    page.on('pageerror', error => report.page_errors.push({ step: currentStep, message: String(error.message).slice(0, 500) }));
    page.on('console', message => { if (message.type() === 'error') report.console_errors.push({ step: currentStep, text: label(message.text()).slice(0, 300) }); });
    page.on('response', response => {
        const target = new URL(response.url());
        if (target.origin !== origin || !target.pathname.startsWith('/api/')) return;
        report.api_response_count += 1;
        if (response.status() >= 400) {
            report.api_failures.push({ step: currentStep, method: response.request().method(), path: label(target.pathname), status: response.status() });
        }
    });

    const chip = page.getByTitle('積算準備の状態（クリックで詳細）');
    const popoverTitle = page.getByText('積算準備チェック', { exact: true });
    const popover = popoverTitle.locator('xpath=../..');
    const settingsItem = page.locator('[data-readiness-key="calculation_settings"]');
    const slabItem = page.locator('[data-readiness-key="base_slab_candidates"]');
    const floorsItem = page.locator('[data-readiness-key="floors_share_elevation"]');
    const columnsItem = page.locator('[data-readiness-key="columns"]');
    const dialog = page.getByTestId('calculation-settings-dialog');
    const badge = page.getByTestId('recalc-badge');
    const section = title => dialog.getByRole('region', { name: title, exact: true });
    const chipButton = (floor, name, action) => slabItem.getByRole('button', { name: `${floor} の ${name} を${action}`, exact: true });
    const openChip = async () => {
        if (!(await popoverTitle.isVisible())) await chip.click();
        await expect(popoverTitle).toBeVisible();
    };
    const closeChip = async () => {
        await page.keyboard.press('Escape');
        await expect(popoverTitle).toBeHidden();
    };
    const openFromMenu = async () => {
        await page.locator('summary[aria-label="その他の操作"]').click();
        await page.getByRole('button', { name: /積算の設定を変える/ }).click();
        await expect(dialog).toBeVisible();
        const menuOpen = await page.locator('details:has(> summary[aria-label="その他の操作"])').evaluate(d => d.open);
        assert.equal(menuOpen, false, '「その他」のメニューが開いたまま');
    };
    const selectRow = async (name) => {
        // 表の行の選択は足されていく（selectMember）ので、先に外してから選ぶ（プロパティ欄に出す部材を 1 つにする）
        const clear = page.getByRole('button', { name: '選択を全て解除', exact: true });
        if (await clear.count()) await clear.click();
        await expect(page.getByRole('button', { name: '全て選択', exact: true })).toBeVisible();
        const row = page.locator('[data-ss-row]').filter({ has: page.getByText(name, { exact: true }) });
        await expect(row).toHaveCount(1, { timeout: 15000 });
        await row.locator('[data-ss-cell]').nth(1).click();  // 「コード」の欄（編集しない欄）
        const panel = page.getByRole('complementary', { name: `${name} のプロパティ` });
        await expect(panel).toBeVisible();
        return panel;
    };
    const switchFloor = async (name) => {
        await page.getByRole('button', { name: `${name}に切替`, exact: true }).click();
        await expect(page.getByRole('button', { name: `${name}に切替`, exact: true })).toHaveAttribute('aria-current', 'page');
    };
    const slabSelectState = async (memberId) => {
        const select = page.locator(`#classification-slab-bottom-${memberId}`);
        await select.scrollIntoViewIfNeeded();
        return select.evaluate(s => ({ value: s.value, text: s.options[s.selectedIndex].textContent,
            options: Array.from(s.options).map(o => o.textContent) }));
    };

    await step('合成の所有者でログインして CAD 画面を開く', async () => {
        allow('ログイン', 'POST', '/api/auth/login', () => true, true);
        await page.goto(`${origin}/login?redirect=${encodeURIComponent('/projects/' + P)}`, { waitUntil: 'domcontentloaded' });
        await page.locator('#email').fill(cred.email);
        await page.locator('#password').fill(cred.password);
        await Promise.all([waitWrite('POST', '/api/auth/login'), page.getByRole('button', { name: 'ログイン', exact: true }).click()]);
        await page.waitForURL(`${origin}/projects/${P}`, { timeout: 60000 });
        await expect(page.getByText(fixture.main.name, { exact: true }).first()).toBeVisible({ timeout: 60000 });
        await expect(chip).toBeVisible({ timeout: 30000 });
        assert(pending.every(s => s.used), 'ログインの要求が出ていない');
        return { url: label(page.url().replace(origin, '')) };
    });

    await step('積算準備のチップに 積算の設定・底盤の可能性（床板 2 件・土間と壁だけの床板は出ない）・高さが同じ階 が出る', async () => {
        await expect(badge).toHaveCount(0);  // 確認の前に積算し直している（reset）
        const chipText = (await chip.innerText()).replace(/\s+/g, ' ').trim();
        await shot('cad-initial');
        const cadOverflow = await overflow('CAD 画面（初め）');
        await openChip();
        await expect(settingsItem).toContainText('積算の設定');
        const lines = ['構造の種類：ラーメン構造', '同じ種類の部材が交わる所：東西方向が先', '基礎梁と柱の取り合い：柱を通す',
            '別の階に登録した部材との重なり・接続：判定する'];
        for (const line of lines) await expect(settingsItem.getByText(line, { exact: true })).toBeVisible();
        await expect(settingsItem.getByRole('button', { name: '積算の設定を開く', exact: true })).toBeVisible();
        await expect(slabItem).toContainText('底盤の可能性がある床板');
        await expect(slabItem.locator('li')).toHaveCount(2);
        for (const reason of ['案件の床板で最も低く、高さ 0m（1 階の床の高さ）以下にあります（下端 -0.300m）', '名前に「FS」を含みます',
            '上に壁が立っています（W1）', '取込で地盤上の床と判定されています']) await expect(slabItem.getByText(reason, { exact: true })).toBeVisible();
        for (const [floor, name] of [['1F', 'FS1'], ['1F-B', 'S1B']]) {
            await expect(chipButton(floor, name, BASE)).toBeEnabled();
            await expect(chipButton(floor, name, SLAB)).toBeEnabled();
        }
        await expect(slabItem.getByRole('button', { name: `2 件とも${BASE}`, exact: true })).toBeEnabled();
        await expect(slabItem.getByRole('button', { name: `2 件とも${SLAB}`, exact: true })).toBeEnabled();
        const listed = await slabItem.locator('li').evaluateAll(items => items.map(li => li.innerText.replace(/\s+/g, ' ').trim()));
        assert(!listed.some(text => /DS1|S2\b|W2/.test(text)), `土間・壁が立つだけの床板が候補にある: ${listed.join(' / ')}`);
        await expect(floorsItem).toContainText('高さが同じ階があります');
        await expect(floorsItem.getByText('高さ 0 m：1F・1F-B', { exact: true })).toBeVisible();
        await expect(columnsItem).toHaveCount(0);  // 柱がある案件には出ない
        const items = await page.locator('[data-readiness-key]').evaluateAll(els => els.map(el => ({
            key: el.getAttribute('data-readiness-key'), text: el.innerText.replace(/\s+/g, ' ').trim().slice(0, 400) })));
        await shot('chips');
        const popoverBox = await popover.boundingBox();
        await overflow('積算準備の詳細');
        const clipped = await clippedTexts(popover);
        await closeChip();
        return { chip_text: chipText, items, candidates: listed, popover_box: popoverBox, clipped_texts: clipped, cad_overflow: cadOverflow };
    });

    await step('ヘッダーの「その他」から積算の設定を開く', async () => {
        await openFromMenu();
        await expect(dialog.getByRole('heading', { name: '積算の設定', exact: true })).toBeVisible();
        await expect(dialog.getByRole('status')).toHaveText('すべて既定（基準どおり）です', { timeout: 15000 });
    });

    await step('4 つの設定・既定（基準どおり）の印・基準の箇所・帳票と同じ文言', async () => {
        const contents = await dialogContents(dialog);
        assert.equal(contents.length, 4, '設定の数');
        EXPECTED_SECTIONS.forEach((expected, index) => {
            const actual = contents[index];
            assert.equal(actual.title, expected.title, '見出し');
            assert(actual.explanation.endsWith(expected.reference), `基準の箇所: ${actual.explanation}`);
            assert.deepEqual(actual.choices.map(c => c.label), expected.choices, `選択肢: ${expected.title}`);
            assert.deepEqual(actual.choices.map(c => c.default_mark), [true, false], `既定の印: ${expected.title}`);
            assert.deepEqual(actual.choices.map(c => c.checked), [true, false], `今の値（既定）: ${expected.title}`);
            assert(actual.choices.every(c => !c.disabled), `押せない: ${expected.title}`);
        });
        assert.equal(await dialog.getByText('既定（基準どおり）', { exact: true }).count(), 4, '既定の印の数');
        const phrases = REPORT_PHRASES.map(phrase => ({ phrase, in_dialog: JSON.stringify(contents).includes(phrase),
            in_report_constants: constantsText.includes(`"${phrase}"`) }));
        assert(phrases.every(p => p.in_dialog && p.in_report_constants), `帳票の文言と違う: ${JSON.stringify(phrases)}`);
        const readiness = await apiRead(`/api/projects/${P}/readiness`);
        const hint = readiness.items.find(item => item.key === 'calculation_settings')?.hint_ja ?? '';
        await expect(dialog.getByRole('button', { name: '保存する', exact: true })).toBeDisabled();
        await expect(dialog.getByRole('button', { name: '既定に戻す', exact: true })).toBeDisabled();
        const geometry = await dialog.evaluate(el => {
            const r = el.getBoundingClientRect(), list = el.querySelector('.overflow-y-auto');
            return { top: Math.round(r.top), bottom: Math.round(r.bottom), height: Math.round(r.height), width: Math.round(r.width),
                list_scroll_height: list.scrollHeight, list_client_height: list.clientHeight, viewport_height: innerHeight };
        });
        geometry.fits_without_scroll = geometry.list_scroll_height <= geometry.list_client_height + 1;
        report.measurements.settings_dialog = geometry;
        const clipped = await clippedTexts(dialog);
        await shot('settings-default');
        await overflow('積算の設定（既定）');
        return { sections: contents, report_phrases: phrases, readiness_hint: hint, geometry, clipped_texts: clipped };
    });

    await step('1 つ変えて保存（PUT）→ 要再計算の印がすぐ出る', async () => {
        await expect(badge).toHaveCount(0);
        await section('同じ種類の部材が交わる所').getByRole('radio', { name: /南北方向の部材を先に計る/ }).check();
        await expect(dialog.getByRole('status')).toHaveText('変更 1 件はまだ保存していません。保存すると数量が「要再計算」になり、次の積算から反映されます');
        await expect(section('同じ種類の部材が交わる所').getByText('保存前の変更', { exact: true })).toBeVisible();
        const spec = allow('積算の設定の保存', 'PUT', `/api/projects/${P}`, jsonEq({ settings: { same_type_order: 'ns_first' } }));
        const started = Date.now();
        const [response] = await Promise.all([waitWrite('PUT', `/api/projects/${P}`), dialog.getByRole('button', { name: '保存する', exact: true }).click()]);
        assert.equal(response.status(), 200);
        assert(spec.used, '保存の要求が許可の形と違う');
        await expect(badge).toBeVisible({ timeout: 10000 });
        const badgeMs = Date.now() - started;
        await expect(badge).toContainText(STALE_TEXT);
        // 理由はサーバーの QUANTITY_SETTING_KEYS の文（calculation_staleness.stale_reason_for_settings）
        await expect(badge).toContainText('同じ種類の部材が交わる所の順序の変更');
        await expect(dialog.getByRole('status')).toHaveText('積算の設定を保存しました。次の積算から反映されます', { timeout: 15000 });
        await expect(section('同じ種類の部材が交わる所').getByText('既定と違う扱いで計算しています', { exact: true })).toBeVisible();
        await expect(section('同じ種類の部材が交わる所').getByRole('radio', { name: /南北方向の部材を先に計る/ })).toBeChecked();
        const badgeText = (await badge.innerText()).replace(/\s+/g, ' ').trim();
        const badgeTitle = await badge.getAttribute('title');
        // 参考（既存の表示）: 印の title の時刻と、その時のブラウザの時刻・API の値を並べて残す
        const project = await apiRead(`/api/projects/${P}`);
        const timeCheck = {
            badge_time_shown: badgeTitle?.match(/（(\d{4}\/\d{1,2}\/\d{1,2} \d{1,2}:\d{2}:\d{2})）/)?.[1] ?? null,
            browser_now_local: await page.evaluate(() => new Date().toLocaleString('ja-JP')),
            browser_timezone: await page.evaluate(() => Intl.DateTimeFormat().resolvedOptions().timeZone),
            api_calculation_stale_at: project.calculation_stale_at,
        };
        report.measurements.stale_badge_time = timeCheck;
        await shot('settings-saved');
        return { badge_visible_after_ms: badgeMs, badge_text: badgeText, badge_title: badgeTitle, time_check: timeCheck };
    });

    await step('閉じると CAD 画面に要再計算の印と「既定と違う積算の設定」が見える', async () => {
        await dialog.getByRole('button', { name: '閉じる', exact: true }).click();
        await expect(dialog).toBeHidden();
        await expect(badge).toBeVisible();
        const differ = page.getByTestId('next-action-settings-differ');
        await expect(differ).toHaveText('既定と違う積算の設定：同じ種類の部材が交わる所（南北方向が先）');
        await shot('cad-stale');
        await overflow('CAD 画面（要再計算）');
        return { badge_box: await badge.boundingBox(), differ_box: await differ.boundingBox() };
    });

    await step('積算準備のチップの「積算の設定を開く」から開く（既定と違う印）', async () => {
        await openChip();
        await expect(settingsItem.getByText('同じ種類の部材が交わる所：南北方向が先（既定と違う）', { exact: true })).toBeVisible({ timeout: 15000 });
        await expect(page.locator('[data-readiness-key="calculation_stale"]')).toContainText('数字が古くなっています（要再計算）');
        await shot('chips-stale');
        await settingsItem.getByRole('button', { name: '積算の設定を開く', exact: true }).click();
        await expect(dialog).toBeVisible();
        await expect(popoverTitle).toBeHidden();
        await expect(section('同じ種類の部材が交わる所').getByRole('radio', { name: /南北方向の部材を先に計る/ })).toBeChecked();
        await expect(dialog.getByRole('status')).toHaveText('既定と違う扱い 1 件で計算します（同じ種類の部材が交わる所）', { timeout: 15000 });
    });

    await step('「既定に戻す」（PUT で null）→ 既定に戻り、API でも既定', async () => {
        const spec = allow('既定に戻す', 'PUT', `/api/projects/${P}`, jsonEq({ settings: { same_type_order: null } }));
        const [response] = await Promise.all([waitWrite('PUT', `/api/projects/${P}`), dialog.getByRole('button', { name: '既定に戻す', exact: true }).click()]);
        assert.equal(response.status(), 200);
        assert(spec.used, '既定に戻す要求が許可の形と違う');
        await expect(dialog.getByRole('status')).toHaveText('積算の設定を既定（基準どおり）に戻しました。次の積算から反映されます', { timeout: 15000 });
        await expect(section('同じ種類の部材が交わる所').getByRole('radio', { name: /東西方向の部材を先に計る/ })).toBeChecked();
        await expect(dialog.getByRole('button', { name: '既定に戻す', exact: true })).toBeDisabled();
        const project = await apiRead(`/api/projects/${P}`);
        const stored = Object.fromEntries(['structure_type', 'same_type_order', 'foundation_beam_column', 'cross_floor_contacts']
            .filter(key => key in (project.settings ?? {})).map(key => [key, project.settings[key]]));
        assert.deepEqual(stored, {}, `settings に値が残っている: ${JSON.stringify(stored)}`);
        const readiness = await apiRead(`/api/projects/${P}/readiness`);
        const values = readiness.items.find(item => item.key === 'calculation_settings').settings;
        for (const [key, value] of Object.entries(values)) assert.deepEqual(value.value, value.default, `既定と違う: ${key}`);
        await shot('settings-reset');
        return { settings_stored: stored, readiness_values: values, stale_after_reset: project.calculation_stale_at !== null,
            stale_reason_after_reset: project.calculation_stale_reason };
    });

    await step('次の一手の「積算の設定」から開く', async () => {
        await page.keyboard.press('Escape');
        await expect(dialog).toBeHidden();
        const guide = page.getByTestId('next-action-guide');
        await expect(guide.getByTestId('next-action-settings-differ')).toHaveCount(0, { timeout: 15000 });
        await guide.getByRole('button', { name: '積算の設定', exact: true }).click();
        await expect(dialog).toBeVisible();
        await expect(dialog.getByRole('status')).toHaveText('すべて既定（基準どおり）です', { timeout: 15000 });
        const guideText = (await guide.innerText()).replace(/\s+/g, ' ').trim().slice(0, 200);
        await dialog.getByRole('button', { name: '閉じる', exact: true }).click();
        await expect(dialog).toBeHidden();
        return { guide_text: guideText };
    });

    await step('チップで FS1 を「底盤として扱う」（bulk-update・exclude）→ 候補から外れる', async () => {
        await openChip();
        const pathname = `/api/floors/${FLOOR['1F']}/members/bulk-update`;
        const spec = allow('底盤の 1 クリック（チップ・exclude）', 'PATCH', pathname,
            jsonEq({ member_ids: [M.FS1], updates: { bottom_face_policy: 'exclude' } }));
        const [response] = await Promise.all([waitWrite('PATCH', pathname), chipButton('1F', 'FS1', BASE).click()]);
        assert.equal(response.status(), 200);
        assert(spec.used, '1 クリックの要求が許可の形と違う');
        const result = await response.json();
        await expect(page.getByText('1 件を底盤として扱います（底面型枠を計上しません）。次の積算から反映されます').first()).toBeVisible({ timeout: 10000 });
        await expect(chipButton('1F', 'FS1', BASE)).toHaveCount(0, { timeout: 15000 });
        await expect(slabItem.locator('li')).toHaveCount(1);
        await expect(slabItem.getByRole('button', { name: /件とも/ })).toHaveCount(0);
        assert.equal(await memberPolicy('FS1'), 'exclude');
        await shot('chips-after-exclude');
        return { updated_count: result.updated_count, skipped_count: result.skipped_count };
    });

    await step('チップで S1B を「床板として扱う」（bulk-update・include）→ 候補から外れる', async () => {
        await openChip();
        const pathname = `/api/floors/${FLOOR['1F-B']}/members/bulk-update`;
        const spec = allow('床板の 1 クリック（チップ・include）', 'PATCH', pathname,
            jsonEq({ member_ids: [M.S1B], updates: { bottom_face_policy: 'include' } }));
        const [response] = await Promise.all([waitWrite('PATCH', pathname), chipButton('1F-B', 'S1B', SLAB).click()]);
        assert.equal(response.status(), 200);
        assert(spec.used, '1 クリックの要求が許可の形と違う');
        const result = await response.json();
        await expect(page.getByText('1 件を床板として扱います（底面型枠を計上します）。底盤の候補から外しました').first()).toBeVisible({ timeout: 10000 });
        await expect(slabItem).toHaveCount(0, { timeout: 15000 });  // 候補が 0 件になり項目ごと消える
        assert.equal(await memberPolicy('S1B'), 'include');
        await shot('chips-after-include');
        await closeChip();
        return { updated_count: result.updated_count, skipped_count: result.skipped_count };
    });

    await step('FS1 のプロパティ欄の底面型枠が「計上しない」（3 択）', async () => {
        const panel = await selectRow('FS1');
        const state = await slabSelectState(M.FS1);
        assert.equal(state.value, 'exclude');
        assert.equal(state.text, '計上しない（底盤など地面に打つもの）');
        assert.deepEqual(state.options, SLAB_OPTIONS);
        await expect(panel.getByText('数量への反映は次の積算からです', { exact: true })).toBeVisible();
        await shot('property-exclude');
        await overflow('プロパティ欄（計上しない）');
        return state;
    });

    await step('FS1 をプロパティ欄から「自動」へ戻す（PATCH /api/members/{id}）→ 候補に戻る', async () => {
        const select = page.locator(`#classification-slab-bottom-${M.FS1}`);
        const spec = allow('プロパティ欄の底面型枠（FS1）', 'PATCH', `/api/members/${M.FS1}`, changesEq({ bottom_face_policy: null }));
        const [response] = await Promise.all([waitWrite('PATCH', `/api/members/${M.FS1}`), select.selectOption('auto')]);
        assert.equal(response.status(), 200);
        assert(spec.used, '部材の更新の要求が許可の形と違う');
        await expect(select).toHaveValue('auto');
        assert.equal(await memberPolicy('FS1'), null);
        await openChip();
        await expect(chipButton('1F', 'FS1', BASE)).toBeVisible({ timeout: 15000 });
        await expect(slabItem.locator('li')).toHaveCount(1);
        await shot('property-auto');
        await closeChip();
        return { request_body: report.non_get_requests.filter(r => r.allowed === 'プロパティ欄の底面型枠（FS1）').at(-1)?.body ?? null };
    });

    await step('1F-B: S1B は「計上する（床板として確認済み）」→「自動」へ戻すと候補に戻る。土間 DS1 には底面型枠の欄が無い', async () => {
        await switchFloor('1F-B');
        await selectRow('S1B');
        const before = await slabSelectState(M.S1B);
        assert.equal(before.value, 'include');
        assert.equal(before.text, '計上する（床板として確認済み）');
        await shot('property-include');
        const select = page.locator(`#classification-slab-bottom-${M.S1B}`);
        const spec = allow('プロパティ欄の底面型枠（S1B）', 'PATCH', `/api/members/${M.S1B}`, changesEq({ bottom_face_policy: null }));
        const [response] = await Promise.all([waitWrite('PATCH', `/api/members/${M.S1B}`), select.selectOption('auto')]);
        assert.equal(response.status(), 200);
        assert(spec.used, '部材の更新の要求が許可の形と違う');
        assert.equal(await memberPolicy('S1B'), null);
        const domPanel = await selectRow('DS1');
        await expect(page.locator(`#classification-slab-bottom-${M.DS1}`)).toHaveCount(0);
        await expect(domPanel.getByText('底面型枠', { exact: true })).toHaveCount(0);
        await shot('property-dom');
        await openChip();
        await expect(chipButton('1F-B', 'S1B', SLAB)).toBeVisible({ timeout: 15000 });
        await expect(slabItem.locator('li')).toHaveCount(2);
        await closeChip();
        await switchFloor('1F');
        return { s1b_before: before };
    });

    await step('読取確認に底盤の欄と、行に 2 つの操作が出る', async () => {
        await page.getByRole('link', { name: '読取確認', exact: true }).click();
        await expect(page.getByRole('main', { name: '読取確認画面' })).toBeVisible({ timeout: 30000 });
        const floorSelect = page.getByRole('combobox', { name: '階' });
        if ((await floorSelect.inputValue()) !== FLOOR['1F']) await floorSelect.selectOption({ label: '1F' });
        const region = page.getByRole('region', { name: '底盤の可能性がある床板' });
        await expect(region).toBeVisible({ timeout: 20000 });
        await expect(region).toContainText('底盤（地面に直接打つ床板）の可能性があります：FS1');
        await expect(region).toContainText('ほかの階にも 1 件あります（階を切り替えると出ます）');
        // この階の候補は 1 件なので、欄の操作は「N 件とも」でなく 1 件の文言で 2 つ（底盤・床板）
        await expect(region.getByRole('button', { name: BASE, exact: true })).toBeEnabled();
        await expect(region.getByRole('button', { name: SLAB, exact: true })).toBeEnabled();
        const row = page.locator('tr[data-review-row]').filter({ has: page.getByRole('button', { name: `FS1 を${BASE}`, exact: true }) });
        await expect(row).toHaveCount(1, { timeout: 15000 });
        await expect(row.getByRole('button', { name: `FS1 を${SLAB}`, exact: true })).toBeEnabled();
        await expect(row.getByTestId('base-slab-row-action')).toContainText('底盤の可能性：');
        const actionText = (await row.getByTestId('base-slab-row-action').innerText()).replace(/\s+/g, ' ').trim();
        await shot('review-candidates');
        await overflow('読取確認（候補）');
        return { row_action_text: actionText };
    });

    await step('読取確認の欄から FS1 を 1 クリック（exclude）→ 欄が消える', async () => {
        const region = page.getByRole('region', { name: '底盤の可能性がある床板' });
        const pathname = `/api/floors/${FLOOR['1F']}/members/bulk-update`;
        const spec = allow('底盤の 1 クリック（読取確認・exclude）', 'PATCH', pathname,
            jsonEq({ member_ids: [M.FS1], updates: { bottom_face_policy: 'exclude' } }));
        const [response] = await Promise.all([waitWrite('PATCH', pathname), region.getByRole('button', { name: BASE, exact: true }).click()]);
        assert.equal(response.status(), 200);
        assert(spec.used, '1 クリックの要求が許可の形と違う');
        await expect(region).toBeHidden({ timeout: 15000 });
        await expect(page.getByRole('button', { name: `FS1 を${BASE}`, exact: true })).toHaveCount(0);
        assert.equal(await memberPolicy('FS1'), 'exclude');
        await shot('review-after-exclude');
    });

    await step('読取確認で 1F-B に切り替え、S1B の行の「床板として扱う」（include）→ 欄が消える。土間 DS1 の行に操作は出ない', async () => {
        await page.getByRole('combobox', { name: '階' }).selectOption({ label: '1F-B' });
        const region = page.getByRole('region', { name: '底盤の可能性がある床板' });
        await expect(region).toContainText('底盤（地面に直接打つ床板）の可能性があります：S1B', { timeout: 20000 });
        const row = page.locator('tr[data-review-row]').filter({ has: page.getByRole('button', { name: `S1B を${SLAB}`, exact: true }) });
        await expect(row).toHaveCount(1, { timeout: 15000 });
        await expect(row.getByRole('button', { name: `S1B を${BASE}`, exact: true })).toBeEnabled();
        await expect(region.getByRole('button', { name: BASE, exact: true })).toBeEnabled();
        await expect(region.getByRole('button', { name: SLAB, exact: true })).toBeEnabled();
        const domRow = page.locator('tr[data-review-row]').filter({ has: page.getByText('DS1', { exact: true }) });
        await expect(domRow).toHaveCount(1);
        await expect(domRow.getByTestId('base-slab-row-action')).toHaveCount(0);
        await shot('review-floor-1fb');
        const pathname = `/api/floors/${FLOOR['1F-B']}/members/bulk-update`;
        const spec = allow('床板の 1 クリック（読取確認・include）', 'PATCH', pathname,
            jsonEq({ member_ids: [M.S1B], updates: { bottom_face_policy: 'include' } }));
        const [response] = await Promise.all([waitWrite('PATCH', pathname), row.getByRole('button', { name: `S1B を${SLAB}`, exact: true }).click()]);
        assert.equal(response.status(), 200);
        assert(spec.used, '1 クリックの要求が許可の形と違う');
        await expect(region).toBeHidden({ timeout: 15000 });
        assert.equal(await memberPolicy('S1B'), 'include');
        await shot('review-after-include');
        return { dom_row: (await domRow.innerText()).replace(/\s+/g, ' ').trim().slice(0, 200) };
    });

    if (fixture.approved_ok) {
        await step('承認済みの案件では積算の設定を変えられず、底盤の 2 つの操作も押せない（書込なし）', async () => {
            await page.goto(`${origin}/projects/${Q}`);
            await expect(page.getByText(fixture.approved.name, { exact: true }).first()).toBeVisible({ timeout: 60000 });
            await openFromMenu();
            await expect(dialog.getByRole('note')).toHaveText('この案件は承認（確定）済みのため、積算の設定は変えられません。変えるには先に承認を取り消してください。', { timeout: 15000 });
            const contents = await dialogContents(dialog);
            assert(contents.every(s => s.choices.every(c => c.disabled)), '選択肢が押せる');
            await expect(dialog.getByRole('button', { name: '保存する', exact: true })).toBeDisabled();
            await expect(dialog.getByRole('button', { name: '既定に戻す', exact: true })).toBeDisabled();
            await shot('approved-settings');
            await dialog.getByRole('button', { name: '閉じる', exact: true }).click();
            await expect(dialog).toBeHidden();
            await openChip();
            for (const action of [BASE, SLAB]) {
                const button = chipButton('1F', 'FS9', action);
                await expect(button).toBeDisabled();
                assert.equal(await button.getAttribute('title'), '承認（確定）済みの案件は変更できません');
            }
            await shot('approved-chips');
            await closeChip();
            return { radios_disabled: contents.reduce((n, s) => n + s.choices.length, 0) };
        });
    } else {
        report.checks.push({ width, name: '承認済みの案件（承認できなかったため行っていない）', passed: true, skipped: true });
    }

    await step('柱の無い案件: ラーメン構造では「柱が0本です」が積算の設定を案内し、壁式構造を保存すると消え、既定に戻すと出る', async () => {
        await page.goto(`${origin}/projects/${R}`);
        await expect(page.getByText(fixture.no_column.name, { exact: true }).first()).toBeVisible({ timeout: 60000 });
        await openChip();
        await expect(columnsItem).toContainText('柱が0本です', { timeout: 15000 });
        await expect(columnsItem).toContainText(COLUMN_HINT);
        const hint = (await columnsItem.innerText()).replace(/\s+/g, ' ').trim();
        await shot('no-column-rahmen');
        await settingsItem.getByRole('button', { name: '積算の設定を開く', exact: true }).click();
        await expect(dialog).toBeVisible();
        await expect(dialog.getByRole('status')).toHaveText('すべて既定（基準どおり）です', { timeout: 15000 });
        await section('構造の種類').getByRole('radio', { name: /壁式構造（壁で支える）/ }).check();
        let spec = allow('積算の設定の保存（壁式構造）', 'PUT', `/api/projects/${R}`, jsonEq({ settings: { structure_type: 'wall' } }));
        let [response] = await Promise.all([waitWrite('PUT', `/api/projects/${R}`), dialog.getByRole('button', { name: '保存する', exact: true }).click()]);
        assert.equal(response.status(), 200);
        assert(spec.used, '保存の要求が許可の形と違う');
        await expect(dialog.getByRole('status')).toHaveText('積算の設定を保存しました。次の積算から反映されます', { timeout: 15000 });
        await dialog.getByRole('button', { name: '閉じる', exact: true }).click();
        await expect(dialog).toBeHidden();
        await openChip();
        await expect(settingsItem.getByText('構造の種類：壁式構造（既定と違う）', { exact: true })).toBeVisible({ timeout: 15000 });
        await expect(columnsItem).toHaveCount(0);
        await shot('no-column-wall');
        await settingsItem.getByRole('button', { name: '積算の設定を開く', exact: true }).click();
        await expect(dialog).toBeVisible();
        spec = allow('既定に戻す（構造の種類）', 'PUT', `/api/projects/${R}`, jsonEq({ settings: { structure_type: null } }));
        [response] = await Promise.all([waitWrite('PUT', `/api/projects/${R}`), dialog.getByRole('button', { name: '既定に戻す', exact: true }).click()]);
        assert.equal(response.status(), 200);
        assert(spec.used, '既定に戻す要求が許可の形と違う');
        await expect(dialog.getByRole('status')).toHaveText('積算の設定を既定（基準どおり）に戻しました。次の積算から反映されます', { timeout: 15000 });
        await dialog.getByRole('button', { name: '閉じる', exact: true }).click();
        await expect(dialog).toBeHidden();
        await openChip();
        await expect(columnsItem).toContainText('柱が0本です', { timeout: 15000 });
        await closeChip();
        return { columns_text: hint };
    });

    await context.close();
    report.source_unchanged = JSON.stringify(report.source_hashes) === JSON.stringify(sourceHashes());
    report.image_source.matches_commit = JSON.stringify(report.source_hashes) === JSON.stringify(committedHashes());
    const failed = report.checks.filter(c => !c.passed);
    report.exit_code = failed.length === 0 && report.page_errors.length === 0 && report.unexpected_writes.length === 0
        && report.source_unchanged && report.image_source.matches_commit ? 0 : 1;
})().catch(error => {
    report.exit_code = 1;
    report.failure = label(String(error?.stack ?? error)).slice(0, 2000);
}).finally(async () => {
    await browser?.close();
    report.finished_at = new Date().toISOString();
    fs.writeFileSync(outPath, JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify({
        width, exit_code: report.exit_code, checks: report.checks.length, failed: report.checks.filter(c => !c.passed).map(c => c.name),
        page_errors: report.page_errors.length, unexpected_writes: report.unexpected_writes.length,
        allowed_writes: report.non_get_requests.filter(r => r.allowed).length, api_failures: report.api_failures.length,
        source_unchanged: report.source_unchanged, matches_commit: report.image_source.matches_commit,
    }));
    process.exitCode = report.exit_code;
});
