import sys
import traceback

print("Attempting to import src.api.formwork...")
try:
    import src.api.formwork
    print("SUCCESS: Imported src.api.formwork")
except Exception:
    print("CRITICAL FAILURE: Could not import src.api.formwork")
    traceback.print_exc()
