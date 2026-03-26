import pdfplumber
import os
import glob

IMPORT_DIR = r"/app/import_data"
OUTPUT_FILE = r"/app/src/scripts/pdf_analysis_result.txt"

def analyze_pdf(path):
    filename = os.path.basename(path)
    result = f"--- Analysis of {filename} ---\n"
    
    try:
        with pdfplumber.open(path) as pdf:
            result += f"Total Pages: {len(pdf.pages)}\n\n"
            
            # Analyze first 5 pages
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
                    if len(tables) > 0 and len(tables[0]) > 0:
                        result += f"Sample Table Header: {tables[0][0]}\n"
                
                result += "\n"
                
    except Exception as e:
        result += f"Error analyzing PDF: {str(e)}\n"
        
    return result

# Get all PDF files in the directory
pdf_files = glob.glob(os.path.join(IMPORT_DIR, "*.pdf"))

with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
    if not pdf_files:
        f.write(f"No PDF files found in {IMPORT_DIR}\n")
    
    for path in pdf_files:
        f.write(analyze_pdf(path))
        f.write("\n" + "="*50 + "\n\n")

print(f"Analysis complete. Found {len(pdf_files)} files. Results saved to {OUTPUT_FILE}")
