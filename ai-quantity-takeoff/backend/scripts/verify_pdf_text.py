
import fitz # PyMuPDF
import sys
import os

def extract_text_from_pdf(pdf_path, keywords):
    print(f"Analyzing {pdf_path} for keywords: {keywords}")
    try:
        doc = fitz.open(pdf_path)
        found_pages = []
        for i, page in enumerate(doc):
            text = page.get_text()
            found_in_page = []
            for kw in keywords:
                if kw in text:
                    found_in_page.append(kw)
            
            if found_in_page:
                print(f"  Page {i+1}: Found {found_in_page}")
                found_pages.append(i+1)
        
        if not found_pages:
            print("  No keywords found. (PDF might be raster image only)")
            return False
        return True
    except Exception as e:
        print(f"  Error reading PDF: {e}")
        return False

def verify_design_drawings():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # Docker path vs Local path handling
    pdf_path = os.path.join("/app/import_data", "新栄1丁目　意匠図.pdf")
    if not os.path.exists(pdf_path):
        pdf_path = os.path.join(base_dir, "../../import_data", "新栄1丁目　意匠図.pdf")
    
    if not os.path.exists(pdf_path):
        print(f"PDF not found: {pdf_path}")
        return

    # Keywords to verify
    keywords = ["AW1", "AW2", "EV", "階段", "S1", "C1"]
    extract_text_from_pdf(pdf_path, keywords)

if __name__ == "__main__":
    verify_design_drawings()
