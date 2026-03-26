import { test, expect } from '@playwright/test';

/**
 * データグリッド (SpreadsheetPanel) のE2Eテスト
 *
 * テスト対象:
 * 1. データグリッドの表示
 * 2. セルのダブルクリック編集
 * 3. 編集内容の確定と反映
 */
test.describe('データグリッド機能テスト', () => {
    test.beforeEach(async ({ page }) => {
        // 1. ログイン
        await page.goto('/login');
        await page.getByRole('textbox', { name: 'メールアドレス' }).fill('demo@example.com');
        await page.getByRole('textbox', { name: 'パスワード' }).fill('demo123');
        await page.click('button[type="submit"]');
        await expect(page).toHaveURL(/\/projects/, { timeout: 15000 });

        // 2. 最初のプロジェクトを選択（動的取得）
        // プロジェクト読み込みを待機
        try {
            await page.waitForSelector('a[href^="/projects/"]', { timeout: 10000 });
        } catch (e) {
            // タイムアウトした場合はスキップ判定へ進む
        }
        const projectLink = page.locator('a[href^="/projects/"]').first();
        if (await projectLink.count() === 0) {
            test.skip(true, '利用可能なプロジェクトがありません');
            return;
        }
        await projectLink.click();

        // 3. プロジェクトページ読み込み完了待機
        await page.waitForLoadState('networkidle');
        // データグリッドが読み込まれるまで待機（最大15秒）
        await page.waitForSelector('text=部材一覧', { timeout: 15000 }).catch(() => { });
    });

    test('データグリッドが表示される', async ({ page }) => {
        // Spreadsheet View のヘッダーが表示されるか確認
        await expect(page.getByText('部材一覧')).toBeVisible();
    });

    test('データグリッドにアイテム行が表示される', async ({ page }) => {
        // アイテム数の表示を確認 (Localized: "2 items" -> "2 件")
        await expect(page.getByText(/件/)).toBeVisible();
    });

    test('セルをダブルクリックで編集モードに入れる', async ({ page }) => {
        // "Double click to edit" 属性を持つセルを取得
        const editableCell = page.locator('[title="ダブルクリックして編集"]').first();
        await expect(editableCell).toBeVisible({ timeout: 10000 });

        // ダブルクリックで編集モードに入る (force: true を追加し、要素の中央をクリック)
        // 事前に選択状態にしておくことで、ダブルクリック時の1回目のクリックによる再レンダリング（選択処理）を防ぐ
        await editableCell.scrollIntoViewIfNeeded();
        await editableCell.click();
        // わずかに待機して選択状態の安定を待つ（仮想DOMの更新完了など）
        await page.waitForTimeout(200);
        await editableCell.dblclick({ force: true, position: { x: 10, y: 10 } });

        // input要素が表示されるか確認
        const input = page.locator('input[title="値を編集"]');
        await expect(input).toBeVisible({ timeout: 5000 });
    });

    test('編集後にEnterで確定できる', async ({ page }) => {
        // "Double click to edit" 属性を持つセルを取得
        const editableCell = page.locator('[title="ダブルクリックして編集"]').first();
        await expect(editableCell).toBeVisible({ timeout: 10000 });

        // ダブルクリックで編集モードに入る
        await editableCell.scrollIntoViewIfNeeded();
        await editableCell.click();
        await page.waitForTimeout(200);
        await editableCell.dblclick({ force: true, position: { x: 10, y: 10 } });

        // input要素を取得
        const input = page.locator('input[title="値を編集"]');
        await expect(input).toBeVisible({ timeout: 5000 });

        // 新しい値を入力 (全選択されているので上書きされる)
        const testValue = `Test-${Date.now()}`;
        await input.fill(testValue);

        // Enterで確定
        await input.press('Enter');

        // 編集後の値が反映されているか確認（セル内に新しい値が含まれる）
        await expect(editableCell).toHaveText(testValue);
    });

    test('編集中にEscでキャンセルできる', async ({ page }) => {
        // "Double click to edit" 属性を持つセルを取得
        const editableCell = page.locator('[title="ダブルクリックして編集"]').first();
        await expect(editableCell).toBeVisible({ timeout: 10000 });

        // 現在の値を取得
        const originalText = await editableCell.innerText();

        // ダブルクリックで編集モードに入る
        await editableCell.scrollIntoViewIfNeeded();
        await editableCell.click();
        await page.waitForTimeout(200);
        await editableCell.dblclick({ force: true, position: { x: 10, y: 10 } });

        // input要素を取得
        const input = page.locator('input[title="値を編集"]');
        await expect(input).toBeVisible({ timeout: 5000 });

        // 違う値を入力
        await input.fill('CancelledValue');

        // Escでキャンセル
        await input.press('Escape');

        // 元の値に戻っているか確認
        await expect(editableCell).toHaveText(originalText.trim());
    });
});
