"""
寸法抽出サービスのテスト（Phase 3）
"""

import asyncio
import sys
import os
sys.path.insert(0, '/app')

from app.services.semantic_structure_classifier import SemanticStructurePageClassifier
from app.services.member_detection_service import MemberDetectionService, MemberType
from app.services.dimension_extractor_service import DimensionExtractorService


async def test_dimension_extraction():
    """寸法抽出テスト"""
    
    print("🧪 寸法抽出テスト（Phase 3）")
    print("=" * 70)
    
    # サービス初期化
    classifier = SemanticStructurePageClassifier(use_ai=True)
    detector = MemberDetectionService(use_ai=True)
    extractor = DimensionExtractorService(use_ai=True)
    
    uploads_dir = "/app/uploads"
    png_files = sorted([
        f for f in os.listdir(uploads_dir) 
        if "構造図" in f and f.endswith('.png')
    ], key=lambda x: int(x.split('page')[1].split('.')[0]))
    
    # 1. ページ分類
    print("📄 Phase 1: ページ分類中...")
    classification_results = []
    for i, filename in enumerate(png_files):
        filepath = os.path.join(uploads_dir, filename)
        result = await classifier.classify_page_with_ai(filepath, i)
        result["filename"] = filename
        result["filepath"] = filepath
        classification_results.append(result)
    
    estimation_pages = classifier.get_estimation_pages(classification_results)
    print(f"  伏図: {len(estimation_pages['plan_floor'])}ページ")
    print(f"  リスト: {len(estimation_pages['member_list'])}ページ")
    
    # 2. 部材検出
    print("\n🔍 Phase 2: 部材検出中...")
    detection_results = []
    for page_idx in estimation_pages["plan_floor"]:
        if page_idx < len(classification_results):
            page_info = classification_results[page_idx]
            floor = page_info.get("floor") or "不明"
            filepath = page_info.get("filepath")
            if filepath:
                result = await detector.detect_members_with_ai(filepath, floor)
                detection_results.append(result)
    
    detection_counts = detector.count_members_by_symbol(detection_results)
    
    # 柱の本数
    column_total = sum(d["total"] for s, d in detection_counts.items() if s.startswith("C") and not s.startswith("FC"))
    print(f"  柱検出: {column_total}本")
    
    # 3. 寸法抽出
    print("\n📏 Phase 3: 寸法抽出中...")
    dimension_results = []
    for page_idx in estimation_pages["member_list"]:
        if page_idx < len(classification_results):
            page_info = classification_results[page_idx]
            filepath = page_info.get("filepath")
            estimation_value = page_info.get("estimation_value", "")
            
            if filepath:
                result = await extractor.extract_dimensions_with_ai(filepath, estimation_value)
                dimension_results.append(result)
                
                print(f"  [{page_idx}] {result.list_type}: {len(result.members)}種類の部材")
                for m in result.members:
                    dims = []
                    if m.width_mm and m.depth_mm:
                        dims.append(f"{m.width_mm}×{m.depth_mm}")
                    elif m.width_mm and m.height_mm:
                        dims.append(f"{m.width_mm}×{m.height_mm}")
                    elif m.thickness_mm:
                        dims.append(f"t={m.thickness_mm}")
                    if m.reinforcement:
                        dims.append(m.reinforcement)
                    print(f"      {m.symbol}: {', '.join(dims)}")
    
    # 4. 統合
    print("\n" + "=" * 70)
    print("📊 統合結果: 本数 + 寸法")
    print("=" * 70)
    
    merged = extractor.merge_dimensions_with_detection(detection_counts, dimension_results)
    
    # 柱
    print("\n【柱】")
    for symbol in sorted([s for s in merged.keys() if s.startswith("C") and not s.startswith("FC")]):
        data = merged[symbol]
        dims = data.get("dimensions", {})
        w = dims.get("width_mm", "?")
        d = dims.get("depth_mm", "?")
        rebar = dims.get("reinforcement", "-")
        print(f"  {symbol}: {data['total']}本 | {w}×{d} | {rebar}")
    
    # 梁
    print("\n【大梁】")
    for symbol in sorted([s for s in merged.keys() if s.startswith("G")]):
        data = merged[symbol]
        dims = data.get("dimensions", {})
        w = dims.get("width_mm", "?")
        h = dims.get("height_mm", "?")
        rebar = dims.get("reinforcement", "-")
        print(f"  {symbol}: {data['total']}本 | {w}×{h} | {rebar}")
    
    # 壁
    print("\n【壁】")
    for symbol in sorted([s for s in merged.keys() if s.startswith("W")]):
        data = merged[symbol]
        dims = data.get("dimensions", {})
        t = dims.get("thickness_mm", "?")
        print(f"  {symbol}: {data['total']}枚 | t={t}")
    
    print("\n✅ Phase 1-3 完了！")
    
    return merged


if __name__ == "__main__":
    asyncio.run(test_dimension_extraction())
