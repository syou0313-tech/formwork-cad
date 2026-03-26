
import fitz
import sys
import os

def read_page_text(pdf_path, page_num):
    print(f"Reading Page {page_num} of {pdf_path}")
    try:
        doc = fitz.open(pdf_path)
        page = doc[page_num - 1] # 0-indexed
        text = page.get_text()
        print("--- extracted text ---")
        print(text)
        print("----------------------")
    except Exception as e:
        print(f"Error: {e}")

def main():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pdf_path = os.path.join(base_dir, "design.pdf")
    
    # Read Page 2 (Drawing List)
    try:
        doc = fitz.open(pdf_path)
        page = doc[2 - 1] # Page 2
        text = page.get_text()
        print(text) # Print to console for quick check
        with open("page_2.txt", "w", encoding="utf-8") as f:
            f.write(text)
        print("Successfully saved page 2 text to page_2.txt")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    main()
