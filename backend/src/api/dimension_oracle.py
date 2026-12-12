"""寸法オラクル照合 API（S7・2026-08-06）

- POST /projects/{id}/dimension-oracle/check : CADファイル（JWW/DXF）の文字要素と
  入力済み通り芯スパンを突合し、誤読候補を返す

ステートレス: DBにもディスクにも一切書かない（結果の永続化はやらない事項）。
読み取り専用のチェックなので役割制限も付けない（viewer でも実行できる＝
readiness GET と同じ扱い。書き込み系と違い壊せるものが無い）。
"""
import logging
from typing import Optional
from uuid import UUID

from fastapi import (APIRouter, Depends, File, Form, HTTPException,
                     UploadFile)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_member_role,
)
from src.db.models import Drawing, Project, User
from src.services.dimension_oracle_service import DimensionOracleService

logger = logging.getLogger(__name__)

router = APIRouter()

# 直接アップロードの上限（JWW/DXFの実寸: 実案件JWWは469KB。図形の多い図面でも
# 文字照合には数十MBあれば十分で、それ以上は別物が来ている）
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


@router.post("/projects/{project_id}/dimension-oracle/check")
async def check_dimensions(
    project_id: UUID,
    file: Optional[UploadFile] = File(None),
    drawing_id: Optional[UUID] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """CAD文字要素との寸法照合。file か drawing_id のどちらか一方を指定する"""
    project = (await db.execute(
        select(Project).where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )).scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    if (file is None) == (drawing_id is None):
        raise HTTPException(
            status_code=400,
            detail="CADファイル（JWW/DXF）のアップロードか、保管済み図面の指定の"
                   "どちらか一方を指定してください")

    if file is not None:
        data = await file.read()
        filename = file.filename or ""
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413, detail="ファイルが大きすぎます（上限50MB）")
    else:
        drawing = (await db.execute(
            select(Drawing).where(Drawing.id == drawing_id)
            .where(Drawing.project_id == project_id)
        )).scalar_one_or_none()
        if not drawing:
            raise HTTPException(status_code=404, detail="図面が見つかりません")
        try:
            with open(drawing.path, "rb") as f:
                data = f.read()
        except FileNotFoundError:
            raise HTTPException(
                status_code=410, detail="図面の実体ファイルが見つかりません")
        filename = drawing.filename or ""

    if not data:
        raise HTTPException(status_code=400, detail="ファイルが空です")

    try:
        result = await DimensionOracleService.check(
            db, project_id, data, filename, drawing_id=drawing_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return result
