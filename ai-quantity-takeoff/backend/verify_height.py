import json

d = json.load(open('formwork_result.json'))
cols = [x for x in d['details'] if x['member_type'] == 'column'][:5]

print("=== Column samples with height_mm ===")
for c in cols:
    print(f"  {c['member_name']}: height={c['height_mm']}mm, floor={c['floor']}, FL={c['floor_level_mm']}mm, formwork={c['net_formwork_sqm']}m2")

# Verification
print("\n=== Verification ===")
if cols:
    c = cols[0]
    w = c['width_mm'] or 0
    d = c['depth_mm'] or 0
    h = c['height_mm'] or 3000
    expected = 2 * (w + d) / 1000 * h / 1000
    print(f"Column: {c['member_name']}")
    print(f"  Dimensions: {w}x{d}mm, Height: {h}mm")
    print(f"  Expected formwork: {expected:.4f} m2")
    print(f"  Actual formwork: {c['net_formwork_sqm']:.4f} m2")
    
    if abs(expected - c['net_formwork_sqm']) < 0.01:
        print("  [OK] height_mm is correctly used!")
    else:
        print("  [WARN] Calculation mismatch")
