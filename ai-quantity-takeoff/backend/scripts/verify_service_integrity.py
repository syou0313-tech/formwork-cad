import sys
import os
sys.path.append(os.getcwd())

try:
    from app.services.graph_service import GraphService
    print("✅ GraphService imported successfully")
except Exception as e:
    print(f"❌ Failed to import GraphService: {e}")
    sys.exit(1)
