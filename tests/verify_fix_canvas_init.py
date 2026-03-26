
import os

target_file = r"c:\Users\syou\formwork_estimation_system\frontend\src\modules\Canvas\CanvasController.js"

with open(target_file, 'r', encoding='utf-8') as f:
    lines = f.readlines()

in_init = False
error_found = False

for i, line in enumerate(lines):
    clean_line = line.strip()
    
    if "init() {" in line:
        in_init = True
        print(f"Checking init() at line {i+1}...")
        continue
    
    if in_init:
        if "}" in line and line.startswith("    }"): # rough end of method check
            in_init = False
            break
        
        # Check for the offending call
        if "this.setupSnapping();" in clean_line:
            # It must be commented out
            if not clean_line.startswith("//") and not clean_line.startswith("/*"):
                print(f"[FAIL] Found active call to setupSnapping at line {i+1}: {clean_line}")
                error_found = True
            else:
                print(f"[OK] Line {i+1} is commented out: {clean_line}")

if error_found:
    print(">>> Verification FAILED: setupSnapping is still active.")
    exit(1)
else:
    print(">>> Verification PASSED: No active execution of setupSnapping detected in init().")
    exit(0)
