"""
空間データAPI
建築的ブール演算を使用した型枠数量計算
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional

from app.db.database import get_db
from app.schemas.spatial_schemas import (
    SpatialColumnCreate,
    SpatialColumnResponse,
    SpatialBeamCreate,
    SpatialBeamResponse,
    SpatialWallCreate,
    SpatialWallResponse,
    SpatialSlabCreate,
    SpatialSlabResponse
)
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab
from app.services.spatial_calculator import SpatialCalculator
from geoalchemy2.shape import to_shape
from geoalchemy2.functions import ST_Intersects
from sqlalchemy.orm import selectinload

router = APIRouter(prefix="/api/spatial", tags=["spatial"])


@router.post("/columns", response_model=SpatialColumnResponse)
async def create_column(
    column_data: SpatialColumnCreate,
    db: AsyncSession = Depends(get_db)
):
    """
    柱を作成（グリッドスナップ適用）
    """
    from geoalchemy2.functions import ST_GeomFromText, ST_SnapToGrid, ST_MakeValid
    from sqlalchemy import select
    
    # GeoAlchemy2関数を使用してジオメトリを処理
    # WKT文字列 -> ジオメトリ -> グリッドスナップ -> バリデーション
    geom_expr = ST_MakeValid(
        ST_SnapToGrid(
            ST_GeomFromText(str(column_data.geometry), 4326),
            0.001
        )
    )
    
    # ジオメトリを評価して取得
    stmt = select(geom_expr)
    result = await db.execute(stmt)
    processed_geom = result.scalar()
    
    column = SpatialColumn(
        project_id=column_data.project_id,
        geometry=processed_geom,
        width_mm=column_data.width_mm,
        depth_mm=column_data.depth_mm,
        height_mm=column_data.height_mm,
        column_type_name=column_data.column_type_name
    )
    
    db.add(column)
    await db.commit()
    await db.refresh(column)
    
    return column


@router.post("/beams", response_model=SpatialBeamResponse)
async def create_beam(
    beam_data: SpatialBeamCreate,
    db: AsyncSession = Depends(get_db)
):
    """
    梁を作成（グリッドスナップ適用）
    """
    from sqlalchemy import text
    
    snap_stmt = text("""
        SELECT ST_MakeValid(
            ST_SnapToGrid(
                ST_GeomFromText(:wkt, 4326),
                0.001
            )
        )
    """)
    
    result = await db.execute(snap_stmt, {"wkt": str(beam_data.geometry)})
    snapped_geom = result.scalar()
    
    beam = SpatialBeam(
        project_id=beam_data.project_id,
        geometry=snapped_geom,
        width_mm=beam_data.width_mm,
        height_mm=beam_data.height_mm,
        length_mm=beam_data.length_mm,
        beam_type_name=beam_data.beam_type_name
    )
    
    db.add(beam)
    await db.commit()
    await db.refresh(beam)
    
    return beam


@router.post("/walls", response_model=SpatialWallResponse)
async def create_wall(
    wall_data: SpatialWallCreate,
    db: AsyncSession = Depends(get_db)
):
    """
    壁を作成（グリッドスナップ適用）
    """
    from sqlalchemy import text
    
    snap_stmt = text("""
        SELECT ST_MakeValid(
            ST_SnapToGrid(
                ST_GeomFromText(:wkt, 4326),
                0.001
            )
        )
    """)
    
    result = await db.execute(snap_stmt, {"wkt": str(wall_data.geometry)})
    snapped_geom = result.scalar()
    
    wall = SpatialWall(
        project_id=wall_data.project_id,
        geometry=snapped_geom,
        thickness_mm=wall_data.thickness_mm,
        height_mm=wall_data.height_mm,
        wall_type_name=wall_data.wall_type_name
    )
    
    db.add(wall)
    await db.commit()
    await db.refresh(wall)
    
    return wall


@router.post("/slabs", response_model=SpatialSlabResponse)
async def create_slab(
    slab_data: SpatialSlabCreate,
    db: AsyncSession = Depends(get_db)
):
    """
    スラブを作成（グリッドスナップ適用）
    """
    from sqlalchemy import text
    
    snap_stmt = text("""
        SELECT ST_MakeValid(
            ST_SnapToGrid(
                ST_GeomFromText(:wkt, 4326),
                0.001
            )
        )
    """)
    
    result = await db.execute(snap_stmt, {"wkt": str(slab_data.geometry)})
    snapped_geom = result.scalar()
    
    slab = SpatialSlab(
        project_id=slab_data.project_id,
        geometry=snapped_geom,
        thickness_mm=slab_data.thickness_mm,
        slab_type_name=slab_data.slab_type_name
    )
    
    db.add(slab)
    await db.commit()
    await db.refresh(slab)
    
    return slab


@router.post("/calculate/{project_id}")
async def calculate_formwork_quantities(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクト内の全部材の型枠数量を計算し、詳細結果を返す
    """
    calculator = SpatialCalculator(db)
    
    try:
        # 1. 計算実行（DB更新）
        await calculator.calculate_net_geometries(project_id)
        
        # 2. 更新されたデータを取得
        from sqlalchemy import select
        
        # 柱
        stmt = select(SpatialColumn).where(SpatialColumn.project_id == project_id)
        result = await db.execute(stmt)
        columns = result.scalars().all()
        
        # 梁
        stmt = select(SpatialBeam).where(SpatialBeam.project_id == project_id)
        result = await db.execute(stmt)
        beams = result.scalars().all()
        
        # 壁
        stmt = select(SpatialWall).where(SpatialWall.project_id == project_id)
        result = await db.execute(stmt)
        walls = result.scalars().all()
        
        # スラブ
        stmt = select(SpatialSlab).where(SpatialSlab.project_id == project_id)
        result = await db.execute(stmt)
        slabs = result.scalars().all()
        
        # 3. 部材ごとのサマリー情報を集計
        columns_summary = {
            "total_count": len(columns),
            "total_formwork_sqm": sum(c.formwork_area_sqm or 0 for c in columns),
            "total_volume_m3": sum(c.net_volume_m3 or 0 for c in columns)
        }
        
        beams_summary = {
            "total_count": len(beams),
            "total_formwork_sqm": sum(b.formwork_area_sqm or 0 for b in beams),
            "total_volume_m3": sum(b.net_volume_m3 or 0 for b in beams)
        }
        
        walls_summary = {
            "total_count": len(walls),
            "total_formwork_sqm": sum(w.formwork_area_sqm or 0 for w in walls),
            "total_volume_m3": sum(w.net_volume_m3 or 0 for w in walls),
            "total_deduction_sqm": sum(w.deduction_area_sqm or 0 for w in walls)
        }
        
        slabs_summary = {
            "total_count": len(slabs),
            "total_formwork_sqm": sum(s.formwork_area_sqm or 0 for s in slabs),
            "total_volume_m3": sum(s.net_volume_m3 or 0 for s in slabs)
        }
        
        # 4. 合計面積計算
        total_area = (
            columns_summary["total_formwork_sqm"] +
            beams_summary["total_formwork_sqm"] +
            walls_summary["total_formwork_sqm"] +
            slabs_summary["total_formwork_sqm"]
        )

        # 5. フロントエンドが期待する形式で返す
        return {
            "project_id": project_id,
            "total_formwork_area_sqm": total_area,
            "columns": columns_summary,
            "beams": beams_summary,
            "walls": walls_summary,
            "slabs": slabs_summary,
            "message": f"計算完了: 合計型枠面積 {total_area:.2f} m²"
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"計算エラー: {str(e)}"
        )



