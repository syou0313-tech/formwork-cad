
import pdfplumber
import os

# Update this path to the actual PDF uploaded by the user if possible, 
# or use the one in the workspace. Since I don't know the exact filename, 
# I will list PDFs first, then try to read the first one found.

def test_extract():
    # Find a PDF file in the project folder
    search_dir = 'uploads/projects/1'
    if not os.path.exists(search_dir):
        print(f"Dir not found: {search_dir}")
        return

    pdf_files = [f for f in os.listdir(search_dir) if f.endswith('.pdf')]
    if not pdf_files:
        print(f"No PDF found in {search_dir}")
        return

    target_pdf = os.path.join(search_dir, pdf_files[0])
    print(f"Testing extraction on: {target_pdf}")

    try:
        with pdfplumber.open(target_pdf) as pdf:
            # Check Page 1
            if len(pdf.pages) > 0:
                p1_text = pdf.pages[0].extract_text()
                print("--- Page 1 Text Preview ---")
                print(p1_text[:500] if p1_text else "[EMPTY TEXT]")
                print("---------------------------")
            
            # Check Page 5
            if len(pdf.pages) >= 5:
                p5_text = pdf.pages[4].extract_text()
                print("--- Page 5 Text Preview ---")
                print(p5_text[:500] if p5_text else "[EMPTY TEXT]")
                print("---------------------------")

    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    test_extract()
