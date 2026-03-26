"""
3D CADシステムのテストデータ作成スクリプト（簡易版）
柱・梁・壁・スラブのテストデータを作成
"""

import sys
sys.path.insert(0, '/app')

from app.db.database import get_db_session

def create_test_3d_data():
    """テスト用の3Dオブジェクトデータを作成"""
    
    with get_db_session() as cur:
        # プロジェクトIDを取得（最初のプロジェクト）
        cur.execute("SELECT id FROM projects LIMIT 1")
        project = cur.fetchone()
        
        if not project:
            print("[ERROR] No projects found")
            return
        
        project_id = project['id']
        print(f"[OK] Project ID: {project_id}")
        
        # === 柱のテストデータ ===
        cur.execute("SELECT id FROM column_types WHERE name = 'C1' LIMIT 1")
        column_type = cur.fetchone()
        
        if column_type:
            column_type_id = column_type['id']
            print(f"[OK] Column type ID: {column_type_id}")
            
            test_columns = [
                {'name': 'Test Column 1', 'position': '{"x": 0, "y": 0, "z": 0}', 'height_m': 3.0, 'confidence': 0.95},
                {'name': 'Test Column 2', 'position': '{"x": 5, "y": 0, "z": 0}', 'height_m': 3.0, 'confidence': 0.85},
                {'name': 'Test Column 3', 'position': '{"x": 0, "y": 0, "z": 5}', 'height_m': 3.0, 'confidence': 0.75}
            ]
            
            for col in test_columns:
                cur.execute("""
                    INSERT INTO project_columns (
                        project_id, column_type_id, name, position, height_m, confidence, created_by
                    )
                    VALUES (%s, %s, %s, %s::jsonb, %s, %s, 'AI')
                    ON CONFLICT DO NOTHING
                """, (project_id, column_type_id, col['name'], col['position'], col['height_m'], col['confidence']))
                print(f"[OK] {col['name']} created")
        
        # === 梁のテストデータ ===
        cur.execute("SELECT id FROM beam_types WHERE name = 'G1' LIMIT 1")
        beam_type = cur.fetchone()
        
        if beam_type:
            beam_type_id = beam_type['id']
            print(f"[OK] Beam type ID: {beam_type_id}")
            
            test_beams = [
                {'name': 'Test Beam 1', 'start': '{"x": 0, "y": 3, "z": 0}', 'end': '{"x": 5, "y": 3, "z": 0}', 'confidence': 0.90},
                {'name': 'Test Beam 2', 'start': '{"x": 0, "y": 3, "z": 0}', 'end': '{"x": 0, "y": 3, "z": 5}', 'confidence': 0.88},
                {'name': 'Test Beam 3', 'start': '{"x": 5, "y": 3, "z": 0}', 'end': '{"x": 5, "y": 3, "z": 5}', 'confidence': 0.92}
            ]
            
            for beam in test_beams:
                cur.execute("""
                    INSERT INTO project_beams (
                        project_id, beam_type_id, name, start_point, end_point, confidence, created_by
                    )
                    VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s, 'AI')
                    ON CONFLICT DO NOTHING
                """, (project_id, beam_type_id, beam['name'], beam['start'], beam['end'], beam['confidence']))
                print(f"[OK] {beam['name']} created")
        
        # === 壁のテストデータ ===
        cur.execute("SELECT id FROM wall_types WHERE name = '耐震壁' LIMIT 1")
        wall_type = cur.fetchone()
        
        if wall_type:
            wall_type_id = wall_type['id']
            print(f"[OK] Wall type ID: {wall_type_id}")
            
            test_walls = [
                {'name': 'Test Wall 1', 'vertices': '[{"x": 0, "y": 0, "z": 0}, {"x": 5, "y": 0, "z": 0}, {"x": 5, "y": 0, "z": 0.18}, {"x": 0, "y": 0, "z": 0.18}]', 'height_m': 3.0, 'confidence': 0.87},
                {'name': 'Test Wall 2', 'vertices': '[{"x": 0, "y": 0, "z": 0}, {"x": 0, "y": 0, "z": 5}, {"x": 0.18, "y": 0, "z": 5}, {"x": 0.18, "y": 0, "z": 0}]', 'height_m': 3.0, 'confidence': 0.91}
            ]
            
            for wall in test_walls:
                cur.execute("""
                    INSERT INTO project_walls (
                        project_id, wall_type_id, name, polygon_vertices, height_m, confidence, created_by
                    )
                    VALUES (%s, %s, %s, %s::jsonb, %s, %s, 'AI')
                    ON CONFLICT DO NOTHING
                """, (project_id, wall_type_id, wall['name'], wall['vertices'], wall['height_m'], wall['confidence']))
                print(f"[OK] {wall['name']} created")
        
        # === スラブのテストデータ ===
        cur.execute("SELECT id FROM slab_types WHERE name = '1階床スラブ' LIMIT 1")
        slab_type = cur.fetchone()
        
        if slab_type:
            slab_type_id = slab_type['id']
            print(f"[OK] Slab type ID: {slab_type_id}")
            
            test_slabs = [
                {'name': 'Test Slab 1', 'vertices': '[{"x": 0, "y": 0, "z": 0}, {"x": 5, "y": 0, "z": 0}, {"x": 5, "y": 0, "z": 5}, {"x": 0, "y": 0, "z": 5}]', 'confidence': 0.93}
            ]
            
            for slab in test_slabs:
                cur.execute("""
                    INSERT INTO project_slabs (
                        project_id, slab_type_id, name, polygon_vertices, confidence, created_by
                    )
                    VALUES (%s, %s, %s, %s::jsonb, %s, 'AI')
                    ON CONFLICT DO NOTHING
                """, (project_id, slab_type_id, slab['name'], slab['vertices'], slab['confidence']))
                print(f"[OK] {slab['name']} created")
        
        print("\n[SUCCESS] Test data created successfully!")
        
        # データ確認
        cur.execute("SELECT COUNT(*) as count FROM project_columns WHERE project_id = %s", (project_id,))
        col_count = cur.fetchone()['count']
        print(f"  Columns: {col_count}")
        
        cur.execute("SELECT COUNT(*) as count FROM project_beams WHERE project_id = %s", (project_id,))
        beam_count = cur.fetchone()['count']
        print(f"  Beams: {beam_count}")
        
        cur.execute("SELECT COUNT(*) as count FROM project_walls WHERE project_id = %s", (project_id,))
        wall_count = cur.fetchone()['count']
        print(f"  Walls: {wall_count}")
        
        cur.execute("SELECT COUNT(*) as count FROM project_slabs WHERE project_id = %s", (project_id,))
        slab_count = cur.fetchone()['count']
        print(f"  Slabs: {slab_count}")

if __name__ == '__main__':
    create_test_3d_data()
