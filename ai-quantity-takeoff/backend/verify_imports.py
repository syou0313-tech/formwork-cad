import sys
import os

# Ensure backend root is in python path
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

print(f"Testing import from: {current_dir}")

try:
    # Attempt to import main app
    from app.main import app
    print("[OK] Successfully imported app.main")
    
    # Verify the new router is mounted
    routes = [route.path for route in app.routes]
    
    target_route = "/api/projects/{project_id}/spatial/deductions"
    if target_route in routes:
        print(f"[OK] Found new route: {target_route}")
    else:
        print(f"[FAIL] Route not found: {target_route}")
        
except ImportError as e:
    print(f"[FAIL] ImportError: {e}")
    import traceback
    traceback.print_exc()
except Exception as e:
    print(f"[FAIL] Unexpected Error: {e}")
    import traceback
    traceback.print_exc()
