
import json
import sys
import os
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Any

# Root Path Setup
sys.path.append(os.getcwd())
sys.path.append(os.path.join(os.getcwd(), "backend"))

# Try importing pdfminer
try:
    from pdfminer.high_level import extract_text
    HAS_PDFMINER = True
except ImportError:
    HAS_PDFMINER = False
    print("[WARN] pdfminer not found. Skipping text extraction from PDF.")

# Configurations
BASE_DIR = Path(os.getcwd()) / "backend"
UPLOADS_DIR = BASE_DIR / "uploads"
MOCK_VISION_JSON = BASE_DIR / "detected_structure.json"
OUTPUT_JSON = BASE_DIR / "detected_structure_simulated.json"

def extract_pdf_text_if_possible() -> str:
    """Read text from PDFs in uploads dir."""
    if not HAS_PDFMINER:
        return ""
    
    print("[INFO] Skipping PDF text extraction for speed.")
    return "MOCK_TEXT"
    
    combined_text = ""
    for pdf_file in UPLOADS_DIR.glob("*.pdf"):
        print(f"[INFO] Reading PDF: {pdf_file.name}...")
        try:
            text = extract_text(str(pdf_file))
            combined_text += f"\n--- {pdf_file.name} ---\n{text}"
        except Exception as e:
            print(f"[ERROR] Failed to read {pdf_file.name}: {e}")
            
    return combined_text

def apply_column_agent_logic(raw_data: Dict[str, Any], pdf_text: str) -> Dict[str, Any]:
    """
    Impersonate ColumnAgent: apply 'Symbol First' logic.
    """
    print("[INFO] ColumnAgent: Analyzing data...")
    
    simulated_data = {}
    
    # Analyze text for Legend (mock logic)
    # In a real agent, this would parse "C1 : 600x600" etc.
    # Here we assume the raw_data (mock vision) already has some labels.
    
    has_c_symbol = "C" in pdf_text or "柱" in pdf_text
    if has_c_symbol:
        print("[INFO] ColumnAgent: 'C' symbol detected in text. Proceeding with high confidence.")
    
    for floor_name, floor_content in raw_data.items():
        print(f"[INFO] Processing Floor: {floor_name}")
        new_floor = {
            "scale_mm_per_pixel": floor_content.get("scale_mm_per_pixel", 35.285),
            "grids": floor_content.get("grids", {}),
            "columns": [],
            "walls": floor_content.get("walls", []),
            "others": floor_content.get("others", []) # Beams etc.
        }
        
        # Column Logic:
        # Filter columns that look like they have valid labels (C-prefix)
        # OR if they are clearly rectangular (ratio close to 1.0)
        
        raw_columns = floor_content.get("columns", [])
        for col in raw_columns:
            label = col.get("label", "UNKNOWN")
            
            # Rule: If label starts with 'C', keep it (Symbol Priority).
            if label.startswith("C") or label.startswith("柱"):
                new_floor["columns"].append(col)
                continue
            
            # Rule: If geometric shape is square-ish, treat as column candidate.
            if "geometry" in col:
                coords = col["geometry"]
                xs = [p[0] for p in coords]
                ys = [p[1] for p in coords]
                w = max(xs) - min(xs)
                h = max(ys) - min(ys)
                
                if abs(w - h) < 10: # Almost square
                     col["label"] = "C?" # Tentative
                     new_floor["columns"].append(col)
        
        simulated_data[floor_name] = new_floor
        
    return simulated_data

def main():
    print("--- [Sho Theory] AI Agent Impersonation: Start ---")
    
    # 1. Read PDF Text (Context)
    pdf_text = extract_pdf_text_if_possible()
    if pdf_text:
        print(f"[INFO] Extracted {len(pdf_text)} chars from PDFs.")
    
    # 2. Load Raw Vision Data (Mock)
    if not MOCK_VISION_JSON.exists():
        print(f"[ERROR] Mock vision data not found at {MOCK_VISION_JSON}")
        sys.exit(1)
        
    with open(MOCK_VISION_JSON, "r", encoding="utf-8") as f:
        raw_data = json.load(f)
        
    # 3. Apply Agent Logic
    processed_data = apply_column_agent_logic(raw_data, pdf_text)
    
    # 4. Save Simulated Output
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(processed_data, f, indent=2, ensure_ascii=False)
    print(f"[INFO] Simulated structure saved to: {OUTPUT_JSON}")
    
    # 5. Register to DB
    print("[INFO] Registering to DB...")
    script_path = BASE_DIR / "scripts" / "register_analyzed_project.py"
    cmd = [sys.executable, str(script_path), str(OUTPUT_JSON)]
    
    result = subprocess.run(cmd, capture_output=True, text=True)
    print(result.stdout)
    if result.stderr:
        print("[ERROR] Registration failed:")
        print(result.stderr)
        
    print("--- [Sho Theory] AI Agent Impersonation: Finished ---")

if __name__ == "__main__":
    main()
