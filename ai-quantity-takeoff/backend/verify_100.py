import json

d = json.load(open('result.json'))

print("=== 型枠積算100点検証 ===\n")

print("--- 部材別集計 ---")
for k in ['columns', 'beams', 'walls', 'slabs', 'stairs']:
    s = d['summary'].get(k, {})
    print(f"{k}: count={s.get('count',0)}, gross={s.get('gross_sqm',0):.2f}m2, net={s.get('net_sqm',0):.2f}m2")

print("\n--- 全体 ---")
print(f"粗面積: {d['totals']['gross_sqm']:.2f} m2")
print(f"控除面積: {d['totals']['deduction_sqm']:.2f} m2")
print(f"純面積: {d['totals']['net_sqm']:.2f} m2")

# 控除率
if d['totals']['gross_sqm'] > 0:
    rate = d['totals']['deduction_sqm'] / d['totals']['gross_sqm'] * 100
    print(f"\n控除率: {rate:.1f}%")

print("\n=== 積算の鬼 検証項目 ===")
print("1. 柱: 控除なし (柱自体は控除対象外)")
print("2. 梁: 柱接続控除あり → gross != net")
print("3. 壁: 開口+柱接続控除あり → gross != net")
print("4. スラブ: 柱貫通控除 (0.5㎡以下なら控除なし)")
print("5. 全体: 控除 > 0 であること")

# 検証
beam_ok = d['summary']['beams']['gross_sqm'] != d['summary']['beams']['net_sqm'] or d['summary']['beams']['count'] == 0
wall_ok = d['summary']['walls']['gross_sqm'] != d['summary']['walls']['net_sqm']
total_ok = d['totals']['deduction_sqm'] > 0

print(f"\n[{'○' if beam_ok else '×'}] 梁控除検証")
print(f"[{'○' if wall_ok else '×'}] 壁控除検証")
print(f"[{'○' if total_ok else '×'}] 総控除 > 0 検証")
