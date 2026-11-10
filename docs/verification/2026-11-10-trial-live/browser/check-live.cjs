/* Live UI verification. Customer content and diagnostics stay outside the repository. */
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const crypto = require('node:crypto');
const Module = require('node:module');
const assert = require('node:assert/strict');

const root = path.resolve(__dirname, '../../../..');
const front = path.join(root, 'frontend');
const projectId = 'a01dc7aa-9023-4851-8e38-3f90dfb133ed';
const floorId = '69fa89e1-57f7-4790-99db-61f8caa88392';
const trialBase = `/api/floors/${floorId}/local-trial-`;
const digest = value => crypto.createHash('sha256').update(value).digest('hex');
const canonical = value => Array.isArray(value)
  ? value.map(canonical).sort((a, b) => typeof a?.id === 'string' && typeof b?.id === 'string' ? a.id.localeCompare(b.id) : 0)
  : value && typeof value === 'object' ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => [k, canonical(v)])) : value;
const jsonDigest = value => digest(JSON.stringify(canonical(value)));

function permittedWrite(method, pathname, preparationEnabled) {
  return preparationEnabled && method === 'POST' && (
    pathname === trialBase + 'preview' || pathname === trialBase + 'preparations'
    || new RegExp('^' + trialBase + 'preparations/[0-9a-f-]{36}/revoke$').test(pathname)
  );
}

function safePath(pathname) {
  const words = new Set(['api', 'auth', 'me', 'login', 'refresh', 'projects', 'floors', 'members', 'drawings', 'pages', 'image', 'images', 'file', 'review', 'reading-review', 'reading-review-quantities', 'local-trial-preview', 'local-trial-preparations', 'approval', 'execute', 'revoke', 'admin', 'stats', 'ai-settings', 'settings', 'readiness', 'calculation', 'calculation-status', 'bottom-formwork', 'grids', 'openings', 'schedules', 'tasks', 'status', 'audit', 'cost', 'history', 'quantity', 'quantities', 'css2']);
  return pathname.split('/').map(part => !part || words.has(part) ? part : '<value>').join('/');
}

if (process.argv[2] === '--self-check') {
  const id = '00000000-0000-0000-0000-000000000000';
  for (const suffix of ['preview', 'preparations', `preparations/${id}/revoke`]) assert(permittedWrite('POST', trialBase + suffix, true));
  for (const suffix of [`preparations/${id}/approval`, `preparations/${id}/execute`, 'preview/execute', `preparations/${id}/revoke/extra`]) assert(!permittedWrite('POST', trialBase + suffix, true));
  assert(!permittedWrite('POST', trialBase + 'preview', false));
  assert(!permittedWrite('PATCH', trialBase + 'preparations', true));
  assert(!permittedWrite('POST', `/api/floors/${id}/local-trial-preview`, true));
  assert(!permittedWrite('PUT', `/api/members/${id}`, true));
  assert(!safePath('/api/projects/customer-name/uploads/private.pdf').includes('customer-name'));
  console.log('offline_write_guard_checks=12 passed; live_requests=0');
  process.exit(0);
}

