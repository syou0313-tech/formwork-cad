
import fitz
import json
import sys
import re

# Page 9 is the target based on previous analysis
TARGET_PAGE = 9
# Image size assumption (A1 300dpi approx) - will scale normalized coords
SCALE_X = 1.0 
SCALE_Y = 1.0

def analyze_vector_data(pdf_path):
    doc = fitz.open(pdf_path)
    page = doc[TARGET_PAGE - 1] # 0-indexed
    
    # Get page dimensions
    rect = page.rect
    width, height = rect.width, rect.height
    print(f"Page Size: {width}x{height}")

    words = page.get_text("words") # (x0, y0, x1, y1, "word", block_no, line_no, word_no)
    
    structure_data = {
        "grids": [],
        "members": []
    }

    print(f"Extracted {len(words)} text elements.")

    # --- 1. GridAgent Simulation ---
    # Look for X1..X10, Y1..Y10 inside circles (text only)
    # Heuristic: X axes vary in X, constant Y. Y axes vary in Y, constant X.
    regex_grid_x = re.compile(r"^[X]?\d+$")
    regex_grid_y = re.compile(r"^[Y]?\d+$")
    
    grids = []
    
    for w in words:
        text = w[4]
        x, y = w[0], w[1]
        
        # Simple heuristic for grids: often standalone numbers or X/Y prefixed
        if regex_grid_x.match(text) or regex_grid_y.match(text):
            grids.append({
                "label": text,
                "x": x,
                "y": y
            })
    
    # Filter grids (logic simplified for mock)
    structure_data["grids"] = grids
    print(f"Found {len(grids)} potential grids.")

    # --- 2. ColumnAgent Simulation ---
    # Look for C1, C2, C3...
    regex_col = re.compile(r"^C\d+$|FC\d+")
    
    columns = []
    for w in words:
        text = w[4]
        if regex_col.match(text):
            # Column position is roughly the text position
            columns.append({
                "type": "column",
                "label": text,
                "p1": [w[0], w[1]], # Top-Left
                "p2": [w[2], w[3]]  # Bottom-Right (Mock size)
            })
    
    print(f"Found {len(columns)} columns.")
    structure_data["members"].extend(columns)

    # --- 3. GirderAgent Simulation ---
    # Look for G1, G2...
    regex_gir = re.compile(r"^G\d+|FG\d+")
    
    girders = []
    for w in words:
        text = w[4]
        if regex_gir.match(text):
             girders.append({
                "type": "girder",
                "label": text,
                "p1": [w[0], w[1]],
                "p2": [w[2], w[3]]
            })
            
    print(f"Found {len(girders)} girders.")
    structure_data["members"].extend(girders)

    # --- 4. BeamAgent Simulation ---
    regex_beam = re.compile(r"^B\d+|FB\d+")
    beams = []
    for w in words:
        text = w[4]
        if regex_beam.match(text):
             beams.append({
                "type": "beam",
                "label": text,
                "p1": [w[0], w[1]],
                "p2": [w[2], w[3]]
            })
    print(f"Found {len(beams)} beams.")
    structure_data["members"].extend(beams)

    # Save to JSON
    output_path = "detected_structure_mock.json"
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(structure_data, f, indent=2, ensure_ascii=False)
    
    print(f"Saved parsed data to {output_path}")

if __name__ == "__main__":
    analyze_vector_data(r"backend/uploads/新栄1丁目　構造図.pdf")
