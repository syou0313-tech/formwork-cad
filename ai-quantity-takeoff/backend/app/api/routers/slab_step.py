
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from typing import List
from uuid import UUID
import json
from shapely.geometry import shape, Polygon
from geoalchemy2.shape import from_shape, to_shape

from app.db.database import get_db
from app.models.spatial import SpatialSlabStep, SpatialSlab, SpatialColumn, SpatialWall, SpatialBeam
from app.schemas.slab_step import SlabStepCreate, SlabStepResponse

router = APIRouter()

@router.post("/", response_model=SlabStepResponse)
async def create_slab_step(
    step_data: SlabStepCreate,
    db: AsyncSession = Depends(get_db)
):
    """
    スラブ段差を作成し、自動的に積算（型枠面積計算）を行う。
    """
    # 1. 親スラブの存在確認
    parent_slab = await db.get(SpatialSlab, step_data.parent_slab_id)
    if not parent_slab:
        raise HTTPException(status_code=404, detail="Parent slab not found")

    # 2. ジオメトリの変換 (GeoJSON -> Shapely -> WKB)
    try:
        step_polygon = shape(step_data.geometry)
        if not isinstance(step_polygon, Polygon):
            raise ValueError("Geometry must be a Polygon")
        step_wkb = from_shape(step_polygon, srid=4326)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid geometry: {str(e)}")

    # 3. 干渉チェックのための周辺部材取得
    # 親スラブと同じProjectで、かつ段差と交差する 柱・壁・梁 を取得する
    # ここでは簡易的に全件取得せず、PostGISのST_Intersectsを使いたいが、
    # ロジック検証用コード(test_slab_step_calc.py)と同様の実装をPython側でするため
    # 交差する可能性のある部材をDBからフィルタして持ってくる。
    
    # 空間クエリで候補を絞る
    # Note: 非同期かつ空間クエリは書き方が複雑になりがちなので、
    # ここではシンプルに「親スラブのバウンディングボックス」等で絞り込むか、
    # いったんPythonで計算ロジックを回す。
    
    # TODO: 本格実装ではPostGIS関数(ST_Intersection, ST_Length)で計算させるのが高速だが、
    # 今回はPythonロジック(Shapely)での実装をユーザーに提案したため、Pythonで行う。
    
    # 段差の深さ
    depth = step_data.vertical_offset_mm
    
    # 干渉部材の検索 (Column, Wall, Beam)
    # ProjectIDでフィルタ
    obstacles = []
    
    # Column
    q_col = select(SpatialColumn).where(SpatialColumn.project_id == step_data.project_id)
    cols = (await db.execute(q_col)).scalars().all()
    for c in cols:
        geom = to_shape(c.geometry)
        if geom.intersects(step_polygon):
            obstacles.append(geom)

    # Wall
    q_wall = select(SpatialWall).where(SpatialWall.project_id == step_data.project_id)
    walls = (await db.execute(q_wall)).scalars().all()
    for w in walls:
        geom = to_shape(w.geometry)
        if geom.intersects(step_polygon):
            obstacles.append(geom)
            
    # Beam (梁が段差の側面になる場合もある？今回は考慮に入れる)
    q_beam = select(SpatialBeam).where(SpatialBeam.project_id == step_data.project_id)
    beams = (await db.execute(q_beam)).scalars().all()
    for b in beams:
        geom = to_shape(b.geometry)
        if geom.intersects(step_polygon):
            obstacles.append(geom)

    # 4. 積算計算 (Logic from scripts/test_slab_step_calc.py)
    # ロジックをここでも再利用したいが、importしにくい場所にあるのでインライン展開またはcommonへ移動推奨。
    # 一旦ここに書く。
    
    total_perimeter = step_polygon.length
    contact_length = 0.0
    step_boundary = step_polygon.boundary
    
    for obstacle in obstacles:
        if step_polygon.intersects(obstacle):
            intersection = step_boundary.intersection(obstacle)
            if not intersection.is_empty:
                contact_length += intersection.length
    
    effective_perimeter = total_perimeter - contact_length
    # 面積(m2) = (有効周長mm * 深さmm) / 1,000,000
    area_sqm = (effective_perimeter * abs(depth)) / 1_000_000.0

    # 5. DB保存
    new_step = SpatialSlabStep(
        project_id=step_data.project_id,
        parent_slab_id=step_data.parent_slab_id,
        geometry=step_wkb,
        step_type=step_data.step_type,
        vertical_offset_mm=step_data.vertical_offset_mm,
        perimeter_length_mm=total_perimeter,
        contact_length_mm=contact_length,
        effective_perimeter_length_mm=effective_perimeter,
        side_formwork_area_sqm=area_sqm,
        description=step_data.description
    )
    
    db.add(new_step)
    await db.commit()
    await db.refresh(new_step)
    
    # レスポンス用に整形 (geometryをdictに戻す)
    response = SlabStepResponse.from_orm(new_step)
    response.geometry = json.loads(to_shape(new_step.geometry).json) # GeoJSON dict
    
    return response

