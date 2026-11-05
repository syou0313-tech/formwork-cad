// Local compiled UI with synthetic API only. This is not human or live AI acceptance.
const path = require('node:path');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const { chromium } = require(path.resolve(__dirname, '../../../frontend/node_modules/@playwright/test'));
const base = new URL(process.env.BASE_URL || 'http://127.0.0.1:3916');
assert(['localhost', '127.0.0.1'].includes(base.hostname));
const label = process.env.RUN_LABEL || 'candidate';
assert(/^[a-z0-9-]+$/.test(label));
const out = path.join(__dirname, label);
fs.mkdirSync(out, { recursive: true });
const pid = '00000000-0000-4000-a000-000000009961';
const fid = '00000000-0000-4000-a000-000000009962';
const mid = '00000000-0000-4000-a000-000000009963';
const wall = { id: mid, floor_id: fid, name: '合成壁 W1', type: 'WAL',
  width: 5, depth: .2, height: 3, pos_x: 0, pos_y: 0, pos_z: 1.5,
  geometry: null, formwork_area: 30, formwork_area_sfcgal: 30,
  formwork_type: 'NORMAL', location_type: 'ABOVE_GROUND', confidence_score: 1 };
const project = { id: pid, name: '開口操作 合成検証', quantity_basis: 'design',
  settings: { small_opening_threshold_m2: .2 },
  floors: [{ id: fid, name: '1F', elevation: 0, story_height: 3.5, members: [wall], grids: [] }] };
const result = { passed: false, synthetic_api: true, real_login: false, human_acceptance: false,
  base_url: base.origin, run_label: label, build_id: process.env.SERVED_BUILD_ID || null,
  cases: [], errors: [], unexpected_requests: [], generated_at: new Date().toISOString() };

