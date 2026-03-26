import os
import re
import ast
import glob
from pathlib import Path

# Paths
BASE_DIR = Path(os.getcwd())
FRONTEND_API_FILE = BASE_DIR / "frontend/src/services/api.ts"
BACKEND_API_DIR = BASE_DIR / "backend/src/api"
BACKEND_MAIN = BASE_DIR / "backend/src/main.py"

def extract_frontend_endpoints():
    endpoints = []
    with open(FRONTEND_API_FILE, "r", encoding="utf-8") as f:
        content = f.read()
        # Regex to find api calls like api.get('/path/to/${id}', ...)
        # Matches: api.method( 'or" path 'or"
        # We need to capture method and path
        pattern = re.compile(r"api\.(get|post|put|delete|patch)\s*\(\s*[`'\"]([^`'\"]+)[`'\"]")
        matches = pattern.findall(content)
        for method, path in matches:
            # Normalize path: replace ${...} with {param} for comparison
            normalized_path = re.sub(r"\$\{[^}]+\}", "{param}", path)
            endpoints.append({
                "method": method.upper(),
                "path": normalized_path.strip(),
                "original_path": path
            })
    return endpoints

def extract_backend_router_prefixes():
    prefixes = {}
    with open(BACKEND_MAIN, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if getattr(node.func, "attr", "") == "include_router":
                    router_name = "unknown"
                    prefix = ""
                    # Identify router arg
                    if node.args:
                        # expect router object, usually imports like auth.router
                        if isinstance(node.args[0], ast.Attribute):
                             router_name = node.args[0].value.id # e.g. auth
                    
                    # Identify prefix kwarg
                    for kw in node.keywords:
                        if kw.arg == "prefix":
                            if isinstance(kw.value, ast.Constant):
                                prefix = kw.value.value
                    
                    if router_name != "unknown":
                        prefixes[router_name] = prefix
    return prefixes

def extract_backend_endpoints(prefixes):
    endpoints = []
    api_files = glob.glob(str(BACKEND_API_DIR / "*.py"))
    
    for file_path in api_files:
        module_name = Path(file_path).stem # e.g. auth
        if module_name == "__init__": continue
        
        prefix = prefixes.get(module_name, "")
        # Fallback: if not found in main.py, maybe it's listed under a different variable or no prefix intended (but we updated main.py to have /api usually)
        # Actually our main.py updates usually ensure prefix, but let's assume empty if not found.
        
        with open(file_path, "r", encoding="utf-8") as f:
            try:
                tree = ast.parse(f.read())
            except:
                print(f"Failed to parse {file_path}")
                continue
                
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    # Check for decorators like @router.get(...)
                    # But ast.walk doesn't give context easily. 
                    # Simpler: regex for decorators in file content might be robust enough for this quick audit
                    pass

    # Regex approach for backend files as AST for decorators is complex
    for file_path in api_files:
        module_name = Path(file_path).stem
        if module_name == "__init__": continue
        prefix = prefixes.get(module_name, "") # Get prefix from main.py mapping

        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
            # Regex: @router.get("/path", ...)
            pattern = re.compile(r"@router\.(get|post|put|delete|patch)\s*\(\s*[\"']([^\"']*)[\"']")
            matches = pattern.findall(content)
            for method, path in matches:
                full_path = f"{prefix}{path}"
                # Normalize: remove double slashes, trailing slashes
                full_path = full_path.replace("//", "/")
                if full_path != "/" and full_path.endswith("/"):
                    full_path = full_path.rstrip("/")
                
                # Normalize params: {project_id} -> {param}
                normalized_path = re.sub(r"\{[^}]+\}", "{param}", full_path)
                
                endpoints.append({
                    "method": method.upper(),
                    "path": normalized_path.strip(),
                    "module": module_name,
                    "original_path": path
                })
    return endpoints

def main():
    print("=== API Integrity Audit ===")
    
    frontend_eps = extract_frontend_endpoints()
    prefixes = extract_backend_router_prefixes()
    backend_eps = extract_backend_endpoints(prefixes)
    
    print(f"Found {len(frontend_eps)} Frontend calls")
    # print(prefixes)
    print(f"Found {len(backend_eps)} Backend definitions")

    fe_set = set((e["method"], e["path"]) for e in frontend_eps)
    be_set = set((e["method"], e["path"]) for e in backend_eps)
    
    print("\n--- Missing in Backend (Frontend calls this, but 404 likely) ---")
    missing_count = 0
    for fe in frontend_eps:
        key = (fe["method"], fe["path"])
        if key not in be_set:
            # Ignore empty path (axios default)
            if fe["path"] == "": continue
            missing_count += 1
            print(f"[MISSING] {fe['method']} {fe['path']} (Original: {fe['original_path']})")
    
    if missing_count == 0:
        print("None! All frontend calls have matching backend definitions.")
    
    print("\n--- Unused in Frontend (Backend has this, but not called) ---")
    unused_count = 0
    for be in backend_eps:
        key = (be["method"], be["path"])
        if key not in fe_set:
            unused_count += 1
            # print(f"[UNUSED] {be['method']} {be['path']} ({be['module']})") 
            # Too noisy, user cares about integrity errors (Missing). Unused is cleanup task.
            pass
            
    print(f"\n{unused_count} unused endpoints found.")

if __name__ == "__main__":
    main()
