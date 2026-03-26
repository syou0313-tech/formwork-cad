"""
PDF図面を画像に変換するスクリプト

構造図と意匠図を高解像度PNGに変換
"""
import os
import sys
from pathlib import Path

# PDFファイルのパス
STRUCTURE_PDF = "/app/import_data/新栄1丁目　構造図.pdf"
DESIGN_PDF = "/app/import_data/新栄1丁目　意匠図.pdf"
OUTPUT_DIR = "/app/data/pdf_images"

def convert_pdf_to_images():
    """PDFを画像に変換"""
    try:
        from pdf2image import convert_from_path
    except ImportError:
        print("❌ pdf2image がインストールされていません")
        print("   pip install pdf2image を実行してください")
        return False
    
    # 出力ディレクトリ作成
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    os.makedirs(f"{OUTPUT_DIR}/structure", exist_ok=True)
    os.makedirs(f"{OUTPUT_DIR}/design", exist_ok=True)
    
    # 構造図変換
    if os.path.exists(STRUCTURE_PDF):
        print(f"📄 構造図を変換中: {STRUCTURE_PDF}")
        try:
            images = convert_from_path(STRUCTURE_PDF, dpi=150, fmt="png")
            for i, img in enumerate(images, 1):
                output_path = f"{OUTPUT_DIR}/structure/page_{i:03d}.png"
                img.save(output_path, "PNG")
                print(f"   ✅ Page {i}/{len(images)} 保存: {output_path}")
            print(f"   合計 {len(images)} ページ変換完了")
        except Exception as e:
            print(f"   ❌ エラー: {e}")
    else:
        print(f"⚠️ 構造図が見つかりません: {STRUCTURE_PDF}")
    
    # 意匠図変換
    if os.path.exists(DESIGN_PDF):
        print(f"📄 意匠図を変換中: {DESIGN_PDF}")
        try:
            images = convert_from_path(DESIGN_PDF, dpi=150, fmt="png")
            for i, img in enumerate(images, 1):
                output_path = f"{OUTPUT_DIR}/design/page_{i:03d}.png"
                img.save(output_path, "PNG")
                print(f"   ✅ Page {i}/{len(images)} 保存: {output_path}")
            print(f"   合計 {len(images)} ページ変換完了")
        except Exception as e:
            print(f"   ❌ エラー: {e}")
    else:
        print(f"⚠️ 意匠図が見つかりません: {DESIGN_PDF}")
    
    # ファイル一覧表示
    print("\n📁 変換されたファイル一覧:")
    for subdir in ["structure", "design"]:
        subdir_path = f"{OUTPUT_DIR}/{subdir}"
        if os.path.exists(subdir_path):
            files = sorted(os.listdir(subdir_path))
            print(f"   {subdir}/: {len(files)} ファイル")
            for f in files[:5]:
                print(f"      - {f}")
            if len(files) > 5:
                print(f"      ... 他 {len(files) - 5} ファイル")
    
    return True

if __name__ == "__main__":
    convert_pdf_to_images()
