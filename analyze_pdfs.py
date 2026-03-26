import pdfplumber
import os

IMPORT_DIR = r"C:\Users\syou\formwork_estimation_system\import_data"
FILES = ["新栄1丁目　意匠図.pdf", "新栄1丁目　構造図.pdf"]
OUTPUT_FILE = "pdf_analysis_result.txt"

def analyze_pdf(filename):
    path = os.path.join(IMPORT_DIR, filename)
    result = f"--- Analysis of {filename} ---\n"
    
    try:
        with pdfplumber.open(path) as pdf:
            result += f"Total Pages: {len(pdf.pages)}\n\n"
            
            # Analyze first 5 pages (usually cover sheet, list of drawings, specifications)
            for i, page in enumerate(pdf.pages[:5]):
                result += f"[Page {i+1}]\n"
                
                # Extract Text
                text = page.extract_text()
                if text:
                    result += "Text Content (First 500 chars):\n"
                    result += text[:500] + "...\n"
                else:
                    result += "No text found (might be scanned image).\n"
                
                # Extract Tables
                tables = page.extract_tables()
                if tables:
                    result += f"Found {len(tables)} tables.\n"
                    # Show first row of first table as sample
                    if len(tables) > 0 and len(tables[0]) > 0:
                        result += f"Sample Table Header: {tables[0][0]}\n"
                
                result += "\n"
                
    except Exception as e:
        result += f"Error analyzing PDF: {str(e)}\n"
        
    return result

with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
    for filename in FILES:
        f.write(analyze_pdf(filename))
        f.write("\n" + "="*50 + "\n\n")

print(f"Analysis complete. Results saved to {OUTPUT_FILE}")
