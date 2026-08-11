import os
import tempfile
import uuid
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    require_member_role,
    get_current_org_id,
    get_current_user,
    get_db,
    require_project_editable,
)
from src.db.models import BackgroundTask, Floor, Member, MemberSchedule, Project, TaskStatus, User
from src.services.drawing_preprocess_service import DrawingPreprocessService
from src.services.calculation_staleness import mark_stale
from src.services.import_service import ImportService
from src.services.import_pipeline_service import ImportPipelineService

router = APIRouter()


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

    # 2. Read File
    try:
        content = await file.read()
    except Exception:
        raise HTTPException(status_code=400, detail="Failed to read file")

    # 3. Parse DXF
    try:
        members_data = ImportService.parse_dxf(content, project_id, floor_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Invalid DXF: {str(e)}")

    if not members_data:
        return {"message": "No valid geometry found in DXF", "count": 0}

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

    return {"message": "Import successful", "count": len(new_members)}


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
    """取込前のファイル検査（実体 MIME・PDF のページ数）

    202頁級の大型 PDF でも全頁変換せず pdfinfo のみで応答する。
    UI はこの結果でページ選択を出し、/import/ai に page を渡す
    """
    await _verify_project_and_floor(db, project_id, floor_id, org_id)

    try:
        content = await file.read()
    except Exception:
        raise HTTPException(status_code=400, detail="Failed to read file")

    mime = DrawingPreprocessService.detect_mime(content)
    if mime is None:
        raise HTTPException(
            status_code=400,
            detail="対応していないファイル形式です（PDF/PNG/JPEG の実体のみ受け付けます）",
        )

    page_count = 1
    if mime == "application/pdf":
        try:
            page_count = DrawingPreprocessService.pdf_page_count(content)
        except Exception:
            raise HTTPException(status_code=400, detail="PDF を読み取れませんでした（破損の可能性）")

    return {"mime": mime, "is_pdf": mime == "application/pdf", "page_count": page_count}


@router.post("/projects/{project_id}/floors/{floor_id}/import/ai")
async def import_ai_layout(
    project_id: UUID,
    floor_id: UUID,
    file: UploadFile | None = File(None),
    drawing_id: UUID | None = Query(None, description="保管済み図面のID（file の代わりに参照。再送不要）"),
    use_mock: bool = False,
    page: int = Query(1, ge=1, description="PDF の場合に解析するページ番号（1始まり）"),
    mode: str = Query("replace", pattern="^(replace|append)$",
                      description="replace=未確定部材を置き換え（自動スナップショット付き） / append=既存を残して追記"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """
    PDF/画像をAI解析し、部材レイアウトをインポートする (Phase 6)

    PDF は指定ページ（既定1ページ目）だけを画像化して解析する。
    入力は file（都度アップロード）か drawing_id（保管済み図面の参照）のどちらか。
    """
    # 1. Access Check
    await _verify_project_and_floor(db, project_id, floor_id, org_id)

    # 2. 入力の解決: 保管済み図面（大容量PDFの再送回避）を優先
    stored_drawing = None
    if drawing_id is not None:
        from src.services.drawing_service import DrawingService
        stored_drawing = await DrawingService.get_for_project(db, drawing_id, project_id)
        if stored_drawing is None:
            raise HTTPException(status_code=404, detail="指定の図面が見つかりません")
        try:
            content = DrawingService.read_bytes(stored_drawing)
        except FileNotFoundError as e:
            raise HTTPException(status_code=410, detail=str(e))
    elif file is not None:
        try:
            content = await file.read()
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
        mime = DrawingPreprocessService.detect_mime(content)
        if mime is None:
            raise HTTPException(
                status_code=400,
                detail="対応していないファイル形式です（PDF/PNG/JPEG の実体のみ受け付けます）",
            )

        # PDF のページ番号を入口で検証（ワーカーに渡る前に 400 で返す）
        if mime == "application/pdf":
            try:
                page_count = DrawingPreprocessService.pdf_page_count(content)
            except Exception:
                raise HTTPException(status_code=400, detail="PDF を読み取れませんでした（破損の可能性）")
            if page > page_count:
                raise HTTPException(
                    status_code=400,
                    detail=f"ページ番号が範囲外です: {page}（全{page_count}ページ）",
                )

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

    # 5. 非同期実行を試みる（Redis/Celeryが利用可能な場合）
    try:
        from src.celery_app import celery_app

        # BackgroundTask レコードを先に作成し、その id で一時ファイル名を一意化する
        # （旧実装の project+floor 固定名は連続取込で「先行タスクの os.remove が
        #   後続の入力を消す」「後発 POST が先行の入力を上書きする」競合を起こした）
        # celery タスクIDを先に採番して行に保存する（キャンセルAPIが revoke に使う。
        # delay 後の後書きだとワーカーの進捗更新と競合する）
        celery_task_id = str(uuid.uuid4())
        task_record = BackgroundTask(
            # 進捗行にも組織を刻む（2026-08-03 段階5・照会と中止のテナント境界）
            organization_id=org_id,
            name=f"ai-import-{project_id}",
            status=TaskStatus.PENDING,
            result={"progress": 0, "message": "キュー投入済み",
                    "celery_task_id": celery_task_id},
        )
        db.add(task_record)
        await db.commit()
        await db.refresh(task_record)

        if stored_drawing is not None:
            # 保管済み図面は実体を直接参照（129MB級のコピーを作らない・削除もしない）
            task_path = stored_drawing.path
            preserve_file = True
        else:
            upload_dir = "/app/uploads" if os.path.exists("/app/uploads") else tempfile.gettempdir()
            os.makedirs(upload_dir, exist_ok=True)
            task_path = os.path.join(upload_dir, f"import_{task_record.id}.tmp")
            with open(task_path, "wb") as f:
                f.write(content)
            preserve_file = False

        # Celery タスク発行（task_record.id を渡し、完了時の結果書込先を一意特定する）
        from src.tasks.calculation_tasks import import_ai_layout_task
        import_ai_layout_task.apply_async(
            args=(
                str(project_id), str(floor_id), task_path, use_mock, page,
                str(task_record.id), mode, preserve_file,
                # 保管済み図面から取り込んだ場合のみ出所を辿れる（3-3 視覚トレーサビリティ）
                str(drawing_id) if stored_drawing is not None else None,
            ),
            task_id=celery_task_id,
        )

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
    except Exception:
        # Celery/Redis が利用不可の場合は同期実行（フォールバック）
        pipeline_result = await ImportPipelineService.run_import_pipeline(
            db=db,
            project_id=project_id,
            image_data=content,
            floor_id=floor_id,
            use_mock=use_mock,
            page=page,
            mode=mode,
            drawing_id=drawing_id if stored_drawing is not None else None,
        )

        if pipeline_result.get("status") == "REJECTED":
            # 受け入れ検証ゲート却下: 入力起因（AI応答の破綻）＝422・日本語文言
            raise HTTPException(status_code=422, detail=pipeline_result.get("error"))
        if pipeline_result.get("status") == "FAILED":
            raise HTTPException(status_code=500, detail=f"AI Import Failed: {pipeline_result.get('error')}")

        return pipeline_result


# ============================================================
# 複数ページ一括取込（WS-E・2026-07-31 import-trust プラン）
# ============================================================

from pydantic import BaseModel, Field


class BatchPageEntry(BaseModel):
    page: int = Field(ge=1)
    role: str = Field(pattern="^(FLOOR_PLAN|SCHEDULE)$",
                      description="実行計画に載るのは伏図と符号表のみ（他は対象外として送らない）")
    floor_id: UUID | None = None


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

    from src.db.models import Drawing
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

    from src.tasks.calculation_tasks import classify_drawing_pages_task
    classify_drawing_pages_task.apply_async(
        args=(str(project_id), str(drawing_id), str(task_record.id)),
        task_id=celery_task_id,
    )
    return JSONResponse(status_code=202, content={
        "task_id": str(task_record.id),
        "status": "PENDING",
        "message": "頁の種類判定を開始しました",
        "cached_page_roles": drawing.page_roles,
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

    # 頁番号の範囲・階の帰属を入口で検証（ワーカーに渡る前に 400 で返す）
    for entry in body.pages:
        if entry.page > drawing.page_count:
            raise HTTPException(
                status_code=400,
                detail=f"ページ番号が範囲外です: {entry.page}（全{drawing.page_count}ページ）")
        if entry.floor_id is not None:
            floor_check = await db.execute(
                select(Floor).where(Floor.id == entry.floor_id)
                .where(Floor.project_id == project_id))
            if not floor_check.scalar_one_or_none():
                raise HTTPException(
                    status_code=400,
                    detail=f"ページ{entry.page} の階がこのプロジェクトにありません")

    celery_task_id = str(uuid.uuid4())
    task_record = BackgroundTask(
        # 進捗行にも組織を刻む（2026-08-03 段階5・照会と中止のテナント境界）
        organization_id=org_id,
        name=f"ai-import-batch-{project_id}",
        status=TaskStatus.PENDING,
        result={"progress": 0, "message": "キュー投入済み",
                "celery_task_id": celery_task_id,
                "total_pages": len(body.pages)},
    )
    db.add(task_record)
    await db.commit()
    await db.refresh(task_record)

    from src.tasks.calculation_tasks import import_ai_batch_task
    import_ai_batch_task.apply_async(
        args=(
            str(project_id), str(floor_id), str(body.drawing_id), body.mode,
            [{"page": e.page, "role": e.role,
              "floor_id": str(e.floor_id) if e.floor_id else None}
             for e in body.pages],
            str(task_record.id),
        ),
        task_id=celery_task_id,
    )
    return JSONResponse(status_code=202, content={
        "task_id": str(task_record.id),
        "status": "PENDING",
        "message": f"一括取込を開始しました（全{len(body.pages)}頁）",
    })
