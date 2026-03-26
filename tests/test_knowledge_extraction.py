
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
    
    print(f"1. Scanning Project: {project_dir}")
    assets = service.scan_entire_project(project_dir)
    print(f"Scan complete. Found {len(assets)} assets.")
    
    print("\n2. Extracting Knowledge...")
    knowledge = service.extract_project_knowledge(project_dir, assets)
    
    print("\n--- KNOWLEDGE BASE ---")
    print(json.dumps(knowledge, indent=2, ensure_ascii=False))

except Exception as e:
    print(f"FAILED: {e}")
    import traceback
    traceback.print_exc()
