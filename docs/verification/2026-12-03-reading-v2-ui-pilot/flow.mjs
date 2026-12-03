// 合成PDFと、隔離サーバーで新規に作成した案件だけを使う。
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import { pathToFileURL } from 'node:url';

const job = JSON.parse(await fs.readFile(process.argv[2], 'utf8'));
const { chromium } = await import(pathToFileURL(job.playwright).href);
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const origin = new URL(job.origin);
assert.equal(origin.origin, 'http://localhost:3888');
const context = await browser.newContext({ viewport: { width: 1366, height: 900 }, acceptDownloads: true });
await context.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.protocol.startsWith('http') && url.origin !== origin.origin) return route.abort();
    return route.continue();
});
const page = await context.newPage();
page.setDefaultTimeout(60000);
const errors = [];
const pilotWrites = [];
const otherWrites = [];
page.on('pageerror', error => errors.push(error.message));
page.on('request', request => {
    const url = new URL(request.url());
    if (url.pathname.includes('/api/') && ['POST', 'PUT', 'PATCH', 'DELETE'].includes(request.method())) {
        (url.pathname.includes('/reading-v2-pilot/') ? pilotWrites : otherWrites).push(url.pathname);
    }
});
const ready = name => page.getByRole('button', { name, exact: true });
const checkText = async (scope, text) => scope.getByText(text, { exact: true }).waitFor();
const output = async (dialog, label, filename) => {
    const downloaded = page.waitForEvent('download');
    await dialog.getByRole('button', { name: label, exact: true }).click();
    await (await downloaded).saveAs(job.out + '/' + filename);
};

try {
    const projectPath = '/projects/' + job.project;
    await page.goto(job.origin + '/login?redirect=' + encodeURIComponent(projectPath));
    await page.locator('input[type=email]').fill(job.email);
    await page.locator('input[type=password]').fill(job.password);
    await page.locator('button[type=submit]').click();
    await page.waitForURL(job.origin + projectPath);
    if (process.argv[3] === '--saved') {
        await ready('開発用の確認事項').click();
        const dialog = page.getByRole('dialog', { name: '質問の一覧（聞く順）' });
        await dialog.getByTestId('question-list-summary').waitFor();
        const pilot = dialog.getByRole('region', { name: '新しい読み取り' });
        await checkText(pilot, '6.9 ㎡');
        await pilot.getByText('確認の履歴（3件）', { exact: true }).click();
        const [drawing] = await Promise.all([
            page.waitForEvent('popup'),
            pilot.getByRole('link', { name: 'column.pdf（1頁）' }).click(),
        ]);
        await drawing.locator('img').first().waitFor();
        assert.match(drawing.url(), /\/pages\/1\/image\?source_sha256=/);
        await drawing.close();
        for (const width of [1366, 1920]) {
            await page.setViewportSize({ width, height: 900 });
            await page.screenshot({ path: job.out + '/saved-' + width + 'x900.png' });
        }
        await page.goto(job.origin + '/admin');
        await page.getByRole('heading', { name: '管理者ダッシュボード' }).waitFor();
        for (const width of [1366, 1920]) {
            await page.setViewportSize({ width, height: 900 });
            await page.screenshot({ path: job.out + '/admin-' + width + 'x900.png' });
        }
        assert.deepEqual(errors, []);
        assert.equal(otherWrites.filter(path => !path.includes('/auth/')).length, 0);
        assert.equal(pilotWrites.length, 0);
        console.log(JSON.stringify({ errors, drawings: 1, savedViews: 2, adminViews: 2, writeRequests: 0 }));
    } else {
        const guide = page.getByRole('region', { name: 'この案件で次にすること' });
        await guide.waitFor();
        const primary = guide.getByRole('button').filter({ hasText: '▶' });
        await (await primary.count() ? primary.first() : page.getByTestId('next-action-primary')).click();
        const closeWizard = page.getByRole('button', { name: '図面一括取込を閉じる' });
        const wizard = page.locator('div.fixed.inset-0').filter({ has: closeWizard });
        await wizard.locator('input[type=file]').setInputFiles(job.pdf);
        const [started] = await Promise.all([
            page.waitForResponse(response =>
                response.url().endsWith('/reading-v2-pilot/start') && response.request().method() === 'POST'),
            ready('新しい読み取りを試す').click(),
        ]);
        assert.equal(started.status(), 202);
        await page.getByText('候補を保存', { exact: true }).first().waitFor();
        await closeWizard.click();

        // 実行中に窓を閉じ、再読込した画面から保存済みの候補に戻る。
        await page.reload();
        await page.getByRole('button', { name: '開発用の確認事項', exact: true }).click();
        const dialog = page.getByRole('dialog', { name: '質問の一覧（聞く順）' });
        const pilot = dialog.getByRole('region', { name: '新しい読み取り' });
        await checkText(pilot, '仮');
        await checkText(pilot, 'C-PILOT 500 x 600 H=3000');
        await pilot.getByRole('button', { name: '計算する', exact: true }).click();
        await checkText(pilot, '6.6 ㎡');
        await output(pilot, '仮帳票 Excel', 'provisional.xlsx');
        await output(pilot, '仮帳票 PDF', 'provisional.pdf');
        assert.equal(await pilot.getByRole('button', { name: '提出用 Excel', exact: true }).isEnabled(), false);
        await page.screenshot({ path: job.out + '/pilot-1366x900.png' });

        await pilot.getByLabel('理由').fill('高さを図面で照合中');
        await pilot.getByRole('button', { name: '不明として保留', exact: true }).click();
        await checkText(pilot, '不明');
        await checkText(pilot, '高さを図面で照合中');
        await pilot.getByRole('button', { name: '計算する', exact: true }).click();
        await checkText(pilot, '型枠面積は未計算');
        await output(pilot, '仮帳票 Excel', 'unknown.xlsx');

        await pilot.getByLabel('幅（mm）').fill('550');
        await pilot.getByLabel('理由').fill('柱の断面幅を訂正');
        await pilot.getByRole('button', { name: '訂正を保存', exact: true }).click();
        await checkText(pilot, '仮');
        await pilot.getByRole('button', { name: '図面と照合して承認', exact: true }).click();
        await checkText(pilot, '確定');
        assert.equal(await pilot.getByRole('button', { name: '提出用 Excel', exact: true }).isEnabled(), false);
        await pilot.getByRole('button', { name: '計算する', exact: true }).click();
        await checkText(pilot, '6.9 ㎡');
        await page.setViewportSize({ width: 1920, height: 900 });
        await page.screenshot({ path: job.out + '/pilot-1920x900.png' });
        await output(pilot, '提出用 Excel', 'submission.xlsx');
        await output(pilot, '提出用 PDF', 'submission.pdf');
        assert.deepEqual(errors, []);
        assert.equal(otherWrites.filter(path => !path.includes('/auth/') && !path.endsWith('/drawings')).length, 0);
        console.log(JSON.stringify({ errors, pilotWrites, otherWrites, area: [6.6, null, 6.9] }));
    }
} catch (error) {
    await page.screenshot({ path: job.out + '/pilot-error.png' });
    console.error(JSON.stringify({ url: new URL(page.url()).pathname, errors, pilotWrites, otherWrites }));
    throw error;
} finally {
    await browser.close();
}
