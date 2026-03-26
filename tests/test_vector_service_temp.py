
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.services.vector_service import vector_service

def test_vector_extraction():
    # Path to an existing PDF
    pdf_path = "c:/Users/syou/formwork_estimation_system/uploads/projects/1/c059ea6c-86dd-423d-b0ab-b6f699b8c7b6.pdf"
    
    if not os.path.exists(pdf_path):
        print(f"Skipping test: PDF not found at {pdf_path}")
        # Try finding ANY pdf
        import glob
        pdfs = glob.glob("c:/Users/syou/formwork_estimation_system/uploads/**/*.pdf", recursive=True)
        if pdfs:
            pdf_path = pdfs[0]
            print(f"Using alternative PDF: {pdf_path}")
        else:
            print("No PDF found for testing.")
            return

    print(f"Testing vector extraction on: {pdf_path}")
    
    try:
        results = vector_service.extract_vectors(pdf_path, page_number=1)
        
        print("--- Extraction Results ---")
        print(f"Page Size: {results['page_info']}")
        print(f"Lines detected: {len(results['lines'])}")
        print(f"Rects detected: {len(results['rects'])}")
        print(f"Text objects detected: {len(results['texts'])}")
        
        if len(results['lines']) > 0:
            print(f"Sample Line 0: {results['lines'][0]}")
        
        if len(results['texts']) > 0:
            print(f"Sample Text 0: {results['texts'][0]}")
            
        print("SUCCESS: Vector extraction completed without error.")
        
    except Exception as e:
        print(f"FAILURE: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    test_vector_extraction()