const [sessionFile, privateDirectory, localUrl, publicUrl] = process.argv.slice(2);
assert(sessionFile && privateDirectory && localUrl && publicUrl, 'Usage: node check-live.cjs <private-session.json> <private-browser-directory> <local-origin> <public-origin>');
const privateDir = path.resolve(privateDirectory);
assert(privateDir.startsWith('/home/syou/backups/formwork-cad/'), 'Private artifacts must remain in the requested backup tree');
assert(!privateDir.startsWith(root + '/'));
const origins = [{ kind: 'local', url: new URL(localUrl).origin }, { kind: 'public', url: new URL(publicUrl).origin }];
assert(['localhost', '127.0.0.1'].includes(new URL(origins[0].url).hostname));
assert(new URL(origins[1].url).protocol === 'https:');
assert(/(?:\.|^)ngrok(?:-free)?\.(?:app|dev|io)$/.test(new URL(origins[1].url).hostname), 'Only the existing ngrok origin is accepted');
fs.mkdirSync(privateDir, { recursive: true, mode: 0o700 });
fs.chmodSync(privateDir, 0o700);
const privateSession = JSON.parse(fs.readFileSync(sessionFile, 'utf8'));
const req = Module.createRequire(path.join(front, 'package.json'));
const sourceTargets = ['app/projects/[id]/page.tsx', 'app/admin/page.tsx', 'components/SpreadsheetPanel.tsx', 'components/DrawingTraceModal.tsx', 'components/MemberInputReviewForm.tsx', 'features/reading-review/ReadingReview.tsx', 'features/reading-review/LocalTrialPreparation.tsx', 'features/reading-review/LocalTrialWorkflow.tsx', 'features/reading-review/TrialRegionSelector.tsx', 'services/api.ts'];
const sourceHashes = () => Object.fromEntries(sourceTargets.map(name => [name, digest(fs.readFileSync(path.join(front, 'src', name)))]));
const originalHashes = sourceHashes();
const report = {
  started_at: new Date().toISOString(), source_hashes: originalHashes, script_sha256: digest(fs.readFileSync(__filename)),
  checks: [], browser_requests: [], api_responses: [], page_errors: [], blocked_requests: [], fonts: [], font_responses: [], font_failures: [], ngrok_interstitials: [],
  snapshots: [], customer_artifacts_in_repository: false, authenticated_with_real_session: true, external_ai_approval_or_execution: false,
  preparation_posts: 0, preview_posts: 0, revoke_posts: 0, unintended_write_requests: 0, screenshots_private: 0,
};
const privateDiagnostics = { failures: [], page_errors: [], request_failures: [], preparations: [] };
let browser, currentStep = 'startup';
function writePrivate(name, value) {
  const file = path.join(privateDir, name);
  fs.writeFileSync(file, typeof value === 'string' ? value : JSON.stringify(value, null, 2) + '\n', { mode: 0o600 });
  fs.chmodSync(file, 0o600);
}
function cookiesFor(origin) {
  const raw = privateSession.cookies ?? privateSession.storageState?.cookies;
  assert(raw && typeof raw === 'object', 'Private session needs cookies');
  return (Array.isArray(raw) ? raw : Object.entries(raw).map(([name, value]) => ({ name, value }))).map(cookie => ({
    name: cookie.name, value: cookie.value, url: origin, httpOnly: cookie.httpOnly ?? true,
    secure: new URL(origin).protocol === 'https:', sameSite: cookie.sameSite ?? 'Lax',
  }));
}

