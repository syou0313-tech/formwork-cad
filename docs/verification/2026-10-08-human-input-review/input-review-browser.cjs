// Compiled UI, synthetic API only: no real account, database, drawing or AI requests.
const path = require('node:path');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const { chromium } = require(path.resolve(__dirname, '../../../frontend/node_modules/@playwright/test'));
const base = new URL(process.env.BASE_URL || 'http://127.0.0.1:3920');
assert(['localhost', '127.0.0.1'].includes(base.hostname));
assert(['http:', 'https:'].includes(base.protocol));
const servedBuildId = process.env.SERVED_BUILD_ID;
if (servedBuildId) assert(/^[a-zA-Z0-9_-]+$/.test(servedBuildId));
const label = process.env.RUN_LABEL || 'candidate';
assert(/^[a-z0-9-]+$/.test(label));
const out = path.join(__dirname, label);
fs.mkdirSync(out, { recursive: true });
const pid = '00000000-0000-4000-a000-000000009971';
const fid = '00000000-0000-4000-a000-000000009972';
const mid = '00000000-0000-4000-a000-000000009973';
const did = '00000000-0000-4000-a000-000000009974';
const status = confirmed => ({ required_fields: ['width', 'depth', 'height'], missing_fields: [], issues: [], confirmation_required: true, can_confirm: true, is_confirmed: confirmed });
const result = { passed: false, synthetic_api: true, real_login: false, human_acceptance: false, real_drawing_accuracy: false,
    base_url: base.origin,
    build_id: servedBuildId || fs.readFileSync(path.resolve(__dirname, '../../../frontend/.next/BUILD_ID'), 'utf8').trim(),
    build_id_source: servedBuildId ? 'expected deployed build; static manifest checked below' : 'local .next/BUILD_ID',
    build_manifest_checks: [],
    cases: [], errors: [], unexpected_requests: [], generated_at: new Date().toISOString() };

