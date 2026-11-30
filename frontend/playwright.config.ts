import { defineConfig, devices } from '@playwright/test';

const baseURL = 'http://127.0.0.1:3838';
const apiURL = 'http://127.0.0.1:8838';

if (process.env.PLAYWRIGHT_BASE_URL !== baseURL || process.env.E2E_API_URL !== apiURL ||
    !process.env.E2E_EMAIL || !process.env.E2E_PASSWORD) {
    throw new Error('隔離環境から実行してください。手順は e2e/README.md にあります');
}

export default defineConfig({
    testDir: './e2e',
    globalSetup: './e2e/seed.ts',
    timeout: 60 * 1000,
    expect: {
        timeout: 10 * 1000,
    },
    fullyParallel: false,
    forbidOnly: !!process.env.CI,
    retries: process.env.CI ? 2 : 0,
    workers: 1,
    reporter: 'list',
    use: {
        baseURL,
        screenshot: 'only-on-failure',
    },
    projects: [
        {
            name: 'chromium',
            use: { ...devices['Desktop Chrome'] },
        },
    ],
    webServer: {
        command: 'npm run dev -- --hostname 127.0.0.1 --port 3838',
        url: baseURL,
        env: {
            BACKEND_INTERNAL_URL: apiURL,
            NEXT_PUBLIC_API_URL: '',
            NEXT_TELEMETRY_DISABLED: '1',
        },
        reuseExistingServer: false,
        timeout: 120 * 1000,
    },
});
