"""
図面画像をプロジェクトに紐付けるスクリプト
"""

import sys
from pathlib import Path
import shutil

sys.path.append(str(Path(__file__).parent.parent))

from app.db.database import get_db_session

def link_drawing_to_project(project_id: str, image_path: str):
    """
    図面画像をプロジェクトに紐付け
    """
    
    # 画像をuploadsディレクトリにコピー
    uploads_dir = Path("/app/uploads") / project_id
    uploads_dir.mkdir(parents=True, exist_ok=True)
    
    source_image = Path(image_path)
    if not source_image.exists():
        print(f"❌ 画像ファイルが見つかりません: {image_path}")
        return False
    
    dest_image = uploads_dir / "drawing.png"
    shutil.copy(source_image, dest_image)
    print(f"✅ 画像コピー: {dest_image}")
    
    # データベースに図面情報を保存
    with get_db_session() as cursor:
        # drawingsテーブルがあるか確認
        cursor.execute("""
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public' AND table_name = 'drawings'
        """)
        
        if cursor.fetchone():
            # drawingsテーブルに挿入
            cursor.execute("""
                INSERT INTO drawings (project_id, filename, storage_path, scale)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT DO NOTHING
                RETURNING id
            """, (
                project_id,
                "drawing.png",
                f"/uploads/{project_id}/drawing.png",
                100.0
            ))
            result = cursor.fetchone()
            if result:
                print(f"✅ 図面データ保存: ID={result['id']}")
            else:
                print("⚠️ 図面データは既に存在します")
        else:
            print("⚠️ drawingsテーブルが存在しません")
            # プロジェクトのメタデータとして保存
            cursor.execute("""
                UPDATE projects 
                SET metadata = jsonb_set(
                    COALESCE(metadata, '{}'::jsonb),
                    '{drawing_path}',
                    %s::jsonb
                )
                WHERE id = %s
            """, (
                f'"/uploads/{project_id}/drawing.png"',
                project_id
            ))
            print("✅ プロジェクトメタデータに図面パスを保存")
    
    return True

if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("Usage: python link_drawing.py <project_id> <image_path>")
        sys.exit(1)
    
    project_id = sys.argv[1]
    image_path = sys.argv[2]
    
    if link_drawing_to_project(project_id, image_path):
        print("\n✅ 図面紐付け成功!")
        print(f"📍 CADページURL: http://localhost:3000/projects/{project_id}/cad")
    else:
        print("\n❌ 図面紐付け失敗")
        sys.exit(1)
