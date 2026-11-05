"""
積算 SSE API - リアルタイム進捗配信
"""
import asyncio
import json
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.db.models import BackgroundTask, Project, TaskStatus, User
from src.db.session import async_session_maker

logger = logging.getLogger(__name__)

router = APIRouter()

async def verify_project_access(
    db: AsyncSession,
    project_id: UUID,
    org_id: UUID
) -> Project:
    """プロジェクトへのアクセス権限を検証 (IDOR対策)"""
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()

    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    return project


@router.get("/projects/{project_id}/calculation/stream")
async def stream_calculation(
    request: Request,
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    SSEエンドポイント - 積算の進捗をリアルタイム配信
    バックグラウンドタスクの状態をポーリングして配信する。
    """
    # IDOR対策
    await verify_project_access(db, project_id, org_id)

    async def event_generator():
        # タスク名のパターンで検索
        task_name_pattern = f"Calculate Quantities for Project {project_id}"

        while True:
            if await request.is_disconnected():
                logger.info("Client disconnected from SSE stream")
                break

            try:
                # 接続を持つのは 1 回の読取の間だけ。セッションは毎回新しいので、
                # 他プロセスが更新した最新の状態を読める。yield と sleep は閉じた後で行う
                # （長い配信の間 API の接続を占有しない）。
                async with async_session_maker() as session:
                    result = await session.execute(
                        select(BackgroundTask)
                        .where(BackgroundTask.name == task_name_pattern)
                        .order_by(desc(BackgroundTask.created_at))
                        .limit(1)
                    )
                    task = result.scalar_one_or_none()
                    task_status = task.status if task else None
                    task_result = task.result if task else None
                    task_error = task.error if task else None

                if task_status is None:
                    yield {
                        "event": "info",
                        "data": json.dumps({"message": "Waiting for calculation to start..."})
                    }
                    await asyncio.sleep(1.0)
                    continue

                # タスクの状態に応じてイベントを送信
                try:
                    if task_status == TaskStatus.RUNNING:
                        # 進行中
                        progress_data = task_result or {}
                        yield {
                            "event": "progress",
                            "data": json.dumps(jsonable_encoder({
                                "status": "RUNNING",
                                "percent": progress_data.get("progress", 0),
                                "message": progress_data.get("message", "Processing...")
                            }))
                        }

                    elif task_status == TaskStatus.COMPLETED:
                        # 完了
                        yield {
                            "event": "complete",
                            "data": json.dumps(jsonable_encoder({
                                "status": "COMPLETED",
                                "result": task_result
                            }))
                        }
                        # 送信後、ループ終了
                        await asyncio.sleep(0.5) # クライアントが受信する時間を確保
                        break

                    elif task_status == TaskStatus.FAILED:
                        # 失敗
                        yield {
                            "event": "error",
                            "data": json.dumps(jsonable_encoder({
                                "status": "FAILED",
                                "error": task_error
                            }))
                        }
                        await asyncio.sleep(0.5)
                        break

                except Exception as e:
                    logger.error(f"SSE Serialization Error: {e}")
                    # エラーイベントを送る試み
                    yield {
                        "event": "error",
                        "data": json.dumps({"status": "FAILED", "error": f"Internal Serialization Error: {str(e)}"})
                    }
                    break
                # ポーリング間隔
                await asyncio.sleep(1.0)

            except Exception as e:
                logger.error(f"SSE Error: {e}")
                yield {
                    "event": "error",
                    "data": json.dumps({"message": "Internal Server Error"})
                }
                break

    return EventSourceResponse(event_generator())