(async () => {
    const browser = await chromium.launch({ executablePath: '/home/syou/.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell', headless: true, args: ['--no-sandbox', '--disable-setuid-sandbox'] });
    let activePage;
    try {
        for (const width of [1366, 1440]) {
            const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block' });
            if (servedBuildId) {
                const manifestPath = `/_next/static/${servedBuildId}/_buildManifest.js`;
                const manifest = await context.request.get(`${base.origin}${manifestPath}`);
                assert.equal(manifest.status(), 200, 'expected deployed build manifest must be served');
                assert((await manifest.text()).includes('__BUILD_MANIFEST'), 'manifest must be JavaScript, not fallback HTML');
                result.build_manifest_checks.push({ width, path: manifestPath, status: manifest.status() });
            }
            await context.addCookies([{ name: 'access_token', value: 'synthetic-input-review-fixture', url: base.origin }]);
            const page = await context.newPage();
            activePage = page;
            page.on('pageerror', error => result.errors.push(error.message));
            const raw = { width: .6, depth: 4, height: 0, plan_read: { width: .6, depth: 4, height: null }, confidence: .99,
                input_evidence: { source_text: 'FG1 (600) 800 H2400 h-350', dimension_candidates: [
                    { basis: 'design', width: .6, depth: .8, height: null, source_text: '(600)x800' },
                    { basis: 'shop', width: .8, depth: 1, height: 2.4, source_text: '800x1000 H2400' },
                    { basis: 'unknown', width: null, depth: null, height: null, source_text: '凡例未読' }],
                    level: { reference: 'top', value_m: -.35, datum: 'floor' },
                    variable_height: { source_text: '別区間 H2400～2100', min_m: 2.1, max_m: 2.4, segments: [{ start_m: 0, end_m: 4, start_height_m: 2.4, end_height_m: 2.1 }] },
                    unresolved_fields: ['height', 'dimensions.basis', 'tile.input_evidence'] },
                input_evidence_alternatives: [{ source_text: '分割画像では中心と読取', level: { reference: 'center', value_m: -.35, datum: 'unknown' } }],
                pdf_text_candidates: [{ text: '(600)', bbox_2d: [.2, .3, .4, .35] }],
            };
            let members = [{ id: mid, floor_id: fid, name: '合成 FG1', type: 'FGB', width: .6, depth: 4, height: 0,
                pos_x: 0, pos_y: 0, pos_z: 0, confidence_score: .99, formwork_area: 0, formwork_area_sfcgal: 0,
                source_drawing_id: did, source_page: 1, source_bbox: [.2, .2, .7, .7], ai_extracted: structuredClone(raw), properties: {},
                input_status: { ...status(false), missing_fields: ['height'], can_confirm: false } }];
            let coverageConfirmed = false;
            let coverageNote = '';
            let generation = 1;
            const mutations = [];
            const project = () => ({ id: pid, name: '人間入力確認 合成検証', quantity_basis: 'shop', settings: {}, floors: [{ id: fid, name: '1F', elevation: 0, story_height: null, members, grids: [] }] });
            const coverage = () => ({ fingerprint: `generation-${generation}`, required: true, is_confirmed: coverageConfirmed,
                pages: [1, 2].map(number => ({ drawing_id: did, filename: '合成基礎・土間.pdf', page: number, member_count: members.filter(m => m.source_page === number).length })),
                possible_duplicates: [], unassigned_count: members.filter(m => !m.source_drawing_id).length, review: coverageNote ? { note: coverageNote } : null });
            await context.route('**/*', async route => {
                const request = route.request(), url = new URL(request.url()), method = request.method();
                if (url.origin !== base.origin && !['data:', 'blob:'].includes(url.protocol)) return route.abort();
                if (!url.pathname.startsWith('/api/')) {
                    if (!['GET', 'HEAD'].includes(method)) {
                        result.unexpected_requests.push({ method, path: url.pathname });
                        return route.abort();
                    }
                    return route.continue();
                }
                let data = {};
                if (method === 'PUT' && url.pathname.startsWith('/api/members/')) {
                    const payload = request.postDataJSON(); const id = url.pathname.split('/').at(-1);
                    mutations.push({ method, id, payload }); generation++; coverageConfirmed = false;
                    members = members.map(m => m.id !== id ? m : { ...m, ...payload, ai_extracted: m.ai_extracted,
                        pos_z: payload.properties?.input_review?.level_reference === 'top' ? payload.properties.input_review.level_value_m - payload.height / 2 : m.pos_z,
                        is_confirmed: payload.confirm_input === true, input_status: status(payload.confirm_input === true) });
                    data = members.find(m => m.id === id);
                } else if (method === 'POST' && url.pathname === `/api/floors/${fid}/members`) {
                    const payload = request.postDataJSON(); mutations.push({ method, payload }); generation++; coverageConfirmed = false;
                    const added = { ...payload, id: 'manual-dom', floor_id: fid, width: 0, height: 0, depth: 0, properties: {},
                        input_status: { ...status(false), missing_fields: ['width', 'height', 'depth'], can_confirm: false } };
                    members.push(added); data = added;
                } else if (method === 'POST' && url.pathname.endsWith('/drawing-coverage')) {
                    const payload = request.postDataJSON(); mutations.push({ method, coverage: payload });
                    assert.equal(payload.fingerprint, `generation-${generation}`); assert(payload.checked); assert(payload.note.trim());
                    coverageConfirmed = true; coverageNote = payload.note; data = coverage();
                } else if (!['GET', 'OPTIONS'].includes(method)) {
                    result.unexpected_requests.push({ method, path: url.pathname }); return route.abort();
                } else if (url.pathname === '/api/auth/me') data = { id: 'synthetic-user', full_name: '合成検証', email: 'test@example.invalid', role: 'owner', organization_id: 'synthetic-org' };
                else if (url.pathname === `/api/projects/${pid}`) data = project();
                else if (/^\/api\/members\/[^/]+$/.test(url.pathname)) data = members.find(m => m.id === url.pathname.split('/').at(-1)) || {};
                else if (url.pathname.endsWith('/members')) data = { members, total: members.length };
                else if (url.pathname.endsWith('/grids')) data = { grids: [] };
                else if (url.pathname.endsWith('/drawings')) data = { drawings: [{ id: did, filename: '合成基礎・土間.pdf', page_count: 2 }] };
                else if (/\/pages\/\d+\/image$/.test(url.pathname)) return route.fulfill({ status: 200, contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="700"><rect width="1000" height="700" fill="white"/><rect x="200" y="220" width="570" height="190" fill="none" stroke="black" stroke-width="4"/><text x="210" y="190" font-size="30">SYNTHETIC FG1: H2400 / TOP -350</text><text x="210" y="470" font-size="24">Review fixture only - not a real drawing</text></svg>' });
                else if (url.pathname.endsWith('/openings')) data = { openings: [], total: 0 };
                else if (url.pathname.endsWith('/calculation-scope')) {
                    const blocked = !coverageConfirmed || members.some(m => !m.input_status.is_confirmed);
                    data = { version: '1', fingerprint: `generation-${generation}`, adopted_basis: 'saved_standard', issues: blocked ? [{ code: 'INPUT_REVIEW', level: 'blocker', member_id: null, member_name: null, message_ja: '入力・図面全体の確認が残っています', hint_ja: '原図と照合してください' }] : [], summary: { blockers: blocked ? 1 : 0, reviews: 0, can_approve: !blocked, requires_scope_review: false } };
                } else if (url.pathname.endsWith('/drawing-coverage')) data = coverage();
                else if (url.pathname.endsWith('/readiness')) data = { items: [], summary: { errors: 0, warnings: 0, can_calculate: true }, next_action: null };
                else if (url.pathname.endsWith('/tasks/active')) data = { tasks: [], total: 0 };
                else if (url.pathname.endsWith('/calculation')) data = { total_formwork_area: 0, total_concrete_volume: 0, by_floor: {}, by_type: {}, details: [], completion: { status: 'partial', calculated_count: 0, excluded_count: 1, unconfirmed_count: 1 } };
                else if (url.pathname.endsWith('/bottom-formwork')) data = { rows: [], by_floor: [], summary: { member_count: 0, known_area_m2: 0, unavailable_count: 0, total_area_m2: 0 } };
                return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(data) });
            });
            await page.goto(`${base.origin}/projects/${pid}`, { waitUntil: 'networkidle' });
            result.step = `${width}: open review`;
            await page.getByText('計算済み小計:', { exact: false }).waitFor();
            await page.getByLabel('🔍 確認が必要', { exact: true }).check();
            assert(await page.locator('[data-ss-row]').count() >= 1, 'high confidence incomplete member must stay in review filter');
            await page.locator('[aria-label="全て選択"]').click();
            await page.screenshot({ path: path.join(out, `selected-${width}.png`) });
            await page.getByRole('button', { name: '🔍 原図と照合・入力を修正', exact: true }).click();
            const dialog = page.getByRole('dialog', { name: '図面と照合', exact: true });
            const form = dialog.getByRole('region', { name: '採用入力と原図確認', exact: true });
            const evidence = dialog.getByRole('region', { name: 'AIとPDFの読取根拠', exact: true });
            await evidence.getByText('寸法候補 2: 施工・増打寸法', { exact: true }).waitFor();
            await evidence.getByText('分割画像ごとの別候補（1件）', { exact: true }).click();
            await evidence.getByText('PDFの文字候補（1件）', { exact: true }).click();
            await evidence.getByText('原文: 分割画像では中心と読取', { exact: true }).waitFor();
            await evidence.scrollIntoViewIfNeeded();
            await page.screenshot({ path: path.join(out, `input-evidence-${width}.png`) });
            assert.equal(await form.getByLabel('幅（X寸法） (m)', { exact: true }).inputValue(), '0.6', 'shop candidate must not auto-apply');
            await form.getByLabel('中心 X (m)', { exact: true }).fill('');
            await form.getByRole('button', { name: '入力を保存', exact: true }).click();
            await form.getByText('位置・偏心が空欄です。原点または偏心なしの場合も、該当欄へ 0 を明示入力してください。').waitFor();
            assert.equal(mutations.length, 0);
            await form.getByLabel('中心 X (m)', { exact: true }).fill('0');
            assert.equal(await form.getByLabel('高さ・厚さ（Z寸法） (m)', { exact: true }).inputValue(), '');
            await form.getByRole('button', { name: '照合して確認済みにする', exact: true }).click();
            await form.getByText('必要な寸法を正の数値で入力してください。未読の値は確認済みにできません。').waitFor();
            assert.equal(mutations.length, 0);
            await form.getByLabel('高さ・厚さ（Z寸法） (m)', { exact: true }).fill('2.4');
            await form.getByLabel('幅（X寸法） (m)', { exact: true }).fill('0.601');
            await form.getByRole('button', { name: '入力を保存', exact: true }).click();
            await form.getByText('入力を保存しました。確認済みにはしていません。').waitFor();
            assert.equal(mutations.length, 1); assert.equal(mutations[0].payload.width, .601); assert.equal(mutations[0].payload.confirm_input, false);
            assert.deepEqual(members[0].ai_extracted, raw); assert(!members[0].input_status.is_confirmed);
            await form.getByLabel('採用寸法の基準', { exact: true }).selectOption('shop');
            await form.getByLabel('標高の基準', { exact: true }).selectOption('top');
            await form.getByLabel('階基準からの標高 (m)', { exact: true }).fill('-0.350');
            await form.getByLabel('採用根拠', { exact: true }).fill('合成図1頁 FG1：施工寸法 H2400、天端-350、偏心なし');
            await form.getByLabel('形状の補足', { exact: true }).fill('合成候補の可変高さは別区間。採用FG1は原図の一定高さH2400で確認');
            for (const box of await form.getByRole('checkbox').all()) await box.check();
            await form.getByRole('button', { name: '照合して確認済みにする', exact: true }).click();
            await form.getByText('原図との照合を確認済みとして保存しました。積算を実行して数量を更新してください。').waitFor();
            assert.equal(mutations.length, 2); assert.equal(mutations[1].payload.confirm_input, true); assert(Math.abs(members[0].pos_z + 1.55) < 1e-12);
            assert.deepEqual(members[0].ai_extracted, raw);
            const layout = await form.evaluate(element => {
                const dialog = element.closest('[role="dialog"]').getBoundingClientRect();
                return [...element.querySelectorAll('input,select,textarea,button')].map(e => { const r = e.getBoundingClientRect(); return { label: e.getAttribute('aria-label') || e.textContent, width: r.width, fits: r.left >= dialog.left && r.right <= dialog.right }; });
            });
            assert(layout.every(control => control.fits && control.width > 10));
            await page.screenshot({ path: path.join(out, `input-reviewed-${width}.png`) });
            await dialog.getByRole('button', { name: '閉じる', exact: true }).click();

            await page.locator('#add-member-type').selectOption('DOM');
            result.step = `${width}: manual DOM`;
            await page.getByRole('button', { name: '＋追加', exact: true }).click();
            await page.getByRole('button', { name: '🔍 原図と照合・入力を修正', exact: true }).click();
            const manualForm = dialog.getByRole('region', { name: '採用入力と原図確認', exact: true });
            await manualForm.getByLabel('幅（X寸法） (m)', { exact: true }).fill('2'); await manualForm.getByLabel('奥行（Y寸法） (m)', { exact: true }).fill('3'); await manualForm.getByLabel('高さ・厚さ（Z寸法） (m)', { exact: true }).fill('.2');
            await manualForm.getByLabel('照合する図面', { exact: true }).selectOption(did); await manualForm.getByLabel('図面の頁', { exact: true }).fill('2');
            await manualForm.getByLabel('採用寸法の基準', { exact: true }).selectOption('shop'); await manualForm.getByLabel('標高の基準', { exact: true }).selectOption('top'); await manualForm.getByLabel('階基準からの標高 (m)', { exact: true }).fill('0');
            await manualForm.getByLabel('採用根拠', { exact: true }).fill('合成図2頁の未抽出土間を追加。FG1の再掲は計上しない');
            for (const box of await manualForm.getByRole('checkbox').all()) await box.check();
            await manualForm.getByRole('button', { name: '照合して確認済みにする', exact: true }).click();
            await manualForm.getByText('原図との照合を確認済みとして保存しました。積算を実行して数量を更新してください。').waitFor();
            assert.equal(members[1].source_drawing_id, did); assert.equal(members[1].source_page, 2); assert.equal(members[1].type, 'DOM');
            await page.screenshot({ path: path.join(out, `manual-dom-${width}.png`) });
            await dialog.getByRole('button', { name: '閉じる', exact: true }).click();
            await page.getByRole('button', { name: 'プロジェクトを承認して確定する', exact: true }).click();
            result.step = `${width}: coverage`;
            const coverageForm = page.getByRole('region', { name: '図面全体の照合', exact: true });
            await coverageForm.getByText('図面全体の照合が未完了です。').waitFor();
            assert(await page.getByRole('button', { name: '承認して確定する', exact: true }).isDisabled());
            assert.equal(await coverageForm.getByRole('link').count(), 2);
            await coverageForm.getByLabel('図面全体の照合根拠', { exact: true }).fill('全2頁を照合。土間の拾い漏れを追加し、基礎と土間のFG1再掲は1部材として計上。対象外範囲なし。');
            await coverageForm.getByRole('checkbox').check(); await coverageForm.getByRole('button', { name: '図面全体の照合を保存', exact: true }).click();
            await coverageForm.getByText('図面全体を照合済み。部材・図面を変更した場合は再照合が必要です。').waitFor();
            await page.waitForFunction(() => [...document.querySelectorAll('button')].some(button => button.textContent === '承認して確定する' && !button.disabled));
            await page.screenshot({ path: path.join(out, `drawing-coverage-${width}.png`) });
            result.cases.push({ width, passed: true, controls: layout, assertions: ['partial subtotal', 'high confidence review', 'missing dimension rejection', 'single save without confirmation', '1mm retained', 'raw AI retained', 'explicit level reference', 'server confirmation', 'manual DOM with source page', 'coverage required before approval', 'dimension and level evidence visible', 'tile and PDF candidates visible without auto-adoption', 'blank position rejected and explicit zero accepted'], mutations });
            await context.close();
        }
        assert.equal(result.errors.length, 0); assert.equal(result.unexpected_requests.length, 0); result.passed = true;
    } catch (error) { result.failure = error.stack; if (activePage && !activePage.isClosed()) {
        await activePage.screenshot({ path: path.join(out, 'failure.png') });
        result.failure_text = await activePage.locator('body').innerText();
    } throw error; }
    finally { await browser.close(); fs.writeFileSync(path.join(out, 'browser-result.json'), JSON.stringify(result, null, 2)); }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
