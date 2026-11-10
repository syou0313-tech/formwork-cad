"""積算の規則を変えた時に、未承認の案件へ要再計算の印を 1 回だけ立てる。

新しい規則で再計算するまで、保存済みの数量は古い規則のままで、帳票には新しい規則の 1 行が
印字される。印を立てれば、画面と帳票が「再計算待ち」と伝える。数量そのものは変えない。
承認済みの案件は確定した数量なので触らない（読むだけ）。

使い方: python scripts/mark_rule_change_stale.py [--dry-run] [--reason "<画面に出す理由>"]
（理由は 200 字まで。省略時は 2026-11-07 の基準化の文言）
"""
import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text  # noqa: E402

from src.db.session import async_session_maker  # noqa: E402
from src.services.calculation_staleness import mark_stale  # noqa: E402

REASON = "積算の規則を公共建築数量積算基準に合わせました。再計算してください"


async def main(dry_run: bool, reason: str = REASON) -> None:
    async with async_session_maker() as db:
        rows = (await db.execute(text("SELECT id, settings FROM projects"))).all()
        targets = [row.id for row in rows if (row.settings or {}).get("status") != "approved"]
        print(f"案件 {len(rows)} 件、未承認 {len(targets)} 件、承認済み {len(rows) - len(targets)} 件")
        if dry_run:
            print("確認だけで終了します（何も変更していません）")
            return
        for project_id in targets:
            await mark_stale(db, project_id, reason)
        await db.commit()
        print(f"要再計算の印を {len(targets)} 件に立てました（理由: {reason}）")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--reason", default=REASON)
    args = parser.parse_args()
    if not args.reason.strip() or len(args.reason) > 200:
        parser.error("--reason は 1〜200 字で指定してください")
    asyncio.run(main(args.dry_run, args.reason))
