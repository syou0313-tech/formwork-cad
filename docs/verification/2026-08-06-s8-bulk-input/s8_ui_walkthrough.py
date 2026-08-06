"""S8 一括入力 UI 実機ウォークスルー（Playwright・使い捨て案件）

1. login → API で使い捨て案件＋階を作成
2. GridEditor 📋一括貼付 → X軸15本+Y軸15本（TSV・mm）→ 通り芯30本
3. AIVisionImportPanel → 符号16件を貼り付け一括追加
4. SpreadsheetPanel 確認パネルは vitest 済みのため UI 表示のみ確認
5. 使い捨て案件を UI の削除でなく API 削除（S6 監査記録も自然に残る）
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:3800"
EMAIL = "verify_uacj@example.com"
PW = Path(sys.argv[1]).read_text().strip()
SHOT_DIR = Path(sys.argv[2])
SHOT_DIR.mkdir(parents=True, exist_ok=True)

console_errors = []

GRID_X = "\n".join(f"X{i+1}\t{i*3},000".replace(",", ",") for i in range(15))
GRID_X = "\n".join(f"X{i+1}\t{i*3000:,}".replace(",", ",") for i in range(15))
GRID_Y = "\n".join(f"Y{i+1}\t{i*2500:,}" for i in range(15))
SCHEDULES = "\n".join(
    [f"C{i}\t柱\t900\t900" for i in range(1, 6)]
    + [f"G{i}\t大梁\t400\t800" for i in range(1, 6)]
    + [f"W{i}\t壁\t\t\t200" for i in range(1, 4)]
    + ["S1\tスラブ\t\t\t180", "FG1\t地中梁\t500\t1,200", "B1\t小梁\t300\t600"])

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

    # API で使い捨て案件＋階を作成（UI 導線は対象外・S8 の検証対象は貼り付け）
    r = page.request.post(f"{BASE}/api/projects",
                          data={"name": "S8受入検証(使い捨て)"})
    assert r.ok, r.text()
    project_id = r.json()["id"] if "id" in r.json() else r.json()["project"]["id"]
    pj = page.request.get(f"{BASE}/api/projects/{project_id}").json()
    floors_list = pj.get("floors") or pj.get("project", {}).get("floors") or []
    assert floors_list, f"階が見つかりません: {pj}"
    floor_id = floors_list[0]["id"]
    print(f"案件作成 OK: {project_id} / 階: {floor_id}")

    page.goto(f"{BASE}/projects/{project_id}", wait_until="networkidle")
    page.wait_for_timeout(2500)

    # --- 通り芯一括貼付（X軸 → Y軸） ---
    bulk_btn = page.get_by_text("📋 一括貼付")
    bulk_btn.scroll_into_view_if_needed()
    bulk_btn.click()
    page.wait_for_timeout(500)
    page.screenshot(path=str(SHOT_DIR / "s8_bulk_panel_open.png"))
    axis_sel = page.locator('select[title="貼り付ける通り芯の軸"]')
    for axis, text in (("X", GRID_X), ("Y", GRID_Y)):
        axis_sel.select_option(value=axis)
        page.locator("textarea").first.fill(text)
        page.screenshot(path=str(SHOT_DIR / f"s8_grid_paste_{axis}.png"))
        page.get_by_text("軸へ一括追加", exact=False).click()
        page.wait_for_timeout(1500)
    # 検証: 30本入ったか（API で確認）
    floors = page.request.get(f"{BASE}/api/projects/{project_id}").json()
    grids_resp = None
    r3 = page.request.get(f"{BASE}/api/floors/{floor_id}/grids")
    print("通り芯投入後: total =", r3.json().get("total"))
    assert r3.json().get("total") == 30, "30本入っていない"
    page.screenshot(path=str(SHOT_DIR / "s8_grids_done.png"))

    # 重複を含む再貼り付け → 全件拒否の文言が出る（トースト確認は目視スクショ）
    axis_sel.select_option(value="X")  # 重複判定は軸ごと（X軸のX1と衝突させる）
    page.locator("textarea").first.fill("X1\t0\nX99\t99,000")
    page.get_by_text("軸へ一括追加", exact=False).click()
    page.wait_for_timeout(1200)
    page.screenshot(path=str(SHOT_DIR / "s8_grid_dup_rejected.png"))
    r4 = page.request.get(f"{BASE}/api/floors/{floor_id}/grids")
    assert r4.json().get("total") == 30, "全件拒否のはずが増えている"
    print("重複貼り付けの全件拒否 OK（30本のまま）")

    # --- 符号表の貼り付け一括追加 ---
    page.get_by_text("1頁ずつ取り込む（従来方式）").click()
    page.wait_for_timeout(800)
    page.get_by_text("📋 表から貼り付けて一括追加").click()
    page.wait_for_timeout(300)
    page.locator('textarea[placeholder*="符号"]').fill(SCHEDULES)
    page.screenshot(path=str(SHOT_DIR / "s8_schedule_paste.png"))
    page.get_by_text("一括追加（1件でも重複なら全件中止）").click()
    page.wait_for_timeout(1500)
    r5 = page.request.get(f"{BASE}/api/projects/{project_id}/schedules")
    print("符号表投入後: total =", r5.json().get("total"))
    assert r5.json().get("total") == 16, "符号16件が入っていない"
    page.screenshot(path=str(SHOT_DIR / "s8_schedule_done.png"))

    # --- 後始末: API 削除（S6 の org 監査に PROJECT_DELETE が残る） ---
    rd = page.request.delete(f"{BASE}/api/projects/{project_id}")
    print("使い捨て案件削除:", rd.status)

    browser.close()

print(f"console errors: {len(console_errors)}")
for e in console_errors[:10]:
    print("  ", e[:200])
print("DONE")
