import { test, expect, type Page } from '@playwright/test';
import ExcelJS from 'exceljs';
import { calculateColumn, createColumnProject, openColumnProject } from './isolated-project';

test.use({ viewport: { width: 1366, height: 900 }, trace: 'off' });

test('別の画面の金物変更を保護し、再読込と案件切替後も積算内訳の数量を保つ', async ({ page, context }) => {
    test.setTimeout(180_000);
    const a = await openColumnProject(page, '金物');
    const b = await createColumnProject(page, '別案件');
    const url = '/api/projects/' + a.id;
    const select = async (tab: Page, project: typeof a) => {
        await tab.locator('[data-row-id="' + project.memberId + '"] [data-editable-cell]').nth(1).click();
        await expect(tab.getByLabel('タラップの数量')).toBeVisible();
    };
    const save = async (tab: Page, name: string, value: string, status: number) => {
        const field = tab.getByLabel(name + 'の数量');
        await field.fill(value);
        const saved = tab.waitForResponse(r => r.url().endsWith(url) && r.request().method() === 'PUT');
        await field.press('Enter');
        expect((await saved).status()).toBe(status);
        await expect(tab.getByText('保存中…', { exact: true })).toBeHidden();
    };
    const other = await context.newPage();
    await other.goto('/projects/' + a.id);
    await select(other, a);
    await select(page, a);
    await save(page, 'タラップ', '3', 200);
    await save(other, 'マンホール', '2', 409);
    await other.close();
    await page.reload();
    await select(page, a);
    await expect(page.getByLabel('タラップの数量')).toHaveValue('3');
    await expect(page.getByLabel('マンホールの数量')).toHaveValue('0');
    await save(page, 'マンホール', '2', 200);
    await page.goto('/projects/' + b.id);
    await select(page, b);
    await expect(page.getByLabel('タラップの数量')).toHaveValue('0');
    await page.goto('/projects/' + a.id);
    await select(page, a);
    await expect(page.getByLabel('マンホールの数量')).toHaveValue('2');
    const start = Date.now();
    await calculateColumn(page);
    console.log('積算結果表示までのミリ秒', Date.now() - start);
    const exported = await page.request.get(url + '/export/internal-breakdown');
    expect(exported.status()).toBe(200);
    const book = new ExcelJS.Workbook();
    await book.xlsx.load(new Uint8Array(await exported.body()).buffer);
    const actual: unknown[][] = [];
    book.getWorksheet('内訳書')!.eachRow(row => {
        if (['タラップ', 'マンホール'].includes(row.getCell(2).text)) {
            actual.push([row.getCell(2).text, row.getCell(4).value, row.getCell(5).text]);
        }
    });
    expect(actual.sort()).toEqual([['タラップ', 3, '箇所'], ['マンホール', 2, '箇所']]);
});
