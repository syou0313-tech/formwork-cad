"""最終検証: 檀社長照合用の数量2版根拠書PDF（プラン検証戦略4）

実案件（エースベーカリー 462a2e57）で:
1. 現状（1,690.16 m²）の根拠書PDFを出力
2. S3 exclude（耐圧盤・土間4部材）適用 → 再計算 → 1,485.73 m² を確認 → PDF出力
3. 解除 → 再計算 → 1,690.16 m² へ完全復帰（部材単位ゼロ差分）を確認

開口投入はマンホール個数が檀社長照合待ちのため今回は含まない（残として明記）。
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:3800"
PW = Path(sys.argv[1]).read_text().strip()
OUT = Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)

PROJECT = "462a2e57-3bba-4295-b062-b3ea33d8a704"
# S3 検証（docs/verification/2026-08-06-s3-bottom-face/diff_exclude.txt）と同一の4部材
TARGETS = {  # floor_name: [member_ids]
    "排水処理槽": ["1c3e9f06-90f0-430e-b5a8-a592bcb89918"],                # FS50
    "棟ピット":   ["04bc6783-9776-453a-a804-aa47d6c08f41"],                # FS40A-pit
    "棟1F":      ["24e30cf5-c8d5-482e-aaec-3ccb20b52595",                 # FS40A-east
                  "9bcf5ed7-a318-4c2a-8e9b-d3bc2528143b"],                # FS30A-小水槽
}


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{BASE}/login", wait_until="networkidle")
        page.fill("#email", "verify_uacj@example.com")
        page.fill('input[type="password"]', PW)
        page.get_by_role("button").filter(has_text="ログイン").first.click()
        page.wait_for_url("**/projects", timeout=20000)
        req = page.request
        print("login OK")

        pj = req.get(f"{BASE}/api/projects/{PROJECT}").json()
        floor_ids = {f["name"]: f["id"] for f in pj["floors"]}

        def adopted_total():
            calc = req.get(f"{BASE}/api/projects/{PROJECT}/calculation").json()
            # 採用値合計のキーを頑健に拾う
            for key in ("total_formwork_area", "total_area", "formwork_total"):
                if key in calc:
                    return float(calc[key]), calc
            summary = calc.get("summary") or {}
            for key in ("total_formwork_area", "total_area"):
                if key in summary:
                    return float(summary[key]), calc
            raise SystemExit(f"合計キーが見つかりません: {list(calc)[:20]}")

        def export_pdf(tag):
            res = req.get(f"{BASE}/api/projects/{PROJECT}/export/audit-report",
                          timeout=180000)
            assert res.ok, res.status
            path = OUT / f"計算根拠報告書_エースベーカリー_{tag}.pdf"
            path.write_bytes(res.body())
            print(f"PDF出力: {path.name} ({len(res.body())//1024} KB)")
            return path

        def set_policy(value):
            for fname, mids in TARGETS.items():
                r = req.patch(
                    f"{BASE}/api/floors/{floor_ids[fname]}/members/bulk-update",
                    data={"member_ids": mids,
                          "updates": {"bottom_face_policy": value}})
                assert r.ok, f"{fname}: {r.text()}"
            print(f"bottom_face_policy={value!r} を4部材へ適用")

        def recalc_and_wait():
            r = req.post(f"{BASE}/api/projects/{PROJECT}/calculation/recalc")
            assert r.ok, r.text()
            task_id = r.json().get("task_id") or r.json().get("id")
            for _ in range(240):
                time.sleep(2)
                st = req.get(f"{BASE}/api/spatial-calc/tasks/{task_id}").json()
                status = (st.get("status") or "").upper()
                if status in ("SUCCESS", "COMPLETED", "FAILURE", "FAILED"):
                    print(f"積算タスク: {status}")
                    assert status in ("SUCCESS", "COMPLETED"), st
                    return
            raise SystemExit("積算がタイムアウト")

        # --- 1. 現状の確認とPDF ---
        total0, _ = adopted_total()
        print(f"現状の採用値合計: {total0}")
        assert abs(total0 - 1690.16) < 0.01, f"現状が 1,690.16 でない: {total0}"
        pdf_current = export_pdf("現状1690.16")

        # --- 2. 耐圧盤除外 → 再計算 → PDF ---
        set_policy("exclude")
        recalc_and_wait()
        total1, _ = adopted_total()
        print(f"除外後の採用値合計: {total1}")
        assert abs(total1 - 1485.73) < 0.01, f"除外後が 1,485.73 でない: {total1}"
        pdf_excluded = export_pdf("耐圧盤除外1485.73")

        # --- 3. 原状復帰（部材単位の完全復帰は snapshot 差分で別途確認） ---
        set_policy(None)
        recalc_and_wait()
        total2, _ = adopted_total()
        print(f"復帰後の採用値合計: {total2}")
        assert abs(total2 - 1690.16) < 0.01, f"復帰が 1,690.16 でない: {total2}"

        browser.close()
        print("DONE")


main()
