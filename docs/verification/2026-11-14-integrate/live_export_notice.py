"""反映 1 回目の事後の確かめ（2026-11-14・壁打ちの足す 1 行）: 公開中の API のコンテナの中で、帳票の出力と同じ部品
（CalculationService.calculate_project_formwork(save_history=False) → run_watches → with_watch_conditions → watch_notice・
overcount_rows）を呼び、数えすぎの欄の出る案件の「帳票の未確定の文」と「数えすぎの行」の文だけを読む。

- 読むだけ: 最後に rollback する。帳票の出力の経路（api/export.py）と同じく履歴を書かない（save_history=False）。
  見張りも DB に書かない。HTTP もログインも使わない（利用者の名で入らない）。
- 出すのは案件の番号の頭 8 文字と文の形の合否と文そのもの（顧客の符号は数えすぎの行に入らない作り）。

  python3 live_export_notice.py b4491018 462a2e57
  （反映の前に新しい版で試す時は FW_CONTAINER=<隔離の API のコンテナ> を付ける。既定は公開中の formwork-backend-dev）
"""
import json
import os
import subprocess
import sys

CONTAINER = os.environ.get("FW_CONTAINER") or "formwork-backend-dev"

CODE = r'''
import asyncio, json
from sqlalchemy import select, cast, String
from src.db.session import async_session_maker
from src.db.models import Project
from src.services.calculation_service import CalculationService
from src.services.watches.service import run_watches
from src.services.export_notice import watch_notice, with_watch_conditions, overcount_rows
from src.services.calculation_staleness import report_rule_notes
PREFIXES = PREFIXES_JSON
async def main():
    out = {}
    async with async_session_maker() as db:
        for prefix in PREFIXES:
            rows = (await db.execute(select(Project).where(cast(Project.id, String).like(prefix + "%")))).scalars().all()
            if len(rows) != 1:
                out[prefix] = {"error": f"案件が {len(rows)} 件"}
                continue
            project = rows[0]
            result = await CalculationService.calculate_project_formwork(db, project.id, save_history=False)
            result["report_status"] = "approved" if (project.settings or {}).get("status") == "approved" else "draft"
            result["watch"] = await run_watches(db, project)
            result["calculation_rule_notes"] = with_watch_conditions(
                report_rule_notes(project), result["watch"], approved=result["report_status"] == "approved")
            out[prefix] = {"notice": watch_notice(result),
                           "overcount_rows": [f"{r['title']}（{r['amount']}）" for r in overcount_rows(result["watch"])],
                           "premises": [n for n in result["calculation_rule_notes"] if "未回答の前提" in n]}
        await db.rollback()
    print(json.dumps(out, ensure_ascii=False))
asyncio.run(main())
'''


def main(prefixes):
    code = CODE.replace("PREFIXES_JSON", json.dumps(prefixes))
    text = subprocess.run(["docker", "exec", "-i", CONTAINER, "python", "-B", "-"], input=code,
                          capture_output=True, text=True, check=True).stdout
    found = json.loads(text.strip().splitlines()[-1])
    passed = True
    for prefix, item in found.items():
        notice = item.get("notice") or ""
        checks = {
            "notice_has_overcount": "数えすぎの恐れ" in notice or "量の分からない底盤の候補" in notice,
            "no_leading_separator": "：・" not in notice and ":・" not in notice and "・・" not in notice,
            "no_zero_range": "約0〜0㎡" not in notice and all("約0〜0㎡" not in r for r in item.get("overcount_rows") or []),
            "overcount_row": bool(item.get("overcount_rows")),
            "premise_note": bool(item.get("premises")),
        }
        item["checks"] = checks
        passed = passed and not item.get("error") and all(checks.values())
        print(prefix, "合否", all(checks.values()), "|", notice, "|", " / ".join(item.get("overcount_rows") or []))
    print(json.dumps({"passed": passed, "projects": found}, ensure_ascii=False, indent=1))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["b4491018"]))
