
import asyncio
import logging
import sys
from pathlib import Path

# パス設定
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.services.vision_service import VisionService
from src.config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def main():
    print(f"Checking API Key... {'OK' if settings.GEMINI_API_KEY else 'MISSING'}")
    
    vision = VisionService()
    if not vision.is_available():
        print("Vision Service is NOT available.")
        return

    image_path = "uploads/新栄1丁目　構造図_page_10.png"
    if not Path(image_path).exists():
        print(f"Image not found: {image_path}")
        return

    print("Starting Vision Scan...")
    # プロダクションと同じくROIなし(全画面)でテスト
    # ただし時間がかかるので、ROIを指定して小さくテストする
    # 右上の柱がありそうな場所 (ざっくり)
    roi = (2000, 1000, 1000, 1000) 
    
    results = await vision.scan_roi(image_path, roi_box=roi)
    
    print(f"Scan Complete. Found {len(results)} items.")
    for item in results:
        print(f"- {item['type']} {item['name']} (Conf: {item['confidence']})")

if __name__ == "__main__":
    asyncio.run(main())