(async () => {
  const browser = await chromium.launch({
    executablePath: '/home/syou/.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell',
    headless: true, args: ['--no-sandbox', '--disable-setuid-sandbox'],
  });
  try {
    for (const width of [1366, 1920]) {
      const context = await browser.newContext({ viewport: { width, height: 900 } });
      await context.addCookies([{ name: 'access_token', value: 'synthetic-opening-fixture', url: base.origin }]);
      const page = await context.newPage();
      page.on('pageerror', error => result.errors.push(error.message));
      let openings = [1, 2].map(n => ({ id: `opening-${n}`, member_id: mid,
        type: 'WINDOW', name: `W${n}`, shape: 'rect', width: .7, height: .7,
        offset_x: .5, offset_z: .5, area: .49, is_deducted: true,
        placement_warning: '他の開口と位置が重複しています。個別に位置を修正してください' }));
      const mutations = [];
      let failList = false;
      let scopeBlocked = false;
      let approvalPayload = null;
      await page.route('**/*', async route => {
        const request = route.request();
        const url = new URL(request.url());
        if (url.origin !== base.origin && !['data:', 'blob:'].includes(url.protocol)) return route.abort();
        if (!url.pathname.startsWith('/api/')) return route.continue();
        let data = {};
        if (request.method() === 'PUT' && url.pathname === '/api/openings/opening-2') {
          const payload = request.postDataJSON();
          mutations.push({ method: 'PUT', payload });
          openings = openings.map(o => ({ ...o, ...(o.id === 'opening-2' ? payload : {}), placement_warning: null }));
          data = openings[1];
        } else if (request.method() === 'POST' && url.pathname.endsWith('/approve')) {
          approvalPayload = request.postDataJSON();
          data = { locked_member_count: 1 };
        } else if (!['GET', 'OPTIONS'].includes(request.method())) {
          result.unexpected_requests.push({ method: request.method(), path: url.pathname });
          return route.abort();
        } else if (url.pathname === '/api/auth/me') data = { id: 'synthetic-user', full_name: '合成検証', email: 'test@example.invalid', role: 'owner', organization_id: 'synthetic-org' };
        else if (url.pathname === `/api/projects/${pid}`) data = project;
        else if (url.pathname.endsWith('/members')) data = { members: [wall], total: 1 };
        else if (url.pathname.endsWith('/grids')) data = { grids: [] };
        else if (url.pathname.endsWith('/openings')) {
          if (failList) return route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: '合成の一覧読込失敗' }) });
          data = { openings, total: openings.length, member_type: 'WAL', warning: null, type_notice: null,
            is_quantity_reflected: true, ignored_count: 0, small_opening_threshold_m2: .2 };
        } else if (url.pathname.endsWith('/calculation-scope')) data = {
          version: '1', fingerprint: 'synthetic-current', adopted_basis: 'saved_standard',
          issues: [{code: 'test-scope', level: scopeBlocked ? 'blocker' : 'review', member_id: mid,
            member_name: '合成壁 W1', message_ja: scopeBlocked ? '入力寸法の食い違いが未解決です' : '円形開口を多角形近似で計算しています',
            hint_ja: '元図と別途計算書を確認してください'}],
          summary: {blockers: scopeBlocked ? 1 : 0, reviews: scopeBlocked ? 0 : 1,
            can_approve: !scopeBlocked, requires_scope_review: !scopeBlocked},
        };
        else if (url.pathname.endsWith('/readiness')) data = { items: [], summary: { errors: 0, warnings: 0, can_calculate: true }, next_action: null };
        else if (url.pathname.endsWith('/tasks/active')) data = { tasks: [], total: 0 };
        else if (url.pathname.endsWith('/calculation')) data = { total_formwork_area: 30, total_concrete_volume: 3, by_floor: {}, by_type: {}, details: [] };
        else if (url.pathname.endsWith('/bottom-formwork')) data = { rows: [], by_floor: [], summary: { member_count: 0, known_area_m2: 0, unavailable_count: 0, total_area_m2: 0 } };
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(data) });
      });
      await page.goto(`${base.origin}/projects/${pid}`, { waitUntil: 'networkidle' });
      await page.locator('[aria-label="全て選択"]').click();
      const panel = page.getByRole('complementary', { name: '合成壁 W1 のプロパティ' });
      await panel.getByText('案件の控除閾値: 0.2m²', { exact: false }).waitFor();
      assert.equal(await panel.getByText('0.49m² （控除）', { exact: false }).count(), 2);
      await panel.getByRole('button', { name: 'W2を編集', exact: true }).click();
      const form = panel.getByRole('group', { name: '開口を編集', exact: true });
      assert.equal(await form.getByLabel('幅 (m)', { exact: true }).inputValue(), '0.7');
      await form.getByLabel('位置X (m)', { exact: true }).fill('2.5');
      await form.getByRole('button', { name: '変更を保存', exact: true }).click();
      await panel.getByText('位置 X: 2.5m / Z: 0.5m', { exact: true }).waitFor();
      assert.equal(mutations.length, 1);
      assert.equal(mutations[0].payload.offset_x, 2.5);
      assert.equal(mutations[0].payload.width, .7);
      assert.equal(await panel.getByText('他の開口と位置が重複しています。個別に位置を修正してください', { exact: true }).count(), 0);
      await panel.getByRole('button', { name: '+ 追加', exact: true }).click();
      const add = panel.getByRole('group', { name: '開口を追加', exact: true });
      await add.getByLabel('幅 (m)', { exact: true }).fill('0');
      await add.getByRole('button', { name: '開口を追加', exact: true }).click();
      await page.getByText('幅は0より大きい数値で入力してください', { exact: true }).waitFor();
      assert.equal(mutations.length, 1);
      const layout = await add.evaluate(element => {
        const panel = element.closest('aside').getBoundingClientRect();
        const controls = [...element.querySelectorAll('input,select,button')].map(e => {
          const r = e.getBoundingClientRect();
          return { label: e.id || e.textContent, left: r.left, right: r.right,
            visible_width: r.width, inside: r.left >= panel.left && r.right <= panel.right && r.width > 30 };
        });
        return { panel_right: panel.right, viewport: innerWidth, controls };
      });
      assert(layout.panel_right <= width);
      assert(layout.controls.every(control => control.inside));
      await page.screenshot({ path: path.join(out, `opening-${width}-validation.png`) });
      await panel.getByRole('button', { name: 'キャンセル', exact: true }).click();
      failList = true;
      await page.reload({ waitUntil: 'networkidle' });
      await page.locator('[aria-label="全て選択"]').click();
      await panel.getByText('開口部（取得失敗）', { exact: true }).waitFor();
      assert.equal(await panel.getByText('開口はありません', { exact: true }).count(), 0);
      failList = false;
      await panel.getByRole('button', { name: '再読み込み', exact: true }).click();
      await panel.getByRole('button', { name: 'W2を編集', exact: true }).waitFor();
      await page.getByRole('button', { name: 'プロジェクトを承認して確定する', exact: true }).click();
      const approve = page.getByRole('button', { name: '承認して確定する', exact: true });
      const reviewReason = page.getByLabel('対応範囲外の条件を採用する根拠（必須）');
      await reviewReason.waitFor();
      assert(await approve.isDisabled());
      await reviewReason.fill('合成の円形開口計算書と照合しました');
      assert(await approve.isDisabled());
      await page.getByRole('checkbox', { name: '対象と根拠を確認し、保存済み数量を採用する', exact: false }).check();
      assert(await approve.isEnabled());
      await page.screenshot({ path: path.join(out, `approval-${width}-review.png`) });
      await approve.click();
      await page.getByText('承認しました（安全率 1・凍結 1 部材）', {exact:true}).waitFor();
      assert.deepEqual(approvalPayload.scope_review, {fingerprint:'synthetic-current', reason:'合成の円形開口計算書と照合しました'});
      assert.equal(approvalPayload.scope_fingerprint, 'synthetic-current');
      scopeBlocked = true;
      await page.getByRole('button', { name: 'プロジェクトを承認して確定する', exact: true }).click();
      await page.getByText('入力寸法の食い違いが未解決です', {exact:true}).waitFor();
      assert(await approve.isDisabled());
      assert.equal(await page.getByRole('checkbox', {name:'対象と根拠を確認し、保存済み数量を採用する', exact:false}).count(), 0);
      await page.screenshot({ path: path.join(out, `approval-${width}-blocked.png`) });
      result.cases.push({ width, checks: ['threshold', 'saved-status', 'edit-payload', 'warning-cleared',
        'zero-rejected', 'controls-fit', 'load-failure-distinct', 'retry-recovers',
        'scope-reason-required','scope-selection-required','scope-payload','unresolved-blocked'], mutations, layout });
      await context.close();
    }
    assert.equal(result.errors.length, 0);
    assert.equal(result.unexpected_requests.length, 0);
    result.passed = true;
  } finally {
    fs.writeFileSync(path.join(out, 'opening-browser-result.json'), JSON.stringify(result, null, 2));
    await browser.close();
  }
  console.log(JSON.stringify({ passed: result.passed, cases: result.cases.length, checks: result.cases.reduce((n, c) => n + c.checks.length, 0) }));
})().catch(error => { console.error(error); process.exitCode = 1; });
