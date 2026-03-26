import sys
import os

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

print("attempting imports...")
try:
    from src.db.models import BackgroundTask
    print("Models OK")
    from src.worker import BackgroundWorker
    print("Worker OK")
    from src.api.spatial_calc import router
    print("API OK")
except Exception as e:
    print(f"Import Error: {e}")
