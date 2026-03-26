
import os
from pdf2image import convert_from_path
import sys

# Windows環境でのPopplerパス設定（必要に応じて調整）
# Docker環境で実行する場合は通常環境変数に含まれているため、この設定は無視されるか、エラーにならないようにする
POPPLER_PATH = None 
if os.name == 'nt':
    # ローカル検証用: ユーザーの環境ごとのパスを設定する必要がある場合がある
    # 今回はDockerでの動作を基本とするが、ローカル実行も考慮してパス指定を柔軟にする
    possible_paths = [
        r"C:\Program Files\poppler-24.02.0\Library\bin",
        r"C:\Program Files\poppler-0.68.0\bin",
        r"C:\Users\syou\scoop\apps\poppler\current\bin",
    ]
    for path in possible_paths:
        if os.path.exists(path):
            POPPLER_PATH = path
            break

def convert_design_drawings():
    # パス設定
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # Dockerとローカルのマウント位置の違いを吸収
    pdf_path = os.path.join("/app/import_data", "新栄1丁目　意匠図.pdf")
    if not os.path.exists(pdf_path):
        # ローカルパス（Windows絶対パス経由での実行時など）
        pdf_path = os.path.join(base_dir, "../../import_data", "新栄1丁目　意匠図.pdf")
    
    if not os.path.exists(pdf_path):
        print(f"Error: PDF file not found at {pdf_path}")
        return

    output_dir = os.path.join(base_dir, "data/verification_images")
    os.makedirs(output_dir, exist_ok=True)

    print(f"Processing PDF: {pdf_path}")
    print(f"Output Directory: {output_dir}")

    # 変換対象ページ: 23-28 (0-indexedでは 22-27)
    # ユーザー指示: 「ページ23-28」は通常ページ番号を指すので、そのまま解釈して1引いて0-indexにするか、
    # ページ指定引数を確認する。first_page, last_pageは1-indexedで指定する仕様。
    target_pages = [23, 24, 25, 26, 27, 28]
    
    # 高解像度設定 (300dpi以上推奨)
    dpi = 400 

    try:
        images = convert_from_path(
            pdf_path, 
            dpi=dpi, 
            first_page=23, 
            last_page=28,
            poppler_path=POPPLER_PATH
        )

        for i, image in enumerate(images):
            page_num = 23 + i
            output_filename = f"design_page_{page_num}.png"
            output_path = os.path.join(output_dir, output_filename)
            image.save(output_path, "PNG")
            print(f"Saved: {output_path}")
            
        print("Conversion completed successfully.")

    except Exception as e:
        print(f"An error occurred during conversion: {e}")
        # 詳細な環境情報の出力
        import shutil
        if shutil.which("pdftoppm") is None:
             print("Error: 'pdftoppm' (Poppler) not found. Please install poppler-utils.")

if __name__ == "__main__":
    convert_design_drawings()
