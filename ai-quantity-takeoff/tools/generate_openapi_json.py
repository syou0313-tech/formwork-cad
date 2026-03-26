import sys
import os
import json
from fastapi.openapi.utils import get_openapi

# Add backend directory to sys.path to import app
current_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.join(current_dir, '..', 'backend')
sys.path.append(backend_dir)

try:
    from app.main import app

    print("Generating OpenAPI schema...")
    openapi_schema = get_openapi(
        title=app.title,
        version=app.version,
        openapi_version=app.openapi_version,
        description=app.description,
        routes=app.routes,
    )
    
    output_path = os.path.join(current_dir, '..', 'docs', 'api', 'openapi.json')
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(openapi_schema, f, indent=2, ensure_ascii=False)
        
    print(f"[OK] OpenAPI schema saved to: {output_path}")

except ImportError as e:
    print(f"[FAIL] ImportError: {e}")
    sys.exit(1)
except Exception as e:
    print(f"[FAIL] Error: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)
