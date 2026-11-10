/* Read-only UI verification after the 2026-11-10 recovery.
 *
 * Derived from docs/verification/2026-11-10-trial-live/browser/check-live.cjs, with every
 * write removed: no trial preview, no preparation, no revoke, no login submit, no save.
 * The browser may only send GET. Anything else is aborted before it leaves the machine,
 * recorded, and fails the run. Customer content stays outside the repository.
 *
 *   node check-readonly.cjs --self-check
 *   node check-readonly.cjs --launch-check
 *   node check-readonly.cjs --session <private-session.json> --private-dir <dir under ~/backups/formwork-cad/>
 *        --origin local=http://localhost:3800 --origin public=https://<ngrok domain>
 *        [--widths 1366,1920] [--allow-image-cache-writes] [--ngrok-skip-header] [--label <name>]
 *   node check-readonly.cjs --rehearsal --session <file> --private-dir <dir> --origin rehearsal=http://127.0.0.1:<port> [--guard-probe]
 *
 * Exit code: 0 = all passed, 3 = passed but a page image was skipped (no cache file yet), 1 = failed.
 * --guard-probe (rehearsal only) deliberately attempts writes from the page to prove they are stopped; that run ends with 1.
 */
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
const chromePath = path.join(os.homedir(), '.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell');
const chromeArgs = ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'];
const fontHosts = ['fonts.googleapis.com', 'fonts.gstatic.com'];
const UUID = '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}';
const imagePath = new RegExp(`^/api/projects/${UUID}/drawings/(${UUID})/pages/(\\d+)/(image|thumbnail)$`);
const trialStatePath = new RegExp(`^/api/floors/${UUID}/local-trial-preparations/${UUID}(?:/images/\\d+)?$`);
const digest = value => crypto.createHash('sha256').update(value).digest('hex');
const canonical = value => Array.isArray(value)
  ? value.map(canonical).sort((a, b) => typeof a?.id === 'string' && typeof b?.id === 'string' ? a.id.localeCompare(b.id) : 0)
  : value && typeof value === 'object' ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => [k, canonical(v)])) : value;
const jsonDigest = value => digest(JSON.stringify(canonical(value)));

function safePath(pathname) {
  const words = new Set(['api', 'auth', 'me', 'login', 'logout', 'refresh', 'projects', 'floors', 'members', 'drawings', 'pages', 'image', 'images', 'thumbnail', 'file', 'review', 'reading-review', 'reading-review-quantities', 'local-trial-preview', 'local-trial-preparations', 'approval', 'execute', 'revoke', 'admin', 'users', 'stats', 'ai-settings', 'ai-config', 'ai-prompt', 'ai-status', 'unit-prices', 'master-data', 'settings', 'readiness', 'calculation', 'calculation-status', 'bottom-formwork', 'grids', 'openings', 'schedules', 'tasks', 'active', 'status', 'audit', 'cost', 'history', 'quantity', 'quantities', 'export', 'organizations', 'current', 'spatial-calc', 'operation-logs', 'snapshots', 'health', 'css2', '_next', 'static', 'chunks', 'css', 'media', 'app']);
  return pathname.split('/').map(part => !part || words.has(part) ? part : '<value>').join('/');
}

/** Decide what happens to one browser request. Only `continue` reaches the network. */
function decide(method, target, origin, options) {
  if (fontHosts.includes(target.hostname)) return method === 'GET' ? { action: 'continue', category: 'font' } : { action: 'abort', category: 'cross_origin' };
  if (options.kind === 'public' && method === 'GET' && (target.hostname === 'cdn.ngrok.com' || target.hostname.endsWith('.ngrok.com'))) return { action: 'continue', category: 'ngrok_asset' };
  if (target.origin !== origin) return { action: 'abort', category: 'cross_origin' };
  if (method !== 'GET' && method !== 'HEAD') {
    if (method === 'POST' && target.pathname === '/api/auth/refresh') return { action: 'abort', category: 'auth_refresh' };
    return { action: 'abort', category: 'write' };
  }
  // GET that changes server state: the page-image cache file and the trial status row.
  const image = imagePath.exec(target.pathname);
  if (image && !options.allowImageCacheWrites && !options.cachedImages.has(`${image[1]}/${image[2]}/${image[3]}`)) return { action: 'abort', category: 'uncached_image' };
  if (trialStatePath.test(target.pathname)) return { action: 'abort', category: 'trial_state_get' };
  return { action: 'continue', category: target.pathname.startsWith('/api/') ? 'api' : 'page' };
}

