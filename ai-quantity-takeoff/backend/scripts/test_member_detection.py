"""
部材検出サービスのテスト
"""

import asyncio
import sys
import os
sys.path.insert(0, '/app')

from app.services.semantic_structure_classifier import (
    SemanticStructurePageClassifier,
    StructurePageType
)
from app.services.member_detection_service import (
    MemberDetectionService,
    MemberType
)


async def test_member_detection():
    """部材検出テスト"""
    
    print("🧪 部材検出テスト")
    print("=" * 60)
    
    # 1. まずページ分類を実行
    classifier = SemanticStructurePageClassifier(use_ai=True)
    detector = MemberDetectionService(use_ai=True)
    
    uploads_dir = "/app/uploads"
    png_files = sorted([
        f for f in os.listdir(uploads_dir) 
        if "構造図" in f and f.endswith('.png')
    ], key=lambda x: int(x.split('page')[1].split('.')[0]))
    
    # 2. ページ分類
    print("📄 ページ分類中...")
    classification_results = []
    for i, filename in enumerate(png_files):
        filepath = os.path.join(uploads_dir, filename)
        result = await classifier.classify_page_with_ai(filepath, i)
        result["filename"] = filename
        result["filepath"] = filepath
        classification_results.append(result)
    
    estimation_pages = classifier.get_estimation_pages(classification_results)
    
    print(f"  伏図ページ: {len(estimation_pages['plan_floor'])}ページ")
    
    # 3. 伏図から部材検出
    print("\n🔍 伏図から部材検出中...")
    detection_results = []
    
    for page_idx in estimation_pages["plan_floor"]:
        if page_idx < len(classification_results):
            page_info = classification_results[page_idx]
            floor = page_info.get("floor") or "不明"
            filepath = page_info.get("filepath")
            
            if filepath:
                result = await detector.detect_members_with_ai(filepath, floor)
                detection_results.append(result)
                
                print(f"  [{page_idx}] {floor}: 柱{len([m for m in result.members if m.member_type == MemberType.COLUMN])}本, 梁{len([m for m in result.members if m.member_type == MemberType.GIRDER])}本")
    
    # 4. 符号別カウント
    print("\n📊 符号別部材カウント:")
    print("=" * 60)
    
    counts = detector.count_members_by_symbol(detection_results)
    
    # 柱のみ表示
    print("\n【柱】")
    column_total = 0
    for symbol, data in sorted(counts.items()):
        if symbol.startswith("C") and not symbol.startswith("FC"):
            print(f"  {symbol}: {data['total']}本 ({data['floors']})")
            column_total += data["total"]
    
    print(f"\n  柱合計: {column_total}本")
    
    # 梁
    print("\n【大梁】")
    girder_total = 0
    for symbol, data in sorted(counts.items()):
        if symbol.startswith("G"):
            print(f"  {symbol}: {data['total']}本 ({data['floors']})")
            girder_total += data["total"]
    
    print(f"\n  大梁合計: {girder_total}本")
    
    # 期待値との比較
    print("\n" + "=" * 60)
    print("📋 期待値（モックデータ）との比較:")
    print("=" * 60)
    print(f"  柱: 期待値 6本×3階 = 18本 → 検出 {column_total}本")
    print(f"  梁: 期待値 6本×3階 = 18本 → 検出 {girder_total}本")
    
    print("\n✅ テスト完了")
    
    return detection_results


if __name__ == "__main__":
    asyncio.run(test_member_detection())
