import { randomUUID } from 'node:crypto';
import { resolve } from 'node:path';
import { expect, test } from '@playwright/test';
import { isolatedCredentials } from './isolated-project';

test('保管したPDFの用途をキーボードで開き、未分類の頁も確認できる', async ({ page }) => {
    const credentials = isolatedCredentials();
    await page.goto('/login');
    await page.locator('#email').fill(credentials.email);
    await page.getByLabel('パスワード', { exact: true }).fill(credentials.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await expect(page).toHaveURL(/\/projects$/);
    await page.getByPlaceholder(/現場名/).fill('資料確認 ' + randomUUID());
    await page.getByRole('button', { name: '作成して開始' }).click();
    await expect(page).toHaveURL(/\/projects\/[\da-f-]+$/);
    await page.getByRole('button', { name: /図面を保管する/ }).first().click();
    await page.getByLabel('＋ 選択またはドロップ', { exact: true }).setInputFiles(resolve('e2e/fixtures/material-plan.pdf'));
    const show = page.getByRole('button', { name: '資料の種類・頁を確認' });
    await expect(show).toHaveAttribute('aria-expanded', 'false');
    const writes: string[] = [];
    page.on('request', request => {
        if (request.method() !== 'GET' && new URL(request.url()).pathname.includes('/drawings')) writes.push(request.method());
    });
    const reading = page.waitForResponse(response => new URL(response.url()).pathname.endsWith('/reading-plan'));
    await show.focus();
    await page.keyboard.press('Enter');
    const response = await reading;
    expect(response.status()).toBe(200);
    expect(new URL(response.url()).searchParams.get('allow_ai')).toBe('false');
    const rows = page.getByRole('region', { name: '各頁の用途と確認先' }).getByRole('row');
    await expect(rows).toHaveCount(3);
    await expect(rows.nth(1)).toContainText('伏図');
    await expect(rows.nth(2)).toContainText('人が確認');
    await page.keyboard.press('Space');
    await expect(show).toHaveAttribute('aria-expanded', 'false');
    expect(writes).toEqual([]);
});
