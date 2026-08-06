"""S7 寸法照合 UI 実機ウォークスルー（Playwright）

login → 実案件（エースベーカリー） → 📏 寸法照合 → 実JWWをアップロード →
結果3面（誤読候補/一致/図面のみ）の描画を確認。console エラーも収集。
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:3800"
PROJECT = "462a2e57-3bba-4295-b062-b3ea33d8a704"
EMAIL = "verify_uacj@example.com"
PW = Path(sys.argv[1]).read_text().strip()
JWW = sys.argv[2]
SHOT_DIR = Path(sys.argv[3])
SHOT_DIR.mkdir(parents=True, exist_ok=True)

console_errors = []

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1600, "height": 900})
    page.on("console", lambda m: console_errors.append(m.text)
            if m.type == "error" else None)

    page.goto(f"{BASE}/login", wait_until="networkidle")
    page.fill("#email", EMAIL)
    page.fill('input[type="password"]', PW)
    page.get_by_role("button").filter(has_text="ログイン").first.click()
    page.wait_for_url("**/projects", timeout=20000)
    print("login OK")

    page.goto(f"{BASE}/projects/{PROJECT}", wait_until="networkidle")
    page.wait_for_timeout(3000)

    btn = page.get_by_role("button", name="CAD原図と寸法照合（誤読候補の検出）")
    btn.scroll_into_view_if_needed()
    btn.click()
    page.wait_for_timeout(600)
    page.screenshot(path=str(SHOT_DIR / "s7_modal_open.png"))
    print("modal open OK")

    page.locator('input[type="file"][accept=".jww,.dxf"]').set_input_files(JWW)
    # 照合完了（結果3面の見出し）を待つ
    page.wait_for_selector("text=図面と一致", timeout=60000)
    page.wait_for_timeout(800)
    page.screenshot(path=str(SHOT_DIR / "s7_result_desktop.png"))

    # 結果サマリをテキストで取得
    for label in ["図面に無い入力値", "図面と一致"]:
        el = page.locator(f"text={label}").first
        print("見出し:", el.text_content())

    # モバイル幅でも崩れないか（フル1枚）
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(800)
    page.screenshot(path=str(SHOT_DIR / "s7_result_mobile.png"), full_page=False)

    browser.close()

print(f"console errors: {len(console_errors)}")
for e in console_errors[:10]:
    print("  ", e[:200])
print("DONE")
