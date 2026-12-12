import logging
import os
import tempfile
import uuid
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from src.api.admin import require_admin
from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_member_role,
    require_project_editable,
)
from src.config import settings
from src.db.models import BackgroundTask, Floor, Member, MemberSchedule, Project, TaskStatus, User
from src.services.calculation_staleness import mark_stale
from src.services.drawing_preprocess_service import DrawingPreprocessService
from src.services.drawing_service import MAX_DRAWING_BYTES
from src.services.jww_selection import JwwSelection, SelectionConflict, parse_selection
from src.services.import_service import ImportService

router = APIRouter()
logger = logging.getLogger(__name__)


async def _resolve_dispatch_failure(
    db: AsyncSession,
    *,
    task_id: UUID,
    organization_id: UUID,
    celery_task_id: str,
    exc: Exception,
    message: str,
    result_extra: dict | None = None,
) -> tuple[bool, TaskStatus | None]:
    """publish例外時、未取得の自組織タスクだけをFAILEDへ終端する。

    Celeryへの送信成功後に応答だけ失われる場合があるため、workerが既に
    RUNNINGへclaimした行は上書きしない。戻り値のboolはAPIがFAILED化したかを表す。
    """
    failed_id = (await db.execute(
        update(BackgroundTask)
        .where(BackgroundTask.id == task_id)
        .where(BackgroundTask.organization_id == organization_id)
        .where(BackgroundTask.status == TaskStatus.PENDING)
        .values(
            status=TaskStatus.FAILED,
            error=str(exc),
            result={
                "progress": 0,
                "status": "failed",
                "message": message,
                "error_code": "E_TASK_DISPATCH",
                "celery_task_id": celery_task_id,
                **(result_extra or {}),
            },
        )
        .returning(BackgroundTask.id)
    )).scalar_one_or_none()
    await db.commit()
    if failed_id is not None:
        return True, TaskStatus.FAILED

    current_status = (await db.execute(
        select(BackgroundTask.status)
        .where(BackgroundTask.id == task_id)
        .where(BackgroundTask.organization_id == organization_id)
    )).scalar_one_or_none()
    return False, current_status


async def _verify_project_and_floor(
    db: AsyncSession, project_id: UUID, floor_id: UUID, org_id: UUID
) -> None:
    """プロジェクトの組織帰属と階の所属を検証する（取込系3ルート共通）"""
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Project not found")

    floor_result = await db.execute(
        select(Floor).where(Floor.id == floor_id).where(Floor.project_id == project_id)
    )
    if not floor_result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Floor not found in this project")

