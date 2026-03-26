
import fitz
import sys
import os

def find_schedule_page(pdf_path, keywords):
    print(f"Searching {pdf_path} for schedule keywords: {keywords}")
    try:
        doc = fitz.open(pdf_path)
        for i, page in enumerate(doc):
            text = page.get_text()
            for kw in keywords:
                if kw in text:
                    msg = f"  Page {i+1}: Found schedule keyword '{kw}'\n"
                    context = f"    Context: {text[:200].replace(chr(10), ' ')}...\n"
                    print(msg)
                    print(context)
                    with open("schedule_search_result.txt", "a", encoding="utf-8") as f:
                         f.write(msg)
                         f.write(context)
                    # continue scanning instead of returning
        return None
    except Exception as e:
        print(f"  Error: {e}")
        return None

def main():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pdf_path = os.path.join(base_dir, "design.pdf") # Local path correction
    
    # 意匠図で建具表を探す
    find_schedule_page(pdf_path, ["建具表", "建具リスト", "Window Schedule", "Door Schedule"])

if __name__ == "__main__":
    main()
