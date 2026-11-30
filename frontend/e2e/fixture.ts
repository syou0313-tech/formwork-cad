import { expect, type Page } from '@playwright/test';

export const projectName = 'ブラウザ試験用の合成案件';

export async function loginThroughUI(page: Page) {
    await page.goto('/login');
    try {
        await page.locator('#email').fill(process.env.E2E_EMAIL!, { timeout: 10000 });
        await page.locator('#password').fill(process.env.E2E_PASSWORD!, { timeout: 10000 });
    } catch {
        throw new Error('隔離利用者のログインフォームに入力できませんでした');
    }
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await expect(page).toHaveURL(/\/projects/, { timeout: 15000 });
}

export function seededProjectLink(page: Page) {
    return page.locator(`a[href="/projects/${process.env.E2E_PROJECT_ID}"]`);
}
