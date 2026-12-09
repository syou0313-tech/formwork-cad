import { test, expect } from '@playwright/test';
import { calculateColumn, openColumnProject } from './isolated-project';

test.use({ viewport: { width: 1600, height: 950 }, trace: 'off' });

test('通り芯への吸着を保存し、整合性と部材ごとの控除内訳を確認する', async ({ page }) => {
    test.setTimeout(180_000);
    const project = await openColumnProject(page, '座標補正', 0.005);
    const grid = await page.request.post('/api/floors/' + project.floorId + '/grids', {
        data: { axis_type: 'X', label: 'X1', coordinate: 0 },
    });
    expect(grid.status()).toBe(200);

    const menu = page.getByLabel('その他の操作');
    await menu.click();
    page.once('dialog', dialog => dialog.accept());
    await page.getByRole('button', { name: /通り芯にぴったり合わせる/ }).click();
    await expect(page.getByText('補正完了: 1個の部材をスナップしました')).toBeVisible();
    const saved = await (await page.request.get('/api/projects/' + project.id)).json();
    expect(saved.floors[0].members[0].pos_x).toBe(0);
    expect(saved.floors[0].members[0].pos_z).toBe(1.75);

    const check = page.waitForResponse(res => new URL(res.url()).pathname.endsWith('/validate'));
    await page.getByRole('button', { name: /支えの過不足をしらべる/ }).click();
    const validation = await check;
    expect(validation.status()).toBe(200);
    const integrity = await validation.json();
    expect(integrity.not_checked).toEqual([]);
    expect(integrity.open).toBe(0);
    await expect(page.getByText(/検証完了: 梁の支えと架かり方/)).toBeVisible();
    const report = await calculateColumn(page);
    await report.getByRole('button', { name: '詳細データ' }).click();
    await report.getByRole('row').filter({ hasText: 'C1' }).getByRole('button', { name: '部材 C1 の監査情報を表示', exact: true }).click();
    await expect(report.getByRole('heading', { name: /控除内訳（検算用）.*C1/ })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(report).toBeHidden();
});
