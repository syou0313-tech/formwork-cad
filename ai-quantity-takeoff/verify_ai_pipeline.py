import asyncio
import os
import sys

# パス設定
# パス設定: backendディレクトリをPYTHONPATHに追加
sys.path.append(os.path.join(os.path.dirname(__file__), "backend"))

from app.services.ai_detection_pipeline import get_ai_detection_pipeline
from app.db.database import async_session_maker
from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab
from sqlalchemy import select, text

async def verify_pipeline():
    print("[TEST] AI Pipeline DB Registration Verification")
    print("=" * 60)
    
    # 1. 既存データの確認（クリアはしないが、件数確認）
    async with async_session_maker() as db:
        result = await db.execute(text("SELECT COUNT(*) FROM spatial_columns WHERE status = 'ai_suggestion'"))
        count_before = result.scalar() or 0
        print(f"[INFO] Pre-existing data (spatial_columns / ai_suggestion): {count_before}")

    # 2. パイプライン実行（Mock Mode）
    pipeline = get_ai_detection_pipeline(use_ai=False)
    
    # ダミープロジェクトID (UUID形式)
    dummy_project_id = "00000000-0000-0000-0000-000000000000"
    dummy_drawing_id = "00000000-0000-0000-0000-000000000001"
    
    # ダミー画像ディレクトリの作成
    temp_dir = "temp_verification_images"
    if not os.path.exists(temp_dir):
        os.makedirs(temp_dir)
    
    # ダミー画像ファイルの作成
    dummy_img_path = os.path.join(temp_dir, "page7.png")
    with open(dummy_img_path, "wb") as f:
        f.write(b"dummy image content")
    
    print(f"\n[INFO] Running pipeline (Image Dir: {temp_dir})...")
    try:
        results = await pipeline.run_pipeline(
            project_id=dummy_project_id,
            drawing_id=dummy_drawing_id,
            image_dir=temp_dir
        )
        print("[OK] Pipeline completed")
    except Exception as e:
        print(f"[ERROR] Pipeline error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        # クリーンアップ
        if os.path.exists(dummy_img_path):
            os.remove(dummy_img_path)
        if os.path.exists(temp_dir):
            os.rmdir(temp_dir)


    # 3. DB登録確認
    async with async_session_maker() as db:
        print("\n[INFO] Verifying DB records:")
        
        # SpatialColumn
        stmt = select(SpatialColumn).where(
            SpatialColumn.status == 'ai_suggestion'
        )
        result = await db.execute(stmt)
        columns = result.scalars().all()
        print(f"  - SpatialColumn (AI): {len(columns)} records")
        
        for col in columns[:3]: # 先頭3件表示
            geom_txt = str(col.geometry)[:30] + "..." if col.geometry else "None"
            print(f"    - ID: {col.id}, Layer: {col.layer}, Height: {col.height_mm}, Geom: {geom_txt}")
            # original_ai_data の確認
            if col.original_ai_data:
                print(f"      - Raw Data: YES (Keys: {list(col.original_ai_data.keys())})")
            else:
                print("      - Raw Data: NO [FAIL]")

        # SpatialBeam
        result = await db.execute(select(SpatialBeam).where(SpatialBeam.status == 'ai_suggestion'))
        beams = result.scalars().all()
        print(f"  - SpatialBeam (AI): {len(beams)} records")

    print("\n[OK] Verification finished")

if __name__ == "__main__":
    asyncio.run(verify_pipeline())