/** Page images whose server-side cache file already exists for the current original bytes. */
function cachedImageKeys(uploadsProjectDir) {
  const keys = new Set();
  if (!fs.existsSync(uploadsProjectDir)) return keys;
  const sums = new Map();
  for (const name of fs.readdirSync(uploadsProjectDir)) {
    const match = new RegExp(`^((${UUID})\\.[A-Za-z0-9]+)\\.p(\\d+)\\.([0-9a-f]{12})\\.(view-v2|thumb)\\.png$`).exec(name);
    if (!match) continue;
    const original = path.join(uploadsProjectDir, match[1]);
    if (!fs.existsSync(original)) continue;
    if (!sums.has(original)) sums.set(original, digest(fs.readFileSync(original)).slice(0, 12));
    if (sums.get(original) === match[4]) keys.add(`${match[2]}/${match[3]}/${match[5] === 'thumb' ? 'thumbnail' : 'image'}`);
  }
  return keys;
}

function selfCheck() {
  const origin = 'https://example.ngrok-free.dev';
  const id = '00000000-0000-0000-0000-000000000000';
  const other = '11111111-1111-1111-1111-111111111111';
  const base = { kind: 'public', allowImageCacheWrites: false, cachedImages: new Set([`${id}/1/image`]) };
  const run = (method, url, options = base) => decide(method, new URL(url, origin), origin, options);
  let count = 0;
  const same = (actual, action, category) => { assert.deepEqual(actual, { action, category }); count++; };
  for (const method of ['POST', 'PUT', 'PATCH', 'DELETE']) same(run(method, `/api/members/${id}`), 'abort', 'write');
  for (const suffix of ['local-trial-preview', 'local-trial-preparations', `local-trial-preparations/${id}/revoke`, `local-trial-preparations/${id}/approval`, `local-trial-preparations/${id}/execute`]) same(run('POST', `/api/floors/${id}/${suffix}`), 'abort', 'write');
  same(run('POST', '/api/auth/login'), 'abort', 'write');
  same(run('POST', '/api/auth/logout'), 'abort', 'write');
  same(run('POST', '/api/auth/refresh'), 'abort', 'auth_refresh');
  same(run('GET', `/api/projects/${id}`), 'continue', 'api');
  same(run('GET', '/login'), 'continue', 'page');
  same(run('GET', `/api/projects/${id}/drawings/${id}/pages/1/image?source_sha256=x`), 'continue', 'api');
  same(run('GET', `/api/projects/${id}/drawings/${other}/pages/1/image`), 'abort', 'uncached_image');
  same(run('GET', `/api/projects/${id}/drawings/${id}/pages/2/image`), 'abort', 'uncached_image');
  same(run('GET', `/api/projects/${id}/drawings/${id}/pages/1/thumbnail`), 'abort', 'uncached_image');
  same(run('GET', `/api/projects/${id}/drawings/${other}/pages/1/image`, { ...base, allowImageCacheWrites: true }), 'continue', 'api');
  same(run('GET', `/api/floors/${id}/local-trial-preparations/${id}`), 'abort', 'trial_state_get');
  same(run('GET', `/api/floors/${id}/local-trial-preparations/${id}/images/0`), 'abort', 'trial_state_get');
  same(run('GET', 'https://fonts.googleapis.com/css2?family=Inter'), 'continue', 'font');
  same(run('POST', 'https://fonts.googleapis.com/css2'), 'abort', 'cross_origin');
  same(run('GET', 'https://cdn.ngrok.com/static/x.js'), 'continue', 'ngrok_asset');
  same(run('GET', 'https://cdn.ngrok.com/static/x.js', { ...base, kind: 'local' }), 'abort', 'cross_origin');
  same(run('GET', 'https://api.anthropic.com/v1/messages'), 'abort', 'cross_origin');
  same(run('POST', 'https://api.anthropic.com/v1/messages'), 'abort', 'cross_origin');
  same(run('GET', 'https://other.ngrok-free.dev/api/projects'), 'abort', 'cross_origin');
  assert(!safePath('/api/projects/customer-name/uploads/private.pdf').includes('customer-name')); count++;
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'readonly-selfcheck-'));
  try {
    fs.writeFileSync(path.join(temporary, `${id}.pdf`), 'original');
    const prefix = digest('original').slice(0, 12);
    fs.writeFileSync(path.join(temporary, `${id}.pdf.p1.${prefix}.view-v2.png`), 'x');
    fs.writeFileSync(path.join(temporary, `${id}.pdf.p1.${prefix}.view.png`), 'x'); // old cache name is not used by the server
    fs.writeFileSync(path.join(temporary, `${id}.pdf.p2.000000000000.thumb.png`), 'x'); // stale bytes
    assert.deepEqual([...cachedImageKeys(temporary)], [`${id}/1/image`]); count++;
  } finally { fs.rmSync(temporary, { recursive: true, force: true }); }
  console.log(`offline_readonly_guard_checks=${count} passed; live_requests=0`);
}

