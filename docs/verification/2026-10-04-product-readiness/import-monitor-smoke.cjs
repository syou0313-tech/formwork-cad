// Synthetic browser verification: every API is mocked/blocked; no real account or DB.
const puppeteer = require('/home/syou/node_modules/puppeteer');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');

const base = new URL(process.env.BASE_URL || 'http://127.0.0.1:3914');
assert(['127.0.0.1', 'localhost'].includes(base.hostname), 'Use a local candidate server');
const output = __dirname;
const root = path.resolve(__dirname, '../../..');
const pid = '00000000-0000-4000-a000-000000009921';
const fid = '00000000-0000-4000-a000-000000009922';
const taskId = '00000000-0000-4000-a000-000000009923';
const drawingId = '00000000-0000-4000-a000-000000009925';
const member = {
  id: '00000000-0000-4000-a000-000000009924', floor_id: fid, name: '合成柱 C1',
  type: 'COL', width: 0.5, depth: 0.5, height: 3, pos_x: 0, pos_y: 0, pos_z: 1.5,
  geometry: null, formwork_area: 6, formwork_area_sfcgal: 6,
  formwork_type: 'NORMAL', location_type: 'ABOVE_GROUND',
};
const project = {
  id: pid, name: '取込監視・通信復帰の合成検証', quantity_basis: 'design', settings: {},
  floors: [{ id: fid, name: '1F', elevation: 0, story_height: 3.5, members: [member], grids: [] }],
};
const result = {
  passed: false, synthetic: true, real_database_access: false, real_login: false,
  checks: [], page_errors: [], unexpected_mutations: [], task_reads: 0,
  hanging_request_failures: [],
  maximum_concurrent_task_reads: 0, screenshots: [],
  build_id: fs.readFileSync(path.join(root, 'frontend/.next/BUILD_ID'), 'utf8').trim(),
  source_sha256: {},
};
for (const file of [
  'frontend/src/services/importTaskWatcher.ts',
  'frontend/src/services/api.ts',
  'frontend/src/components/ImportProgressCard.tsx',
  'frontend/src/components/AIVisionImportPanel.tsx',
  'frontend/src/features/import-wizard/ImportWizard.tsx',
  'frontend/src/store/useProjectStore.ts',
  'frontend/src/components/CalculationModal.tsx',
  'frontend/src/components/spreadsheet/BottomFormworkPanel.tsx',
]) {
  result.source_sha256[file] = crypto.createHash('sha256')
    .update(fs.readFileSync(path.join(root, file))).digest('hex');
}

