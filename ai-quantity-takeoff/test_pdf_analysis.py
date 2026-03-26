#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PDF分析機能のテスト - 元のエラーログで見つかった問題の検証"""

import requests
import sys
import io

# Windows環境でのUnicode出力を強制
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

API_BASE = "http://localhost:8085"

def test_pdf_analysis(pdf_path, pdf_name):
    """PDF分析APIをテスト"""
    print(f"\n=== PDF分析テスト: {pdf_name} ===")
    
    try:
        with open(pdf_path, 'rb') as f:
            files = {'file': (pdf_name, f, 'application/pdf')}
            response = requests.post(f"{API_BASE}/api/analyze", files=files)
        
        print(f"ステータスコード: {response.status_code}")
        
        if response.status_code == 200:
            result = response.json()
            print(f"✅ PDF分析成功")
            
            # 結果の詳細を表示
            visual_data = result.get('visual_data', {})
            metadata = visual_data.get('metadata', {})
            
            print(f"   ページタイプ: {metadata.get('page_classification', {}).get('type', 'N/A')}")
            print(f"   スキップ: {metadata.get('skipped', False)}")
            print(f"   検出された部屋数: {len(visual_data.get('rooms', []))}")
            
            if metadata.get('skipped'):
                print(f"   スキップ理由: {metadata.get('reason', 'N/A')}")
            
            return True
        else:
            print(f"❌ PDF分析失敗")
            print(f"   エラー: {response.text}")
            return False
    
    except Exception as e:
        print(f"❌ 例外発生: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    """メイン処理"""
    print("=" * 60)
    print("PDF分析機能テスト - 元のエラーログで見つかった問題の検証")
    print("=" * 60)
    
    results = []
    
    # テスト1: blueprint_structure.pdf
    results.append((
        "blueprint_structure.pdf",
        test_pdf_analysis(
            "backend/uploads/blueprint_structure.pdf",
            "blueprint_structure.pdf"
        )
    ))
    
    # テスト2: blueprint_design.pdf
    results.append((
        "blueprint_design.pdf",
        test_pdf_analysis(
            "backend/uploads/blueprint_design.pdf",
            "blueprint_design.pdf"
        )
    ))
    
    # 結果サマリー
    print("\n" + "=" * 60)
    print("テスト結果サマリー")
    print("=" * 60)
    
    for pdf_name, result in results:
        status = "✅ 成功" if result else "❌ 失敗"
        print(f"{pdf_name}: {status}")
    
    success_count = sum(1 for _, result in results if result)
    total_count = len(results)
    
    print(f"\n成功率: {success_count}/{total_count} ({success_count/total_count*100:.1f}%)")
    
    if success_count == total_count:
        print("\n🎉 全てのPDF分析テストが成功しました！")
        print("元のエラーログで見つかった問題は解決されています。")
    else:
        print("\n⚠️  一部のPDF分析テストが失敗しました")

if __name__ == "__main__":
    main()
