
import fitz
import re

PDF_PATH = "uploads/新栄1丁目　構造図.pdf"

def debug_pdf_text():
    doc = fitz.open(PDF_PATH)
    print(f"Pages: {len(doc)}")
    
    # Check Page 9
    try:
        page = doc[9]
        text = page.get_text()
        print("--- Page 9 Text ---")
        print(text)
        
        match = re.search(r"(R|\d+)[階F](?:[床梁]?)伏図", text)
        print(f"Match logic: {match}")
    except Exception as e:
        print(f"Page 9 error: {e}")

if __name__ == "__main__":
    debug_pdf_text()
