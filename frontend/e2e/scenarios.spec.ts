import { test, expect } from '@playwright/test';
import { loginThroughUI, seededProjectLink } from './fixture';

test.describe('Critical Path Scenarios', () => {

    test('Full Workflow: Select AI Project -> Strict Calculation -> Verify Results', async ({ page }) => {
        // Increase timeout for this long scenario including calculation
        test.setTimeout(300000);

        const log = (message: string) => console.log(message);

        // Debug: Log console and network errors
        page.on('console', msg => log(`[Browser Console] ${msg.text()}`));
        page.on('pageerror', err => log(`[Browser Error] ${err.message}`));
        page.on('requestfailed', req => log(`[Network Error] ${req.url()} - ${req.failure()?.errorText}`));

        log('0. Login Flow started');
        await loginThroughUI(page);
        log('0. Login Success, Redirected to Projects');

        // 1. Dashboard & Project Selection (Select Seeded AI Project)
        await page.goto('/projects');

        // Ensure the project card is visible before clicking
        log('1. Searching for Project Card');
        const projectCard = seededProjectLink(page);
        await expect(projectCard).toBeVisible();
        await projectCard.click();
        log('1. Project Card Clicked');

        // 2. Editor Interaction
        await expect(page.locator('.sidebar').first()).toBeVisible();
        await expect(page.locator('canvas').first()).toBeVisible();
        log('2. Editor Loaded');

        console.log(`[Test] Entered Editor for AI Project`);

        // 3. Calculation Execution
        // Click "Strict Verification" button (Localized: "積算実行")
        log('3. Searching for Calculation Button');
        // Ensure we target the visible button in the sidebar, avoiding hidden ones
        const calcButton = page.locator('button').filter({ hasText: /積算実行/ }).locator('visible=true').first();
        await expect(calcButton).toBeVisible();
        await expect(calcButton).toBeEnabled();

        // Force click to bypass potential overlays or hit-test issues
        await calcButton.click({ force: true });
        log('3. Calculation Button Clicked (Forced)');

        // Short wait to ensure event dispatch
        await page.waitForTimeout(1000);

        // 4. Verify Feedback
        // Wait for Modal to open (Loading state)
        await expect(page.locator('.fixed.inset-0')).toBeVisible();
        log('4. Loading Modal Appeared');

        // 5. Wait for calculation result in UI (DB-based verification)
        // Note: SSE has cross-origin issues with EventSource, so we check for result display instead
        // The calculation result shows "型枠総面積" with a non-zero value when complete
        log('5. Waiting for calculation result display...');
        const resultArea = page.locator('text=/型枠総面積.*m²/').first();
        await expect(resultArea).toBeVisible({ timeout: 120000 }); // Wait up to 2 minutes
        log('5. Calculation Result Visible');

        // 5. Result Modal verification
        // Check tabs
        await expect(page.getByRole('button', { name: '標準' })).toBeVisible();
        await expect(page.getByRole('button', { name: '実質' })).toBeVisible();
        await expect(page.getByRole('button', { name: '差分' })).toBeVisible();

        // Verify some value is displayed (e.g. "m²")
        await expect(page.getByText('型枠総面積')).toBeVisible();
        await expect(page.getByText('m²').first()).toBeVisible();

        // Close modal for grid check
        await page.getByRole('button', { name: '✕' }).click().catch(() => page.keyboard.press('Escape'));

        // 6. Calculation workflow complete - main objectives verified:
        // - Calculation task started and accepted
        // - Loading modal appeared
        // - Calculation result (型枠総面積) is visible
        log('[Test] Full Workflow VERIFIED successfully with actual calculation.');

    });

});
