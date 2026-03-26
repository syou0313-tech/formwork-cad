"""
3D CADシステムのテストデータ作成スクリプト
簡単な柱オブジェクトをデータベースに登録
"""

import sys
sys.path.insert(0, '/app')

from app.db.database import get_db_session
import psycopg2.extras

def get_db_connection():
    """データベース接続を取得（互換性のため）"""
    session_gen = get_db_session()
    return next(session_gen)

def create_test_3d_data():
    """テスト用の3Dオブジェクトデータを作成"""
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # プロジェクトIDを取得（最初のプロジェクト）
        cur.execute("SELECT id FROM projects LIMIT 1")
        project = cur.fetchone()
        
        if not project:
            print("❌ プロジェクトが見つかりません")
            return
        
        project_id = project['id']
        print(f"✅ プロジェクトID: {project_id}")
        
        # === 柱のテストデータ ===
        cur.execute("SELECT id FROM column_types WHERE name = 'C1' LIMIT 1")
        column_type = cur.fetchone()
        
        if not column_type:
            print("❌ 柱マスター（C1）が見つかりません")
            return
        
        column_type_id = column_type['id']
        print(f"✅ 柱マスターID: {column_type_id}")
        
        test_columns = [
            {
                'name': 'テスト柱1',
                'position': {'x': 0, 'y': 0, 'z': 0},
                'height_m': 3.0,
                'confidence': 0.95,
                'created_by': 'AI'
            },
            {
                'name': 'テスト柱2',
                'position': {'x': 5, 'y': 0, 'z': 0},
                'height_m': 3.0,
                'confidence': 0.85,
                'created_by': 'AI'
            },
            {
                'name': 'テスト柱3',
                'position': {'x': 0, 'y': 0, 'z': 5},
                'height_m': 3.0,
                'confidence': 0.75,
                'created_by': 'AI'
            }
        ]
        
        for col in test_columns:
            cur.execute("""
                INSERT INTO project_columns (
                    project_id, column_type_id, name, position, height_m, confidence, created_by
                )
                VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s)
                RETURNING id
            """, (
                project_id,
                column_type_id,
                col['name'],
                str(col['position']).replace("'", '"'),
                col['height_m'],
                col['confidence'],
                col['created_by']
            ))
            
            result = cur.fetchone()
            print(f"✅ {col['name']} 作成完了: {result['id']}")
        
        # === 梁のテストデータ ===
        cur.execute("SELECT id FROM beam_types WHERE name = 'G1' LIMIT 1")
        beam_type = cur.fetchone()
        
        if not beam_type:
            print("❌ 梁マスター（G1）が見つかりません")
        else:
            beam_type_id = beam_type['id']
            print(f"✅ 梁マスターID: {beam_type_id}")
            
            test_beams = [
                {
                    'name': 'テスト梁1',
                    'start_point': {'x': 0, 'y': 3, 'z': 0},
                    'end_point': {'x': 5, 'y': 3, 'z': 0},
                    'confidence': 0.90,
                    'created_by': 'AI'
                },
                {
                    'name': 'テスト梁2',
                    'start_point': {'x': 0, 'y': 3, 'z': 0},
                    'end_point': {'x': 0, 'y': 3, 'z': 5},
                    'confidence': 0.88,
                    'created_by': 'AI'
                },
                {
                    'name': 'テスト梁3',
                    'start_point': {'x': 5, 'y': 3, 'z': 0},
                    'end_point': {'x': 5, 'y': 3, 'z': 5},
                    'confidence': 0.92,
                    'created_by': 'AI'
                }
            ]
            
            for beam in test_beams:
                cur.execute("""
                    INSERT INTO project_beams (
                        project_id, beam_type_id, name, start_point, end_point, confidence, created_by
                    )
                    VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s, %s)
                    RETURNING id
                """, (
                    project_id,
                    beam_type_id,
                    beam['name'],
                    str(beam['start_point']).replace("'", '"'),
                    str(beam['end_point']).replace("'", '"'),
                    beam['confidence'],
                    beam['created_by']
                ))
                
                result = cur.fetchone()
                print(f"✅ {beam['name']} 作成完了: {result['id']}")
        
        # === 壁のテストデータ ===
        cur.execute("SELECT id FROM wall_types WHERE name = '耐震壁' LIMIT 1")
        wall_type = cur.fetchone()
        
        if not wall_type:
            print("❌ 壁マスター（耐震壁）が見つかりません")
        else:
            wall_type_id = wall_type['id']
            print(f"✅ 壁マスターID: {wall_type_id}")
            
            test_walls = [
                {
                    'name': 'テスト壁1',
                    'polygon_vertices': [
                        {'x': 0, 'y': 0, 'z': 0},
                        {'x': 5, 'y': 0, 'z': 0},
                        {'x': 5, 'y': 0, 'z': 0.18},
                        {'x': 0, 'y': 0, 'z': 0.18}
                    ],
                    'height_m': 3.0,
                    'confidence': 0.87,
                    'created_by': 'AI'
                },
                {
                    'name': 'テスト壁2',
                    'polygon_vertices': [
                        {'x': 0, 'y': 0, 'z': 0},
                        {'x': 0, 'y': 0, 'z': 5},
                        {'x': 0.18, 'y': 0, 'z': 5},
                        {'x': 0.18, 'y': 0, 'z': 0}
                    ],
                    'height_m': 3.0,
                    'confidence': 0.91,
                    'created_by': 'AI'
                }
            ]
            
            for wall in test_walls:
                cur.execute("""
                    INSERT INTO project_walls (
                        project_id, wall_type_id, name, polygon_vertices, height_m, confidence, created_by
                    )
                    VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s)
                    RETURNING id
                """, (
                    project_id,
                    wall_type_id,
                    wall['name'],
                    str(wall['polygon_vertices']).replace("'", '"'),
                    wall['height_m'],
                    wall['confidence'],
                    wall['created_by']
                ))
                
                result = cur.fetchone()
                print(f"✅ {wall['name']} 作成完了: {result['id']}")
        
        # === スラブのテストデータ ===
        cur.execute("SELECT id FROM slab_types WHERE name = '1階床スラブ' LIMIT 1")
        slab_type = cur.fetchone()
        
        if not slab_type:
            print("❌ スラブマスター（1階床スラブ）が見つかりません")
        else:
            slab_type_id = slab_type['id']
            print(f"✅ スラブマスターID: {slab_type_id}")
            
            test_slabs = [
                {
                    'name': 'テストスラブ1',
                    'polygon_vertices': [
                        {'x': 0, 'y': 0, 'z': 0},
                        {'x': 5, 'y': 0, 'z': 0},
                        {'x': 5, 'y': 0, 'z': 5},
                        {'x': 0, 'y': 0, 'z': 5}
                    ],
                    'confidence': 0.93,
                    'created_by': 'AI'
                }
            ]
            
            for slab in test_slabs:
                cur.execute("""
                    INSERT INTO project_slabs (
                        project_id, slab_type_id, name, polygon_vertices, confidence, created_by
                    )
                    VALUES (%s, %s, %s, %s::jsonb, %s, %s)
                    RETURNING id
                """, (
                    project_id,
                    slab_type_id,
                    slab['name'],
                    str(slab['polygon_vertices']).replace("'", '"'),
                    slab['confidence'],
                    slab['created_by']
                ))
                
                result = cur.fetchone()
                print(f"✅ {slab['name']} 作成完了: {result['id']}")
        
        conn.commit()
        print("\n✅ テストデータ作成完了！")
        
        # 作成されたデータを確認
        print("\n📊 プロジェクト内のオブジェクト:")
        
        # 柱の確認
        cur.execute("""
            SELECT 
                pc.id,
                pc.name,
                pc.position,
                pc.height_m,
                pc.confidence,
                ct.name as column_type_name,
                ct.width_mm,
                ct.depth_mm
            FROM project_columns pc
            JOIN column_types ct ON pc.column_type_id = ct.id
            WHERE pc.project_id = %s
        """, (project_id,))
        
        columns = cur.fetchall()
        print(f"\n  柱: {len(columns)}本")
        for col in columns:
            print(f"    - {col['name']}: {col['position']} (信頼度: {col['confidence']*100:.0f}%)")
        
        # 梁の確認
        cur.execute("""
            SELECT COUNT(*) as count FROM project_beams WHERE project_id = %s
        """, (project_id,))
        beam_count = cur.fetchone()['count']
        print(f"\n  梁: {beam_count}本")
        
        # 壁の確認
        cur.execute("""
            SELECT COUNT(*) as count FROM project_walls WHERE project_id = %s
        """, (project_id,))
        wall_count = cur.fetchone()['count']
        print(f"\n  壁: {wall_count}枚")
        
        # スラブの確認
        cur.execute("""
            SELECT COUNT(*) as count FROM project_slabs WHERE project_id = %s
        """, (project_id,))
        slab_count = cur.fetchone()['count']
        print(f"\n  スラブ: {slab_count}枚")
        
    except Exception as e:
        print(f"❌ エラー: {e}")
        conn.rollback()
    finally:
        cur.close()
        conn.close()

if __name__ == '__main__':
    create_test_3d_data()
