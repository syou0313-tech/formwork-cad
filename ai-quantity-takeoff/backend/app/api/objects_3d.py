"""
3Dオブジェクトデータ取得API
プロジェクトの3Dオブジェクト（柱、梁、壁、スラブ）を取得
"""

from fastapi import APIRouter, HTTPException
# typing imports removed - not used in this file
from app.db.database import get_db_session

router = APIRouter()

@router.get("/projects/{project_id}/objects-3d")
async def get_project_objects_3d(project_id: str):
    """プロジェクトの3Dオブジェクトを取得"""
    try:
        columns_list = []
        beams_list = []
        walls_list = []
        slabs_list = []
        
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
            for col in columns:
                pos = col['position']
                columns_list.append({
                    'id': str(col['id']),
                    'type': 'column',
                    'position': [pos.get('x', 0), pos.get('y', 0), pos.get('z', 0)],
                    'width': col['width_mm'] / 1000,  # mm → m
                    'height': col['height_m'],
                    'depth': col['depth_mm'] / 1000,  # mm → m
                    'confidence': col['confidence'],
                    'created_by': col['created_by'],
                    'column_type_name': col['column_type_name']
                })
            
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
                start = beam['start_point']
                end = beam['end_point']
                beams_list.append({
                    'id': str(beam['id']),
                    'type': 'beam',
                    'start': [start.get('x', 0), start.get('y', 0), start.get('z', 0)],
                    'end': [end.get('x', 0), end.get('y', 0), end.get('z', 0)],
                    'width': beam['width_mm'] / 1000,  # mm → m
                    'height': beam['height_mm'] / 1000,  # mm → m
                    'confidence': beam['confidence'],
                    'created_by': beam['created_by'],
                    'beam_type_name': beam['beam_type_name']
                })
            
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
                vertices = wall['polygon_vertices']
                # vertices は [{x, y, z}, ...] の形式
                vertices_list = [[v.get('x', 0), v.get('y', 0), v.get('z', 0)] for v in vertices]
                walls_list.append({
                    'id': str(wall['id']),
                    'type': 'wall',
                    'position': [0, 0, 0],  # 壁の基準位置
                    'vertices': vertices_list,
                    'height': wall['height_m'],
                    'thickness': wall['thickness_mm'] / 1000,  # mm → m
                    'confidence': wall['confidence'],
                    'created_by': wall['created_by'],
                    'wall_type_name': wall['wall_type_name']
                })
            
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
            for slab in slabs:
                vertices = slab['polygon_vertices']
                # vertices は [{x, y, z}, ...] の形式
                vertices_list = [[v.get('x', 0), v.get('y', 0), v.get('z', 0)] for v in vertices]
                slabs_list.append({
                    'id': str(slab['id']),
                    'type': 'slab',
                    'position': [0, 0, 0],  # スラブの基準位置
                    'vertices': vertices_list,
                    'thickness': slab['thickness_mm'] / 1000,  # mm → m
                    'confidence': slab['confidence'],
                    'created_by': slab['created_by'],
                    'slab_type_name': slab['slab_type_name']
                })
        
        # すべてのオブジェクトを統合
        all_objects = columns_list + beams_list + walls_list + slabs_list
        
        return {
            'columns': columns_list,
            'beams': beams_list,
            'walls': walls_list,
            'slabs': slabs_list,
            'objects': all_objects,  # 後方互換性のため
            'count': len(all_objects)
        }
        
    except Exception as e:
        print(f"❌ Error fetching 3D objects: {e}")
        raise HTTPException(status_code=500, detail=str(e))
