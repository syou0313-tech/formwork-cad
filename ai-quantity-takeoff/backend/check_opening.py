import json

d = json.load(open('full.json'))
walls = [x for x in d['details'] if x['member_type'] == 'wall']

print("=== 壁の開口控除検証 ===")
print(f"壁件数: {len(walls)}")

total_gross = sum(w['gross_formwork_sqm'] for w in walls)
total_deduction = sum(w['deduction_sqm'] for w in walls)
total_net = sum(w['net_formwork_sqm'] for w in walls)

print(f"粗面積合計: {total_gross:.2f} m2")
print(f"開口控除合計: {total_deduction:.2f} m2")
print(f"純面積合計: {total_net:.2f} m2")

print("\n=== 壁詳細 ===")
for w in walls:
    if w['deduction_sqm'] > 0:
        print(f"  [控除あり] {w['member_name']}: Gross={w['gross_formwork_sqm']:.2f}, Deduction={w['deduction_sqm']:.2f}, Net={w['net_formwork_sqm']:.2f}")

print("\n=== MLIT基準検証 ===")
print("期待値:")
print("  - AW-1 (1800x1200=2.16m2 > 0.5m2): 両面控除 = 2.16 x 2 = 4.32 m2")
print("  - SD-1 (900x2100=1.89m2 > 0.5m2): 両面控除 = 1.89 x 2 = 3.78 m2")
print("  - AW-2 (600x600=0.36m2 < 0.5m2): 控除なし")
print("  - FIX-1 (2400x1500=3.6m2 > 0.5m2): 両面控除 = 3.6 x 2 = 7.2 m2")
