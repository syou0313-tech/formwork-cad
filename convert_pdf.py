
import os
import fitz  # PyMuPDF
import sys

def convert_pdf_to_images(pdf_path, output_dir):
    if not os.path.exists(pdf_path):
        print(f"Error: PDF not found at {pdf_path}")
        return

    doc = fitz.open(pdf_path)
    base_name = os.path.splitext(os.path.basename(pdf_path))[0]
    
    print(f"Converting {base_name} ({len(doc)} pages)...")
    
    generated_files = []
    
    for i, page in enumerate(doc):
        # Render high quality (300 DPI equivalent)
        zoom = 2.0 
        mat = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=mat)
        
        output_filename = f"{base_name}_page_{i+1}.png"
        output_path = os.path.join(output_dir, output_filename)
        
        pix.save(output_path)
        print(f"Saved: {output_path}")
        generated_files.append(output_path)
        
    doc.close()
    return generated_files

if __name__ == "__main__":
    target_dir = r"backend/uploads"
    pdfs = [f for f in os.listdir(target_dir) if f.endswith(".pdf")]
    
    if not pdfs:
        print("No PDFs found inside backend/uploads")
        sys.exit(1)
        
    for pdf in pdfs:
        full_path = os.path.join(target_dir, pdf)
        convert_pdf_to_images(full_path, target_dir)
        
    print("Conversion complete.")
