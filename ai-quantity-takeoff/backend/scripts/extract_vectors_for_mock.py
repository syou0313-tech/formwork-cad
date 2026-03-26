#!/usr/bin/env python3
"""
構造図PDFからベクターを抽出し、モックデータを生成するスクリプト
"""
import json
import sys
import os

# パスを追加
sys.path.insert(0, '/app')

from app.services.vector_extractor import VectorExtractor

def main():
    pdf_path = "/tmp/structure.pdf"
    
    if not os.path.exists(pdf_path):
        print(f"Error: {pdf_path} not found")
        return
    
    print(f"Processing: {pdf_path}")
    print("=" * 60)
    
    # ベクターを抽出
    extractor = VectorExtractor()
    
    # ページ数を取得
    import fitz
    doc = fitz.open(pdf_path)
    num_pages = len(doc)
    print(f"Total pages: {num_pages}")
    doc.close()
    
    all_vectors = []
    
    # 各ページからベクターを抽出
    for page_num in range(min(num_pages, 5)):  # 最初の5ページのみ
        print(f"\nProcessing page {page_num + 1}...")
        try:
            vectors = extractor.extract_structural_lines(
                pdf_path=pdf_path,
                page_num=page_num,
                filter_layers=False  # 全てのベクターを抽出
            )
            print(f"  Vectors on page {page_num + 1}: {len(vectors)}")
            
            for v in vectors:
                v['page'] = page_num
            all_vectors.extend(vectors)
        except Exception as e:
            print(f"  Error on page {page_num + 1}: {e}")
    
    print(f"\n{'=' * 60}")
    print(f"Total vectors extracted: {len(all_vectors)}")
    
    # 統計
    types = {}
    layers = {}
    for v in all_vectors:
        vtype = v.get('type', 'unknown')
        types[vtype] = types.get(vtype, 0) + 1
        layer = v.get('layer', 'unknown')
        layers[layer] = layers.get(layer, 0) + 1
    
    print("\nVector types:")
    for t, count in sorted(types.items(), key=lambda x: -x[1])[:10]:
        print(f"  {t}: {count}")
    
    print("\nTop 10 layers:")
    for l, count in sorted(layers.items(), key=lambda x: -x[1])[:10]:
        print(f"  {l}: {count}")
    
    # サンプルを出力
    print("\nFirst 5 vectors (sample):")
    for i, v in enumerate(all_vectors[:5]):
        print(f"  {i}: type={v.get('type')}, layer={v.get('layer')}, points={len(v.get('points', []))}")
    
    # JSONとして保存
    output_path = "/tmp/shinei_structure_vectors.json"
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(all_vectors, f, ensure_ascii=False, indent=2, default=str)
    
    print(f"\nVectors saved to: {output_path}")
    print(f"File size: {os.path.getsize(output_path)} bytes")

if __name__ == "__main__":
    main()
