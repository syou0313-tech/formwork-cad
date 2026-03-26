"""
型枠数量計算API
プロジェクトの構造部材（柱、梁、壁、スラブ）から型枠面積を計算
"""

import math
from fastapi import APIRouter, HTTPException
from app.db.database import get_db_session
from app.services.formwork_calculator import FormworkCalculator
from shapely.geometry import box
from shapely.ops import unary_union

router = APIRouter()

@router.get("/projects/{project_id}/formwork-quantities")
async def get_formwork_quantities(project_id: str):
    """
    プロジェクトの型枠数量を計算
    
    Phase 4: 柱 + 梁 + 壁（柱控除あり）実装
    """
    try:
        calculator = FormworkCalculator()
        columns_list = []
        beams_list = []
        walls_list = []
        total_formwork_area = 0.0
        
        with get_db_session() as db:
            # 柱を取得
            db.execute("""
                SELECT 
                    pc.id,
                    pc.position,
                    pc.height_m,
                    pc.confidence,
                    pc.created_by,
                    ct.width_mm,
                    ct.depth_mm,
                    ct.name as column_type_name
                FROM project_columns pc
                JOIN column_types ct ON pc.column_type_id = ct.id
                WHERE pc.project_id = %s
            """, (project_id,))
            
            columns = db.fetchall()
            column_polygons = []  # 柱のポリゴンを保存（壁の控除用）
            
            for col in columns:
                # 寸法をメートルに変換
                width_m = col['width_mm'] / 1000
                depth_m = col['depth_mm'] / 1000
                height_m = col['height_m']
                
                # 柱の型枠面積計算: (幅 + 奥行) × 2 × 高さ
                formwork_area_sqm = (width_m + depth_m) * 2 * height_m
                
                # 型枠コスト計算
                formwork_cost = calculator.calculate_formwork_cost(
                    area_sqm=formwork_area_sqm,
                    ceiling_height_m=height_m,
                    reuse_count=3,
                    formwork_type="column"
                )
                
                pos = col['position']
                x, y = pos.get('x', 0), pos.get('y', 0)
                
                # 柱のポリゴンを作成（壁の控除用）
                column_polygon = box(
                    x - width_m/2, y - depth_m/2,
                    x + width_m/2, y + depth_m/2
                )
                column_polygons.append(column_polygon)
                
                column_data = {
                    'id': str(col['id']),
                    'type': 'column',
                    'position': [x, y, pos.get('z', 0)],
                    'width_m': width_m,
                    'depth_m': depth_m,
                    'height_m': height_m,
                    'formwork_area_sqm': round(formwork_area_sqm, 2),
                    'formwork_cost': {
                        'total_cost': round(formwork_cost.total_cost, 0),
                        'final_unit_cost': round(formwork_cost.final_unit_cost, 0),
                        'support_type': formwork_cost.support_type,
                        'reuse_count': formwork_cost.reuse_count
                    },
                    'confidence': col['confidence'],
                    'created_by': col['created_by'],
                    'column_type_name': col['column_type_name']
                }
                
                columns_list.append(column_data)
                total_formwork_area += formwork_area_sqm
            
            # 梁を取得
            db.execute("""
                SELECT 
                    pb.id,
                    pb.start_point,
                    pb.end_point,
                    pb.confidence,
                    pb.created_by,
                    bt.width_mm,
                    bt.height_mm,
                    bt.name as beam_type_name
                FROM project_beams pb
                JOIN beam_types bt ON pb.beam_type_id = bt.id
                WHERE pb.project_id = %s
            """, (project_id,))
            
            beams = db.fetchall()
            
            for beam in beams:
                # 寸法をメートルに変換
                width_m = beam['width_mm'] / 1000
                height_m = beam['height_mm'] / 1000
                
                # 梁の長さを計算
                start = beam['start_point']
                end = beam['end_point']
                dx = end.get('x', 0) - start.get('x', 0)
                dy = end.get('y', 0) - start.get('y', 0)
                dz = end.get('z', 0) - start.get('z', 0)
                length_m = math.sqrt(dx**2 + dy**2 + dz**2)
                
                # 梁の型枠面積計算: (幅 + 高さ) × 2 × 長さ
                formwork_area_sqm = (width_m + height_m) * 2 * length_m
                
                # 型枠コスト計算
                formwork_cost = calculator.calculate_formwork_cost(
                    area_sqm=formwork_area_sqm,
                    ceiling_height_m=height_m,
                    reuse_count=3,
                    formwork_type="beam"
                )
                
                beam_data = {
                    'id': str(beam['id']),
                    'type': 'beam',
                    'start': [start.get('x', 0), start.get('y', 0), start.get('z', 0)],
                    'end': [end.get('x', 0), end.get('y', 0), end.get('z', 0)],
                    'width_m': width_m,
                    'height_m': height_m,
                    'length_m': round(length_m, 2),
                    'formwork_area_sqm': round(formwork_area_sqm, 2),
                    'formwork_cost': {
                        'total_cost': round(formwork_cost.total_cost, 0),
                        'final_unit_cost': round(formwork_cost.final_unit_cost, 0),
                        'support_type': formwork_cost.support_type,
                        'reuse_count': formwork_cost.reuse_count
                    },
                    'confidence': beam['confidence'],
                    'created_by': beam['created_by'],
                    'beam_type_name': beam['beam_type_name']
                }
                
                beams_list.append(beam_data)
                total_formwork_area += formwork_area_sqm
            
            # 壁を取得
            db.execute("""
                SELECT 
                    pw.id,
                    pw.polygon_vertices,
                    pw.height_m,
                    pw.confidence,
                    pw.created_by,
                    wt.thickness_mm,
                    wt.name as wall_type_name
                FROM project_walls pw
                JOIN wall_types wt ON pw.wall_type_id = wt.id
                WHERE pw.project_id = %s
            """, (project_id,))
            
            walls = db.fetchall()
            
            for wall in walls:
                # 寸法をメートルに変換
                thickness_m = wall['thickness_mm'] / 1000
                height_m = wall['height_m']
                
                # 壁の頂点から長さを計算
                vertices = wall['polygon_vertices']
                if len(vertices) >= 2:
                    # 最初の2つの頂点から長さを計算
                    v1 = vertices[0]
                    v2 = vertices[1]
                    dx = v2.get('x', 0) - v1.get('x', 0)
                    dy = v2.get('y', 0) - v1.get('y', 0)
                    length_m = math.sqrt(dx**2 + dy**2)
                    
                    # 壁の型枠面積計算（控除前）: 長さ × 高さ × 2（両面）
                    gross_formwork_area_sqm = length_m * height_m * 2
                    
                    # 柱控除の計算（Shapelyを使用）
                    deduction_area_sqm = 0.0
                    if column_polygons:
                        # 壁のポリゴンを作成（矩形として簡略化）
                        min_x = min(v1.get('x', 0), v2.get('x', 0))
                        max_x = max(v1.get('x', 0), v2.get('x', 0))
                        min_y = min(v1.get('y', 0), v2.get('y', 0))
                        max_y = max(v1.get('y', 0), v2.get('y', 0))
                        
                        wall_polygon = box(
                            min_x - thickness_m/2, min_y - thickness_m/2,
                            max_x + thickness_m/2, max_y + thickness_m/2
                        )
                        
                        # 柱との交差を計算
                        columns_union = unary_union(column_polygons)
                        intersection = wall_polygon.intersection(columns_union)
                        
                        if not intersection.is_empty:
                            # 交差面積を計算（2D平面での面積）
                            intersection_area_2d = intersection.area
                            # 高さを考慮して型枠面積の控除量を計算（両面）
                            deduction_area_sqm = intersection_area_2d * height_m * 2
                    
                    # 正味型枠面積 = 総面積 - 控除面積
                    net_formwork_area_sqm = max(0, gross_formwork_area_sqm - deduction_area_sqm)
                    
                    # 型枠コスト計算
                    formwork_cost = calculator.calculate_formwork_cost(
                        area_sqm=net_formwork_area_sqm,
                        ceiling_height_m=height_m,
                        reuse_count=3,
                        formwork_type="wall"
                    )
                    
                    wall_data = {
                        'id': str(wall['id']),
                        'type': 'wall',
                        'vertices': [[v.get('x', 0), v.get('y', 0), v.get('z', 0)] for v in vertices],
                        'thickness_m': thickness_m,
                        'height_m': height_m,
                        'length_m': round(length_m, 2),
                        'gross_formwork_area_sqm': round(gross_formwork_area_sqm, 2),
                        'deduction_area_sqm': round(deduction_area_sqm, 2),
                        'net_formwork_area_sqm': round(net_formwork_area_sqm, 2),
                        'formwork_cost': {
                            'total_cost': round(formwork_cost.total_cost, 0),
                            'final_unit_cost': round(formwork_cost.final_unit_cost, 0),
                            'support_type': formwork_cost.support_type,
                            'reuse_count': formwork_cost.reuse_count
                        },
                        'confidence': wall['confidence'],
                        'created_by': wall['created_by'],
                        'wall_type_name': wall['wall_type_name']
                    }
                    
                    walls_list.append(wall_data)
                    total_formwork_area += net_formwork_area_sqm
            
            # スラブを取得
            db.execute("""
                SELECT 
                    ps.id,
                    ps.polygon_vertices,
                    ps.confidence,
                    ps.created_by,
                    st.thickness_mm,
                    st.name as slab_type_name
                FROM project_slabs ps
                JOIN slab_types st ON ps.slab_type_id = st.id
                WHERE ps.project_id = %s
            """, (project_id,))
            
            slabs = db.fetchall()
            slabs_list = []
            
            for slab in slabs:
                # 寸法をメートルに変換
                thickness_m = slab['thickness_mm'] / 1000
                
                # スラブの頂点からポリゴンを作成
                vertices = slab['polygon_vertices']
                if len(vertices) >= 3:
                    # Shapelyポリゴンを作成
                    from shapely.geometry import Polygon
                    coords = [(v.get('x', 0), v.get('y', 0)) for v in vertices]
                    slab_polygon = Polygon(coords)
                    
                    # スラブの面積を計算（2D平面）
                    gross_area_2d = slab_polygon.area
                    
                    # スラブの型枠面積計算（控除前）: 面積（底面のみ）
                    # 注: スラブの型枠は底面のみ（上面はコンクリート打設後に露出）
                    gross_formwork_area_sqm = gross_area_2d
                    
                    # 全部材の控除計算（Shapelyを使用）
                    deduction_area_sqm = 0.0
                    
                    # 柱・梁・壁のポリゴンを統合
                    all_deduction_polygons = []
                    
                    # 柱の控除
                    if column_polygons:
                        all_deduction_polygons.extend(column_polygons)
                    
                    # 梁の控除（簡略化: 梁の幅で矩形を作成）
                    for beam in beams:
                        start = beam['start_point']
                        end = beam['end_point']
                        width_m = beam['width_mm'] / 1000
                        
                        # 梁の中心線から幅の半分ずつ広げた矩形を作成
                        x1, y1 = start.get('x', 0), start.get('y', 0)
                        x2, y2 = end.get('x', 0), end.get('y', 0)
                        
                        # 梁の方向ベクトル
                        dx = x2 - x1
                        dy = y2 - y1
                        length = math.sqrt(dx**2 + dy**2)
                        
                        if length > 0:
                            # 正規化
                            dx /= length
                            dy /= length
                            
                            # 垂直ベクトル
                            perp_x = -dy
                            perp_y = dx
                            
                            # 梁の4つの角の座標
                            half_width = width_m / 2
                            p1 = (x1 + perp_x * half_width, y1 + perp_y * half_width)
                            p2 = (x1 - perp_x * half_width, y1 - perp_y * half_width)
                            p3 = (x2 - perp_x * half_width, y2 - perp_y * half_width)
                            p4 = (x2 + perp_x * half_width, y2 + perp_y * half_width)
                            
                            beam_polygon = Polygon([p1, p2, p3, p4])
                            all_deduction_polygons.append(beam_polygon)
                    
                    # 壁の控除（既に計算済みの壁ポリゴンを使用）
                    for wall in walls:
                        vertices_wall = wall['polygon_vertices']
                        if len(vertices_wall) >= 2:
                            v1 = vertices_wall[0]
                            v2 = vertices_wall[1]
                            thickness_m_wall = wall['thickness_mm'] / 1000
                            
                            min_x = min(v1.get('x', 0), v2.get('x', 0))
                            max_x = max(v1.get('x', 0), v2.get('x', 0))
                            min_y = min(v1.get('y', 0), v2.get('y', 0))
                            max_y = max(v1.get('y', 0), v2.get('y', 0))
                            
                            wall_polygon = box(
                                min_x - thickness_m_wall/2, min_y - thickness_m_wall/2,
                                max_x + thickness_m_wall/2, max_y + thickness_m_wall/2
                            )
                            all_deduction_polygons.append(wall_polygon)
                    
                    # 全部材のポリゴンを統合して交差を計算
                    if all_deduction_polygons:
                        all_deductions_union = unary_union(all_deduction_polygons)
                        intersection = slab_polygon.intersection(all_deductions_union)
                        
                        if not intersection.is_empty:
                            # 交差面積を計算（2D平面での面積）
                            deduction_area_sqm = intersection.area
                    
                    # 正味型枠面積 = 総面積 - 控除面積
                    net_formwork_area_sqm = max(0, gross_formwork_area_sqm - deduction_area_sqm)
                    
                    # スラブの高さを推定（厚さを使用）
                    # 注: スラブの型枠コスト計算では、階高ではなく厚さを使用
                    ceiling_height_for_cost = thickness_m
                    
                    # 型枠コスト計算
                    formwork_cost = calculator.calculate_formwork_cost(
                        area_sqm=net_formwork_area_sqm,
                        ceiling_height_m=ceiling_height_for_cost,
                        reuse_count=3,
                        formwork_type="slab"
                    )
                    
                    slab_data = {
                        'id': str(slab['id']),
                        'type': 'slab',
                        'vertices': [[v.get('x', 0), v.get('y', 0), v.get('z', 0)] for v in vertices],
                        'thickness_m': thickness_m,
                        'gross_formwork_area_sqm': round(gross_formwork_area_sqm, 2),
                        'deduction_area_sqm': round(deduction_area_sqm, 2),
                        'net_formwork_area_sqm': round(net_formwork_area_sqm, 2),
                        'formwork_cost': {
                            'total_cost': round(formwork_cost.total_cost, 0),
                            'final_unit_cost': round(formwork_cost.final_unit_cost, 0),
                            'support_type': formwork_cost.support_type,
                            'reuse_count': formwork_cost.reuse_count
                        },
                        'confidence': slab['confidence'],
                        'created_by': slab['created_by'],
                        'slab_type_name': slab['slab_type_name']
                    }
                    
                    slabs_list.append(slab_data)
                    total_formwork_area += net_formwork_area_sqm
        
        return {
            'columns': columns_list,
            'beams': beams_list,
            'walls': walls_list,
            'slabs': slabs_list,
            'total_formwork_area_sqm': round(total_formwork_area, 2),
            'count': len(columns_list) + len(beams_list) + len(walls_list) + len(slabs_list),
            'phase': 'Phase 5: 柱 + 梁 + 壁 + スラブ（全控除）'
        }
        
    except Exception as e:
        print(f"❌ Error calculating formwork quantities: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
