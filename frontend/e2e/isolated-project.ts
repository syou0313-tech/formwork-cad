import { randomUUID } from 'node:crypto';
import { expect, type Page } from '@playwright/test';

export function isolatedCredentials() {
    const origin = new URL(process.env.PLAYWRIGHT_BASE_URL ?? 'about:blank');
    if (!['127.0.0.1', 'localhost', '[::1]'].includes(origin.hostname) || origin.protocol !== 'http:'
        || !origin.port || ['3800', '3840', '8800'].includes(origin.port)) {
        throw new Error('PLAYWRIGHT_BASE_URL にローカルの隔離環境を指定してください');
    }
    const email = process.env.E2E_EMAIL;
    const password = process.env.E2E_PASSWORD;
    if (!email || !password) throw new Error('専用の E2E_EMAIL と E2E_PASSWORD を設定してください');
    return { email, password };
}

export async function loginForTest(page: Page) {
    const login = await page.request.post('/api/auth/login', { data: isolatedCredentials() });
    expect(login.status()).toBe(200);
}

export async function createColumnProject(page: Page, label: string, x = 0) {
    const name = label + ' ' + randomUUID();
    const response = await page.request.post('/api/projects', { data: { name } });
    expect(response.status()).toBe(200);
    const project = await response.json();
    const floorId: string = project.floors[0].id;
    const member = await page.request.post('/api/floors/' + floorId + '/members', { data: {
        type: 'COL', name: 'C1', width: 0.8, depth: 0.8, height: 3.5,
        pos_x: x, pos_y: 0, pos_z: 1.75,
    } });
    expect(member.status()).toBe(200);
    return { id: project.id as string, name, floorId, memberId: (await member.json()).id as string };
}

export async function openColumnProject(page: Page, label: string, x = 0) {
    await loginForTest(page);
    const project = await createColumnProject(page, label, x);
    await page.goto('/projects/' + project.id);
    await expect(page.getByRole('heading', { name: project.name, exact: true })).toBeVisible();
    return project;
}

export async function calculateColumn(page: Page) {
    await page.getByRole('button', { name: '積算を実行', exact: true }).click();
    const report = page.getByRole('dialog', { name: '積算結果レポート' });
    const total = report.getByRole('heading', { name: '型枠総面積', exact: true }).locator('..');
    // 柱の周長 3.2m × 高さ 3.5m。
    await expect(total).toContainText('11.20', { timeout: 90_000 });
    return report;
}
