
import fitz
import os
import json
import re

def extract_schedule_from_page(page, page_num):
    print(f"Extracting specific window data from Page {page_num}...")
    
    # words: list of (x0, y0, x1, y1, "word", block_no, line_no, word_no)
    words = page.get_text("words")
    
    # Sort by Y (top to bottom), then X (left to right)
    words.sort(key=lambda w: (round(w[1]), w[0]))
    
    # Cluster by Y to find rows
    rows = []
    current_row = []
    current_y = -1
    
    threshold = 10 # pixel tolerance for calling it the "same row"
    
    for w in words:
        y_center = (w[1] + w[3]) / 2
        
        if current_y == -1:
            current_y = y_center
            current_row.append(w)
        elif abs(y_center - current_y) < threshold:
            current_row.append(w)
        else:
            # Sort individual row by X
            current_row.sort(key=lambda w: w[0])
            rows.append(current_row)
            current_row = [w]
            current_y = y_center
            
    if current_row:
        current_row.sort(key=lambda w: w[0])
        rows.append(current_row)
        
    # Extract Data based on heuristics
    # We look for rows that appear to contain window symbols like AW-1, WD-2, etc.
    # And nearby numbers that look like dimensions.
    
    extracted_items = []
    
    # Specific logic might be needed. For now, let's dump rows that contain symbols.
    symbol_pattern = re.compile(r"^[A-Z]{1,3}-?[0-9]{1,2}$") # e.g., AW-1, SD-1, WD-10
    
    # We need to find the "Symbol" column X-coordinate roughly
    # In many schedules, Symbol is a distinct column.
    
    for row in rows:
        row_text = [w[4] for w in row] 
        full_text = " ".join(row_text)
        
        # Check for symbol
        found_symbol = None
        dims = []
        
        for w in row:
            text = w[4]
            if symbol_pattern.match(text):
                found_symbol = text
            if text.replace(",","").isdigit():
                 val = int(text.replace(",",""))
                 if 100 < val < 5000: # Plausible dimension range
                     dims.append(val)
        
        if found_symbol:
            # If we found a symbol, we assume this row (or nearby relative to it) defines it.
            # But header/row alignment is tricky.
            # Simplified approach: If row has symbol and 2 numbers, assume W x H
            # But often W and H are in separate columns.
            
            item = {
                "page": page_num,
                "symbol": found_symbol,
                "raw_row": row_text,
                "potential_dims": dims
            }
            extracted_items.append(item)
            
    return extracted_items

def main():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pdf_path = os.path.join(base_dir, "design.pdf")
    
    all_data = []
    
    try:
        doc = fitz.open(pdf_path)
        # Pages 41 and 42 (0-indexed: 40, 41)
        for p_idx in [40, 41]: 
            data = extract_schedule_from_page(doc[p_idx], p_idx + 1)
            all_data.extend(data)
            
        print("--- Extracted Candidates ---")
        print(json.dumps(all_data, indent=2, ensure_ascii=False))
        
        with open("extracted_schedule.json", "w", encoding="utf-8") as f:
            json.dump(all_data, f, indent=2, ensure_ascii=False)
            
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    main()
