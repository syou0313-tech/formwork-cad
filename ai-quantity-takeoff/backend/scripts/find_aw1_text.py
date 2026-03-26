
import fitz
import sys
import os

def search_text_in_pages(pdf_path, start_page, end_page, keywords):
    print(f"Searching pages {start_page}-{end_page} in {pdf_path} for {keywords}...")
    try:
        doc = fitz.open(pdf_path)
        found = False
        for i in range(start_page - 1, end_page):
            if i >= len(doc): break
            page = doc[i]
            text = page.get_text()
            for kw in keywords:
                if kw in text:
                    print(f"  [FOUND] Page {i+1}: '{kw}'")
                    found = True
        
        if not found:
            print("  No keywords found in range.")
            
    except Exception as e:
        print(f"  Error: {e}")

def main():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pdf_path = os.path.join(base_dir, "design.pdf")
    # Search probable range for Window Schedule
    search_text_in_pages(pdf_path, 20, 60, ["AW1", "AW-1", "SD1", "AD1", "建具符号"])

if __name__ == "__main__":
    main()
