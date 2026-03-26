"""
PDF解析APIテストスクリプト

import_data内のPDFファイルを使用してAI PDF解析APIをテストする
"""
import requests
import os

# APIエンドポイント
API_BASE_URL = "http://localhost:8000/api"

# PDFファイルのパス
PDF_FILES = [
    "import_data/新栄1丁目　意匠図.pdf",
    "import_data/新栄1丁目　構造図.pdf"
]

def test_pdf_analysis():
    """PDF解析APIをテストする"""
    print("=" * 80)
    print("PDF解析APIテスト開始")
    print("=" * 80)
    
    # PDFファイルの存在確認
    for pdf_file in PDF_FILES:
        if not os.path.exists(pdf_file):
            print(f"❌ エラー: PDFファイルが見つかりません: {pdf_file}")
            return
        print(f"✅ PDFファイル確認: {pdf_file} ({os.path.getsize(pdf_file):,} bytes)")
    
    print("\n" + "=" * 80)
    print("PDF解析APIにリクエスト送信中...")
    print("=" * 80)
    
    # PDFファイルを開いてアップロード
    files = []
    try:
        for pdf_file in PDF_FILES:
            files.append(('files', (os.path.basename(pdf_file), open(pdf_file, 'rb'), 'application/pdf')))
        
        # API呼び出し
        response = requests.post(
            f"{API_BASE_URL}/analyze-pdf",
            files=files,
            timeout=60
        )
        
        print(f"\nステータスコード: {response.status_code}")
        
        if response.status_code == 200:
            result = response.json()
            print("\n✅ PDF解析成功!")
            print("\n" + "=" * 80)
            print("解析結果:")
            print("=" * 80)
            
            # プロジェクト情報
            if 'project' in result:
                print("\n【プロジェクト情報】")
                project = result['project']
                for key, value in project.items():
                    print(f"  {key}: {value}")
            
            # 積算明細
            if 'estimation_items' in result:
                print(f"\n【積算明細】 ({len(result['estimation_items'])}件)")
                for i, item in enumerate(result['estimation_items'][:5], 1):  # 最初の5件のみ表示
                    print(f"\n  {i}. {item.get('name', 'N/A')}")
                    print(f"     数量: {item.get('quantity', 0)} {item.get('unit', '')}")
                    print(f"     単価: ¥{item.get('unit_price', 0):,}")
                    print(f"     金額: ¥{item.get('amount', 0):,}")
                
                if len(result['estimation_items']) > 5:
                    print(f"\n  ... 他 {len(result['estimation_items']) - 5} 件")
            
            # 新規材料
            if 'new_materials' in result and result['new_materials']:
                print(f"\n【新規材料】 ({len(result['new_materials'])}件)")
                for material in result['new_materials'][:3]:
                    print(f"  - {material.get('name', 'N/A')}: {material.get('specification', 'N/A')}")
            
            print("\n" + "=" * 80)
            print("テスト完了!")
            print("=" * 80)
            
        else:
            print(f"\n❌ エラー: {response.status_code}")
            print(f"詳細: {response.text}")
    
    finally:
        # ファイルを閉じる
        for _, (_, file_obj, _) in files:
            file_obj.close()

if __name__ == "__main__":
    test_pdf_analysis()