(async () => {
  const { chromium, expect } = req('@playwright/test');
  browser = await chromium.launch({ executablePath: path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell'), headless: true, args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  for (const { kind, url } of origins) {
    for (const width of [1366, 1920]) {
      const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block' });
      await context.addCookies(cookiesFor(url));
      let preparationEnabled = false, createdPreparation = null, revoked = false;
      const record = name => report.checks.push({ origin: kind, width, name, passed: true });
      const routeRecord = request => ({ origin: kind, width, method: request.method(), path: safePath(new URL(request.url()).pathname) });
      await context.route('**/*', async route => {
        const request = route.request(), target = new URL(request.url());
        const sameOrigin = target.origin === url;
        const font = ['fonts.googleapis.com', 'fonts.gstatic.com'].includes(target.hostname);
        if (font && request.method() === 'GET') { report.fonts.push({ origin: kind, width, host: target.hostname }); return route.continue(); }
        const allowedWrite = sameOrigin && permittedWrite(request.method(), target.pathname, preparationEnabled);
        if (!sameOrigin || (request.method() !== 'GET' && !allowedWrite)) {
          report.blocked_requests.push(routeRecord(request));
          if (request.method() !== 'GET') report.unintended_write_requests++;
          return route.abort();
        }
        if (request.method() === 'POST') {
          if (target.pathname.endsWith('/local-trial-preview')) report.preview_posts++;
          else if (target.pathname.endsWith('/local-trial-preparations')) report.preparation_posts++;
          else if (target.pathname.endsWith('/revoke')) report.revoke_posts++;
          if (report.preparation_posts > 1) {
            report.blocked_requests.push(routeRecord(request)); report.unintended_write_requests++;
            return route.abort();
          }
        }
        if (target.pathname.startsWith('/api/')) report.browser_requests.push(routeRecord(request));
        return route.continue();
      });
      const page = await context.newPage();
      page.on('pageerror', error => {
        report.page_errors.push({ origin: kind, width, name: error.name, digest: digest(error.message) });
        privateDiagnostics.page_errors.push({ origin: kind, width, message: error.stack });
      });
      page.on('requestfailed', request => {
        const target = new URL(request.url());
        if (['fonts.googleapis.com', 'fonts.gstatic.com'].includes(target.hostname)) report.font_failures.push({ origin: kind, width, host: target.hostname });
        privateDiagnostics.request_failures.push({ ...routeRecord(request), error: request.failure()?.errorText });
      });
      page.on('response', response => {
        const target = new URL(response.url());
        if (target.origin === url && target.pathname.startsWith('/api/')) report.api_responses.push({ origin: kind, width, path: safePath(target.pathname), method: response.request().method(), status: response.status() });
        if (['fonts.googleapis.com', 'fonts.gstatic.com'].includes(target.hostname)) report.font_responses.push({ origin: kind, width, host: target.hostname, status: response.status() });
      });
      const screenshot = async name => {
        const file = path.join(privateDir, `${kind}-${width}-${name}.png`);
        await page.screenshot({ path: file }); fs.chmodSync(file, 0o600); report.screenshots_private++;
      };
      const getJson = async pathname => {
        const response = await context.request.get(url + pathname);
        report.api_responses.push({ origin: kind, width, path: safePath(pathname), method: 'GET', status: response.status(), inspection: true });
        assert(response.ok(), 'Read-only inspection request failed');
        return response.json();
      };
      try {
        currentStep = `${kind}-${width}-cad`;
        await page.goto(url + '/projects/' + projectId, { waitUntil: 'domcontentloaded', timeout: 60000 });
        const warning = page.getByRole('button', { name: /Visit Site|Visit site|サイトにアクセス|サイトへアクセス/ }).first();
        if (kind === 'public' && await warning.isVisible().catch(() => false)) {
          report.ngrok_interstitials.push({ width, detected: true }); await screenshot('ngrok-warning');
          await warning.click();
        } else report.ngrok_interstitials.push({ origin: kind, width, detected: false });
        await expect(page.getByRole('link', { name: '読取確認', exact: true })).toBeVisible({ timeout: 60000 });
        await expect(page.getByText('型枠工事の数量を拾うソフト', { exact: true })).not.toBeVisible({ timeout: 15000 });
        const project = await getJson('/api/projects/' + projectId);
        assert.equal(project.id, projectId);
        const floor = project.floors.find(item => item.id === floorId); assert(floor, 'Requested floor was not found');
        const floorButton = page.getByRole('button', { name: `${floor.name}に切替`, exact: true });
        if (await floorButton.getAttribute('aria-current') !== 'page') await floorButton.click();
        await expect(floorButton).toHaveAttribute('aria-current', 'page');
        const membersBefore = await getJson('/api/floors/' + floorId + '/members');
        await expect(page.getByRole('tab', { name: /^部材一覧/ })).toBeVisible();
        await expect(page.locator('canvas').first()).toBeVisible();
        await screenshot('cad'); record('cad-project-and-requested-floor');

        currentStep = `${kind}-${width}-bottom`;
        await page.getByRole('tab', { name: '底受け', exact: true }).click();
        await expect(page.getByLabel('底受け面積')).toBeVisible();
        await expect(page.getByLabel('底受け面積').getByRole('status')).not.toBeVisible({ timeout: 30000 });
        await screenshot('bottom'); record('bottom-tab');

        currentStep = `${kind}-${width}-input-review`;
        await page.getByRole('tab', { name: /^部材一覧/ }).click();
        const firstRow = page.locator('[data-ss-row]').first();
        await expect(firstRow).toBeVisible({ timeout: 30000 });
        await firstRow.click({ position: { x: 5, y: 8 } });
        await page.getByRole('button', { name: '🔍 原図と照合・入力を修正', exact: true }).click();
        const inputDialog = page.getByRole('dialog', { name: '図面と照合', exact: true });
        await expect(inputDialog).toBeVisible();
        await inputDialog.getByRole('region', { name: '採用入力と原図確認' }).scrollIntoViewIfNeeded();
        await expect(inputDialog.getByRole('button', { name: '入力を保存', exact: true })).toBeVisible();
        await screenshot('input-review');
        await inputDialog.getByRole('button', { name: '閉じる', exact: true }).click();
        await expect(inputDialog).not.toBeVisible(); record('input-review-open-and-cancel-without-save');

        currentStep = `${kind}-${width}-import`;
        await page.getByRole('button', { name: '図面ファイル取込を開く（JWW・PDF・画像・DXF）', exact: true }).click();
        await expect(page.getByRole('heading', { name: '📚 図面一括取込', exact: true })).toBeVisible();
        await screenshot('import');
        await page.keyboard.press('Escape');
        await expect(page.getByRole('heading', { name: '📚 図面一括取込', exact: true })).not.toBeVisible(); record('import-view-open-and-cancel-without-sending');

        currentStep = `${kind}-${width}-reading-review`;
        await page.getByRole('link', { name: '読取確認', exact: true }).click();
        await expect(page.getByRole('main', { name: '読取確認画面', exact: true })).toBeVisible({ timeout: 30000 });
        const floorSelect = page.getByRole('combobox', { name: '階', exact: true });
        if (await floorSelect.count()) { await floorSelect.selectOption(floorId); await expect(floorSelect).toHaveValue(floorId); }
        const panel = page.getByRole('region', { name: 'AI局所試験の準備情報', exact: true });
        await expect(panel).toBeVisible();
        const originalImage = page.getByRole('img', { name: '原図', exact: true });
        await expect(originalImage).toBeVisible({ timeout: 30000 });
        await expect.poll(() => originalImage.evaluate(img => img.complete && img.naturalWidth > 0), { timeout: 30000 }).toBe(true);
        await screenshot('reading-review'); record('reading-review-original-image-and-trial-panel');

        if (kind === 'public' && width === 1920) {
          currentStep = `${kind}-${width}-prepare-without-approval`;
          preparationEnabled = true;
          await panel.getByRole('radio', { name: /^小 / }).check();
          const selector = panel.getByLabel('局所試験の対象指定', { exact: true });
          await selector.getByText('キーボードで範囲を指定', { exact: true }).click();
          for (const [name, value] of [['左', '10'], ['上', '10'], ['右', '20'], ['下', '20']]) await selector.getByRole('spinbutton', { name: `範囲の${name}（%）` }).fill(value);
          await selector.getByRole('button', { name: '範囲を追加', exact: true }).click();
          await panel.getByRole('button', { name: '対象と原図の版を検査', exact: true }).click();
          const workflow = panel.getByRole('region', { name: '保存した試験準備', exact: true });
          await expect(workflow).toBeVisible({ timeout: 30000 }); record('original-version-preview-without-ai');
          const preparationResponse = page.waitForResponse(response => response.request().method() === 'POST' && new URL(response.url()).pathname === trialBase + 'preparations', { timeout: 60000 });
          await workflow.getByRole('button', { name: '指定範囲を切り出して保存', exact: true }).click();
          const preparedResponse = await preparationResponse; assert(preparedResponse.ok(), 'Preparation did not succeed');
          createdPreparation = await preparedResponse.json();
          assert(/^[a-f0-9-]{36}$/.test(createdPreparation.id) && Number.isSafeInteger(createdPreparation.generation) && createdPreparation.generation >= 1, 'Invalid preparation response');
          privateDiagnostics.preparations.push({ id: createdPreparation.id, generation: createdPreparation.generation });
          await expect(workflow).toContainText('状態：画像準備済み・未承認');
          const savedImage = workflow.getByRole('img', { name: '保存した試験画像1', exact: true });
          await expect.poll(() => savedImage.evaluate(img => img.complete && img.naturalWidth > 0), { timeout: 30000 }).toBe(true);
          await expect(workflow).toContainText('API小計の保守予約上限');
          await expect(workflow.getByRole('checkbox')).not.toBeChecked();
          await expect(workflow.getByRole('button', { name: 'この条件を承認', exact: true })).toBeDisabled();
          await expect(workflow.getByRole('button', { name: '承認した試験を実行', exact: true })).toBeDisabled();
          await workflow.scrollIntoViewIfNeeded(); await screenshot('prepared-unapproved'); record('saved-image-cost-and-unchecked-consent');
          await workflow.getByRole('button', { name: '準備と承認を取り消す', exact: true }).click();
          await expect(workflow).toContainText('状態：取消済み', { timeout: 30000 }); revoked = true;
          await screenshot('preparation-revoked'); record('prepared-trial-revoked-without-approval-or-execution');
        }

        currentStep = `${kind}-${width}-admin`;
        await page.goto(url + '/admin', { waitUntil: 'domcontentloaded', timeout: 60000 });
        await expect(page.getByRole('heading', { name: '管理者ダッシュボード', exact: true })).toBeVisible({ timeout: 30000 });
        await page.getByRole('button', { name: '📊 統計', exact: true }).click();
        await expect(page.getByText('総プロジェクト', { exact: true })).toBeVisible();
        await screenshot('admin'); record('admin-statistics');
        await page.getByRole('button', { name: '🤖 AI', exact: true }).click();
        await expect(page.getByRole('heading', { name: '図面AI読み取りの設定（APIキー）', exact: true })).toBeVisible();
        await screenshot('admin-ai'); record('admin-ai-settings-without-save');
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false); record('admin-no-horizontal-overflow');
        const projectAfter = await getJson('/api/projects/' + projectId);
        const membersAfter = await getJson('/api/floors/' + floorId + '/members');
        const unchanged = jsonDigest(project) === jsonDigest(projectAfter) && jsonDigest(membersBefore) === jsonDigest(membersAfter);
        report.snapshots.push({ origin: kind, width, project_before: jsonDigest(project), project_after: jsonDigest(projectAfter), members_before: jsonDigest(membersBefore), members_after: jsonDigest(membersAfter), unchanged });
        assert(unchanged, 'Project or members changed during read-only UI verification'); record('project-and-members-unchanged');
      } finally {
        if (createdPreparation && !revoked) {
          const pathname = trialBase + 'preparations/' + createdPreparation.id + '/revoke';
          assert(permittedWrite('POST', pathname, true));
          const response = await context.request.post(url + pathname, { data: { generation: createdPreparation.generation } });
          report.revoke_posts++;
          report.api_responses.push({ origin: kind, width, method: 'POST', path: safePath(pathname), status: response.status(), cleanup: true });
          report.cleanup_revoked = response.ok();
        }
        await context.close();
      }
    }
  }
  report.failed_api_responses = report.api_responses.filter(item => item.status >= 400);
  assert.equal(report.failed_api_responses.length, 0, 'API error responses were observed');
  assert.equal(report.page_errors.length, 0, 'Browser page errors were observed');
  assert.equal(report.unintended_write_requests, 0, 'An unintended write was blocked');
  assert.equal(report.blocked_requests.length, 0, 'Unexpected requests were blocked');
  assert.equal(report.preview_posts, 1); assert.equal(report.preparation_posts, 1); assert.equal(report.revoke_posts, 1);
  report.source_unchanged = JSON.stringify(originalHashes) === JSON.stringify(sourceHashes());
  assert(report.source_unchanged);
  report.exit_code = 0;
})().catch(error => {
  report.exit_code = 1; report.failure_step = currentStep; report.failure_digest = digest(error.stack ?? error.message);
  privateDiagnostics.failures.push({ step: currentStep, error: error.stack }); process.exitCode = 1;
}).finally(async () => {
  await browser?.close();
  report.finished_at = new Date().toISOString();
  report.failed_api_responses ??= report.api_responses.filter(item => item.status >= 400);
  writePrivate('diagnostics-private.json', privateDiagnostics);
  const output = path.join(__dirname, 'results.json');
  if (fs.existsSync(output)) fs.copyFileSync(output, path.join(__dirname, `previous-results-${Date.now()}.json`));
  fs.writeFileSync(output, JSON.stringify(report, null, 2) + '\n');
  console.log(JSON.stringify({ exit_code: report.exit_code, checks: report.checks.length, page_errors: report.page_errors.length, failed_api_responses: report.failed_api_responses.length, blocked_requests: report.blocked_requests.length, unintended_writes: report.unintended_write_requests, failure_step: report.failure_step }));
});