@router.post("/projects/{project_id}/floors/{floor_id}/import/dxf")
async def import_dxf_file(
    project_id: UUID,
    floor_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """
    DXFファイルをインポートし、現在の階に部材を追加する。
    """
    # 1. Access Check
    await _verify_project_and_floor(db, project_id, floor_id, org_id)

    # 2. Read File（上限+1バイトで打ち切り、巨大入力を全量メモリ化しない）
    try:
        content = await file.read(MAX_DRAWING_BYTES + 1)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="DXFファイルを読み取れませんでした") from exc
    if not content:
        raise HTTPException(status_code=400, detail="DXFファイルが空です")
    if len(content) > MAX_DRAWING_BYTES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"DXFファイルが大きすぎます（上限 "
                f"{MAX_DRAWING_BYTES // (1024 * 1024)}MB）"
            ),
        )

    # 3. Parse DXF
    try:
        members_data, diagnostics = ImportService.parse_dxf_with_diagnostics(
            content, project_id, floor_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not members_data:
        return {
            # 既存クライアント向けのキーを維持し、warningへ具体的な直し方を足す。
            "message": "No valid geometry found in DXF",
            "count": 0,
            "warning": {
                "code": "W_DXF_NO_GEOMETRY",
                "message": diagnostics["message"],
            },
            "diagnostics": diagnostics,
        }

    # 4. Save to DB
    # Bulk insert is more efficient but Member has defaults/relationships.
    # Using add_all for simplicity + SQLAlchemy ORM handling of IDs/types.

    new_members = []
    for m_data in members_data:
        # Filter out keys not in Member model if any (project_id is not in Member)
        # ImportService returns project_id but Member doesn't need it (via floor)
        # Update: ImportService return dict includes project_id, remove it
        m_data.pop("project_id", None)

        member = Member(**m_data)
        new_members.append(member)

    db.add_all(new_members)
    # DXF 取込は部材を足すだけで計算を一切走らせない（AI取込と違い run_full_pipeline も
    # 通らない）。保存されている合計は取り込んだ分だけ足りない状態になるので、
    # 事実として「要再計算」を立てる（2026-08-03 段階4-6）
    if new_members:
        await mark_stale(db, project_id, f"DXFの取込（部材{len(new_members)}件）")
    await db.commit()

    return {
        "message": "Import successful",
        "count": len(new_members),
        "diagnostics": diagnostics,
    }


@router.post("/projects/{project_id}/floors/{floor_id}/import/ai/inspect")
async def inspect_ai_import_file(
    project_id: UUID,
    floor_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """取込前のファイル検査（実体 MIME・ページ数）

    202頁級の大型 PDF は全頁を画像展開せずに応答する。複数ページ画像は
    後半フレームの破損も見逃さないよう全フレームを検証する。
    UI はこの結果でページ選択を出し、/import/ai に page を渡す。
    """
    await _verify_project_and_floor(db, project_id, floor_id, org_id)

    try:
        content = await file.read(MAX_DRAWING_BYTES + 1)
    except Exception:
        raise HTTPException(status_code=400, detail="Failed to read file")

    if len(content) > MAX_DRAWING_BYTES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"ファイルが大きすぎます（上限 "
                f"{MAX_DRAWING_BYTES // (1024 * 1024)}MB）"
            ),
        )

    try:
        page_count = await run_in_threadpool(DrawingPreprocessService.page_count, content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    mime = DrawingPreprocessService.detect_mime(content)

    return {"mime": mime, "is_pdf": mime == "application/pdf", "page_count": page_count}


@router.post("/projects/{project_id}/floors/{floor_id}/import/ai")
async def import_ai_layout(
    project_id: UUID,
    floor_id: UUID,
    file: UploadFile | None = File(None),
    drawing_id: UUID | None = Query(None, description="保管済み図面のID（file の代わりに参照。再送不要）"),
    use_mock: bool = False,
    page: int = Query(
        1, ge=1,
        description="PDF・複数ページTIFFで解析するページ番号（JWWは1固定）",
    ),
    mode: str = Query("replace", pattern="^(replace|append)$",
                      description="同じ出所の再読込では、保護されていない候補だけを照合します"),
    jww_selection: Annotated[str | None, Form()] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """
    JWW/PDF/画像をAI解析し、部材レイアウトをインポートする (Phase 6)

    JWWは原本を内部描画し、PDF・複数ページTIFFは指定ページだけを画像化して解析する。
    入力は file（都度アップロード）か drawing_id（保管済み図面の参照）のどちらか。
    """
    # 1. Access Check
    await _verify_project_and_floor(db, project_id, floor_id, org_id)

    # デモ用の解析は架空の部材を案件へ入れ、入力検査も飛ばす。環境設定で許可した時だけ受ける
    if use_mock and not settings.ALLOW_MOCK_AI_IMPORT:
        raise HTTPException(
            status_code=403,
            detail="デモ用の解析はこの環境では使えません。図面ファイルを選んで取り込んでください。",
        )

    # 2. 入力の解決: 保管済み図面（大容量PDFの再送回避）を優先
    stored_drawing = None
    validated_page_count = None
    if drawing_id is not None:
        from src.services.drawing_service import DrawingService
        stored_drawing = await DrawingService.get_for_project(db, drawing_id, project_id)
        if stored_drawing is None:
            raise HTTPException(status_code=404, detail="指定の図面が見つかりません")
        try:
            content, validated_page_count = await DrawingService.validated_content(
                db, stored_drawing,
            )
        except FileNotFoundError as e:
            raise HTTPException(status_code=410, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    elif file is not None:
        try:
            content = await file.read(MAX_DRAWING_BYTES + 1)
        except Exception:
            raise HTTPException(status_code=400, detail="Failed to read file")
    elif use_mock:
        content = b""
    else:
        raise HTTPException(status_code=400, detail="file か drawing_id のどちらかを指定してください")

    # 3-4. ファイル実体の検証（Content-Type・拡張子は偽装可能なため信用しない）
    # モックモードは画像データを一切使わない（mock_extraction 直行・前処理もスキップ）ため
    # 検証もスキップする（UI はファイル未選択時に "dummy" ダミーファイルを送る）
    if not use_mock:
        if len(content) > MAX_DRAWING_BYTES:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"ファイルが大きすぎます（上限 "
                    f"{MAX_DRAWING_BYTES // (1024 * 1024)}MB）"
                ),
            )

        # JWW/PDF/画像の実体・ページ番号を、ワーカーへ渡す前に検証する。
        if validated_page_count is None:
            try:
                page_count = await run_in_threadpool(
                    DrawingPreprocessService.page_count, content,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            page_count = validated_page_count
        if page > page_count:
            raise HTTPException(
                status_code=400,
                detail=f"ページ番号が範囲外です: {page}（全{page_count}ページ）",
            )

    try:
        selection = parse_selection(jww_selection)
        if selection:
            if use_mock:
                raise ValueError("デモ取込では範囲を指定できません。")
            selection.checked(content)
    except SelectionConflict as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None

    # 4b. 符号表ファースト案内（P10・ブロックしない）: 表が空のまま伏図を取り込むと
    # 寸法がAI目視読みだけで決まる。202 応答に警告を添え、UIが導線トーストを出す
    schedule_warning = None
    if not use_mock:
        row = (await db.execute(
            select(func.count()).select_from(MemberSchedule)
            .where(MemberSchedule.project_id == project_id)
        )).scalar_one()
        if row == 0:
            from src.core.error_codes import user_message
            schedule_warning = {
                "code": "W_SCHEDULE_EMPTY",
                "message": user_message("W_SCHEDULE_EMPTY"),
            }

    # 5. 非同期実行。publish の成否が曖昧な例外で同期fallbackすると、同じ入力を
    # workerとAPIの双方が実行し得る。DB行を一度だけclaimするワーカーへ任せ、
    # publish例外時はまだPENDINGの行だけをFAILEDへ終端する。
    celery_task_id = str(uuid.uuid4())
    task_record = BackgroundTask(
        organization_id=org_id,
        name=f"ai-import-{project_id}",
        status=TaskStatus.PENDING,
        result={"progress": 0, "message": "キュー投入待ち",
                "celery_task_id": celery_task_id},
    )
    db.add(task_record)
    await db.commit()
    await db.refresh(task_record)

    task_path: str | None = None
    preserve_file = stored_drawing is not None
    try:
        if stored_drawing is not None:
            # 保管済み図面は実体を直接参照（129MB級のコピーを作らない・削除もしない）
            task_path = stored_drawing.path
        else:
            upload_dir = "/app/uploads" if os.path.exists("/app/uploads") else tempfile.gettempdir()
            await run_in_threadpool(os.makedirs, upload_dir, exist_ok=True)
            task_path = os.path.join(upload_dir, f"import_{task_record.id}.tmp")

            def _write_task_input() -> None:
                with open(task_path, "xb") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())

            await run_in_threadpool(_write_task_input)

        from src.tasks.calculation_tasks import import_ai_layout_task
        import_ai_layout_task.apply_async(
            args=(
                str(project_id), str(floor_id), task_path, use_mock, page,
                str(task_record.id), mode, preserve_file,
                str(drawing_id) if stored_drawing is not None else None,
            ),
            **({"kwargs": {"jww_selection": selection.model_dump()}} if selection else {}),
            task_id=celery_task_id,
        )
    except Exception as exc:
        # workerがまだclaimしていないPENDINGだけを失敗にできる。publishは成功したが
        # 応答だけ失われworkerが先にRUNNINGへclaimした場合は、ここで上書きしない。
        failed_by_api, current_status = await _resolve_dispatch_failure(
            db,
            task_id=task_record.id,
            organization_id=org_id,
            celery_task_id=celery_task_id,
            exc=exc,
            message="AI解析をキューへ投入できませんでした。時間を置いて再実行してください",
        )

        if failed_by_api:
            if task_path is not None and not preserve_file:
                try:
                    await run_in_threadpool(os.unlink, task_path)
                except FileNotFoundError:
                    pass
                except OSError:
                    # cleanup失敗で本来のbroker障害503を500へすり替えない。
                    logger.warning(
                        "AI取込の一時入力を回収できませんでした: %s",
                        task_path,
                        exc_info=True,
                    )
            raise HTTPException(
                status_code=503,
                detail="AI解析キューを利用できません。時間を置いて再実行してください",
            ) from exc

        # workerが原子的にclaim済みなら、publish応答が失われただけで処理は開始済み。
        # 一時原本はworkerのfinallyが回収するので、API側から削除しない。
        if current_status in (TaskStatus.RUNNING, TaskStatus.COMPLETED):
            return JSONResponse(
                status_code=202,
                content={
                    "task_id": str(task_record.id),
                    "status": current_status.value,
                    "page": page,
                    "message": "AI解析をバックグラウンドで開始しました",
                    "warning": schedule_warning,
                },
            )
        raise HTTPException(
            status_code=503,
            detail="AI解析キューの状態を確認できません。タスク履歴を確認してください",
        ) from exc

    return JSONResponse(
        status_code=202,
        content={
            "task_id": str(task_record.id),
            "status": "PENDING",
            "page": page,
            "message": "AI解析をバックグラウンドで開始しました",
            "warning": schedule_warning,
        },
    )


# ============================================================
# 複数ページ一括取込（WS-E・2026-07-31 import-trust プラン）
# ============================================================

from pydantic import BaseModel, Field


class BatchPageEntry(BaseModel):
    page: int = Field(ge=1)
    role: str = Field(pattern="^(FLOOR_PLAN|SCHEDULE|COLUMN_KEY|SECTION|DETAIL)$",
                      description="実行計画に載るのは伏図・符号表・柱の符号の図と、図ごとに読む断面図・詳細図"
                                  "（2026-11-28 W5 の (6) の 2。表紙・特記・その他は送らない）")
    floor_id: UUID | None = None
    jww_selection: JwwSelection | None = None


class BatchImportRequest(BaseModel):
    drawing_id: UUID
    mode: str = Field("replace", pattern="^(replace|append)$")
    pages: list[BatchPageEntry] = Field(min_length=1, max_length=300)


@router.post("/projects/{project_id}/drawings/{drawing_id}/classify-pages")
async def classify_drawing_pages(
    project_id: UUID,
    drawing_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """保管済み図面の頁役割をAI判定する（202 + task_id・一括取込ウィザードの第0段）。

    判定結果は Drawing.page_roles に保存され、次回は再判定なしで初期値に使える。
    分類は既定値であって固定でない（人間の修正が常に勝つ）。
    """
    result = await db.execute(
        select(Project).where(Project.id == project_id)
        .where(Project.organization_id == org_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Project not found")

    from src.services.drawing_service import DrawingService
    drawing = await DrawingService.get_for_project(db, drawing_id, project_id)
    if drawing is None:
        raise HTTPException(status_code=404, detail="指定の図面が見つかりません")

    celery_task_id = str(uuid.uuid4())
    task_record = BackgroundTask(
        # 進捗行にも組織を刻む（2026-08-03 段階5・照会と中止のテナント境界）
        organization_id=org_id,
        name=f"ai-classify-{project_id}",
        status=TaskStatus.PENDING,
        result={"progress": 0, "message": "キュー投入済み",
                "celery_task_id": celery_task_id},
    )
    db.add(task_record)
    await db.commit()
    await db.refresh(task_record)

    try:
        from src.tasks.calculation_tasks import classify_drawing_pages_task
        classify_drawing_pages_task.apply_async(
            args=(str(project_id), str(drawing_id), str(task_record.id)),
            task_id=celery_task_id,
        )
    except Exception as exc:
        failed_by_api, current_status = await _resolve_dispatch_failure(
            db,
            task_id=task_record.id,
            organization_id=org_id,
            celery_task_id=celery_task_id,
            exc=exc,
            message="頁の種類判定をキューへ投入できませんでした。時間を置いて再実行してください",
        )
        if failed_by_api:
            raise HTTPException(
                status_code=503,
                detail="頁の種類判定キューを利用できません。時間を置いて再実行してください",
            ) from exc
        if current_status in (TaskStatus.RUNNING, TaskStatus.COMPLETED):
            return JSONResponse(status_code=202, content={
                "task_id": str(task_record.id),
                "status": current_status.value,
                "message": "頁の種類判定を開始しました",
                "cached_page_roles": drawing.page_roles,
            })
        raise HTTPException(
            status_code=503,
            detail="頁の種類判定キューの状態を確認できません。タスク履歴を確認してください",
        ) from exc
    return JSONResponse(status_code=202, content={
        "task_id": str(task_record.id),
        "status": "PENDING",
        "message": "頁の種類判定を開始しました",
        "cached_page_roles": drawing.page_roles,
    })


async def _start_batch(db: AsyncSession, *, project_id: UUID, org_id: UUID, default_floor_id: str, drawing_id: str,
                       mode: str, pages: list[dict], resume: dict | None = None, before_commit=None) -> JSONResponse:
    """一括取込の依頼を 1 件作る（取込の開始と、費用の上限で止めた取込の続きで同じ道を使う）"""
    from src.core.reading_trace import reading_event

    celery_task_id = str(uuid.uuid4())
    task_record = BackgroundTask(
        # 進捗行にも組織を刻む（2026-08-03 段階5・照会と中止のテナント境界）
        organization_id=org_id,
        name=f"ai-import-batch-{project_id}",
        status=TaskStatus.PENDING,
        result={"progress": 0, "message": "キュー投入済み",
                "celery_task_id": celery_task_id,
                "total_pages": len(pages)},
    )
    db.add(task_record)
    if before_commit is not None:
        await db.flush()
        await before_commit(task_record)
    await db.commit()
    await db.refresh(task_record)
    trace_id = str(task_record.id)
    reading_event("accepted", task_id=trace_id, pages=len(pages), web=True)

    try:
        from src.tasks.calculation_tasks import import_ai_batch_task
        import_ai_batch_task.apply_async(
            args=(
                str(project_id), default_floor_id, drawing_id, mode, pages,
                str(task_record.id), *([resume] if resume else []),
            ),
            task_id=celery_task_id,
        )
    except Exception as exc:
        reading_event("queue_publish_error", task_id=trace_id, web=True)
        failed_by_api, current_status = await _resolve_dispatch_failure(
            db,
            task_id=task_record.id,
            organization_id=org_id,
            celery_task_id=celery_task_id,
            exc=exc,
            message="一括取込をキューへ投入できませんでした。時間を置いて再実行してください",
            result_extra={"total_pages": len(pages)},
        )
        if failed_by_api:
            raise HTTPException(
                status_code=503,
                detail="一括取込キューを利用できません。時間を置いて再実行してください",
            ) from exc
        if current_status in (TaskStatus.RUNNING, TaskStatus.COMPLETED):
            return JSONResponse(status_code=202, content={
                "task_id": str(task_record.id),
                "status": current_status.value,
                "message": f"一括取込を開始しました（全{len(pages)}頁）",
            })
        raise HTTPException(
            status_code=503,
            detail="一括取込キューの状態を確認できません。タスク履歴を確認してください",
        ) from exc
    reading_event("queued", task_id=trace_id, web=True)
    return JSONResponse(status_code=202, content={
        "task_id": str(task_record.id),
        "status": "PENDING",
        "message": f"一括取込を開始しました（全{len(pages)}頁）",
    })


@router.post("/projects/{project_id}/floors/{floor_id}/import/ai/batch")
async def import_ai_batch(
    project_id: UUID,
    floor_id: UUID,
    body: BatchImportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """複数ページ一括取込（202 + task_id）。

    処理順は符号表→伏図（符号表ファーストの構造的保証）。伏図頁は
    頁ごとに floor_id を割当可能（省略時はパスの階）。立体計算は全頁登録後に1回だけ。
    頁単位の失敗は記録して継続し、進捗は background_tasks.result.pages に頁別で載る。
    """
    await _verify_project_and_floor(db, project_id, floor_id, org_id)

    from src.services.drawing_service import DrawingService
    drawing = await DrawingService.get_for_project(db, body.drawing_id, project_id)
    if drawing is None:
        raise HTTPException(status_code=404, detail="指定の図面が見つかりません")

    try:
        validated_content, validated_page_count = await DrawingService.validated_content(
            db, drawing,
        )
        pages = []
        for entry in body.pages:
            item = {"page": entry.page, "role": entry.role,
                    "floor_id": str(entry.floor_id) if entry.floor_id else None}
            if entry.jww_selection:
                if entry.role not in ("FLOOR_PLAN", "SCHEDULE"):
                    raise HTTPException(422, "範囲選択は伏図と断面リストに対応しています。")
                item["jww_regions"] = entry.jww_selection.checked(validated_content)
                item["jww_sha256"] = entry.jww_selection.source_sha256
            pages.append(item)
        # batch workerは共有原本を改めて読む。入口では検証済み頁数だけを保持し、
        # 300MB級のbytesをキュー投入完了まで二重保持しない。
        del validated_content
    except SelectionConflict as exc:
        raise HTTPException(409, str(exc)) from None
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # 頁番号の範囲・階の帰属を入口で検証（ワーカーに渡る前に 400 で返す）
    for entry in body.pages:
        if entry.page > validated_page_count:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"ページ番号が範囲外です: {entry.page}"
                    f"（全{validated_page_count}ページ）"
                ),
            )
        if entry.floor_id is not None:
            floor_check = await db.execute(
                select(Floor).where(Floor.id == entry.floor_id)
                .where(Floor.project_id == project_id))
            if not floor_check.scalar_one_or_none():
                raise HTTPException(
                    status_code=400,
                    detail=f"ページ{entry.page} の階がこのプロジェクトにありません")

    return await _start_batch(
        db, project_id=project_id, org_id=org_id, default_floor_id=str(floor_id), drawing_id=str(body.drawing_id),
        mode=body.mode, pages=pages)


@router.post("/projects/{project_id}/imports/{task_id}/continue")
async def continue_stopped_import(
    project_id: UUID,
    task_id: UUID,
    db: AsyncSession = Depends(get_db),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    admin: User = Depends(require_admin),
):
    """AI の費用の上限で止めた取込を、止めた頁から続ける（管理者だけ・2026-11-25 W2-b）。

    押した人・増やした額を記録し、止めた段の上限を 1 回分増やして、止めた頁だけの一括取込を始める。
    済んだ頁は読み直さない。すでに置き換えた階の部材は消さない。
    """
    from src.services import ai_spend
    from src.services.import_resume import ResumeConflict, resume_plan
    try:
        stopped_task, stop = await resume_plan(db, project_id, org_id, task_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ResumeConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    inner = [key for key in stop["limits"] if key != "org_day"]
    multiplier = int(stop.get("multiplier") or 1) + (1 if inner else 0)
    # 1 日の上限で止めた取込だけ、今日の上限を増やす。止めたのが昨日まで・押し直しの時は増やさない
    extend_day = ("org_day" in stop["limits"] and stopped_task.updated_at >= ai_spend.day_start()
                  and not await ai_spend.day_extended_for(db, org_id, task_id))

    async def record(new_task: BackgroundTask) -> None:
        limits, _, _ = await ai_spend.organization_limits(db, org_id)
        detail = {"project_id": str(project_id), "stopped_task_id": str(task_id), "continued_task_id": str(new_task.id),
                  "limits": stop["limits"], "multiplier": multiplier,
                  "added_usd": {key: ai_spend.usd(limits[key]) for key in inner}}
        if extend_day:
            await ai_spend.extend_day(db, org_id, user_id=admin.id, detail=detail)
        else:
            await ai_spend.grant(db, org_id, user_id=admin.id, detail=detail)
        stopped_task.result = {**stopped_task.result,
                               "cost_limit": {**stop, "continued_task_id": str(new_task.id)}}

    return await _start_batch(
        db, project_id=project_id, org_id=org_id, default_floor_id=stop["default_floor_id"],
        drawing_id=stop["drawing_id"], mode=stop["mode"], pages=stop["pages"],
        resume={"replaced_floors": stop["replaced_floors"], "multiplier": multiplier, "run_id": stop["run_id"]},
        before_commit=record)
