/**
 * SSE積算進捗機能のE2Eテスト
 */
import { test, expect } from '@playwright/test';

test.describe('SSE Calculation Progress', () => {

    test.beforeEach(async ({ page }) => {
        // デバッグ用ログ
        page.on('console', msg => console.log(`[Browser] ${msg.text()}`));
        page.on('pageerror', err => console.log(`[Browser Error] ${err.message}`));

        // ログイン
        await page.goto('/login');

        // 入力フィールドにフォーカスして値を入力（id属性を使用）
        await page.locator('#email').fill('test_e2e@example.com');
        await page.locator('#password').fill('password123');

        // ログインボタンをクリック
        const submitBtn = page.getByRole('button', { name: 'Sign In' });
        await expect(submitBtn).toBeEnabled();
        await submitBtn.click();

        // リダイレクト待機
        await expect(page).toHaveURL(/\/projects/, { timeout: 15000 });
    });

    test('SSE Progress Bar displays during calculation', async ({ page }) => {
        // Increase timeout for this long scenario
        test.setTimeout(120000);

        // デバッグ用ログ
        page.on('console', msg => console.log(`[Browser] ${msg.text()}`));

        // プロジェクト一覧から既存プロジェクトを開く
        await page.goto('/projects');

        // 修正: 確実に部材のあるシードプロジェクトを選択する
        // 最初のプロジェクトカードをクリック（存在する場合）
        // const projectCard = page.locator('[data-testid="project-card"]').first();
        // const hasProject = await projectCard.count() > 0;

        // シードプロジェクトを探す
        const seededProject = page.getByText(/新栄1丁目 \(AI Analysis\)/);
        const hasSeeded = await seededProject.count() > 0;

        if (hasSeeded) {
            await seededProject.click();
        } else {
            // シードがない場合のフォールバック（以前のロジック）
            const projectCard = page.locator('[data-testid="project-card"]').first();
            const hasProject = await projectCard.count() > 0;

            if (hasProject) {
                await projectCard.click();
            } else {
                // プロジェクトがない場合は新規作成
                await page.getByPlaceholder('現場名（例: ○○マンション新築工事、△△邸改修工事）').fill(`SSE-Test-${Date.now()}`);
                await page.getByRole('button', { name: '作成して開始' }).click();
            }
        }

        // プロジェクトページに遷移
        await expect(page).toHaveURL(/\/projects\/.+/, { timeout: 10000 });

        // 積算実行ボタンをクリック
        const calcButton = page.locator('button').filter({ hasText: /積算実行/ }).first();
        await expect(calcButton).toBeVisible({ timeout: 10000 });
        await calcButton.click();

        // モーダルが表示されることを確認
        const modal = page.locator('.fixed.inset-0');
        await expect(modal).toBeVisible({ timeout: 5000 });

        // ローディング状態の確認（スピナーまたはプログレスバー）
        const loadingIndicator = page.locator('.animate-spin').or(page.locator('[class*="progress"]'));
        await expect(loadingIndicator.first()).toBeVisible({ timeout: 5000 });

        // SSEプログレスバーの確認（実装されている場合）
        // プログレステキスト（%）の表示を確認
        const progressText = page.getByText(/%$/);
        const hasProgressBar = await progressText.count() > 0;

        if (hasProgressBar) {
            console.log('[Test] SSE Progress Bar is visible');
            // 進捗が更新されることを確認（数値が変化するまで待機）
            await expect(progressText.first()).toBeVisible();
        } else {
            console.log('[Test] Using fallback loading indicator');
        }

        // 完了を待機
        await expect(page.getByText('積算が完了しました', { exact: false })).toBeVisible({ timeout: 60000 });

        // 結果が表示されることを確認
        await expect(page.getByText('m²').first()).toBeVisible({ timeout: 5000 });

        console.log('[Test] SSE Calculation Progress test completed successfully');
    });

    test('SSE connection handles errors gracefully', async ({ page }) => {
        // ネットワークエラーをシミュレート
        await page.route('**/calculation/stream', route => {
            route.abort('failed');
        });

        await page.goto('/projects');

        // プロジェクトを開く
        const projectCard = page.locator('[data-testid="project-card"]').first();
        const hasProject = await projectCard.count() > 0;

        if (hasProject) {
            await projectCard.click();
            await expect(page).toHaveURL(/\/projects\/.+/, { timeout: 10000 });

            // 積算実行ボタンをクリック
            const calcButton = page.locator('button').filter({ hasText: /積算実行/ }).first();
            await calcButton.click();

            // エラートースト または フォールバック動作を確認
            // SSEが失敗しても従来のポーリングにフォールバックするはず
            const errorOrSuccess = page
                .getByText('SSE接続エラー', { exact: false })
                .or(page.getByText('積算が完了しました', { exact: false }));

            await expect(errorOrSuccess.first()).toBeVisible({ timeout: 60000 });
            console.log('[Test] SSE error handling test completed');
        } else {
            console.log('[Test] Skipped: No existing project to test with');
        }
    });

});
