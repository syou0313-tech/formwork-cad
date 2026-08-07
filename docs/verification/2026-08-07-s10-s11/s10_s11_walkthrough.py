"""S10/S11 実機ウォークスルー（Playwright）

S10: 使い捨て案件に RUNNING の取込タスク行を仕込み（別セッションで走行中の想定）、
     **まっさらなブラウザ文脈**（sessionStorage なし）でプロジェクトを開いて
     進捗カードがサーバの事実から復帰することを確認。
S11: 管理画面 🤖AI タブでモデル上書きを保存 → リロードで永続 → 空欄で解除。
"""
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:3800"
PW = Path(sys.argv[1]).read_text().strip()
SHOT_DIR = Path(sys.argv[2])
SHOT_DIR.mkdir(parents=True, exist_ok=True)

console_errors = []


def sql(q):
    return subprocess.run(
        ["docker", "exec", "formwork-db-dev", "psql", "-U", "postgres",
         "-d", "formwork_dev", "-t", "-c", q],
        capture_output=True, text=True).stdout.strip()


def login(page):
    page.goto(f"{BASE}/login", wait_until="networkidle")
    page.fill("#email", "verify_uacj@example.com")
    page.fill('input[type="password"]', PW)
    page.get_by_role("button").filter(has_text="ログイン").first.click()
    page.wait_for_url("**/projects", timeout=20000)


with sync_playwright() as p:
    browser = p.chromium.launch()

    # ===== S10: 別ブラウザ文脈からの進捗カード復帰 =====
    ctx1 = browser.new_context()
    page = ctx1.new_page()
    page.on("console", lambda m: console_errors.append(m.text)
            if m.type == "error" else None)
    login(page)
    r = page.request.post(f"{BASE}/api/projects",
                          data={"name": "S10受入検証(使い捨て)"})
    project_id = r.json()["id"]
    org_id = sql("SELECT organization_id FROM users "
                 "WHERE email='verify_uacj@example.com'")
    # 走行中タスク行を直挿し（celery 実体なしの疑似・進捗表示の検証用）
    sql(f"""INSERT INTO background_tasks (id, organization_id, name, status, result, created_at, updated_at)
            VALUES (gen_random_uuid(), '{org_id}', 'ai-import-batch-{project_id}',
                    'RUNNING', '{{"progress": 42, "phase": "EXTRACT", "message": "伏図を読み取り中(疑似)"}}'::jsonb,
                    now(), now())""")
    api_check = page.request.get(
        f"{BASE}/api/projects/{project_id}/tasks/active").json()
    print("tasks/active:", api_check["total"], "件 kind:",
          [t["kind"] for t in api_check["tasks"]])
    assert api_check["total"] == 1
    ctx1.close()

    # まっさらな文脈（sessionStorage 無し）で開く → サーバから復帰するか
    ctx2 = browser.new_context()
    page2 = ctx2.new_page()
    page2.on("console", lambda m: console_errors.append(m.text)
             if m.type == "error" else None)
    login(page2)
    page2.goto(f"{BASE}/projects/{project_id}", wait_until="networkidle")
    page2.wait_for_timeout(4000)  # resume() のサーバ照会＋初回ポーリング
    card = page2.get_by_text("伏図を読み取り中(疑似)")
    visible = card.count() > 0
    print("進捗カード復帰(別ブラウザ文脈):", "OK" if visible else "NG")
    page2.screenshot(path=str(SHOT_DIR / "s10_resume_fresh_context.png"))
    assert visible, "sessionStorage 無しで進捗カードが復帰していない"

    # 後始末: 疑似タスク行と使い捨て案件
    sql(f"DELETE FROM background_tasks WHERE name = 'ai-import-batch-{project_id}'")
    rd = page2.request.delete(f"{BASE}/api/projects/{project_id}")
    print("使い捨て案件削除:", rd.status)

    # ===== S11: 管理画面のモデル設定 =====
    page2.goto(f"{BASE}/admin", wait_until="networkidle")
    page2.wait_for_timeout(1500)
    page2.get_by_text("🤖", exact=False).first.click()
    page2.wait_for_timeout(800)
    page2.get_by_text("AIモデル設定（上級者向け", exact=False).click()
    page2.wait_for_timeout(400)
    pro_input = page2.locator('input[placeholder*="pro"]').first
    pro_input.fill("gemini-flash-latest")   # 上限日の運用: pro を flash へ
    page2.get_by_text("モデル設定を保存").click()
    page2.wait_for_timeout(1200)
    page2.screenshot(path=str(SHOT_DIR / "s11_models_saved.png"))
    saved = page2.get_by_text("モデル設定を保存しました", exact=False).count()
    print("保存メッセージ:", "OK" if saved else "NG")

    # リロードして永続確認
    page2.reload(wait_until="networkidle")
    page2.wait_for_timeout(1500)
    page2.get_by_text("🤖", exact=False).first.click()
    page2.wait_for_timeout(600)
    page2.get_by_text("AIモデル設定（上級者向け", exact=False).click()
    page2.wait_for_timeout(400)
    val = page2.locator('input[placeholder*="pro"]').first.input_value()
    print("リロード後の保存値:", val)
    assert val == "gemini-flash-latest", "保存値がリロードで消えた"

    # 空欄へ戻して解除
    page2.locator('input[placeholder*="pro"]').first.fill("")
    page2.get_by_text("モデル設定を保存").click()
    page2.wait_for_timeout(1200)
    row = sql(f"SELECT count(*) FROM organization_settings WHERE key='gemini_model_pro' AND organization_id='{org_id}'")
    print("解除後のDB行数:", row)
    assert row.strip() == "0", "空欄保存で上書きが解除されていない"

    ctx2.close()
    browser.close()

print(f"console errors: {len(console_errors)}")
for e in console_errors[:10]:
    print("  ", e[:200])
print("DONE")
