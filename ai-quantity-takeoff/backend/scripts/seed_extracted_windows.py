
import json
import os
import re

def main():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    input_path = os.path.join(base_dir, "extracted_schedule.json")
    output_path = os.path.join(base_dir, "shinei_extracted_windows.json")
    
    if not os.path.exists(input_path):
        print("extracted_schedule.json not found.")
        return

    with open(input_path, "r", encoding="utf-8") as f:
        data = json.load(f)
        
    cleaned_data = []
    
    for item in data:
        symbol = item["symbol"]
        dims = item["potential_dims"]
        
        width = 0
        height = 0
        
        # Heuristic: Largest 2 numbers are W and H. Usually W is wider? Not always.
        # Window schedule usually lists W then H.
        # But extracted text might be scrambled.
        # For AW-1 (Window), default height is often < 2500.
        # For SD (Door), height is often 2000-2200.
        
        if len(dims) >= 2:
            # Assume first two are W, H
            d1 = dims[0]
            d2 = dims[1]
            width = d1
            height = d2
            # Swap if it looks like H < W for a Door? No, doors are tall.
            # Windows can be anything.
            
            # Special override based on JSON trace
            if symbol == "AW-1":
                # JSON had 2000, 1800. Likely W=1800 H=2000 or W=2000 H=1800? 
                # Let's keep input order but be aware.
                pass
        elif len(dims) == 1:
            width = dims[0]
            height = 0 # Missing
            
        record = {
            "member_type": "Window" if "AW" in symbol or "WD" in symbol else "Door", # Simple guess
            "member_name": symbol,
            "width": width,
            "height": height,
            "specifications": " ".join(item["raw_row"][:5]) # First few words as spec
        }
        cleaned_data.append(record)
        
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(cleaned_data, f, indent=2, ensure_ascii=False)
        
    print(f"Saved {len(cleaned_data)} extracted members to {output_path}")

if __name__ == "__main__":
    main()
