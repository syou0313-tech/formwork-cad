// All API traffic is synthetic or blocked. No real account, DB, AI, or drawings.
const puppeteer = require('/home/syou/node_modules/puppeteer');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const base = new URL(process.env.BASE_URL || 'http://127.0.0.1:3916');
assert(['localhost', '127.0.0.1'].includes(base.hostname));
const runLabel = process.env.RUN_LABEL || 'candidate';
assert(/^[a-z0-9-]+$/.test(runLabel));
const outputDir = path.join(__dirname, runLabel);
fs.mkdirSync(outputDir, { recursive: true });
const root = path.resolve(__dirname, '../../..');
const pid = '00000000-0000-4000-a000-000000009961';
const fid = '00000000-0000-4000-a000-000000009962';
const members = [0, 1].map(index => ({
  id: `00000000-0000-4000-a000-00000000996${index + 3}`, floor_id: fid,
  name: `合成柱 C${index + 1}`, code: `C${index + 1}`, type: 'COL',
  width: 0.5, depth: 0.5, height: 3, pos_x: index * 2, pos_y: 0, pos_z: 1.5,
  geometry: null, formwork_area: 6, formwork_area_sfcgal: 6,
  formwork_type: 'NORMAL', location_type: 'ABOVE_GROUND', confidence_score: 0.5,
}));
const project = { id: pid, name: '操作欄レイアウト合成検証', quantity_basis: 'design', settings: {},
  floors: [{ id: fid, name: '1F', elevation: 0, story_height: 3.5, members, grids: [] }] };
const result = { passed: false, synthetic: true, real_database_access: false, real_login: false,
  base_url: base.origin, run_label: runLabel,
  generated_at: new Date().toISOString(), cases: [], scroll_cases: [], page_errors: [], unexpected_mutations: [], checks: [], source_sha256: {} };
for (const file of ['frontend/src/components/SpreadsheetPanel.tsx',
  'frontend/src/components/spreadsheet/CalculationSummaryPanel.tsx',
  'frontend/src/components/spreadsheet/SpreadsheetTable.tsx',
  'frontend/src/components/spreadsheet/SpreadsheetTable.module.css',
  'frontend/src/app/projects/[id]/page.tsx',
  'frontend/src/components/spreadsheet/SpreadsheetToolbar.module.css', 'frontend/src/services/api.ts']) {
  result.source_sha256[file] = crypto.createHash('sha256').update(fs.readFileSync(path.join(root, file))).digest('hex');
}
const buildPath = path.join(root, 'frontend/.next/BUILD_ID');
result.local_candidate_build_id = fs.existsSync(buildPath) ? fs.readFileSync(buildPath, 'utf8').trim() : null;
result.build_id = process.env.SERVED_BUILD_ID || (runLabel === 'candidate' ? result.local_candidate_build_id : null);
result.build_id_source = process.env.SERVED_BUILD_ID ? 'provided-serving-build-id' : (runLabel === 'candidate' ? 'local-candidate-build-file' : 'not-provided');

