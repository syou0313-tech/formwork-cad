"""元データ完全分析スクリプト"""
import json
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JSON_PATH = os.path.join(BASE_DIR, "data", "mock_detections", "shinei_verified_complete.json")

with open(JSON_PATH, 'r', encoding='utf-8') as f:
    d = json.load(f)

print("=" * 60)
print("shinei_verified_complete.json COMPLETE STRUCTURE ANALYSIS")
print("=" * 60)
print(f"Top-level keys: {list(d.keys())}")
print()

# Columns
print("--- COLUMNS ---")
cols = d.get('columns', [])
print(f"Types: {len(cols)}")
col_symbols = [c['symbol'] for c in cols]
print(f"Symbols: {col_symbols}")
total_col = sum(len(loc.get('floors', [])) for c in cols for loc in c.get('locations', []))
print(f"Total placements: {total_col}")
print()

# Beams
print("--- BEAMS ---")
beams = d.get('beams', {})
print(f"Categories: {list(beams.keys())}")
for cat, items in beams.items():
    symbols = [b['symbol'] for b in items]
    spans = sum(len(s.get('floors', [])) for b in items for s in b.get('spans', []))
    print(f"  {cat}: {len(items)} types -> {spans} placements")
    print(f"    Symbols: {symbols}")
print()

# Walls
print("--- WALLS ---")
walls = d.get('walls', [])
print(f"Types: {len(walls)}")
wall_symbols = [w['symbol'] for w in walls]
print(f"Symbols: {wall_symbols}")
wall_locs = sum(len(loc.get('floors', [])) for w in walls for loc in w.get('locations', []))
print(f"Total placements: {wall_locs}")
openings_in_walls = []
for w in walls:
    for loc in w.get('locations', []):
        for op in loc.get('openings', []):
            openings_in_walls.append({
                'wall': w['symbol'],
                'type': op.get('type'),
                'symbol': op.get('symbol'),
                'w': op.get('width_mm'),
                'h': op.get('height_mm')
            })
print(f"Openings in walls: {len(openings_in_walls)}")
for op in openings_in_walls:
    print(f"  - {op}")
print()

# Slabs
print("--- SLABS ---")
slabs = d.get('slabs', [])
print(f"Types: {len(slabs)}")
slab_symbols = [s['symbol'] for s in slabs]
print(f"Symbols: {slab_symbols}")
slab_locs = sum(len(loc.get('floors', [])) for s in slabs for loc in s.get('locations', []))
print(f"Total placements: {slab_locs}")
openings_in_slabs = []
for s in slabs:
    for loc in s.get('locations', []):
        for op in loc.get('openings', []):
            openings_in_slabs.append({
                'slab': s['symbol'],
                'type': op.get('type'),
                'desc': op.get('description'),
                'area': op.get('area_sqm'),
                'note': op.get('note', '')
            })
print(f"Openings in slabs: {len(openings_in_slabs)}")
for op in openings_in_slabs:
    print(f"  - {op}")
print()

# Stairs
print("--- STAIRS ---")
stairs = d.get('stairs', [])
print(f"Types: {len(stairs)}")
for st in stairs:
    print(f"  Symbol: {st['symbol']}")
    print(f"  Type: {st.get('stair_type')}")
    print(f"  Description: {st.get('description')}")
    for loc in st.get('locations', []):
        print(f"    Floors: {loc.get('floors')}")
        print(f"    Components: {[c.get('type') for c in loc.get('components', [])]}")
print()

# Summary
print("=" * 60)
print("TOTAL SUMMARY")
print("=" * 60)
print(f"Columns: {len(cols)} types, {total_col} placements")
beam_total = sum(len(s.get('floors', [])) for cat in beams.values() for b in cat for s in b.get('spans', []))
print(f"Beams: {sum(len(items) for items in beams.values())} types, {beam_total} placements")
print(f"Walls: {len(walls)} types, {wall_locs} placements, {len(openings_in_walls)} openings")
print(f"Slabs: {len(slabs)} types, {slab_locs} placements, {len(openings_in_slabs)} openings")
print(f"Stairs: {len(stairs)} types")
print()
print("EXPECTED DB COUNTS:")
print(f"  spatial_columns: {total_col}")
print(f"  spatial_beams: {beam_total}")
print(f"  spatial_walls: {wall_locs}")
print(f"  spatial_slabs: {slab_locs}")
print(f"  spatial_stairs: ?")
print(f"  wall_openings or original_ai_data: {len(openings_in_walls)}")
print(f"  slab_openings or original_ai_data: {len(openings_in_slabs)}")
