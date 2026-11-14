"""v18 の合成の試験の形（一覧 1〜13・8 の境界）を手計算の入力の行にし、前の読み（--tjunction off）と v18 の読みで流して、
手で出した期待値と比べる（製品のコードを使わない・2026-11-14 壁打ちの検算と一致）。使い方: python3 handcalc_shapes.py"""
import json, subprocess, sys
import os
HERE = os.path.dirname(os.path.abspath(__file__))
HC = os.path.join(HERE, '..', 'completion-condition-1', 'handcalc_general.py')
import tempfile
T = tempfile.mkdtemp() + '/'
def m(i, t, name, w, d, h, x, y, z):
    return {"id": f"{i:08d}-0000-0000-0000-000000000000", "project_id": "p", "type": t, "name": name, "width": w, "depth": d,
            "height": h, "pos_x": x, "pos_y": y, "pos_z": z, "elevation": 0, "floor_name": "1F", "bottom_face_policy": None,
            "is_deleted": False}
W1 = lambda d=0.2, h=3: m(1, "WAL", "W1", 6, d, h, 0, 0, h / 2)
cases = {
 "1 壁の T 0.6㎡": ([W1(), m(2, "WAL", "W2", 0.2, 4, 3, 0, 2, 1.5)], "ns_first", {"W1": "37.20", "W2": "24.00"}),
 "1' 同じ形 ew_first": ([W1(), m(2, "WAL", "W2", 0.2, 4, 3, 0, 2, 1.5)], "ew_first", {"W1": "37.20", "W2": "24.00"}),
 "2 1.2㎡ ns": ([W1(), m(2, "WAL", "W2", 0.4, 4, 3, 0, 2, 1.5)], "ns_first", {"W1": "36.00", "W2": "24.60"}),
 "2 1.2㎡ ew": ([W1(), m(2, "WAL", "W2", 0.4, 4, 3, 0, 2, 1.5)], "ew_first", {"W1": "36.00", "W2": "24.60"}),
 "3 ちょうど 1.0": ([W1(h=4), m(2, "WAL", "W2", 0.25, 4, 4, 0, 2, 2)], "ns_first", {"W1": "49.60", "W2": "32.20"}),
 "4 厚さ違い": ([W1(d=0.3), m(2, "WAL", "W2", 0.15, 4, 3, 0, 2, 1.5)], "ns_first", {"W1": "37.80", "W2": "23.55"}),
 "5 梁 浅い": ([m(1, "GIR", "G1", 8, 0.4, 0.8, 0, 0, -0.4), m(2, "GIR", "G2", 0.3, 5, 0.6, 0, 2.5, -0.3)], "ns_first",
               {"G1": "16.64", "G2": "7.38"}),
 "6 梁 深い": ([m(1, "GIR", "G1", 8, 0.4, 0.8, 0, 0, -0.4), m(2, "GIR", "G2", 0.3, 5, 1.0, 0, 2.5, -0.5)], "ns_first",
               {"G1": "16.64", "G2": "11.54"}),
 "7 突き抜け 0.1": ([m(1, "GIR", "G1", 8, 0.4, 0.8, 0, 0, -0.4), m(2, "GIR", "G2", 0.3, 5.3, 0.6, 0, 2.35, -0.3)], "ns_first", None),
 "9 基礎梁×小梁": ([m(1, "BEM", "B1", 8, 0.35, 0.7, 0, 0, -0.35), m(2, "FGB", "F1", 0.5, 5, 1.2, 0, 2.5, -0.6)], "ew_first",
                   {"B1": "14.49", "F1": "12.61"}),
 "10 十字": ([W1(), m(2, "WAL", "W2", 0.2, 8, 3, 0, 0, 1.5)], "ns_first", None),
 "11 L": ([m(1, "WAL", "W1", 5, 0.2, 3, 2.5, 0, 1.5), m(2, "WAL", "W2", 0.2, 5, 3, 0, 2.5, 1.5)], "ew_first", {"W1": "30.90", "W2": "30.60"}),
 "12 柱と梁": ([m(1, "COL", "C1", 0.6, 0.6, 3, 0, 0, 1.5), m(2, "GIR", "G1", 4, 0.4, 0.8, 2.3, 0, 2.6)], "ew_first", None),
 "13 梁と床板": ([m(1, "GIR", "G1", 8, 0.4, 0.8, 0, 0, -0.4), m(2, "SLB", "S1", 8, 4, 0.15, 0, 2.0, -0.075)], "ew_first", None),
}
# 試験 8 の境界（2026-11-14 11:3x に置き換え）: 製品は部材の輪郭を 0.5mm の格子にそろえるので、1.9mm と 2.1mm はどちらも
# 2.0mm 出る形になって見分けられない。格子に載る 1.5mm（中）・2.0mm（中・境目ちょうど）・2.5mm（外）で、製品と同じ mm の細かさで測る
exact = {"8 境界 1.5mm": 0.0015, "8 境界 2.0mm": 0.002, "8 境界 2.5mm": 0.0025}
results = {}
def run(rows, order, tj, precision="mm"):
    path = T + 'rows.json'; out = T + 'out.json'
    json.dump(rows, open(path, 'w'))
    subprocess.run(['python3', '-I', HC, path, out, '--order', order, '--tjunction', tj, '--precision', precision], check=True,
                   capture_output=True)
    return {r['name']: r['expected'] for r in json.load(open(out))['members']}
ok = True
for name, (rows, order, expected) in cases.items():
    old = run(rows, order, 'off'); new = run(rows, order, 'on')
    verdict = '' if expected is None else ('一致' if new == expected else f'不一致 期待 {expected}')
    if expected is None:
        verdict = '変わらない' if new == old else '変わった（要確認）'
    ok &= ('不一致' not in verdict and '要確認' not in verdict)
    print(f'{name:14s} 前 {old} → v18 {new}  {verdict}')
for name, out in exact.items():
    g2_lo = -0.2 - out; d = 5 - g2_lo; rows = [m(1, "GIR", "G1", 8, 0.4, 0.8, 0, 0, -0.4), m(2, "GIR", "G2", 0.3, d, 0.6, 0, (g2_lo + 5) / 2, -0.3)]
    old = run(rows, 'ns_first', 'off', 'mm'); new = run(rows, 'ns_first', 'on', 'mm')
    inside = {"G1": "16.64", "G2": "7.38"}
    expected = {"8 境界 1.5mm": inside, "8 境界 2.0mm": inside, "8 境界 2.5mm": old}[name]
    verdict = "一致" if new == expected else f"不一致 期待 {expected}"
    ok &= verdict == "一致"
    print(f'{name:14s} 前 {old} → v18 {new}  {"差し込み" if new != old else "今のまま"}・{verdict}')
print('すべて一致' if ok else '要確認あり')
