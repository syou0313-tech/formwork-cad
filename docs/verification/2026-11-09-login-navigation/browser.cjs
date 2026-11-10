// frontend/ で実行。認証と案件の API は合成応答で遮断し、利用者の DB を変更しない。
const { chromium, expect } = require(require.resolve('@playwright/test', { paths: [process.cwd()] }));
const fs = require('node:fs');
const path = require('node:path');

const base = process.env.LOGIN_TEST_URL || 'http://127.0.0.1:3800';
const out = process.env.LOGIN_TEST_OUTPUT || path.join(__dirname, 'browser-results');
const executablePath = process.env.LOGIN_TEST_CHROMIUM;
const user = { id: 'synthetic', email: 'synthetic@example.invalid', full_name: 'ログイン検証', role: 'member', organization_id: 'synthetic' };

(async () => {
    fs.mkdirSync(out, { recursive: true });
    const browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
    const results = [];
    try {
        for (const width of [1366, 1920]) {
            for (const entry of ['home', 'direct']) {
                const context = await browser.newContext({
                    viewport: { width, height: 900 },
                    extraHTTPHeaders: { 'ngrok-skip-browser-warning': '1' },
                });
                const page = await context.newPage();
                const requests = [];
                const pageErrors = [];
                const unexpectedWrites = [];
                let acceptLogin = false;
                page.on('pageerror', error => pageErrors.push(error.message));
                page.on('request', request => {
                    const url = new URL(request.url());
                    if (url.origin === base && !url.pathname.startsWith('/_next/')) {
                        requests.push({ method: request.method(), path: url.pathname, document: request.isNavigationRequest() });
                    }
                });
                await page.route('**/api/**', async route => {
                    const request = route.request();
                    const url = new URL(request.url());
                    if (url.pathname === '/api/auth/login' && request.method() === 'POST') {
                        if (!acceptLogin) return route.fulfill({ status: 401, json: { detail: 'メールアドレスまたはパスワードが正しくありません' } });
                        await context.addCookies([{
                            name: 'access_token', value: 'synthetic-browser-only', url: base,
                            httpOnly: true, sameSite: 'Lax', secure: base.startsWith('https:'),
                        }]);
                        return route.fulfill({ json: { status: 'success', user } });
                    }
                    if (request.method() !== 'GET') {
                        unexpectedWrites.push({ method: request.method(), path: url.pathname });
                        return route.abort();
                    }
                    if (url.pathname === '/api/auth/me') return route.fulfill({ json: user });
                    if (url.pathname.replace(/\/$/, '') === '/api/projects') return route.fulfill({ json: { projects: [], total: 0 } });
                    if (url.pathname === '/api/health') return route.fulfill({ json: { status: 'healthy', db: 'connected' } });
                    return route.fulfill({ json: {} });
                });
                const result = { width, entry, passed: false, requests, pageErrors, unexpectedWrites };
                try {
                    if (entry === 'home') {
                        await page.goto(base + '/');
                        await page.locator('a[href="/projects"]').first().click();
                        await page.waitForURL('**/login?redirect=*');
                    } else {
                        await page.goto(base + '/login?redirect=%2Fprojects');
                    }
                    await page.getByLabel('メールアドレス', { exact: true }).fill(user.email);
                    await page.getByLabel('パスワード', { exact: true }).fill('synthetic-invalid-password');
                    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
                    await expect(page.getByText('メールアドレスまたはパスワードが正しくありません', { exact: false })).toBeVisible();
                    await expect(page).toHaveURL(/\/login\?/);
                    acceptLogin = true;
                    await page.getByLabel('パスワード', { exact: true }).fill('synthetic-valid-password');
                    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
                    await page.waitForURL(base + '/projects', { timeout: 10000 });
                    await expect(page.getByRole('heading', { name: /現場一覧/ })).toBeVisible();
                    await expect(page.getByText('現場がありません', { exact: true })).toBeVisible();
                    expect(requests.some(r => r.path === '/api/auth/me')).toBe(true);
                    await page.screenshot({ path: path.join(out, `${entry}-${width}.png`) });
                    expect(pageErrors).toEqual([]);
                    expect(unexpectedWrites).toEqual([]);
                    if (entry === 'home') expect(requests.some(r => r.path === '/projects' && r.document)).toBe(true);
                    result.passed = true;
                } catch (error) {
                    result.error = error.message;
                    result.finalPath = new URL(page.url()).pathname;
                    await page.screenshot({ path: path.join(out, `${entry}-${width}-failed.png`) }).catch(() => {});
                } finally {
                    results.push(result);
                    await context.close();
                    console.log(JSON.stringify({ width, entry, passed: result.passed, pageErrors: pageErrors.length, unexpectedWrites: unexpectedWrites.length }));
                }
            }
        }
    } finally {
        await browser.close();
        fs.writeFileSync(path.join(out, 'results.json'), JSON.stringify({ base, results }, null, 2) + '\n');
    }
    if (results.length !== 4 || results.some(result => !result.passed)) process.exitCode = 1;
})().catch(error => { console.error(error); process.exitCode = 1; });
