import { test, expect } from '@playwright/test';
import { calculateColumn, openColumnProject } from './isolated-project';

test.use({ trace: 'off', viewport: { width: 1600, height: 950 } });

test('進捗イベントの百分率と処理内容を表示し、不明な部材数は表示しない', async ({ page }) => {
    await openColumnProject(page, '積算の進捗');
    // 小さい案件は1回の状態確認で完了する。配信だけ中間状態に固定して実画面を確かめる。
    await page.route('**/calculation/stream', route => route.fulfill({
        contentType: 'text/event-stream', body: 'event: progress\ndata: {"status":"RUNNING","percent":40,"message":"型枠面積を計算中"}\n\n',
    }));
    await page.getByRole('button', { name: '積算を実行', exact: true }).click();
    const report = page.getByRole('dialog', { name: '積算結果レポート' });
    await expect(report.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '40');
    await expect(report.getByText('型枠面積を計算中', { exact: true })).toBeVisible();
    await expect(report).not.toContainText(/\/\s*部材/);
    await expect(report.getByRole('heading', { name: '型枠総面積' }).locator('..')).toContainText('11.20', { timeout: 45_000 });
});

test('配信が切れても同じ積算を追跡し、二重実行せずに確定した結果を表示する', async ({ page }) => {
    const project = await openColumnProject(page, '通信切断時の積算');
    let starts = 0;
    page.on('request', req => {
        if (req.method() === 'POST' && req.url().endsWith('/calculation/recalc')) starts++;
    });
    await page.route('**/calculation/stream', route => route.abort('connectionfailed'));
    const started = page.waitForResponse(res => res.url().endsWith('/projects/' + project.id + '/calculation/recalc'));
    const polled = page.waitForResponse(res => res.url().includes('/api/spatial-calc/tasks/') && res.ok());
    const report = await calculateColumn(page);
    const task = await (await started).json();
    expect(new URL((await polled).url()).pathname).toBe('/api/spatial-calc/tasks/' + task.task_id);
    expect(starts).toBe(1);
    await expect(report.getByRole('progressbar')).toHaveCount(0);
});
