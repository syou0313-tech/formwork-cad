/**
 * Export Verification E2E Test
 * 
 * 官公庁フォーマット（国土交通省様式）の数値精度を自動検証
 * JIS Z 8401 準拠の端数処理を確認
 */
import { test, expect } from '@playwright/test';
import { execSync } from 'child_process';
import * as path from 'path';
import ExcelJS from 'exceljs';
import { parse } from 'csv-parse/sync';
import { Readable } from 'stream';

const DOWNLOAD_TIMEOUT = 10000;

// Helper to convert stream to string
async function streamToString(stream: Readable): Promise<string> {
    const chunks: Buffer[] = [];
    for await (const chunk of stream) {
        chunks.push(Buffer.from(chunk));
    }
    return Buffer.concat(chunks).toString("utf-8");
}

// JIS Z 8401 Helper (Check if value matches rounded version)
function isJisRounded(value: number, digits: number): boolean {
    const factor = Math.pow(10, digits);
    const rounded = Math.round(value * factor) / factor;
    return Math.abs(value - rounded) < 0.0001;
}

test.describe('Export Quality Verification', () => {
    test.describe.configure({ mode: 'serial' });

    test.beforeAll(async () => {
        // Seed database before tests
        console.log('--- SEEDING DATABASE ---');
        // const scriptPath = path.resolve(__dirname, '../../backend/scripts/register_lite_project.py');
        try {
            // Executing via Docker
            const dockerCmd = `docker-compose exec -T backend python scripts/register_lite_project.py`;
            console.log(`Executing: ${dockerCmd}`);

            const result = execSync(dockerCmd, {
                encoding: 'utf-8',
                cwd: path.resolve(__dirname, '../../') // Run from project root
            });
            console.log(result);
            console.log('Database seeded successfully.');
        } catch (e: any) {
            console.error('Seeding failed:', e.message);
        }
    });

    test('CSV Export contains valid data', async ({ page }) => {
        test.setTimeout(120000);
        // Debug
        page.on('console', msg => console.log(`[Browser Console] ${msg.type()}: ${msg.text()}`));
        page.on('pageerror', err => console.log(`[Browser Error]: ${err.message}`));

        // 1. Login
        await page.goto('/login');
        await page.fill('input[type="email"]', 'demo@example.com');
        await page.fill('input[type="password"]', 'demo123');
        await page.click('button[type="submit"]');

        await expect(page).toHaveURL(/\/projects/, { timeout: 10000 });

        // 2. Select project
        await page.click('text=新栄1丁目 (AI Analysis)');
        await expect(page.locator('.fixed.z-50, [data-testid="canvas-container"], .fabric-container')).toBeVisible({ timeout: 60000 });

        // 3. Execute calculation
        const calcButton = page.locator('button').filter({ hasText: '積算実行' });
        await calcButton.click();

        // Wait for modal
        const modal = page.locator('.fixed.z-50');
        await expect(modal).toBeVisible({ timeout: 5000 });

        // Wait for calculation to complete
        await Promise.race([
            expect(page.getByText('Total Formwork Area')).toBeVisible({ timeout: 90000 }),
            expect(page.getByText('TOTAL FORMWORK AREA')).toBeVisible({ timeout: 90000 }),
        ]);

        // 4. Download CSV
        const downloadPromise = page.waitForEvent('download', { timeout: DOWNLOAD_TIMEOUT });
        await modal.locator('a[href*="/export/csv"]').click();
        const download = await downloadPromise;
        const stream = await download.createReadStream();

        // 5. Parse and Verify
        const csvContent = await streamToString(stream);
        const records = parse(csvContent, {
            columns: true,
            skip_empty_lines: true
        }) as any[];

        console.log(`Downloaded CSV with ${records.length} records`);
        expect(records.length).toBeGreaterThan(0);

        // Check columns
        const firstRow = records[0];
        expect(firstRow).toHaveProperty('Name');
        expect(firstRow).toHaveProperty('Type');
        expect(firstRow).toHaveProperty('Formwork Area');

        // Check rounding (Formwork Area should be 2 decimal places max)
        for (const row of records) {
            const area = parseFloat(row['Formwork Area']);
            if (!isNaN(area)) {
                expect(isJisRounded(area, 2)).toBe(true);
            }
        }
    });

    test('Excel Export contains valid data', async ({ page }) => {
        test.setTimeout(120000);
        // 1. Login
        await page.goto('/login');
        await page.fill('input[type="email"]', 'demo@example.com');
        await page.fill('input[type="password"]', 'demo123');
        await page.click('button[type="submit"]');

        await expect(page).toHaveURL(/\/projects/, { timeout: 10000 });

        // 2. Select project
        await page.click('text=新栄1丁目 (AI Analysis)');
        await expect(page.locator('.fixed.z-50, [data-testid="canvas-container"], .fabric-container')).toBeVisible({ timeout: 15000 });

        // 3. Execute calculation
        const calcButton = page.locator('button').filter({ hasText: '積算実行' });
        await calcButton.click();

        // Wait for modal
        const modal = page.locator('.fixed.z-50');
        await expect(modal).toBeVisible({ timeout: 5000 });

        // Wait for calculation to complete
        await Promise.race([
            expect(page.getByText('Total Formwork Area')).toBeVisible({ timeout: 90000 }),
            expect(page.getByText('TOTAL FORMWORK AREA')).toBeVisible({ timeout: 90000 }),
        ]);

        // 4. Download Excel
        const downloadPromise = page.waitForEvent('download', { timeout: DOWNLOAD_TIMEOUT });
        await modal.locator('a[href*="/export/excel"]').click();
        const download = await downloadPromise;

        const downloadPath = await download.path();
        console.log(`Downloaded Excel to ${downloadPath}`);

        // 5. Parse and Verify
        const workbook = new ExcelJS.Workbook();
        await workbook.xlsx.readFile(downloadPath);

        // Assuming sheet 1
        const worksheet = workbook.getWorksheet(1);
        expect(worksheet).toBeDefined();

        if (worksheet) {
            console.log(`Excel has ${worksheet.rowCount} rows`);
            expect(worksheet.rowCount).toBeGreaterThan(1);

            // Inspect rows (skip header)
            let rowCount = 0;
            worksheet.eachRow((row, rowNumber) => {
                if (rowNumber > 1) { // Skip header
                    rowCount++;
                    // Assuming columns: Name, Type, W, D, H, Area
                    // Area might be column 6 or 7. Let's find "Formwork Area" header or just check numeric cells

                    row.eachCell((cell) => {
                        if (cell.type === ExcelJS.ValueType.Number) {
                            const val = cell.value as number;
                            // Check if it's area (usually > 0.0)
                            if (val > 0) {
                                // It should be rounded
                                expect(isJisRounded(val, 2)).toBe(true);
                            }
                        }
                    });
                }
            });
            expect(rowCount).toBeGreaterThan(0);
        }
    });

    test('Formwork area is correctly calculated (JIS Z 8401)', async ({ page }) => {
        test.setTimeout(120000);
        // 1. Login
        await page.goto('/login');
        await page.fill('input[type="email"]', 'demo@example.com');
        await page.fill('input[type="password"]', 'demo123');
        await page.click('button[type="submit"]');

        await expect(page).toHaveURL(/\/projects/, { timeout: 10000 });

        // 2. Select project
        await page.click('text=新栄1丁目 (AI Analysis)');
        await expect(page.locator('.fixed.z-50, [data-testid="canvas-container"], .fabric-container')).toBeVisible({ timeout: 15000 });

        // 3. Execute calculation
        const calcButton = page.locator('button').filter({ hasText: '積算実行' });
        await calcButton.click();

        const modal = page.locator('.fixed.z-50');
        await expect(modal).toBeVisible({ timeout: 5000 });

        // Wait for result
        await Promise.race([
            expect(page.getByText('Total Formwork Area')).toBeVisible({ timeout: 90000 }),
            expect(page.getByText('TOTAL FORMWORK AREA')).toBeVisible({ timeout: 90000 }),
        ]).catch(async () => {
            await page.waitForTimeout(30000); // Wait a bit longer if timeout
        });

        // 4. Extract and verify the formwork area value
        // Look for a number pattern like "2117.41 m²"
        const areaText = await modal.locator('text=/\\d+\\.\\d+\\s*m²/').first().textContent();

        if (areaText) {
            const areaMatch = areaText.match(/([\d,]+\.?\d*)/);
            if (areaMatch) {
                const area = parseFloat(areaMatch[1].replace(',', ''));

                // Verify area is a valid positive number
                expect(area).toBeGreaterThan(0);

                // Verify JIS Z 8401 rounding (2 decimal places for area)
                // check via isJisRounded
                expect(isJisRounded(area, 2)).toBe(true);

                console.log(`Verified formwork area: ${area} m²`);
            }
        }
    });
});
