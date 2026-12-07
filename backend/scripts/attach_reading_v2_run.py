"""通しの出力を、開発用の読取の記録（reading-v2-pilot-<案件>）に流し直しの元として持たせる。

使い方（backend のコンテナの中で）:
    python scripts/attach_reading_v2_run.py <案件の番号> <通しの出力先> [--view 表示用のまとめ.json]

通しの出力は全部の段（S0〜S11）がそろい、原本の指紋が読取の記録の原図と一致し、代役で流した物でない事を
確かめてから、AI の答えを「<出力先>-再生の答え」へ凍らせて書く。使えない通しなら流し直しの元を外し、
理由（流し直しの元を書かなかった理由）を残す。--view を付けると表示用のまとめも差し替える（指紋が合う時だけ）。
出力先はコンテナを作り直しても消えない所（例: uploads の下）に置くこと。
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from src.config import settings  # noqa: E402
from src.db.models import BackgroundTask, TaskStatus  # noqa: E402
from src.services.harness_v2 import rerun, rerun_source, ui_pilot  # noqa: E402


def updated_result(result, out, view=None):
    """読取の記録の result に流し直しの元（と表示用のまとめ）を書いた新しい辞書を返す。合わなければ ValueError。"""
    fingerprint = result["pilot"]["sha256"]
    if rerun.is_running(result):
        raise ValueError("流し直し中は流し直しの元と表示用のまとめを差し替えられません")
    if view is not None:
        if view.get("原本の指紋") != fingerprint:
            raise ValueError("表示用のまとめの原本の指紋が読取の原図と一致しません")
        result = {**result, "view_summary": view}
    return rerun_source.attach(result, out, fingerprint)


async def main(project_id, out, view_path):
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            task = await db.scalar(select(BackgroundTask).where(
                BackgroundTask.name == f"{ui_pilot.READ_TASK_PREFIX}{project_id}",
                BackgroundTask.status == TaskStatus.COMPLETED,
            ).order_by(BackgroundTask.created_at.desc()).limit(1).with_for_update())
            if task is None:
                raise SystemExit("この案件に完了した開発用の読取の記録がありません")
            view = json.loads(Path(view_path).read_text(encoding="utf-8")) if view_path else None
            result = await asyncio.to_thread(updated_result, dict(task.result), out, view)
            task.result = result
            await db.commit()
            print(json.dumps({"流し直しの元": rerun.source_status(result),
                              "書かなかった理由": result.get(rerun.SOURCE_SKIPPED)}, ensure_ascii=False))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("project_id", type=UUID)
    parser.add_argument("out", type=Path)
    parser.add_argument("--view", type=Path)
    args = parser.parse_args()
    asyncio.run(main(args.project_id, args.out, args.view))
