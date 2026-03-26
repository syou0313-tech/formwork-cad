"""
3D CADシステムのテストデータ作成スクリプト（簡易版）
SQLを直接実行してテストデータを作成
"""

import psycopg2
from psycopg2.extras import RealDictCursor
import json
import os

# データベース接続
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@db:5432/formwork_db')

def create_test_3d_data():
    """テスト用の3Dオブジェクトデータを作成"""
    conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
    cur = conn.cursor()
    
    try:
        # プロジェクトIDを取得
        cur.execute("SELECT id FROM projects LIMIT 1")
        project = cur.fetchone()
        
        if not project:
            print("❌ プロジェクトが見つかりません")
            return
        
        project_id = project['id']
        print(f"✅ プロジェクトID: {project_id}")
        
        # 柱マスターIDを取得
        cur.execute("SELECT id FROM column_types WHERE name = 'C1' LIMIT 1")
        column_type = cur.fetchone()
        
        if not column_type:
            print("❌ 柱マスター（C1）が見つかりません")
            return
        
        column_type_id = column_type['id']
        print(f"✅ 柱マスターID: {column_type_id}")
        
        # テスト用の柱を3本作成
        test_columns = [
            {'name': 'テスト柱1', 'x': 0, 'y': 0, 'z': 0, 'height': 3.0, 'confidence': 0.95},
            {'name': 'テスト柱2', 'x': 5, 'y': 0, 'z': 0, 'height': 3.0, 'confidence': 0.85},
            {'name': 'テスト柱3', 'x': 0, 'y': 0, 'z': 5, 'height': 3.0, 'confidence': 0.75}
        ]
        
        for col in test_columns:
            position_json = json.dumps({'x': col['x'], 'y': col['y'], 'z': col['z']})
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
                position_json,
                col['height'],
                col['confidence'],
                'AI'
            ))
            
            result = cur.fetchone()
            print(f"✅ {col['name']} 作成完了: {result['id']}")
        
        conn.commit()
        print("\n✅ テストデータ作成完了！")
        
        # 確認
        cur.execute("""
            SELECT 
                pc.id,
                pc.name,
                pc.position,
                pc.height_m,
                pc.confidence
            FROM project_columns pc
            WHERE pc.project_id = %s
        """, (project_id,))
        
        columns = cur.fetchall()
        print(f"\n📊 プロジェクト内の柱: {len(columns)}本")
        for col in columns:
            print(f"  - {col['name']}: {col['position']} (信頼度: {col['confidence']*100:.0f}%)")
        
    except Exception as e:
        print(f"❌ エラー: {e}")
        import traceback
        traceback.print_exc()
        conn.rollback()
    finally:
        cur.close()
        conn.close()

if __name__ == '__main__':
    create_test_3d_data()
