"""
モックAI応答によるページ分類テスト
"""

import asyncio
import sys
import os
sys.path.insert(0, '/app')

from app.services.semantic_structure_classifier import (
    SemanticStructurePageClassifier,
    StructurePageType
)


async def test_mock_ai_classification():
    """モックAI分類テスト（Vertex AIなしで動作）"""
    
    print("🧪 モックAI分類テスト")
    print("=" * 60)
    
    # 分類器を初期化（AI有効 = モックAI応答を使用）
    classifier = SemanticStructurePageClassifier(use_ai=True)
    
    # 構造図PNGファイルを検索
    uploads_dir = "/app/uploads"
    png_files = sorted([
        f for f in os.listdir(uploads_dir) 
        if "構造図" in f and f.endswith('.png')
    ], key=lambda x: int(x.split('page')[1].split('.')[0]))
    
    print(f"📄 構造図PNGファイル: {len(png_files)}個")
    print()
    
    # 各ファイルを分類
    results = []
    for i, filename in enumerate(png_files):
        filepath = os.path.join(uploads_dir, filename)
        result = await classifier.classify_page_with_ai(filepath, i)
        result["filename"] = filename
        results.append(result)
        
        page_type = result.get("page_type")
        if isinstance(page_type, StructurePageType):
            page_type_str = page_type.value
        else:
            page_type_str = str(page_type)
        
        floor = result.get("floor", "-")
        estimation = result.get("estimation_value", "")[:50]
        method = result.get("method", "unknown")
        
        print(f"  Page {i:2d}: {page_type_str:12} | 階層: {floor or '-':4} | {estimation}")
    
    # 積算対象ページ抽出
    estimation_pages = classifier.get_estimation_pages(results)
    
    print("\n" + "=" * 60)
    print("📊 積算対象ページサマリー:")
    print("=" * 60)
    
    for page_type, pages in estimation_pages.items():
        if pages:
            print(f"\n  【{page_type}】 {len(pages)}ページ")
            for p in pages:
                if p < len(results):
                    r = results[p]
                    print(f"    - Page {p}: {r.get('estimation_value', '')[:40]}")
    
    # 統計
    print("\n" + "=" * 60)
    print("📈 分類統計:")
    print("=" * 60)
    type_counts = {}
    for r in results:
        pt = r.get("page_type")
        if isinstance(pt, StructurePageType):
            pt = pt.value
        type_counts[pt] = type_counts.get(pt, 0) + 1
    
    for pt, count in sorted(type_counts.items()):
        print(f"  {pt}: {count}ページ")
    
    print("\n✅ テスト完了")
    
    return results


if __name__ == "__main__":
    asyncio.run(test_mock_ai_classification())
