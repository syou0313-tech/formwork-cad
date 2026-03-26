import re

# Frontend Store
FRONTEND_FILE = r"c:\Users\syou\.gemini\antigravity\scratch\formwork-cad\frontend\src\store\useProjectStore.ts"
# Backend Model
BACKEND_FILE = r"c:\Users\syou\.gemini\antigravity\scratch\formwork-cad\backend\src\api\members.py"

def extract_ts_interface(filepath, interface_name):
    fields = set()
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()
        # Find interface definitions
        match = re.search(f"export interface {interface_name} \{{([^}}]*)\}}", content, re.DOTALL)
        if match:
            block = match.group(1)
            # Parse lines like "name: string;" or "width?: number;"
            for line in block.replace("\n", "").split(";"):
                parts = line.split(":")
                if len(parts) >= 2:
                    key = parts[0].strip().replace("?", "")
                    fields.add(key)
    return fields

def extract_pydantic_model(filepath, model_name):
    fields = set()
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()
        # Find class definition
        # Very rough parsing
        in_model = False
        for line in content.splitlines():
            if f"class {model_name}" in line:
                in_model = True
                continue
            if in_model:
                if line.startswith("class ") and f"class {model_name}" not in line:
                    break # End of model
                if ":" in line and "=" in line: # type: str = ...
                    key = line.split(":")[0].strip()
                    fields.add(key)
                elif ":" in line: # type: str
                    key = line.split(":")[0].strip()
                    fields.add(key)
    return fields

def main():
    fe_fields = extract_ts_interface(FRONTEND_FILE, "Member")
    be_fields = extract_pydantic_model(BACKEND_FILE, "MemberResponse")
    
    # Manually added fields in backend (from inheritance? No, MemberResponse is flat in this audit context)
    # Actually MemberResponse might not have all DB fields.
    
    print(f"Frontend Member Fields: {len(fe_fields)}")
    print(f"Backend MemberResponse Fields: {len(be_fields)}")
    
    missing_in_be = fe_fields - be_fields
    missing_in_fe = be_fields - fe_fields
    
    print("\n[Missing in Backend] (Frontend expects, but API doesn't return explicitly?)")
    # Some might be optional?
    for f in missing_in_be:
        print(f" - {f}")
        
    print("\n[Missing in Frontend] (Backend sends, but Frontend ignores?)")
    for f in missing_in_fe:
        print(f" - {f}")

if __name__ == "__main__":
    main()
