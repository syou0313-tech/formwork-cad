
import os
from pdf2image import convert_from_path

def convert_index_page():
    # PDF paths
    base_dir = "/app" # Docker internal path
    pdf_path = os.path.join(base_dir, "import_data", "新栄1丁目　意匠図.pdf")
    output_dir = os.path.join(base_dir, "ai-quantity-takeoff/backend/data/verification_images")
    os.makedirs(output_dir, exist_ok=True)

    print(f"Converting Page 2 of {pdf_path}...")
    # ページ2（インデックス）のみ変換
    images = convert_from_path(pdf_path, first_page=2, last_page=2, dpi=150)
    
    save_path = os.path.join(output_dir, "design_index_page2.png")
    images[0].save(save_path, "PNG")
    print(f"Saved: {save_path}")

if __name__ == "__main__":
    convert_index_page()