(async () => {
  const browser = await puppeteer.launch({
    executablePath: process.env.CHROME_PATH
      || '/home/syou/.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell',
    headless: true, args: ['--no-sandbox', '--disable-setuid-sandbox'],
  });
  let stage = 'offline';
  let inFlight = 0;
  const activeTaskRequests = new Set();
  const hangingTaskRequests = new Map();
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 1440, height: 900 });
    await page.setCookie({ name: 'access_token', value: 'synthetic-monitor-fixture', url: base.origin });
    await page.evaluateOnNewDocument(({ taskId, projectId, floorId }) => {
      sessionStorage.setItem('formwork.activeImportTask', JSON.stringify({
        taskId, projectId, floorId, startedAt: Date.now(),
      }));
    }, { taskId, projectId: pid, floorId: fid });
    page.on('pageerror', error => result.page_errors.push(error.message));
    const finishRequest = request => {
      if (activeTaskRequests.delete(request)) inFlight -= 1;
      const hangingSince = hangingTaskRequests.get(request);
      if (hangingSince !== undefined) {
        hangingTaskRequests.delete(request);
        result.hanging_request_failures.push({
          error: request.failure()?.errorText || 'finished', elapsed_ms: Date.now() - hangingSince,
        });
      }
    };
    page.on('requestfinished', finishRequest);
    page.on('requestfailed', finishRequest);
    await page.setRequestInterception(true);
    page.on('request', async request => {
      const url = new URL(request.url());
      if (url.origin !== base.origin && !['data:', 'blob:'].includes(url.protocol)) {
        return request.abort();
      }
      if (!url.pathname.startsWith('/api/')) return request.continue();
      if (!['GET', 'OPTIONS'].includes(request.method())) {
        result.unexpected_mutations.push({ method: request.method(), path: url.pathname });
        return request.abort();
      }
      let data = {};
      if (url.pathname === `/api/spatial-calc/tasks/${taskId}`) {
        result.task_reads += 1;
        activeTaskRequests.add(request);
        inFlight += 1;
        result.maximum_concurrent_task_reads = Math.max(result.maximum_concurrent_task_reads, inFlight);
        if (stage === 'offline') return request.abort('internetdisconnected');
        if (stage === 'timeout') {
          // Leave this intercepted API request unanswered. The actual XHR must time out.
          hangingTaskRequests.set(request, Date.now());
          return;
        }
        // Longer than the 2-second poll interval: a second request must not overlap.
        if (stage === 'recovered') {
          await new Promise(resolve => setTimeout(resolve, 3500));
          data = { status: 'RUNNING', result: { progress: 60, phase: 'AI_EXTRACT', message: '合成タスク：解析中' } };
        } else if (stage === 'recovered-after-timeout') {
          data = { status: 'RUNNING', result: { progress: 75, phase: 'AI_EXTRACT', message: '合成タスク：通信復帰後も解析中' } };
        } else {
          data = { status: 'COMPLETED', result: { progress: 100, phase: 'DONE', members_created: 1, message: '合成タスク：完了' } };
        }
        return request.respond({ status: 200, contentType: 'application/json', body: JSON.stringify(data) });
      }
      if (url.pathname === '/api/auth/me') data = {
        id: 'synthetic-user', full_name: '合成検証', email: 'synthetic@example.invalid',
        role: 'owner', organization_id: 'synthetic-org',
      };
      else if (url.pathname === `/api/projects/${pid}`) data = project;
      else if (url.pathname.endsWith('/members')) data = { members: [member], total: 1 };
      else if (url.pathname.endsWith('/grids')) data = { grids: [] };
      else if (url.pathname.endsWith('/readiness')) data = { items: [], summary: { errors: 0, warnings: 0, can_calculate: true }, next_action: null };
      else if (url.pathname.endsWith('/tasks/active')) data = { tasks: [], total: 0 };
      else if (url.pathname.endsWith('/drawings')) data = {
        drawings: [{ id: drawingId, filename: '合成図面.pdf', page_count: 1, size_bytes: 1000 }], total: 1,
      };
      else if (url.pathname.endsWith('/schedules')) data = { schedules: [], total: 0 };
      else if (url.pathname.endsWith('/calculation')) data = { total_formwork_area: 6, total_concrete_volume: 0.75, by_floor: {}, by_type: {}, details: [] };
      else if (url.pathname.includes('operation-log')) data = { logs: [], total: 0 };
      return request.respond({ status: 200, contentType: 'application/json', body: JSON.stringify(data) });
    });

    await page.goto(`${base.origin}/projects/${pid}`, { waitUntil: 'networkidle0', timeout: 45000 });
    await page.waitForFunction(() => document.body.textContent.includes('進捗を確認できません'));
    await page.waitForFunction(() => !Array.from(document.querySelectorAll('div')).some(
      element => element.classList.contains('z-[100]') && element.classList.contains('fixed'),
    ));
    const warning = await page.$eval('[role="status"]', element => element.textContent);
    assert(warning.includes('同じ図面を再取込しないで'));
    assert(warning.includes('接続が戻ると自動で確認'));
    assert(!warning.includes('処理が詰まっている'));
    assert.equal(await page.evaluate(() => document.body.textContent.includes('System Error:')), false);
    await page.screenshot({ path: path.join(output, 'import-monitor-offline.png'), fullPage: true });
    result.screenshots.push('import-monitor-offline.png');
    result.checks.push('offline-visible-without-declaring-task-failed', 'do-not-reimport-warning', 'no-global-polling-error-toast');

    // The usual wizard must resume the same job, not expose another upload during the outage.
    await page.click('button[aria-label="図面ファイル取込を開く（JWW・PDF・画像・DXF）"]');
    await page.waitForFunction(() => document.body.textContent.includes('このウィザードを閉じても取込は続き'));
    assert.equal(await page.evaluate(() => {
      const heading = Array.from(document.querySelectorAll('h2'))
        .find(element => element.textContent.includes('図面一括取込'));
      return heading.parentElement.parentElement.querySelector('input[type="file"]') === null;
    }), true);
    await page.screenshot({ path: path.join(output, 'import-monitor-wizard-resumed.png'), fullPage: true });
    result.screenshots.push('import-monitor-wizard-resumed.png');
    await page.click('button[title="閉じる（実行中の取込は右下カードで追えます）"]');
    result.checks.push('wizard-reopen-resumes-existing-task-without-upload');

    // The legacy single-page route must also refuse another import for the same project.
    await page.evaluate(() => Array.from(document.querySelectorAll('summary'))
      .find(element => element.textContent.includes('詳細な操作')).click());
    await page.click('button[aria-label="AI Vision Import（1頁ずつ）を開く"]');
    await page.waitForSelector(`option[value="${drawingId}"]`);
    const storedSelect = await page.$(`select:has(option[value="${drawingId}"])`);
    await storedSelect.select(drawingId);
    const runButton = await page.waitForFunction(() => Array.from(document.querySelectorAll('button'))
      .find(element => element.textContent.includes('AI解析を開始')));
    assert.equal(await runButton.evaluate(element => element.disabled), true);
    await runButton.asElement().click();
    assert.equal(result.unexpected_mutations.length, 0);
    await page.screenshot({ path: path.join(output, 'import-monitor-duplicate-blocked.png'), fullPage: true });
    result.screenshots.push('import-monitor-duplicate-blocked.png');
    await page.click('button[title="閉じる（解析中でも進捗は右下カードで追えます）"]');
    result.checks.push('legacy-reimport-disabled-during-unavailable-task');

    stage = 'recovered';
    await page.waitForFunction(() => document.body.textContent.includes('合成タスク：解析中'));
    assert.equal(await page.$('[role="status"]'), null);
    await page.screenshot({ path: path.join(output, 'import-monitor-recovered.png'), fullPage: true });
    result.screenshots.push('import-monitor-recovered.png');
    assert.equal(result.maximum_concurrent_task_reads, 1);
    result.checks.push('same-task-recovers-without-reimport', 'single-poll-request-despite-slow-response');

    stage = 'timeout';
    await page.waitForFunction(() => document.body.textContent.includes('進捗を確認できません'), { timeout: 25000 });
    assert.equal(await page.evaluate(() => document.body.textContent.includes('合成タスク：解析中')), true);
    assert.equal(await page.evaluate(() => document.body.textContent.includes('System Error:')), false);
    assert.equal(result.hanging_request_failures.length, 1);
    assert(result.hanging_request_failures[0].elapsed_ms >= 14000);
    assert(result.hanging_request_failures[0].elapsed_ms < 22000);
    assert.equal(result.maximum_concurrent_task_reads, 1);
    await page.screenshot({ path: path.join(output, 'import-monitor-timeout.png'), fullPage: true });
    result.screenshots.push('import-monitor-timeout.png');
    result.checks.push('hung-status-request-times-out-and-keeps-last-progress');

    stage = 'recovered-after-timeout';
    await page.waitForFunction(() => document.body.textContent.includes('合成タスク：通信復帰後も解析中'));
    assert.equal(await page.$('[role="status"]'), null);
    result.checks.push('status-poll-retries-after-timeout-and-recovers');

    stage = 'completed';
    await page.waitForFunction(() => document.body.textContent.includes('合成タスク：完了'));
    assert.equal(await page.evaluate(() => sessionStorage.getItem('formwork.activeImportTask')), null);
    await page.screenshot({ path: path.join(output, 'import-monitor-completed.png'), fullPage: true });
    result.screenshots.push('import-monitor-completed.png');
    result.checks.push('completed-task-clears-tracking-bookmark');
    assert.deepEqual(result.unexpected_mutations, []);
    assert.deepEqual(result.page_errors, []);
    result.checks.push('no-API-mutation', 'no-page-errors', 'all-API-mocked-and-external-origins-blocked');
    result.passed = true;
  } catch (error) {
    result.error = error.message;
    throw error;
  } finally {
    fs.writeFileSync(path.join(output, 'import-monitor-result.json'), JSON.stringify(result, null, 2) + '\n');
    await browser.close();
  }
  console.log(JSON.stringify({ passed: result.passed, checks: result.checks, task_reads: result.task_reads }));
})().catch(error => { console.error(error.message); process.exitCode = 1; });
