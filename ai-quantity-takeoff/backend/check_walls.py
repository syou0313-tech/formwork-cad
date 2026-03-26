import json

d = json.load(open('full.json'))
walls = [x for x in d['details'] if x['member_type'] == 'wall']

print(f"=== Wall Summary ===")
print(f"Wall count: {len(walls)}")
print(f"Wall gross total: {d['walls']['gross_sqm']} m2")
print(f"Wall net total: {d['walls']['net_sqm']} m2")

print(f"\n=== Sample Walls ===")
for w in walls[:5]:
    print(f"  {w['member_name']}: Length={w['length_mm']}mm, Height={w['height_mm']}mm, Floor={w['floor']}, Formwork={w['net_formwork_sqm']} m2")

print(f"\n=== Full Summary ===")
print(f"Columns: {d['columns']}")
print(f"Beams: {d['beams']}")
print(f"Walls: {d['walls']}")
print(f"Slabs: {d['slabs']}")
print(f"Stairs: {d['stairs']}")
print(f"Total net formwork: {d['net_formwork_sqm']} m2")
