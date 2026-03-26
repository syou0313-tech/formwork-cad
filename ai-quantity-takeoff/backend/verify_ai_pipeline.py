
import asyncio
import os
import shutil
from app.services.ai_detection_pipeline import get_ai_detection_pipeline
from app.db.database import async_session_maker
from sqlalchemy import text

async def verify_pipeline():
    print("[INFO] Starting AI Pipeline Verification (with Gemini API)...")
    
    # 1. テストデータの準備
    project_id = "00000000-0000-0000-0000-000000000001" # 固定
    drawing_id = "test-drawing-001"
    
    # テスト画像用ディレクトリ
    test_dir = "temp_test_images"
    if os.path.exists(test_dir):
        shutil.rmtree(test_dir)
    os.makedirs(test_dir)
    
    # ダミー画像の代わりに、もし assets/page7.png があればコピー、なければダミー生成
    # ここでは、ユーザー環境にあるはずの画像を想定
    # もし無ければエラーになるので、ダミー画像を作成するロジックを入れておく
    source_image = "assets/page7.png" 
    target_image = os.path.join(test_dir, "page1.png")
    
    if os.path.exists(source_image):
        print(f"[INFO] Using existing image: {source_image}")
        shutil.copy(source_image, target_image)
    else:
        print("[WARN] 'assets/page7.png' not found. creating a dummy text image.")
        # PILでテキスト画像を作成
        from PIL import Image, ImageDraw, ImageFont
        img = Image.new('RGB', (1000, 1000), color='white')
        d = ImageDraw.Draw(img)
        d.text((100,100), "C1 x4 600x600", fill=(0,0,0))
        d.text((100,200), "G1 x2 400x800", fill=(0,0,0))
        img.save(target_image)
        
    # 2. パイプライン実行
    pipeline = get_ai_detection_pipeline(use_ai=True)
    result = await pipeline.run_pipeline(project_id, drawing_id, test_dir)
    
    # 3. 結果検証
    print("-" * 50)
    print(f"Status: {result.status}")
    print(f"Pages Analyzed: {result.pages_analyzed}")
    print(f"Members Detected: {result.members_detected}")
    print(f"DB Records Created: {result.db_records_created}")
    print(f"Errors: {result.errors}")
    print("-" * 50)
    
    # 4. DB確認
    async with async_session_maker() as session:
        r = await session.execute(text(f"SELECT COUNT(*) FROM spatial_columns WHERE project_id = '{project_id}' AND layer='L1_AI'"))
        count = r.scalar()
        print(f"[DEBUG] DB L1_AI Columns Count: {count}")

    # クリーンアップ
    # shutil.rmtree(test_dir) 

if __name__ == "__main__":
    asyncio.run(verify_pipeline())
