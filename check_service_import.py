import sys
import traceback

print("Attempting to import src.services.formwork_service...")
try:
    import src.services.formwork_service
    print("SUCCESS: Imported src.services.formwork_service")
except Exception:
    print("CRITICAL FAILURE: Could not import src.services.formwork_service")
    traceback.print_exc()

print("\nAttempting to import src.api.formwork...")
try:
    import src.api.formwork
    print("SUCCESS: Imported src.api.formwork")
except Exception:
    print("CRITICAL FAILURE: Could not import src.api.formwork")
    traceback.print_exc()
