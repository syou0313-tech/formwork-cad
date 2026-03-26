import sys
import os

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

try:
    from src.api.spatial_calc import router
    print("spatial_calc import OK")
except Exception as e:
    import traceback
    traceback.print_exc()
    print(f"Error: {e}")
