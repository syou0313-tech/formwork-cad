"""S9 開口の実在化 UI 実機ウォークスルー（Playwright・使い捨て案件）

1. login → API で使い捨て案件（既定1F）＋壁・スラブ部材を作成
2. readiness に openings_missing（警告）が出る
3. 部材行を選択 → OpeningEditor で 円形φ1.2×2個 を追加（UI経由の bulk 経路）
4. 開口一覧に φ表記・2D キャンバスに円が描かれる（スクショ）
5. readiness が 開口2件 ok ＋ 閾値0.5既定 に変わる
6. 使い捨て案件を API 削除
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:3800"
PW = Path(sys.argv[1]).read_text().strip()
SHOT_DIR = Path(sys.argv[2])
SHOT_DIR.mkdir(parents=True, exist_ok=True)

console_errors = []

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1600, "height": 900})
    page.on("console", lambda m: console_errors.append(m.text)
            if m.type == "error" else None)

    page.goto(f"{BASE}/login", wait_until="networkidle")
    page.fill("#email", "verify_uacj@example.com")
    page.fill('input[type="password"]', PW)
    page.get_by_role("button").filter(has_text="ログイン").first.click()
    page.wait_for_url("**/projects", timeout=20000)
    print("login OK")

    r = page.request.post(f"{BASE}/api/projects",
                          data={"name": "S9受入検証(使い捨て)"})
    assert r.ok, r.text()
    project_id = r.json()["id"]
    pj = page.request.get(f"{BASE}/api/projects/{project_id}").json()
    floor_id = pj["floors"][0]["id"]
    rm = page.request.post(
        f"{BASE}/api/floors/{floor_id}/members/bulk",
        data=[{"type": "SLB", "name": "FS1", "width": 10.0, "depth": 8.0,
               "height": 0.5, "pos_x": 5.0, "pos_y": 4.0, "pos_z": 0.25},
              {"type": "WAL", "name": "W1", "width": 10.0, "depth": 0.2,
               "height": 3.0, "pos_x": 5.0, "pos_y": 0.0, "pos_z": 2.0}])
    assert rm.ok, rm.text()
    print(f"案件作成 OK: {project_id}")

    # readiness: openings_missing 警告
    rd = page.request.get(f"{BASE}/api/projects/{project_id}/readiness").json()
    items = {i["key"]: i for i in rd["items"]}
    assert items["openings_missing"]["level"] == "warning", items.get("openings_missing")
    print("readiness 開口未登録 warning OK")

    page.goto(f"{BASE}/projects/{project_id}", wait_until="networkidle")
    page.wait_for_timeout(2500)

    # スラブ行を選択 → PropertyPanel の OpeningEditor
    row = page.locator("[data-ss-row]").filter(has_text="FS1").first
    row.click()
    page.wait_for_timeout(1000)
    page.get_by_text("+ 追加").click()
    page.wait_for_timeout(400)

    # 形状=円形・直径1.2・個数2（開口追加フォーム内にスコープして特定）
    form = page.locator('input[placeholder="W1, D1..."]').locator(
        "xpath=ancestor::div[contains(@class,'bg-secondary/50')]")
    form.locator("select").filter(
        has=page.locator('option[value="circle"]')).select_option("circle")
    page.wait_for_timeout(200)
    form.locator('input[step="0.01"]').first.fill("1.2")   # 円形時の先頭=直径
    form.locator('input[min="1"]').fill("2")
    form.locator('input[placeholder="W1, D1..."]').fill("MH")
    page.screenshot(path=str(SHOT_DIR / "s9_opening_form.png"))
    page.get_by_text("開口を追加", exact=False).first.click()
    page.wait_for_timeout(2000)
    page.screenshot(path=str(SHOT_DIR / "s9_opening_added.png"))

    # API で実体確認（φ1.2×2・area=π/4·1.44）
    import math
    ol = page.request.get(f"{BASE}/api/projects/{project_id}").json()
    slab = next(m for m in ol["floors"][0]["members"] if m["name"] == "FS1")
    assert len(slab["openings"]) == 2, slab["openings"]
    assert all(o["shape"] == "circle" and abs(o["area"] - math.pi/4*1.44) < 1e-9
               for o in slab["openings"])
    print("円形開口 2件（π/4·d² 保存）OK")

    # readiness 更新確認
    rd2 = page.request.get(f"{BASE}/api/projects/{project_id}/readiness").json()
    items2 = {i["key"]: i for i in rd2["items"]}
    assert items2["openings_missing"]["level"] == "ok"
    assert "0.5" in items2["small_opening_threshold"]["label_ja"]
    print("readiness 開口ok＋閾値既定表示 OK")

    # 2D キャンバスに円が描かれた状態のスクショ（目視検証用）
    page.wait_for_timeout(1000)
    page.screenshot(path=str(SHOT_DIR / "s9_canvas_2d.png"))

    rdel = page.request.delete(f"{BASE}/api/projects/{project_id}")
    print("使い捨て案件削除:", rdel.status)
    browser.close()

print(f"console errors: {len(console_errors)}")
for e in console_errors[:10]:
    print("  ", e[:200])
print("DONE")
