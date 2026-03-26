
import fitz
import os

def main():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pdf_path = os.path.join(base_dir, "design.pdf")
    
    try:
        doc = fitz.open(pdf_path)
        for page_num in range(40, 47): # 40 to 46
            # 0-indexed
            page = doc[page_num - 1]
            text = page.get_text()
            filename = f"page_{page_num}.txt"
            with open(filename, "w", encoding="utf-8") as f:
                f.write(text)
            print(f"Saved {filename}")
            
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    main()
