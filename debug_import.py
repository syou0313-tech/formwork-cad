
import sys
import os

# Add project root to sys.path
sys.path.append(os.getcwd())

try:
    print("Attempting to import src.api.formwork...")
    from src.api import formwork
    print("Successfully imported src.api.formwork")
except Exception as e:
    print(f"Failed to import src.api.formwork: {e}")
    import traceback
    traceback.print_exc()
