"""
テスト図面をプロジェクトに紐付けるスクリプト

生成したtest_floor_plan.pngをデータベースに登録し、
既存の3Dテストデータを持つプロジェクトに紐付ける
"""

import sys
sys.path.insert(0, '/app')

from app.db.database import get_db_session

def link_test_drawing():
    """テスト図面をプロジェクトに紐付け"""
    
    with get_db_session() as cur:
        # プロジェクトIDを取得（最初のプロジェクト）
        cur.execute("SELECT id, name FROM projects LIMIT 1")
        project = cur.fetchone()
        
        if not project:
            print("[ERROR] No projects found")
            return
        
        project_id = project['id']
        project_name = project['name']
        print(f"[OK] Project: {project_name} (ID: {project_id})")
        
        # 図面ファイルの情報
        filename = 'test_floor_plan.png'
        storage_path = '/uploads/drawings/test_floor_plan.png'
        scale = 100  # 1:100スケール
        
        # 既存の図面を確認
        cur.execute("""
            SELECT id FROM drawings 
            WHERE project_id = %s
        """, (project_id,))
        
        existing = cur.fetchone()
        
        if existing:
            # 既存の図面を更新
            cur.execute("""
                UPDATE drawings
                SET filename = %s,
                    storage_path = %s,
                    scale = %s
                WHERE project_id = %s
            """, (filename, storage_path, scale, project_id))
            print(f"[OK] Updated existing drawing for project {project_id}")
        else:
            # 新規図面を登録
            cur.execute("""
                INSERT INTO drawings (project_id, filename, storage_path, scale)
                VALUES (%s, %s, %s, %s)
            """, (project_id, filename, storage_path, scale))
            print(f"[OK] Created new drawing for project {project_id}")
        
        # 確認
        cur.execute("""
            SELECT id, filename, storage_path, scale, created_at
            FROM drawings
            WHERE project_id = %s
        """, (project_id,))
        
        drawing = cur.fetchone()
        if drawing:
            print(f"[SUCCESS] Drawing linked:")
            print(f"  ID: {drawing['id']}")
            print(f"  Filename: {drawing['filename']}")
            print(f"  Path: {drawing['storage_path']}")
            print(f"  Scale: 1:{drawing['scale']}")
            print(f"  Created: {drawing['created_at']}")
        else:
            print("[ERROR] Failed to link drawing")

if __name__ == '__main__':
    link_test_drawing()