@router.get("/columns/{project_id}", response_model=List[SpatialColumnResponse])
async def get_columns(
    project_id: str,
    bbox: Optional[str] = None,
    page: Optional[int] = None,  # ページフィルタリング用
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトの柱一覧を取得
    
    Args:
        project_id: プロジェクトID
        bbox: バウンディングボックス（カンマ区切り）
              例: "139.0,35.0,140.0,36.0"
              省略時は全データを返却（後方互換性）
        page: ページ番号（source_pageフィルタリング用）
              例: 120
              省略時は全ページのデータを返却
    """
    from sqlalchemy import select
    from geoalchemy2.functions import ST_MakeEnvelope
    from uuid import UUID
    
    # project_idをUUIDに変換
    try:
        project_uuid = UUID(project_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid project_id format")
    
    stmt = select(SpatialColumn).options(selectinload(SpatialColumn.member_master)).where(SpatialColumn.project_id == project_uuid)
    
    # ビューポート・カリング
    if bbox:
        try:
            xmin, ymin, xmax, ymax = map(float, bbox.split(','))
            bbox_geom = ST_MakeEnvelope(xmin, ymin, xmax, ymax, 4326)
            stmt = stmt.where(ST_Intersects(SpatialColumn.geometry, bbox_geom))
        except ValueError:
            raise HTTPException(
                status_code=400, 
                detail="Invalid bbox format. Expected: 'xmin,ymin,xmax,ymax'"
            )
    
    # ページフィルタリング
    if page is not None:
        stmt = stmt.where(SpatialColumn.source_page == page)
    
    result = await db.execute(stmt)
    columns = result.scalars().all()
    
    return columns


@router.put("/columns/{column_id}", response_model=SpatialColumnResponse)
async def update_column(
    column_id: str,
    width_mm: Optional[float] = None,
    depth_mm: Optional[float] = None,
    height_mm: Optional[float] = None,
    db: AsyncSession = Depends(get_db)
):
    """
    柱の寸法を更新
    """
    from sqlalchemy import select, update
    from uuid import UUID
    
    try:
        column_uuid = UUID(column_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid column_id format")
    
    # 柱を取得
    stmt = select(SpatialColumn).where(SpatialColumn.id == column_uuid)
    result = await db.execute(stmt)
    column = result.scalar_one_or_none()
    
    if not column:
        raise HTTPException(status_code=404, detail="Column not found")
    
    # 寸法を更新
    if width_mm is not None:
        column.width_mm = width_mm
    if depth_mm is not None:
        column.depth_mm = depth_mm
    if height_mm is not None:
        column.height_mm = height_mm
    
    await db.commit()
    await db.refresh(column)
    
    return column


@router.get("/beams/{project_id}", response_model=List[SpatialBeamResponse])
async def get_beams(
    project_id: str,
    bbox: Optional[str] = None,
    page: Optional[int] = None,  # ページフィルタリング用
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトの梁一覧を取得
    
    Args:
        project_id: プロジェクトID
        bbox: バウンディングボックス（カンマ区切り）
              例: "139.0,35.0,140.0,36.0"
              省略時は全データを返却（後方互換性）
        page: ページ番号（source_pageフィルタリング用）
    """
    from sqlalchemy import select
    from geoalchemy2.functions import ST_MakeEnvelope
    from uuid import UUID
    
    # project_idをUUIDに変換
    try:
        project_uuid = UUID(project_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid project_id format")
    
    stmt = select(SpatialBeam).options(selectinload(SpatialBeam.member_master)).where(SpatialBeam.project_id == project_uuid)
    
    # ビューポート・カリング
    if bbox:
        try:
            xmin, ymin, xmax, ymax = map(float, bbox.split(','))
            bbox_geom = ST_MakeEnvelope(xmin, ymin, xmax, ymax, 4326)
            stmt = stmt.where(ST_Intersects(SpatialBeam.geometry, bbox_geom))
        except ValueError:
            raise HTTPException(
                status_code=400, 
                detail="Invalid bbox format. Expected: 'xmin,ymin,xmax,ymax'"
            )
    
    # ページフィルタリング
    if page is not None:
        stmt = stmt.where(SpatialBeam.source_page == page)
    
    result = await db.execute(stmt)
    beams = result.scalars().all()
    
    return beams


@router.put("/beams/{beam_id}", response_model=SpatialBeamResponse)
async def update_beam(
    beam_id: str,
    width_mm: Optional[float] = None,
    height_mm: Optional[float] = None,
    length_mm: Optional[float] = None,
    db: AsyncSession = Depends(get_db)
):
    """
    梁の寸法を更新
    """
    from sqlalchemy import select
    from uuid import UUID
    
    try:
        beam_uuid = UUID(beam_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid beam_id format")
    
    stmt = select(SpatialBeam).where(SpatialBeam.id == beam_uuid)
    result = await db.execute(stmt)
    beam = result.scalar_one_or_none()
    
    if not beam:
        raise HTTPException(status_code=404, detail="Beam not found")
    
    if width_mm is not None:
        beam.width_mm = width_mm
    if height_mm is not None:
        beam.height_mm = height_mm
    if length_mm is not None:
        beam.length_mm = length_mm
    
    await db.commit()
    await db.refresh(beam)
    
    return beam


@router.get("/walls/{project_id}", response_model=List[SpatialWallResponse])
async def get_walls(
    project_id: str,
    bbox: Optional[str] = None,
    page: Optional[int] = None,  # ページフィルタリング用
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトの壁一覧を取得
    
    Args:
        project_id: プロジェクトID
        bbox: バウンディングボックス（カンマ区切り）
              例: "139.0,35.0,140.0,36.0"
              省略時は全データを返却（後方互換性）
        page: ページ番号（source_pageフィルタリング用）
    """
    from sqlalchemy import select
    from geoalchemy2.functions import ST_MakeEnvelope
    from uuid import UUID
    
    # project_idをUUIDに変換
    try:
        project_uuid = UUID(project_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid project_id format")
    
    stmt = select(SpatialWall).options(selectinload(SpatialWall.member_master)).where(SpatialWall.project_id == project_uuid)
    
    # ビューポート・カリング
    if bbox:
        try:
            xmin, ymin, xmax, ymax = map(float, bbox.split(','))
            bbox_geom = ST_MakeEnvelope(xmin, ymin, xmax, ymax, 4326)
            stmt = stmt.where(ST_Intersects(SpatialWall.geometry, bbox_geom))
        except ValueError:
            raise HTTPException(
                status_code=400, 
                detail="Invalid bbox format. Expected: 'xmin,ymin,xmax,ymax'"
            )
    
    # ページフィルタリング
    if page is not None:
        stmt = stmt.where(SpatialWall.source_page == page)
    
    result = await db.execute(stmt)
    walls = result.scalars().all()
    
    return walls


@router.put("/walls/{wall_id}", response_model=SpatialWallResponse)
async def update_wall(
    wall_id: str,
    thickness_mm: Optional[float] = None,
    height_mm: Optional[float] = None,
    db: AsyncSession = Depends(get_db)
):
    """
    壁の寸法を更新
    """
    from sqlalchemy import select
    from uuid import UUID
    
    try:
        wall_uuid = UUID(wall_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid wall_id format")
    
    stmt = select(SpatialWall).where(SpatialWall.id == wall_uuid)
    result = await db.execute(stmt)
    wall = result.scalar_one_or_none()
    
    if not wall:
        raise HTTPException(status_code=404, detail="Wall not found")
    
    if thickness_mm is not None:
        wall.thickness_mm = thickness_mm
    if height_mm is not None:
        wall.height_mm = height_mm
    
    await db.commit()
    await db.refresh(wall)
    
    return wall


@router.get("/slabs/{project_id}", response_model=List[SpatialSlabResponse])
async def get_slabs(
    project_id: str,
    bbox: Optional[str] = None,
    page: Optional[int] = None,  # ページフィルタリング用
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトのスラブ一覧を取得
    
    Args:
        project_id: プロジェクトID
        bbox: バウンディングボックス（カンマ区切り）
              例: "139.0,35.0,140.0,36.0"
              省略時は全データを返却（後方互換性）
        page: ページ番号（source_pageフィルタリング用）
    """
    from sqlalchemy import select
    from geoalchemy2.functions import ST_MakeEnvelope
    from uuid import UUID
    
    # project_idをUUIDに変換
    try:
        project_uuid = UUID(project_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid project_id format")
    
    stmt = select(SpatialSlab).options(selectinload(SpatialSlab.member_master)).where(SpatialSlab.project_id == project_uuid)
    
    # ビューポート・カリング
    if bbox:
        try:
            xmin, ymin, xmax, ymax = map(float, bbox.split(','))
            bbox_geom = ST_MakeEnvelope(xmin, ymin, xmax, ymax, 4326)
            stmt = stmt.where(ST_Intersects(SpatialSlab.geometry, bbox_geom))
        except ValueError:
            raise HTTPException(
                status_code=400, 
                detail="Invalid bbox format. Expected: 'xmin,ymin,xmax,ymax'"
            )
    
    # ページフィルタリング
    if page is not None:
        stmt = stmt.where(SpatialSlab.source_page == page)
    
    result = await db.execute(stmt)
    slabs = result.scalars().all()
    
    return slabs


@router.put("/slabs/{slab_id}", response_model=SpatialSlabResponse)
async def update_slab(
    slab_id: str,
    thickness_mm: Optional[float] = None,
    db: AsyncSession = Depends(get_db)
):
    """
    スラブの寸法を更新
    """
    from sqlalchemy import select
    from uuid import UUID
    
    try:
        slab_uuid = UUID(slab_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid slab_id format")
    
    stmt = select(SpatialSlab).where(SpatialSlab.id == slab_uuid)
    result = await db.execute(stmt)
    slab = result.scalar_one_or_none()
    
    if not slab:
        raise HTTPException(status_code=404, detail="Slab not found")
    
    if thickness_mm is not None:
        slab.thickness_mm = thickness_mm
    
    await db.commit()
    await db.refresh(slab)
    
    return slab


@router.get("/stairs/{project_id}")
async def get_stairs(
    project_id: str,
    floor: Optional[str] = None,
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトの階段一覧を取得
    
    Args:
        project_id: プロジェクトID
        floor: フロアフィルタリング（例: "1F", "2F"）
    """
    from sqlalchemy import text
    from uuid import UUID
    
    try:
        project_uuid = UUID(project_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid project_id format")
    
    # Raw SQLで階段データを取得
    sql = """
        SELECT 
            id, symbol, stair_type, description,
            width_mm, tread_mm, riser_mm, landing_thickness_mm, step_count,
            floor, layer, status, member_name,
            landing_formwork_sqm, flight_formwork_sqm, stringer_formwork_sqm, total_formwork_sqm,
            grid_x_from, grid_x_to, grid_y_from, grid_y_to,
            ST_AsGeoJSON(geometry) as geometry_json,
            original_ai_data,
            created_at
        FROM spatial_stairs
        WHERE project_id = :project_id
    """
    
    params = {"project_id": str(project_uuid)}
    
    if floor:
        sql += " AND floor = :floor"
        params["floor"] = floor
    
    sql += " ORDER BY floor, symbol"
    
    result = await db.execute(text(sql), params)
    rows = result.mappings().all()
    
    stairs = []
    for row in rows:
        stairs.append({
            "id": row["id"],
            "symbol": row["symbol"],
            "stair_type": row["stair_type"],
            "description": row["description"],
            "dimensions": {
                "width_mm": row["width_mm"],
                "tread_mm": row["tread_mm"],
                "riser_mm": row["riser_mm"],
                "landing_thickness_mm": row["landing_thickness_mm"],
                "step_count": row["step_count"]
            },
            "floor": row["floor"],
            "layer": row["layer"],
            "status": row["status"],
            "member_name": row["member_name"],
            "formwork": {
                "landing_sqm": row["landing_formwork_sqm"],
                "flight_sqm": row["flight_formwork_sqm"],
                "stringer_sqm": row["stringer_formwork_sqm"],
                "total_sqm": row["total_formwork_sqm"]
            },
            "grid": {
                "x_from": row["grid_x_from"],
                "x_to": row["grid_x_to"],
                "y_from": row["grid_y_from"],
                "y_to": row["grid_y_to"]
            },
            "geometry": row["geometry_json"],
            "original_ai_data": row["original_ai_data"]
        })
    
    return {
        "project_id": project_id,
        "stairs": stairs,
        "summary": {
            "total_count": len(stairs),
            "total_formwork_sqm": sum(s["formwork"]["total_sqm"] or 0 for s in stairs)
        }
    }


@router.get("/deductions/{project_id}")
async def get_deductions(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトの減算エリア（部材間の交差部分）を取得
    
    型枠計算で控除される部分を可視化するためのデータを返す:
    - 梁と柱の交差部分
    - 壁と柱の交差部分
    - 壁と梁の交差部分
    - スラブと柱の交差部分
    - スラブと梁の交差部分
    - スラブと壁の交差部分
    """
    from sqlalchemy import select, text
    from geoalchemy2.functions import ST_Intersection, ST_AsGeoJSON, ST_Area
    from uuid import UUID
    
    try:
        project_uuid = UUID(project_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid project_id format")
    
    deductions = []
    
    try:
        # 1. 梁と柱の交差（梁から柱を控除）
        beam_column_sql = text("""
            SELECT 
                b.id as beam_id,
                c.id as column_id,
                'beam_column' as deduction_type,
                ST_AsGeoJSON(ST_Intersection(b.geometry, c.geometry)) as geometry,
                ST_Area(ST_Intersection(b.geometry, c.geometry)) as area_sqm
            FROM spatial_beams b
            JOIN spatial_columns c ON ST_Intersects(b.geometry, c.geometry)
            WHERE b.project_id = :project_id AND c.project_id = :project_id
        """)
        result = await db.execute(beam_column_sql, {"project_id": str(project_uuid)})
        for row in result.mappings():
            if row['geometry'] and row['area_sqm'] and float(row['area_sqm']) > 0.001:
                deductions.append({
                    "id": f"bc_{row['beam_id']}_{row['column_id']}",
                    "type": "beam_column",
                    "source_member": f"梁#{row['beam_id']}",
                    "deducted_by": f"柱#{row['column_id']}",
                    "geometry": row['geometry'],
                    "area_sqm": float(row['area_sqm'])
                })
        
        # 2. 壁と柱の交差（壁から柱を控除）
        wall_column_sql = text("""
            SELECT 
                w.id as wall_id,
                c.id as column_id,
                'wall_column' as deduction_type,
                ST_AsGeoJSON(ST_Intersection(w.geometry, c.geometry)) as geometry,
                ST_Area(ST_Intersection(w.geometry, c.geometry)) as area_sqm
            FROM spatial_walls w
            JOIN spatial_columns c ON ST_Intersects(w.geometry, c.geometry)
            WHERE w.project_id = :project_id AND c.project_id = :project_id
        """)
        result = await db.execute(wall_column_sql, {"project_id": str(project_uuid)})
        for row in result.mappings():
            if row['geometry'] and row['area_sqm'] and float(row['area_sqm']) > 0.001:
                deductions.append({
                    "id": f"wc_{row['wall_id']}_{row['column_id']}",
                    "type": "wall_column",
                    "source_member": f"壁#{row['wall_id']}",
                    "deducted_by": f"柱#{row['column_id']}",
                    "geometry": row['geometry'],
                    "area_sqm": float(row['area_sqm'])
                })
        
        # 3. 壁と梁の交差（壁から梁を控除）
        wall_beam_sql = text("""
            SELECT 
                w.id as wall_id,
                b.id as beam_id,
                'wall_beam' as deduction_type,
                ST_AsGeoJSON(ST_Intersection(w.geometry, b.geometry)) as geometry,
                ST_Area(ST_Intersection(w.geometry, b.geometry)) as area_sqm
            FROM spatial_walls w
            JOIN spatial_beams b ON ST_Intersects(w.geometry, b.geometry)
            WHERE w.project_id = :project_id AND b.project_id = :project_id
        """)
        result = await db.execute(wall_beam_sql, {"project_id": str(project_uuid)})
        for row in result.mappings():
            if row['geometry'] and row['area_sqm'] and float(row['area_sqm']) > 0.001:
                deductions.append({
                    "id": f"wb_{row['wall_id']}_{row['beam_id']}",
                    "type": "wall_beam",
                    "source_member": f"壁#{row['wall_id']}",
                    "deducted_by": f"梁#{row['beam_id']}",
                    "geometry": row['geometry'],
                    "area_sqm": float(row['area_sqm'])
                })
        

        # 4. スラブと柱の交差（スラブから柱を控除）
        slab_column_sql = text("""
            SELECT 
                s.id as slab_id,
                c.id as column_id,
                'slab_column' as deduction_type,
                ST_AsGeoJSON(ST_Intersection(s.geometry, c.geometry)) as geometry,
                ST_Area(ST_Intersection(s.geometry, c.geometry)) as area_sqm
            FROM spatial_slabs s
            JOIN spatial_columns c ON ST_Intersects(s.geometry, c.geometry)
            WHERE s.project_id = :project_id AND c.project_id = :project_id
        """)
        result = await db.execute(slab_column_sql, {"project_id": str(project_uuid)})
        for row in result.mappings():
            if row['geometry'] and row['area_sqm'] and float(row['area_sqm']) > 0.001:
                deductions.append({
                    "id": f"sc_{row['slab_id']}_{row['column_id']}",
                    "type": "slab_column",
                    "source_member": f"スラブ#{row['slab_id']}",
                    "deducted_by": f"柱#{row['column_id']}",
                    "geometry": row['geometry'],
                    "area_sqm": float(row['area_sqm'])
                })
        
        # 5. スラブと壁の交差（スラブから壁を控除）
        slab_wall_sql = text("""
            SELECT 
                s.id as slab_id,
                w.id as wall_id,
                'slab_wall' as deduction_type,
                ST_AsGeoJSON(ST_Intersection(s.geometry, w.geometry)) as geometry,
                ST_Area(ST_Intersection(s.geometry, w.geometry)) as area_sqm
            FROM spatial_slabs s
            JOIN spatial_walls w ON ST_Intersects(s.geometry, w.geometry)
            WHERE s.project_id = :project_id AND w.project_id = :project_id
        """)
        result = await db.execute(slab_wall_sql, {"project_id": str(project_uuid)})
        for row in result.mappings():
            if row['geometry'] and row['area_sqm'] and float(row['area_sqm']) > 0.001:
                deductions.append({
                    "id": f"sw_{row['slab_id']}_{row['wall_id']}",
                    "type": "slab_wall",
                    "source_member": f"スラブ#{row['slab_id']}",
                    "deducted_by": f"壁#{row['wall_id']}",
                    "geometry": row['geometry'],
                    "area_sqm": float(row['area_sqm'])
                })
        
        # 合計控除面積
        total_deduction_area = sum(d['area_sqm'] for d in deductions)
        
        return {
            "project_id": project_id,
            "deductions": deductions,
            "summary": {
                "total_count": len(deductions),
                "total_area_sqm": round(total_deduction_area, 4),
                "by_type": {
                    "beam_column": len([d for d in deductions if d['type'] == 'beam_column']),
                    "wall_column": len([d for d in deductions if d['type'] == 'wall_column']),
                    "wall_beam": len([d for d in deductions if d['type'] == 'wall_beam']),
                    "slab_column": len([d for d in deductions if d['type'] == 'slab_column']),
                    "slab_wall": len([d for d in deductions if d['type'] == 'slab_wall'])
                }
            }
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"減算エリア計算エラー: {str(e)}")


@router.get("/projects/{project_id}/stats")
async def get_project_stats(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトの空間データ統計（件数）を取得
    Data Integrity Monitor用
    """
    from sqlalchemy import text
    from uuid import UUID
    
    try:
        project_uuid = UUID(project_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid project_id format")
    
    stats = {}
    
    # 高速化のためCOUNTクエリを並列実行、または単純なselect count(*)
    # ここでは可読性重視で順番に実行
    
    # 柱
    r_col = await db.execute(text("SELECT COUNT(*) FROM spatial_columns WHERE project_id = :pid"), {"pid": str(project_uuid)})
    stats["columns"] = r_col.scalar()
    
    # 梁
    r_beam = await db.execute(text("SELECT COUNT(*) FROM spatial_beams WHERE project_id = :pid"), {"pid": str(project_uuid)})
    stats["beams"] = r_beam.scalar()
    
    # 壁
    r_wall = await db.execute(text("SELECT COUNT(*) FROM spatial_walls WHERE project_id = :pid"), {"pid": str(project_uuid)})
    stats["walls"] = r_wall.scalar()
    
    # スラブ
    r_slab = await db.execute(text("SELECT COUNT(*) FROM spatial_slabs WHERE project_id = :pid"), {"pid": str(project_uuid)})
    stats["slabs"] = r_slab.scalar()
    
    # 階段
    r_stair = await db.execute(text("SELECT COUNT(*) FROM spatial_stairs WHERE project_id = :pid"), {"pid": str(project_uuid)})
    stats["stairs"] = r_stair.scalar()
    
    stats["total"] = stats["columns"] + stats["beams"] + stats["walls"] + stats["slabs"] + stats["stairs"]
    
    return stats
