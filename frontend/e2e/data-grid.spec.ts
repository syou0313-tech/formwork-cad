import { test, expect } from '@playwright/test';

/**
 * データグリッド (SpreadsheetPanel) のE2Eテスト
 *
 * テスト対象:
 * 1. データグリッドの表示
 * 2. セルのダブルクリック編集
 * 3. 編集内容の確定と反映
 */
const EMAIL = process.env.E2E_EMAIL ?? 'demo@example.com';
const PASSWORD = process.env.E2E_PASSWORD ?? 'demo123';

test.describe('データグリッド機能テスト', () => {
    // 既定の 1280×720 だと通常表示の表の本体の高さが 0 になり、行が描かれない案件がある
    test.use({ viewport: { width: 1366, height: 900 } });

    // 画面から部材への PUT は 0 件。部材の保存は PATCH だけ
    let memberPuts: string[] = [];
    test.afterEach(() => {
        expect(memberPuts, '画面から部材への PUT').toEqual([]);
    });

    test.beforeEach(async ({ page }) => {
        memberPuts = [];
        page.on('request', r => {
            if (r.method() === 'PUT' && r.url().includes('/api/members/')) memberPuts.push(r.url());
        });
        // 1. ログイン
        await page.goto('/login');
        await page.getByRole('textbox', { name: 'メールアドレス' }).fill(EMAIL);
        await page.getByRole('textbox', { name: 'パスワード' }).fill(PASSWORD);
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
        // 件数はタブの「部材一覧 (N)」に出る。行そのものも描かれていること
        await expect(page.getByRole('tab', { name: /部材一覧 \(\d+\)/ })).toBeVisible();
        await expect(page.locator('[data-ss-row]').first()).toBeVisible();
    });

    test('セルをダブルクリックで編集モードに入れる', async ({ page }) => {
        // 編集できるセルを取得
        const editableCell = page.locator('[data-editable-cell]').first();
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
        // 編集できるセルを取得
        const editableCell = page.locator('[data-editable-cell]').first();
        await expect(editableCell).toBeVisible({ timeout: 10000 });

        // 確定で行が動いても同じ行を指せるように、位置でなく行の id で控える
        const rowId = await page.locator('[data-ss-row]').first().getAttribute('data-row-id');
        const sameCell = page.locator(`[data-ss-row][data-row-id="${rowId}"] [data-editable-cell]`).first();
        const originalName = (await editableCell.innerText()).trim();

        // ダブルクリックで編集モードに入る
        await editableCell.scrollIntoViewIfNeeded();
        await editableCell.click();
        await page.waitForTimeout(200);
        await editableCell.dblclick({ force: true, position: { x: 10, y: 10 } });

        // input要素を取得
        const input = page.locator('input[title="値を編集"]');
        await expect(input).toBeVisible({ timeout: 5000 });

        // 新しい値を入力 (全選択されているので上書きされる)。
        // 元の名称を頭に残して、名称順の並びから大きく動かない（描画範囲の外へ出ない）ようにする
        const testValue = `${originalName}-${Date.now()}`;
        await input.fill(testValue);

        // Enterで確定
        await input.press('Enter');

        // 編集後の値が反映されているか確認。Enter でフォーカスは下のセルへ移るが、
        // 行が 1 つだけなら入力欄のまま残るので、どちらでも中身を読む
        await expect.poll(() => sameCell.evaluate(el =>
            el instanceof HTMLInputElement ? el.value : el.textContent)).toBe(testValue);
    });

    test('編集中にEscでキャンセルできる', async ({ page }) => {
        // 編集できるセルを取得
        const editableCell = page.locator('[data-editable-cell]').first();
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

        // 元の値に戻っているか確認（Esc の後もセルは選択中＝入力欄のまま）
        await expect(input).toHaveValue(originalText.trim());
    });
});
