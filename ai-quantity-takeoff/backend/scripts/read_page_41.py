
import fitz
import sys
import os

def read_page_41():
    base_dir = "/app"
    pdf_path = os.path.join(base_dir, "import_data", "新栄1丁目　意匠図.pdf")
    try:
        doc = fitz.open(pdf_path)
        page = doc[40] # 0-indexed (Page 41)
        text = page.get_text()
        print("--- Page 41 Content ---")
        print(text)
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    read_page_41()
