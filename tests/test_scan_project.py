
import sys
import os
import json

# Add src to path
sys.path.append(os.path.join(os.getcwd(), 'src'))

try:
    from services.hybrid_analysis_service import HybridAnalysisService
    service = HybridAnalysisService()
    
    # Target actual project directory (ID: 1)
    project_dir = os.path.join(os.getcwd(), 'uploads', 'projects', '1')
    
    print(f"Scanning Project Dir: {project_dir}")
    
    results = service.scan_entire_project(project_dir)
    
    print("\n--- SCAN RESULTS ---")
    for res in results:
        print(f"File: {res['file_name']} | P.{res['page_number']} | Category: {res['category']} | Reason: {res.get('reasoning')}")

except Exception as e:
    print(f"FAILED: {e}")
    import traceback
    traceback.print_exc()
