"""
部材マスター（MemberMaster）のAPIルーター
積算士ワークフロー対応: 符号→仕様のCRUD操作
"""

from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, HTTPException, Depends, Query
from sqlalchemy import select, func, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.spatial import MemberMaster, FloorMaster
from app.schemas.member_master_schemas import (
    MemberMasterCreate,
    MemberMasterUpdate,
    MemberMasterResponse,
    MemberMasterListResponse,
    MemberMasterSummary
)

router = APIRouter(prefix="/member-masters", tags=["Member Masters"])


@router.get("/", response_model=MemberMasterListResponse)
async def list_member_masters(
    project_id: UUID,
    member_type: Optional[str] = Query(None, description="filter by type: column, beam, wall, slab"),
    floor_name: Optional[str] = Query(None, description="filter by floor"),
    db: AsyncSession = Depends(get_db)
):
    """
    部材マスター一覧を取得
    プロジェクト内の全部材符号とその仕様を返す
    """
    query = select(MemberMaster).where(MemberMaster.project_id == project_id)
    
    if member_type:
        query = query.where(MemberMaster.member_type == member_type)
    if floor_name:
        query = query.where(MemberMaster.floor_name == floor_name)
    
    query = query.order_by(MemberMaster.member_type, MemberMaster.member_code, MemberMaster.floor_name)
    
    result = await db.execute(query)
    items = result.scalars().all()
    
    # 統計情報を計算
    by_type = {}
    by_floor = {}
    for item in items:
        by_type[item.member_type] = by_type.get(item.member_type, 0) + 1
        if item.floor_name:
            by_floor[item.floor_name] = by_floor.get(item.floor_name, 0) + 1
    
    return MemberMasterListResponse(
        items=[MemberMasterResponse.model_validate(item) for item in items],
        total=len(items),
        by_type=by_type,
        by_floor=by_floor
    )


@router.get("/{member_master_id}", response_model=MemberMasterResponse)
async def get_member_master(
    member_master_id: int,
    db: AsyncSession = Depends(get_db)
):
    """
    部材マスターを1件取得
    """
    result = await db.execute(
        select(MemberMaster).where(MemberMaster.id == member_master_id)
    )
    member = result.scalar_one_or_none()
    
    if not member:
        raise HTTPException(status_code=404, detail="Member master not found")
    
    return MemberMasterResponse.model_validate(member)


@router.get("/by-code/{member_code}", response_model=List[MemberMasterResponse])
async def get_member_masters_by_code(
    member_code: str,
    project_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    部材符号で検索（階ごとに複数の仕様がある場合があるためリスト返却）
    例: C1の仕様を階ごとに取得
    """
    result = await db.execute(
        select(MemberMaster)
        .where(MemberMaster.project_id == project_id)
        .where(MemberMaster.member_code == member_code)
        .order_by(MemberMaster.floor_name)
    )
    items = result.scalars().all()
    
    return [MemberMasterResponse.model_validate(item) for item in items]


@router.post("/", response_model=MemberMasterResponse, status_code=201)
async def create_member_master(
    data: MemberMasterCreate,
    db: AsyncSession = Depends(get_db)
):
    """
    部材マスターを新規作成
    積算士フロー: 符号認識 → 仕様登録
    """
    # 重複チェック（同一プロジェクト・同一符号・同一階）
    existing = await db.execute(
        select(MemberMaster)
        .where(MemberMaster.project_id == data.project_id)
        .where(MemberMaster.member_code == data.member_code)
        .where(MemberMaster.floor_name == data.floor_name)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=409,
            detail=f"Member master with code '{data.member_code}' for floor '{data.floor_name}' already exists"
        )
    
    member = MemberMaster(**data.model_dump())
    db.add(member)
    await db.commit()
    await db.refresh(member)
    
    return MemberMasterResponse.model_validate(member)


@router.post("/bulk", response_model=List[MemberMasterResponse], status_code=201)
async def create_member_masters_bulk(
    items: List[MemberMasterCreate],
    db: AsyncSession = Depends(get_db)
):
    """
    部材マスターを一括作成
    AI検出結果の一括登録に使用
    """
    created = []
    for data in items:
        member = MemberMaster(**data.model_dump())
        db.add(member)
        created.append(member)
    
    await db.commit()
    
    for member in created:
        await db.refresh(member)
    
    return [MemberMasterResponse.model_validate(m) for m in created]


@router.patch("/{member_master_id}", response_model=MemberMasterResponse)
async def update_member_master(
    member_master_id: int,
    data: MemberMasterUpdate,
    db: AsyncSession = Depends(get_db)
):
    """
    部材マスターを更新
    ユーザーによる検証・修正に使用
    """
    result = await db.execute(
        select(MemberMaster).where(MemberMaster.id == member_master_id)
    )
    member = result.scalar_one_or_none()
    
    if not member:
        raise HTTPException(status_code=404, detail="Member master not found")
    
    update_data = data.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(member, key, value)
    
    await db.commit()
    await db.refresh(member)
    
    return MemberMasterResponse.model_validate(member)


@router.delete("/{member_master_id}", status_code=204)
async def delete_member_master(
    member_master_id: int,
    db: AsyncSession = Depends(get_db)
):
    """
    部材マスターを削除
    注意: 参照している空間データがある場合はエラー
    """
    result = await db.execute(
        select(MemberMaster).where(MemberMaster.id == member_master_id)
    )
    member = result.scalar_one_or_none()
    
    if not member:
        raise HTTPException(status_code=404, detail="Member master not found")
    
    # TODO: 参照チェック（spatial_*テーブルから参照されているか確認）
    
    await db.delete(member)
    await db.commit()


@router.delete("/project/{project_id}", status_code=204)
async def delete_all_member_masters(
    project_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクト内の全部材マスターを削除
    再読み込み時のクリアに使用
    """
    await db.execute(
        delete(MemberMaster).where(MemberMaster.project_id == project_id)
    )
    await db.commit()


@router.post("/{member_master_id}/verify", response_model=MemberMasterResponse)
async def verify_member_master(
    member_master_id: int,
    db: AsyncSession = Depends(get_db)
):
    """
    部材マスターを検証済みにする
    積算士による確認完了を記録
    """
    result = await db.execute(
        select(MemberMaster).where(MemberMaster.id == member_master_id)
    )
    member = result.scalar_one_or_none()
    
    if not member:
        raise HTTPException(status_code=404, detail="Member master not found")
    
    member.verified_by_user = True
    await db.commit()
    await db.refresh(member)
    
    return MemberMasterResponse.model_validate(member)
