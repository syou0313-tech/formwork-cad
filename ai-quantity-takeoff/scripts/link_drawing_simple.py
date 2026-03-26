"""
テスト図面をプロジェクトに紐付けるスクリプト（簡易版）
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
        
        # 既存の図面を削除
        cur.execute("DELETE FROM drawings WHERE project_id = %s", (project_id,))
        print(f"[OK] Deleted existing drawings for project {project_id}")
        
        # 新規図面を登録
        cur.execute("""
            INSERT INTO drawings (project_id, filename, storage_path, scale)
            VALUES (%s, %s, %s, %s)
            RETURNING id
        """, (project_id, filename, storage_path, scale))
        
        drawing_id = cur.fetchone()['id']
        print(f"[OK] Created new drawing (ID: {drawing_id})")
        
        # 確認
        cur.execute("""
            SELECT id, filename, storage_path, scale, created_at
            FROM drawings
            WHERE project_id = %s
        """, (project_id,))
        
        drawing = cur.fetchone()
        if drawing:
            print("[SUCCESS] Drawing linked:")
            print(f"  ID: {drawing['id']}")
            print(f"  Filename: {drawing['filename']}")
            print(f"  Path: {drawing['storage_path']}")
            print(f"  Scale: 1:{drawing['scale']}")
            print(f"  Created: {drawing['created_at']}")
            print(f"\n✅ プロジェクトURL: http://localhost:3000/projects/{project_id}/cad")
        else:
            print("[ERROR] Failed to link drawing")

if __name__ == '__main__':
    link_test_drawing()
