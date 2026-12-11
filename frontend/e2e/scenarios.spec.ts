import { test, expect } from '@playwright/test';
import { calculateColumn, createColumnProject, isolatedCredentials } from './isolated-project';

test.use({ viewport: { width: 1600, height: 950 }, trace: 'off' });

test('ログインして案件を選び、平面・立体を切り替えて積算モードを確認する', async ({ page }) => {
    test.setTimeout(180_000);
    const credentials = isolatedCredentials();
    await page.goto('/login');
    await page.locator('#email').fill(credentials.email);
    await page.getByLabel('パスワード', { exact: true }).fill(credentials.password);
    await page.getByRole('button', { name: 'ログイン', exact: true }).click();
    await expect(page).toHaveURL(/\/projects$/);
    const project = await createColumnProject(page, '画面操作');
    await page.reload();
    await page.getByTestId('project-card').filter({ hasText: project.name }).getByRole('link').click();
    await expect(page).toHaveURL(new RegExp('/projects/' + project.id + '$'));

    const menu = page.getByLabel('その他の操作');
    await expect(page.locator('canvas.upper-canvas')).toBeVisible();
    await menu.click();
    await page.getByRole('button', { name: /3D表示に切り替える/ }).click();
    // GPUのない試験機でも、照明を含むWebGLの実描画が終わるまで待つ。
    await expect(page.getByText('部材凡例')).toBeVisible({ timeout: 90_000 });
    await expect(page.locator('canvas[data-engine^="three.js"]')).toBeVisible();
    await page.getByRole('button', { name: 'ズームリセット' }).click();
    await menu.click();
    await page.getByRole('button', { name: /2D表示に切り替える/ }).click();
    await expect(page.locator('canvas.upper-canvas')).toBeVisible();

    const report = await calculateColumn(page);
    const modes = report.getByTitle('計算モードを選択');
    for (const mode of ['net', 'diff', 'standard']) {
        const response = page.waitForResponse(res => res.url().includes('/calculation?mode=' + mode) && res.ok());
        await modes.selectOption(mode);
        await response;
        await expect(modes).toHaveValue(mode);
        if (mode === 'diff') {
            const summary = report.getByRole('region', { name: '型枠面積の差分分析' });
            await expect(summary).toContainText('標準 11.20 m² − 実質 11.20 m² ＝ 差分 0.00 m²');
        } else {
            await expect(report.getByRole('row').filter({ hasText: '1F' })).toContainText('2.24');
        }
    }
    await page.keyboard.press('Escape');
    await expect(report).toBeHidden();
});
