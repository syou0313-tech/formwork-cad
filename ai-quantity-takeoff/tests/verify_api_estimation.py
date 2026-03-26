import sys
from unittest.mock import MagicMock

# Mock supabase module BEFORE any app imports
mock_supabase = MagicMock()
sys.modules["supabase"] = mock_supabase
sys.modules["app.db.supabase_client"] = MagicMock() 

from fastapi import FastAPI
# Try to import the module to check for syntax errors and Pydantic validation
try:
    from app.api import estimation
    print("✅ Module 'app.api.estimation' imported successfully.")
except ImportError as e:
    print(f"❌ Import Failed: {e}")
    sys.exit(1)
except Exception as e:
    print(f"❌ Syntax or Model Error: {e}")
    sys.exit(1)

if __name__ == "__main__":
    print("Verification (Import-Only) Passed.")
