import { test, expect } from '@playwright/test';
import { openColumnProject } from './isolated-project';

test.use({ viewport: { width: 1366, height: 900 }, trace: 'off' });

test('部材表のダブルクリック編集はEscで破棄され、Enterで確定した名称は再読込後も残る', async ({ page }) => {
    const { memberId } = await openColumnProject(page, '部材表');
    const writes: string[] = [];
    page.on('request', req => {
        if (req.url().endsWith('/members/' + memberId) && req.method() !== 'GET') writes.push(req.method());
    });
    await expect(page.getByRole('tab', { name: /部材一覧 \(1\)/ })).toBeVisible();
    const row = page.locator('[data-row-id="' + memberId + '"]');
    const nameCell = row.locator('[data-editable-cell]').first();
    await expect(nameCell).toHaveText('C1');
    await nameCell.dblclick();
    const editor = row.getByTitle('値を編集');
    await editor.fill('破棄する名称');
    await editor.press('Escape');
    await expect(editor).toHaveValue('C1');
    expect(writes).toEqual([]);

    await nameCell.dblclick();
    await editor.fill('柱C1確定');
    const save = page.waitForResponse(res => res.url().endsWith('/members/' + memberId) && res.request().method() === 'PATCH');
    await editor.press('Enter');
    expect((await save).ok()).toBeTruthy();
    await page.reload();
    await expect(nameCell).toHaveText('柱C1確定');
    expect(writes).toEqual(['PATCH']);
});