(async () => {
  const browser = await puppeteer.launch({
    executablePath: '/home/syou/.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell',
    headless: true, args: ['--no-sandbox', '--disable-setuid-sandbox'],
  });
  try {
    for (const [width, height] of [[1366, 768], [1440, 900], [1920, 1080]]) {
      let sceneMembers = members;
      let sceneProject = project;
      const page = await browser.newPage();
      await page.setViewport({ width, height });
      await page.setCookie({ name: 'access_token', value: 'synthetic-toolbar-fixture', url: base.origin });
      page.on('pageerror', error => result.page_errors.push(error.message));
      await page.setRequestInterception(true);
      page.on('request', request => {
        const url = new URL(request.url());
        if (url.origin !== base.origin && !['data:', 'blob:'].includes(url.protocol)) return request.abort();
        if (!url.pathname.startsWith('/api/')) return request.continue();
        if (!['GET', 'OPTIONS'].includes(request.method())) {
          result.unexpected_mutations.push({ method: request.method(), path: url.pathname });
          return request.abort();
        }
        let data = {};
        if (url.pathname === '/api/auth/me') data = { id: 'synthetic-user', full_name: '合成検証', email: 'synthetic@example.invalid', role: 'owner', organization_id: 'synthetic-org' };
        else if (url.pathname === `/api/projects/${pid}`) data = sceneProject;
        else if (url.pathname.endsWith('/members')) data = { members: sceneMembers, total: sceneMembers.length };
        else if (url.pathname.endsWith('/grids')) data = { grids: [] };
        else if (url.pathname.endsWith('/readiness')) data = { items: [], summary: { errors: 0, warnings: 0, can_calculate: true }, next_action: null };
        else if (url.pathname.endsWith('/tasks/active')) data = { tasks: [], total: 0 };
        else if (url.pathname.endsWith('/calculation')) data = { total_formwork_area: 12, total_concrete_volume: 1.5, by_floor: {}, by_type: {}, details: [] };
        else if (url.pathname.endsWith('/bottom-formwork')) data = { rows: [], by_floor: [], summary: { member_count: 0, known_area_m2: 0, unavailable_count: 0, total_area_m2: 0 } };
        else if (url.pathname.endsWith('/openings')) data = [];
        return request.respond({ status: 200, contentType: 'application/json', body: JSON.stringify(data) });
      });
      const clickText = async (selector, text) => {
        const handle = await page.waitForFunction((selector, text) => Array.from(document.querySelectorAll(selector))
          .find(element => element.textContent.includes(text)), {}, selector, text);
        await handle.asElement().click();
      };
      const snapshot = async name => {
        await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
        const state = await page.evaluate(() => {
          const region = document.querySelector('[aria-label="部材一覧スプレッドシート"]');
          const panel = region.getBoundingClientRect();
          const toolbar = document.querySelector('[aria-label="部材一覧の操作"]');
          const summary = document.querySelector('[aria-label="積算結果と出力"]');
          const controls = [...toolbar.querySelectorAll('button, input, select, label'), ...summary.querySelectorAll('button, a')]
            .filter(element => element.getBoundingClientRect().width > 0 && getComputedStyle(element).visibility !== 'hidden');
          const failures = [];
          const rects = controls.map(element => {
            const r = element.getBoundingClientRect();
            const label = element.getAttribute('aria-label') || element.textContent.trim() || element.getAttribute('title') || element.type;
            if (r.left < panel.left - 1 || r.right > panel.right + 1 || r.top < panel.top - 1 || r.bottom > panel.bottom + 1 || r.right > innerWidth + 1 || r.bottom > innerHeight + 1) failures.push(`clipped:${label}`);
            const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            if (!hit || (!element.contains(hit) && !hit.contains(element))) failures.push(`covered:${label}`);
            const css = getComputedStyle(element);
            if (element.matches('button,a,label') && r.height - parseFloat(css.paddingTop) - parseFloat(css.paddingBottom) - parseFloat(css.borderTopWidth) - parseFloat(css.borderBottomWidth) > parseFloat(css.lineHeight) + 5) failures.push(`wrapped-label:${label}`);
            return { label, x: r.x, y: r.y, width: r.width, height: r.height };
          });
          for (let i = 0; i < controls.length; i++) for (let j = i + 1; j < controls.length; j++) {
            if (controls[i].contains(controls[j]) || controls[j].contains(controls[i])) continue;
            const a = rects[i], b = rects[j];
            if (Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x) > 1 && Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y) > 1) failures.push(`overlap:${a.label}/${b.label}`);
          }
          const bodyElement = region.querySelector('.spreadsheet-body');
          const body = bodyElement?.getBoundingClientRect();
          if (bodyElement && bodyElement.clientHeight < 35) failures.push('less-than-one-full-table-row');
          const main = document.querySelector('main').getBoundingClientRect();
          const rightPanel = document.querySelector('main + aside')?.getBoundingClientRect();
          if (rightPanel && rightPanel.right > innerWidth + 1) failures.push('right-property-panel-clipped');
          if (rightPanel && main.right > rightPanel.left + 1) failures.push('main-overlaps-property-panel');
          return { failures, controls: rects, panel: { width: panel.width, height: panel.height }, table_body_height: body?.height ?? null,
            table_client_height: bodyElement?.clientHeight ?? null,
            main: { left: main.left, right: main.right }, right_panel: rightPanel ? { left: rightPanel.left, right: rightPanel.right } : null };
        });
        const screenshot = `toolbar-${width}-${name}.png`;
        await page.screenshot({ path: path.join(outputDir, screenshot), fullPage: true });
        result.cases.push({ width, height, name, screenshot, ...state });
      };
      await page.goto(`${base.origin}/projects/${pid}`, { waitUntil: 'networkidle0', timeout: 60000 });
      await page.waitForSelector('[aria-label="全て選択"]');
      await page.waitForFunction(() => !Array.from(document.querySelectorAll('div')).some(element => element.classList.contains('z-[100]') && element.classList.contains('fixed')));
      await snapshot('normal');
      await page.click('[aria-label="全て選択"]');
      await snapshot('selected');
      await clickText('.spreadsheet-header label', 'AI検査官');
      await snapshot('selected-ai');
      await clickText('.spreadsheet-header button', '表を広げる');
      await snapshot('focused-selected-ai');
      await page.click('[aria-label="選択を全て解除"]');
      await snapshot('focused-ai');
      await clickText('.spreadsheet-header label', 'AI検査官');
      await snapshot('focused');
      await clickText('.spreadsheet-header button', '底受け');
      await page.waitForSelector('[aria-label="底受け面積"]');
      result.checks.push(`${width}:bottom-tab-clickable`);
      await clickText('.spreadsheet-header button', '部材一覧');
      await clickText('.spreadsheet-header button', '図面に戻る');
      await page.waitForSelector('canvas');
      result.checks.push(`${width}:selection-ai-focus-and-return-clickable`);
      await page.click('summary[aria-label="その他の操作"]');
      await page.click('button[title="3Dビューに切り替え"]');
      await page.click('summary[aria-label="その他の操作"]');
      await page.waitForFunction(() => document.querySelector('main canvas')
        && !document.querySelector('main canvas.upper-canvas')
        && !document.body.textContent.includes('Loading 3D Engine'));
      await snapshot('3d-normal');
      await page.click('summary[aria-label="その他の操作"]');
      await page.click('button[title="2Dビューに切り替え"]');
      await page.click('summary[aria-label="その他の操作"]');
      await page.waitForSelector('main canvas.upper-canvas');
      result.checks.push(`${width}:2d-3d-return`);
      if (width === 1366) {
        sceneMembers = Array.from({ length: 40 }, (_, index) => ({ ...members[index % 2],
          id: `synthetic-scroll-${index}`, name: `合成スクロール柱 ${index + 1}`, code: `SC${index + 1}` }));
        sceneProject = { ...project, floors: [{ ...project.floors[0], members: sceneMembers }] };
        await page.reload({ waitUntil: 'networkidle0' });
        await page.waitForFunction(() => document.querySelector('.spreadsheet-header')?.textContent.includes('(40)'));
        for (const [name, atEnd] of [['left-top', false], ['right-bottom', true], ['left-top-return', false]]) {
          await page.evaluate(atEnd => {
            const body = document.querySelector('.spreadsheet-body');
            body.scrollLeft = atEnd ? body.scrollWidth : 0;
            body.scrollTop = atEnd ? body.scrollHeight : 0;
          }, atEnd);
          await page.waitForFunction(atEnd => {
            const rows = [...document.querySelectorAll('[data-ss-row]')];
            return rows.some(row => Number(row.dataset.index) === (atEnd ? 39 : 0));
          }, {}, atEnd);
          await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
          const scroll = await page.evaluate(() => {
            const body = document.querySelector('.spreadsheet-body');
            const head = [...document.querySelectorAll('.spreadsheet-th')];
            const cells = [...document.querySelector('[data-ss-row]').querySelectorAll('[data-ss-cell]')];
            const columns = head.map((element, index) => {
              const h = element.getBoundingClientRect(), c = cells[index].getBoundingClientRect();
              return { label: element.textContent.trim(), header_x: h.x, cell_x: c.x, header_width: h.width, cell_width: c.width,
                aligned: Math.abs(h.x - c.x) < 1 && Math.abs(h.width - c.width) < 1 };
            });
            return { scroll_left: body.scrollLeft, scroll_top: body.scrollTop, scroll_width: body.scrollWidth,
              client_width: body.clientWidth, rendered_rows: [...document.querySelectorAll('[data-ss-row]')].map(row => Number(row.dataset.index)), columns };
          });
          result.scroll_cases.push({ name, ...scroll });
          await page.screenshot({ path: path.join(outputDir, `table-scroll-${name}.png`), fullPage: true });
        }
      }
      await page.close();
    }
    assert.deepEqual(result.unexpected_mutations, []);
    assert.deepEqual(result.page_errors, []);
    assert(result.scroll_cases.every(c => c.columns.every(column => column.aligned)), 'column headers and body cells must align after horizontal scroll');
    assert(result.scroll_cases[1].scroll_left > 0 && result.scroll_cases[1].scroll_top > 0, 'both scroll directions must move');
    assert(result.scroll_cases[1].rendered_rows.includes(39) && !result.scroll_cases[1].rendered_rows.includes(0), 'vertical virtualization must reach the last row');
    const failures = result.cases.flatMap(c => c.failures.map(f => `${c.width}/${c.name}:${f}`));
    assert.deepEqual(failures, []);
    result.passed = true;
  } catch (error) {
    result.error = error.message;
    process.exitCode = 1;
  } finally {
    fs.writeFileSync(path.join(outputDir, 'toolbar-result.json'), JSON.stringify(result, null, 2) + '\n');
    await browser.close();
  }
  console.log(JSON.stringify({ passed: result.passed, cases: result.cases.length, errors: result.page_errors,
    failures: result.cases.filter(c => c.failures.length).map(c => ({ width: c.width, name: c.name, failures: c.failures })), error: result.error }));
})();