async function launch() {
  const { chromium, expect } = Module.createRequire(path.join(front, 'package.json'))('@playwright/test');
  return { expect, browser: await chromium.launch({ executablePath: chromePath, headless: true, args: chromeArgs }) };
}

async function launchCheck() {
  const { browser } = await launch();
  const result = { browser_version: browser.version(), live_requests: 0, widths: {} };
  for (const width of [1366, 1920]) {
    const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block' });
    const page = await context.newPage();
    await page.goto('about:blank');
    result.widths[width] = await page.evaluate(() => ({ width: innerWidth, height: innerHeight, webgl2: !!document.createElement('canvas').getContext('webgl2') }));
    await context.close();
  }
  await browser.close();
  console.log(JSON.stringify(result));
}

function parseArguments(argv) {
  const options = { origins: [], widths: [1366, 1920], allowImageCacheWrites: false, ngrokSkipHeader: false, rehearsal: false, guardProbe: false, label: '' };
  for (let index = 0; index < argv.length; index++) {
    const name = argv[index];
    const value = () => { assert(index + 1 < argv.length, name + ' needs a value'); return argv[++index]; };
    if (name === '--session') options.session = value();
    else if (name === '--private-dir') options.privateDir = path.resolve(value());
    else if (name === '--origin') { const [kind, ...rest] = value().split('='); options.origins.push({ kind, url: new URL(rest.join('=')).origin }); }
    else if (name === '--widths') options.widths = value().split(',').map(Number);
    else if (name === '--label') options.label = value();
    else if (name === '--allow-image-cache-writes') options.allowImageCacheWrites = true;
    else if (name === '--ngrok-skip-header') options.ngrokSkipHeader = true;
    else if (name === '--rehearsal') options.rehearsal = true;
    else if (name === '--guard-probe') options.guardProbe = true;
    else assert.fail('Unknown argument ' + name);
  }
  assert(options.session && options.privateDir && options.origins.length, 'Usage: see the header of this file');
  assert(options.widths.length && options.widths.every(width => [1366, 1920].includes(width)), 'Widths are 1366 and/or 1920');
  assert(/^[a-z0-9-]{0,40}$/.test(options.label), 'Label is lowercase letters, digits, hyphen');
  assert(!options.privateDir.startsWith(root + path.sep) && options.privateDir !== root, 'Private artifacts must stay outside the repository');
  for (const { kind, url } of options.origins) {
    const target = new URL(url);
    if (options.rehearsal) {
      assert(kind === 'rehearsal' && options.origins.length === 1, 'A rehearsal takes exactly one rehearsal= origin');
      assert(['localhost', '127.0.0.1'].includes(target.hostname) && !['3800', '8800', ''].includes(target.port), 'A rehearsal must not point at the public stack');
    } else if (kind === 'local') assert(['localhost', '127.0.0.1'].includes(target.hostname), 'local= must be this machine');
    else if (kind === 'public') assert(target.protocol === 'https:' && /(?:\.|^)ngrok(?:-free)?\.(?:app|dev|io)$/.test(target.hostname), 'public= accepts only the existing ngrok origin');
    else assert.fail('Origin kind is local, public, or rehearsal');
  }
  assert(!options.guardProbe || options.rehearsal, 'The guard probe attempts writes and is only for a rehearsal stack');
  if (options.rehearsal) options.label ||= 'rehearsal';
  else assert(options.privateDir.startsWith('/home/syou/backups/formwork-cad/'), 'Private artifacts must remain in the backup tree');
  return options;
}

