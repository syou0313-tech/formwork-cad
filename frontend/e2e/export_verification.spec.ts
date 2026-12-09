import { test, expect, type Locator, type Page, type TestInfo } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import { randomUUID } from 'node:crypto';
import ExcelJS from 'exceljs';
import { parse } from 'csv-parse/sync';

const origin = process.env.PLAYWRIGHT_BASE_URL;
const email = process.env.E2E_EMAIL;
const password = process.env.E2E_PASSWORD;

test.skip(!origin || !email || !password, '隔離環境のURLと試験用アカウントが必要です');
test.use({ trace: 'off', viewport: { width: 1920, height: 1080 } });

// 干渉しない柱2本。側面積は 2×(幅+奥行)×高さ、承認時に面積だけへ安全率1.10を適用する。
const columns = [
    { name: 'C-01', side: 0.8, height: 3.5, x: 0, approvedArea: 12.32, volume: 2.24 },
    { name: 'C-02', side: 0.5, height: 3, x: 10, approvedArea: 6.6, volume: 0.75 },
];

async function saveDownload(page: Page, link: Locator, filename: string, testInfo: TestInfo) {
    const [download] = await Promise.all([page.waitForEvent('download'), link.click()]);
    const file = testInfo.outputPath(filename);
    await download.saveAs(file);
    return file;
}

test('承認した柱の確定数量が画面・CSV・Excel・提出用の計算根拠報告書で一致する', async ({ page }, testInfo) => {
    test.setTimeout(180_000);
    const url = new URL(origin!);
    if (!['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname) || url.protocol !== 'http:'
        || !url.port || ['3800', '8800'].includes(url.port)) {
        throw new Error('この試験は明示したローカル隔離環境で実行してください');
    }
    const api = page.request;
    const login = await api.post('/api/auth/login', { data: { email, password } });
    expect(login.status()).toBe(200);
    const created = await api.post('/api/projects', { data: { name: '提出帳票の検証 ' + randomUUID() } });
    expect(created.status(), created.ok() ? '' : await created.text()).toBe(200);
    const project = await created.json();
    expect((await api.put('/api/projects/' + project.id, { data: { settings: { edge_face_policy: 'exclude' } } })).ok()).toBeTruthy();
    for (const column of columns) {
        const result = await api.post('/api/floors/' + project.floors[0].id + '/members', { data: {
            type: 'COL', name: column.name, width: column.side, depth: column.side, height: column.height,
            pos_x: column.x, pos_y: 0, pos_z: column.height / 2,
        } });
        expect(result.ok()).toBeTruthy();
    }

    await page.goto('/projects/' + project.id);
    await page.getByRole('button', { name: '積算を実行', exact: true }).click();
    const report = page.getByRole('dialog', { name: '積算結果レポート' });
    const area = report.getByRole('heading', { name: '型枠総面積', exact: true }).locator('..');
    await expect(area).toContainText('17.20', { timeout: 90_000 });
    await page.keyboard.press('Escape');
    await page.getByRole('button', { name: 'プロジェクトを承認して確定する' }).click();
    await expect(page.getByRole('region', { name: '計算対応範囲' })).toBeVisible();
    await page.getByLabel('対応範囲外の条件を採用する根拠（必須）').fill('柱2本の独立した側面だけを対象に、寸法と手計算の結果を照合した。');
    await page.getByRole('checkbox', { name: /対象と根拠を確認/ }).check();
    await page.locator('input[type=number][step="0.01"][max="2"]').fill('1.10');
    await page.getByRole('button', { name: '承認して確定する', exact: true }).click();

    const outputs = page.getByRole('group', { name: '積算結果と出力' });
    await expect(outputs).toContainText('承認（確定）済み・編集不可');
    await expect(outputs).toContainText('18.92 m²');
    const csvPath = await saveDownload(page, outputs.getByTitle('CSV出力', { exact: true }), 'approved.csv', testInfo);
    const xlsxPath = await saveDownload(page, outputs.getByTitle('Excel出力', { exact: true }), 'approved.xlsx', testInfo);
    const pdfPath = await saveDownload(page, outputs.getByRole('link', { name: /根拠書PDF/ }), 'approved-audit.pdf', testInfo);

    const csv = parse(await readFile(csvPath), { columns: true, bom: true, skip_empty_lines: true }) as Record<string, string>[];
    expect(csv).toHaveLength(columns.length);
    const book = new ExcelJS.Workbook();
    await book.xlsx.readFile(xlsxPath);
    const summary = book.getWorksheet('Summary')!;
    const totals = new Map<string, ExcelJS.CellValue>();
    summary.eachRow(row => totals.set(row.getCell(1).text, row.getCell(2).value));
    expect(totals.get('Total Formwork Area')).toBe(18.92);
    expect(totals.get('Total Concrete Volume')).toBe(2.99);
    expect(totals.get('帳票状態')).toBe('承認済み');
    const sheet = book.getWorksheet('Details')!;
    const headings = new Map<string, number>();
    sheet.getRow(1).eachCell((cell, index) => headings.set(cell.text, index));
    const rows = new Map<string, ExcelJS.Row>();
    sheet.eachRow((row, index) => { if (index > 1) rows.set(row.getCell(headings.get('name')!).text, row); });
    expect(rows.size).toBe(columns.length);

    const pdfLines = execFileSync('pdftotext', ['-layout', pdfPath, '-'], { encoding: 'utf8' })
        .normalize('NFKC').split('\n').map(line => line.replace(/\s+/g, ''));
    expect(pdfLines).toContain('型枠面積合計(採用値):18.92m2');
    expect(pdfLines).toContain('安全率係数:1.1');
    expect(pdfLines.some(line => /^参照スナップショットID:[a-f\d-]{36}$/.test(line))).toBe(true);
    for (const column of columns) {
        const csvRow = csv.find(row => row.name === column.name)!;
        expect(csvRow['帳票状態']).toBe('承認済み');
        expect(Number(csvRow.formwork_area)).toBe(column.approvedArea);
        expect(Number(csvRow.concrete_volume)).toBe(column.volume);
        const row = rows.get(column.name)!;
        expect(row.getCell(headings.get('帳票状態')!).text).toBe('承認済み');
        expect(row.getCell(headings.get('formwork_area')!).value).toBe(column.approvedArea);
        expect(row.getCell(headings.get('concrete_volume')!).value).toBe(column.volume);
        const basisLine = pdfLines.find(line => line.startsWith(column.name + '(COL)'));
        const pdfArea = basisLine?.match(/([\d.]+)m2$/)?.[1];
        expect(Number(pdfArea), column.name + ' のPDF明細').toBe(column.approvedArea);
    }
});
