from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.db.models import Floor, Member, Project, User
from src.services.import_service import ImportService
from src.services.import_pipeline_service import ImportPipelineService

router = APIRouter()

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
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    # Verify Floor belongs to Project
    floor_result = await db.execute(
        select(Floor).where(Floor.id == floor_id).where(Floor.project_id == project_id)
    )
    floor = floor_result.scalar_one_or_none()
    if not floor:
        raise HTTPException(status_code=404, detail="Floor not found in this project")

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


@router.post("/projects/{project_id}/floors/{floor_id}/import/ai")
async def import_ai_layout(
    project_id: UUID,
    floor_id: UUID,
    file: UploadFile = File(...),
    use_mock: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    PDF/画像をAI解析し、部材レイアウトをインポートする (Phase 6)
    """
    # 1. Access Check
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    floor_result = await db.execute(
        select(Floor).where(Floor.id == floor_id).where(Floor.project_id == project_id)
    )
    floor = floor_result.scalar_one_or_none()
    if not floor:
        raise HTTPException(status_code=404, detail="Floor not found")

    # 2. Read File
    try:
        content = await file.read()
    except Exception:
        raise HTTPException(status_code=400, detail="Failed to read file")

    # 3. Validte File Type (Basic Check)
    if file.content_type not in ["application/pdf", "image/png", "image/jpeg"]:
        # Fallback check by extension if content_type is generic
        filename = file.filename.lower() if file.filename else ""
        if not (filename.endswith(".pdf") or filename.endswith(".png") or filename.endswith(".jpg") or filename.endswith(".jpeg")):
             raise HTTPException(status_code=400, detail="Unsupported file type. Only PDF, PNG, JPG allowed.")

    # 4. Run Pipeline
    pipeline_result = await ImportPipelineService.run_import_pipeline(
        db=db,
        project_id=project_id,
        image_data=content,
        floor_id=floor_id,
        use_mock=use_mock # Can be triggered via query param for testing
    )

    if pipeline_result.get("status") == "FAILED":
        raise HTTPException(status_code=500, detail=f"AI Import Failed: {pipeline_result.get('error')}")

    return pipeline_result
