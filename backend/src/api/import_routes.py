import os
import tempfile
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.db.models import BackgroundTask, Floor, Member, Project, TaskStatus, User
from src.services.drawing_preprocess_service import DrawingPreprocessService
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
    file: UploadFile = File(...),
    use_mock: bool = False,
    page: int = Query(1, ge=1, description="PDF の場合に解析するページ番号（1始まり）"),
    mode: str = Query("replace", pattern="^(replace|append)$",
                      description="replace=未確定部材を置き換え（自動スナップショット付き） / append=既存を残して追記"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    PDF/画像をAI解析し、部材レイアウトをインポートする (Phase 6)

    PDF は指定ページ（既定1ページ目）だけを画像化して解析する。
    多ページ PDF は /import/ai/inspect でページ数を取得し、page で指定する
    """
    # 1. Access Check
    await _verify_project_and_floor(db, project_id, floor_id, org_id)

    # 2. Read File
    try:
        content = await file.read()
    except Exception:
        raise HTTPException(status_code=400, detail="Failed to read file")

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

    # 5. 非同期実行を試みる（Redis/Celeryが利用可能な場合）
    try:
        from src.celery_app import celery_app

        # BackgroundTask レコードを先に作成し、その id で一時ファイル名を一意化する
        # （旧実装の project+floor 固定名は連続取込で「先行タスクの os.remove が
        #   後続の入力を消す」「後発 POST が先行の入力を上書きする」競合を起こした）
        task_record = BackgroundTask(
            name=f"ai-import-{project_id}",
            status=TaskStatus.PENDING,
            result={"progress": 0, "message": "キュー投入済み"},
        )
        db.add(task_record)
        await db.commit()
        await db.refresh(task_record)

        upload_dir = "/app/uploads" if os.path.exists("/app/uploads") else tempfile.gettempdir()
        os.makedirs(upload_dir, exist_ok=True)
        tmp_path = os.path.join(upload_dir, f"import_{task_record.id}.tmp")
        with open(tmp_path, "wb") as f:
            f.write(content)

        # Celery タスク発行（task_record.id を渡し、完了時の結果書込先を一意特定する）
        from src.tasks.calculation_tasks import import_ai_layout_task
        import_ai_layout_task.delay(
            str(project_id), str(floor_id), tmp_path, use_mock, page, str(task_record.id), mode
        )

        return JSONResponse(
            status_code=202,
            content={
                "task_id": str(task_record.id),
                "status": "PENDING",
                "page": page,
                "message": "AI解析をバックグラウンドで開始しました",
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
        )

        if pipeline_result.get("status") == "FAILED":
            raise HTTPException(status_code=500, detail=f"AI Import Failed: {pipeline_result.get('error')}")

        return pipeline_result