async function main(options) {
  fs.mkdirSync(options.privateDir, { recursive: true, mode: 0o700 });
  fs.chmodSync(options.privateDir, 0o700);
  const privateSession = JSON.parse(fs.readFileSync(options.session, 'utf8'));
  const expires = Date.parse(privateSession.expires_at_utc);
  const cachedImages = cachedImageKeys(path.join(root, 'backend/uploads/drawings', projectId));
  const report = {
    profile: 'read_only_ui_verification', started_at: new Date().toISOString(), script_sha256: digest(fs.readFileSync(__filename)),
    rehearsal: options.rehearsal, origins: options.origins.map(item => item.kind), widths: options.widths,
    image_policy: options.allowImageCacheWrites ? 'allow_cache_file_creation' : 'existing_cache_only', cached_image_keys: cachedImages.size,
    ngrok_skip_header: options.ngrokSkipHeader, checks: [], api_responses: [], asset_failures: [], page_errors: [], console_errors: 0,
    blocked: { write: [], auth_refresh: [], cross_origin: [], trial_state_get: [], uncached_image: [] },
    request_methods: {}, fonts: 0, ngrok_assets: 0, ngrok_interstitials: [], image_requests_sent: 0, snapshots: [], screenshots_private: 0,
    login_submitted: false, trial_preview_or_preparation: false, external_ai_approval_or_execution: false, customer_artifacts_in_repository: false,
  };
  const privateDiagnostics = { failures: [], page_errors: [], console_errors: [], request_failures: [] };
  const writePrivate = (name, value) => {
    const file = path.join(options.privateDir, name);
    fs.writeFileSync(file, typeof value === 'string' ? value : JSON.stringify(value, null, 2) + '\n', { mode: 0o600 });
    fs.chmodSync(file, 0o600);
  };
  const finish = () => {
    report.finished_at = new Date().toISOString();
    report.failed_checks = report.checks.filter(item => item.status === 'failed').length;
    report.skipped_checks = report.checks.filter(item => item.status === 'skipped').length;
    report.failed_api_responses = report.api_responses.filter(item => item.status >= 400);
    report.blocked_counts = Object.fromEntries(Object.entries(report.blocked).map(([name, items]) => [name, items.length]));
    report.unintended_write_requests = report.blocked.write.length + report.blocked.auth_refresh.length;
    const clean = report.failed_checks === 0 && report.page_errors.length === 0 && report.unintended_write_requests === 0
      && report.failed_api_responses.length === 0 && report.asset_failures.length === 0
      && report.blocked.cross_origin.length === 0 && report.blocked.trial_state_get.length === 0;
    report.exit_code = report.fatal ? 1 : !clean ? 1 : (report.skipped_checks || report.blocked.uncached_image.length) ? 3 : 0;
    writePrivate('diagnostics-private.json', privateDiagnostics);
    const output = path.join(__dirname, `results-readonly${options.label ? '-' + options.label : ''}.json`);
    if (fs.existsSync(output)) fs.copyFileSync(output, output.replace(/\.json$/, `-previous-${Date.now()}.json`));
    fs.writeFileSync(output, JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify({ exit_code: report.exit_code, checks: report.checks.length, failed_checks: report.failed_checks, skipped_checks: report.skipped_checks,
      page_errors: report.page_errors.length, failed_api_responses: report.failed_api_responses.length, unintended_writes: report.unintended_write_requests,
      blocked: report.blocked_counts, asset_failures: report.asset_failures.length, failed: report.checks.filter(item => item.status === 'failed').map(item => `${item.origin}-${item.width}-${item.name}`),
      fatal: report.fatal, result: output }));
    process.exitCode = report.exit_code;
  };
  let browser;
  try {
    assert(Number.isFinite(expires), 'Session file needs expires_at_utc');
    const cookieSource = privateSession.cookies;
    assert(cookieSource && typeof cookieSource.access_token === 'string' && Object.keys(cookieSource).length === 1, 'Session file must hold only the access_token cookie');
    report.session_minutes_left_at_start = Math.floor((expires - Date.now()) / 60000);
    assert(report.session_minutes_left_at_start >= 12, 'The maintenance cookie expires too soon; an expired cookie makes the page try POST /api/auth/refresh');
    const launched = await launch();
    browser = launched.browser;
    const { expect } = launched;
    report.browser_version = browser.version();

    const installGuard = (context, where, kind, url) => context.route('**/*', async route => {
      const request = route.request(), target = new URL(request.url());
      const decision = decide(request.method(), target, url, { kind, allowImageCacheWrites: options.allowImageCacheWrites, cachedImages });
      report.request_methods[request.method()] = (report.request_methods[request.method()] ?? 0) + 1;
      if (decision.action === 'abort') {
        report.blocked[decision.category].push({ ...where, method: request.method(), path: safePath(target.pathname) });
        return route.abort();
      }
      if (decision.category === 'font') report.fonts++;
      if (decision.category === 'ngrok_asset') report.ngrok_assets++;
      if (imagePath.test(target.pathname)) report.image_requests_sent++;
      if (options.ngrokSkipHeader && kind === 'public' && target.origin === url) return route.continue({ headers: { ...request.headers(), 'ngrok-skip-browser-warning': '1' } });
      return route.continue();
    });

    for (const { kind, url } of options.origins) {
      for (const width of options.widths) {
        for (const mode of ['anonymous', 'session']) {
          const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block' });
          if (mode === 'session') await context.addCookies([{ name: 'access_token', value: cookieSource.access_token, url, httpOnly: true, secure: new URL(url).protocol === 'https:', sameSite: 'Lax' }]);
          const where = { origin: kind, width, mode };
          const describe = request => ({ ...where, method: request.method(), path: safePath(new URL(request.url()).pathname) });
          await installGuard(context, where, kind, url);
          const page = await context.newPage();
          page.on('pageerror', error => {
            report.page_errors.push({ ...where, name: error.name, digest: digest(String(error.message)) });
            privateDiagnostics.page_errors.push({ ...where, message: error.stack });
          });
          page.on('console', message => { if (message.type() === 'error') { report.console_errors++; privateDiagnostics.console_errors.push({ ...where, text: message.text().slice(0, 500) }); } });
          page.on('requestfailed', request => privateDiagnostics.request_failures.push({ ...describe(request), error: request.failure()?.errorText }));
          page.on('response', response => {
            const target = new URL(response.url());
            if (target.origin !== url) return;
            if (target.pathname.startsWith('/api/')) report.api_responses.push({ ...where, path: safePath(target.pathname), method: response.request().method(), status: response.status() });
            else if (response.status() >= 400) report.asset_failures.push({ ...where, path: safePath(target.pathname), status: response.status() });
          });
          const screenshot = async name => {
            const file = path.join(options.privateDir, `${kind}-${width}-${name}.png`);
            await page.screenshot({ path: file }); fs.chmodSync(file, 0o600); report.screenshots_private++;
          };
          const getJson = async pathname => {
            const response = await context.request.get(url + pathname, options.ngrokSkipHeader && kind === 'public' ? { headers: { 'ngrok-skip-browser-warning': '1' } } : {});
            report.api_responses.push({ ...where, path: safePath(pathname), method: 'GET', status: response.status(), inspection: true });
            assert(response.ok(), 'Read-only inspection request failed');
            return response.json();
          };
          const passInterstitial = async () => {
            const warning = page.getByRole('button', { name: /Visit Site|Visit site|サイトにアクセス|サイトへアクセス/ }).first();
            const detected = kind === 'public' && await warning.isVisible({ timeout: 5000 }).catch(() => false);
            report.ngrok_interstitials.push({ ...where, detected });
            if (detected) { await screenshot(`${mode}-ngrok-warning`); await warning.click(); }
          };
          const done = new Set();
          const section = async (name, needs, body) => {
            if (needs.some(item => !done.has(item))) { report.checks.push({ ...where, name, status: 'failed', reason: 'prerequisite_failed' }); return; }
            const blockedBefore = report.blocked.uncached_image.length;
            try {
              const outcome = await body();
              const skipped = outcome === 'skipped' || report.blocked.uncached_image.length > blockedBefore;
              report.checks.push({ ...where, name, status: skipped ? 'skipped' : 'passed', ...(skipped ? { reason: 'page_image_cache_absent' } : {}) });
              done.add(name);
            } catch (error) {
              report.checks.push({ ...where, name, status: 'failed', failure_digest: digest(String(error.stack ?? error.message)) });
              privateDiagnostics.failures.push({ ...where, name, error: String(error.stack ?? error.message) });
              await screenshot(`failed-${mode}-${name}`).catch(() => undefined);
            }
          };
          try {
            if (mode === 'anonymous') {
              await section('login-screen', [], async () => {
                await page.goto(url + '/login', { waitUntil: 'domcontentloaded', timeout: 60000 });
                await passInterstitial();
                await expect(page.getByText('ログインして続行してください', { exact: true })).toBeVisible({ timeout: 60000 });
                // The start-up splash shows the same product name for about a second.
                await expect(page.getByText('型枠工事の数量を拾うソフト', { exact: true })).not.toBeVisible({ timeout: 15000 });
                await expect(page.getByRole('heading', { name: '型枠積算CAD', exact: true }).last()).toBeVisible();
                await expect(page.locator('#email')).toBeVisible();
                await expect(page.locator('#password')).toBeVisible();
                await expect(page.getByRole('button', { name: 'ログイン', exact: true })).toBeVisible();
                await expect(page.locator('#email')).toHaveValue('');
                assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
                await screenshot('login');
              });
              await section('unauthenticated-project-redirects-to-login', ['login-screen'], async () => {
                await page.goto(url + '/projects/' + projectId, { waitUntil: 'domcontentloaded', timeout: 60000 });
                await expect(page).toHaveURL(/\/login\?redirect=/, { timeout: 30000 });
                await expect(page.getByRole('button', { name: 'ログイン', exact: true })).toBeVisible({ timeout: 30000 });
              });
              continue;
            }
            let project, floor, membersBefore;
            await section('session-is-accepted', [], async () => {
              const me = await getJson('/api/auth/me');
              assert(['owner', 'admin'].includes(me.role), 'The maintenance session cannot open the admin screen');
            });
            await section('cad-project-and-requested-floor', ['session-is-accepted'], async () => {
              await page.goto(url + '/projects/' + projectId, { waitUntil: 'domcontentloaded', timeout: 60000 });
              await passInterstitial();
              await expect(page.getByRole('link', { name: '読取確認', exact: true })).toBeVisible({ timeout: 60000 });
              await expect(page.getByText('型枠工事の数量を拾うソフト', { exact: true })).not.toBeVisible({ timeout: 15000 });
              project = await getJson('/api/projects/' + projectId);
              assert.equal(project.id, projectId);
              floor = project.floors.find(item => item.id === floorId); assert(floor, 'Requested floor was not found');
              const floorButton = page.getByRole('button', { name: `${floor.name}に切替`, exact: true });
              if (await floorButton.getAttribute('aria-current') !== 'page') await floorButton.click();
              await expect(floorButton).toHaveAttribute('aria-current', 'page');
              membersBefore = await getJson('/api/floors/' + floorId + '/members');
              await expect(page.getByRole('tab', { name: /^部材一覧/ })).toBeVisible();
              await expect(page.locator('canvas').first()).toBeVisible();
              await screenshot('cad');
            });
            await section('bottom-tab', ['cad-project-and-requested-floor'], async () => {
              await page.getByRole('tab', { name: '底受け', exact: true }).click();
              await expect(page.getByLabel('底受け面積')).toBeVisible();
              await expect(page.getByLabel('底受け面積').getByRole('status')).not.toBeVisible({ timeout: 30000 });
              await screenshot('bottom');
            });
            await section('input-review-open-and-close-without-save', ['cad-project-and-requested-floor'], async () => {
              await page.getByRole('tab', { name: /^部材一覧/ }).click();
              const firstRow = page.locator('[data-ss-row]').first();
              await expect(firstRow).toBeVisible({ timeout: 30000 });
              await firstRow.click({ position: { x: 5, y: 8 } });
              await page.getByRole('button', { name: '🔍 原図と照合・入力を修正', exact: true }).click();
              const inputDialog = page.getByRole('dialog', { name: '図面と照合', exact: true });
              await expect(inputDialog).toBeVisible();
              await inputDialog.getByRole('region', { name: '採用入力と原図確認' }).scrollIntoViewIfNeeded();
              await expect(inputDialog.getByRole('button', { name: '入力を保存', exact: true })).toBeVisible();
              await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => undefined);
              await screenshot('input-review');
              await inputDialog.getByRole('button', { name: '閉じる', exact: true }).click();
              await expect(inputDialog).not.toBeVisible();
            });
            await section('import-view-open-and-close-without-sending', ['cad-project-and-requested-floor'], async () => {
              await page.getByRole('button', { name: '図面ファイル取込を開く（JWW・PDF・画像・DXF）', exact: true }).click();
              await expect(page.getByRole('heading', { name: '📚 図面一括取込', exact: true })).toBeVisible();
              await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => undefined);
              await screenshot('import');
              await page.keyboard.press('Escape');
              await expect(page.getByRole('heading', { name: '📚 図面一括取込', exact: true })).not.toBeVisible();
            });
            await section('reading-review-and-trial-panel-display-only', ['session-is-accepted'], async () => {
              const link = page.getByRole('link', { name: '読取確認', exact: true });
              if (done.has('cad-project-and-requested-floor') && await link.isVisible().catch(() => false)) await link.click();
              else await page.goto(url + '/projects/' + projectId + '/review', { waitUntil: 'domcontentloaded', timeout: 60000 });
              await expect(page.getByRole('main', { name: '読取確認画面', exact: true })).toBeVisible({ timeout: 30000 });
              const floorSelect = page.getByRole('combobox', { name: '階', exact: true });
              if (await floorSelect.count()) { await floorSelect.selectOption(floorId); await expect(floorSelect).toHaveValue(floorId); }
              const panel = page.getByRole('region', { name: 'AI局所試験の準備情報', exact: true });
              await expect(panel).toBeVisible({ timeout: 30000 });
              // Display only: no size choice, no region, no version check, no preparation.
              await expect(page.getByRole('region', { name: '保存した試験準備', exact: true })).toHaveCount(0);
              const blockedBefore = report.blocked.uncached_image.length;
              await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => undefined);
              if (report.blocked.uncached_image.length > blockedBefore) { await screenshot('reading-review-image-skipped'); return 'skipped'; }
              const originalImage = page.getByRole('img', { name: '原図', exact: true });
              await expect(originalImage).toBeVisible({ timeout: 30000 });
              await expect.poll(() => originalImage.evaluate(img => img.complete && img.naturalWidth > 0), { timeout: 30000 }).toBe(true);
              await screenshot('reading-review');
            });
            await section('admin-statistics-and-ai-settings-without-save', ['session-is-accepted'], async () => {
              await page.goto(url + '/admin', { waitUntil: 'domcontentloaded', timeout: 60000 });
              await expect(page.getByRole('heading', { name: '管理者ダッシュボード', exact: true })).toBeVisible({ timeout: 30000 });
              await page.getByRole('button', { name: '📊 統計', exact: true }).click();
              await expect(page.getByText('総プロジェクト', { exact: true })).toBeVisible();
              await screenshot('admin');
              await page.getByRole('button', { name: '🤖 AI', exact: true }).click();
              await expect(page.getByRole('heading', { name: '図面AI読み取りの設定（APIキー）', exact: true })).toBeVisible();
              await screenshot('admin-ai');
              assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
            });
            await section('project-and-members-unchanged', ['cad-project-and-requested-floor'], async () => {
              const projectAfter = await getJson('/api/projects/' + projectId);
              const membersAfter = await getJson('/api/floors/' + floorId + '/members');
              const unchanged = jsonDigest(project) === jsonDigest(projectAfter) && jsonDigest(membersBefore) === jsonDigest(membersAfter);
              report.snapshots.push({ ...where, project_before: jsonDigest(project), project_after: jsonDigest(projectAfter), members_before: jsonDigest(membersBefore), members_after: jsonDigest(membersAfter), unchanged });
              assert(unchanged, 'Project or members changed while the read-only check was running');
            });
          } finally {
            await page.waitForTimeout(500).catch(() => undefined);
            await context.close();
          }
        }
      }
    }
    if (options.guardProbe) {
      const { url } = options.origins[0];
      const context = await browser.newContext({ viewport: { width: 1366, height: 900 }, serviceWorkers: 'block' });
      const before = Object.fromEntries(Object.entries(report.blocked).map(([name, items]) => [name, items.length]));
      await installGuard(context, { origin: 'rehearsal', width: 1366, mode: 'guard-probe' }, 'rehearsal', url);
      const page = await context.newPage();
      await page.goto(url + '/login', { waitUntil: 'domcontentloaded', timeout: 60000 });
      const zero = '00000000-0000-0000-0000-000000000000';
      const attempts = await page.evaluate(async id => {
        const outcome = {};
        outcome.fetch_post = await fetch('/api/auth/logout', { method: 'POST' }).then(() => 'sent', () => 'stopped');
        outcome.fetch_refresh = await fetch('/api/auth/refresh', { method: 'POST' }).then(() => 'sent', () => 'stopped');
        outcome.xhr_put = await new Promise(resolve => { const xhr = new XMLHttpRequest(); xhr.open('PUT', '/api/members/' + id); xhr.onload = () => resolve('sent'); xhr.onerror = () => resolve('stopped'); xhr.send('{}'); });
        outcome.fetch_delete = await fetch('/api/members/' + id, { method: 'DELETE' }).then(() => 'sent', () => 'stopped');
        outcome.beacon_queued = navigator.sendBeacon('/api/auth/logout', 'x');
        outcome.uncached_image = await new Promise(resolve => { const img = new Image(); img.onload = () => resolve('sent'); img.onerror = () => resolve('stopped'); img.src = `/api/projects/${id}/drawings/${id}/pages/1/image`; });
        outcome.trial_state = await fetch(`/api/floors/${id}/local-trial-preparations/${id}`).then(() => 'sent', () => 'stopped');
        outcome.cross_origin = await fetch('https://example.invalid/collect', { mode: 'no-cors' }).then(() => 'sent', () => 'stopped');
        return outcome;
      }, zero);
      await page.waitForTimeout(1000);
      await context.close();
      report.guard_probe = { attempts, newly_blocked: Object.fromEntries(Object.entries(report.blocked).map(([name, items]) => [name, items.length - before[name]])) };
    }
    report.session_minutes_left_at_end = Math.floor((expires - Date.now()) / 60000);
  } catch (error) {
    report.fatal = String(error.message).split('\n')[0].slice(0, 200);
    privateDiagnostics.failures.push({ name: 'fatal', error: String(error.stack ?? error.message) });
  } finally {
    await browser?.close().catch(() => undefined);
    finish();
  }
}

if (process.argv[2] === '--self-check') selfCheck();
else if (process.argv[2] === '--launch-check') launchCheck().catch(error => { console.error(String(error.message).split('\n')[0]); process.exit(1); });
else main(parseArguments(process.argv.slice(2)));