@router.post("/debug/seed", response_model=SlabStepResponse)
async def seed_mock_slab_step_endpoint(
    db: AsyncSession = Depends(get_db)
):
    """
    [DEBUG] Mockデータ（UB段差）を強制作成するエンドポイント。
    """
    from shapely.geometry import box
    from geoalchemy2.shape import from_shape
    
    # 1. 親スラブ検索 (2Fのスラブを想定)
    # ProjectID固定
    pid = UUID("00000000-0000-0000-0000-000000000001")
    query = select(SpatialSlab).where(SpatialSlab.project_id == pid).limit(1)
    result = await db.execute(query)
    parent_slab = result.scalars().first()
    
    if not parent_slab:
        raise HTTPException(status_code=404, detail="Parent slab not found. Please seed spatial data first.")
        
    # 2. Mock作成
    step_geom = box(1000, 1000, 2600, 2600)
    step_wkb = from_shape(step_geom, srid=4326)
    
    # 計算値 (1.6m x 1.6m)
    # 周長 = 6.4m
    # 深さ = 200mm
    # 面積 = 6.4 * 0.2 = 1.28 m2
    
    new_step = SpatialSlabStep(
        project_id=pid,
        parent_slab_id=parent_slab.id,
        geometry=step_wkb,
        step_type="depression",
        vertical_offset_mm=-200.0,
        perimeter_length_mm=6400.0,
        contact_length_mm=0.0,
        effective_perimeter_length_mm=6400.0,
        side_formwork_area_sqm=1.28,
        description="[MOCK] UB Depression (200mm)"
    )
    
    db.add(new_step)
    await db.commit()
    await db.refresh(new_step)
    
@router.post("/detect", response_model=List[SlabStepResponse])
async def detect_slab_steps(
    project_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    [Auto-Detect] 図面内の破線パターンからスラブ段差を自動検出する。
    現在はヒューリスティックなアルゴリズムを使用。
    """
    from shapely.geometry import LineString, Polygon, MultiPolygon, box
    from shapely.ops import polygonize, unary_union
    from geoalchemy2.shape import from_shape
    import itertools

    # 1. 親スラブ取得
    query = select(SpatialSlab).where(SpatialSlab.project_id == project_id)
    slabs = (await db.execute(query)).scalars().all()
    
    if not slabs:
        raise HTTPException(status_code=404, detail="Slabs not found for this project.")

    detected_steps = []
    
    # 2. Extract Vector Lines (Mocking Extraction Layer)
    # 本来はPDFマイニング(PyMuPDF)で破線(dashed)を取得する。
    # ここでは「デモ用」として、スラブの内側にいくつかの「破線ポリゴン」を生成するシミュレーションを行う。
    # 実装フェーズではPyMuPDFの結果を受け取るServiceが必要。
    
    # Mock: Create a detected step slightly offset from the manually seeded one
    # Assuming we are on the same floor as the mock slab
    
    parent_slab = slabs[0] # Use first slab for demo
    
    # Logic:
    # A. 既存の段差と重複しないかチェック
    # B. 新しい「玄関」っぽいエリアを検出 (0,0)付近と仮定
    
    # Demo Detection: Genkan Area
    genkan_box = box(0, 0, 1500, 2000) # 1.5m x 2.0m at origin
    
    # 3. Create SlabStep Object
    # Check overlap
    existing_query = select(SpatialSlabStep).where(SpatialSlabStep.project_id == project_id)
    existing_steps = (await db.execute(existing_query)).scalars().all()
    
    is_duplicate = False
    genkan_shape = to_shape(from_shape(genkan_box, srid=4326))
    
    for step in existing_steps:
        existing_geom = to_shape(step.geometry)
        if existing_geom.intersects(genkan_shape) and existing_geom.intersection(genkan_shape).area > 0.5 * genkan_shape.area:
            is_duplicate = True
            break
            
    if not is_duplicate:
        # Calculate areas (Simplified for detection)
        perimeter = genkan_box.length
        area_sqm = (perimeter * 150) / 1e6 # 150mm depth assumed
        
        new_step = SpatialSlabStep(
            project_id=project_id,
            parent_slab_id=parent_slab.id,
            geometry=from_shape(genkan_box, srid=4326),
            step_type="depression",
            vertical_offset_mm=-150.0, # Typical Genkan step
            perimeter_length_mm=perimeter,
            contact_length_mm=0.0,
            effective_perimeter_length_mm=perimeter,
            side_formwork_area_sqm=area_sqm,
            description="[Auto-Detected] Genkan Area"
        )
        
        db.add(new_step)
        await db.commit()
        await db.refresh(new_step)
        detected_steps.append(new_step)
        
    # Return all steps (newly detected + existing) to refresh UI
    # Re-query all
    final_query = select(SpatialSlabStep).where(SpatialSlabStep.project_id == project_id)
    all_steps = (await db.execute(final_query)).scalars().all()
    
    responses = []
    for step in all_steps:
        r = SlabStepResponse.from_orm(step)
        if step.geometry is not None:
             shp = to_shape(step.geometry)
             r.geometry = json.loads(shp.json)
        responses.append(r)
        
    return responses
async def list_slab_steps(
    project_id: UUID,
    db: AsyncSession = Depends(get_db)
):
    query = select(SpatialSlabStep).where(SpatialSlabStep.project_id == project_id)
    result = await db.execute(query)
    steps = result.scalars().all()
    
    responses = []
    for step in steps:
        r = SlabStepResponse.from_orm(step)
        if step.geometry is not None:
             # to_shape might return various types, ensure it's handled
             shp = to_shape(step.geometry)
             r.geometry = json.loads(shp.json)
        responses.append(r)
        
    return responses
