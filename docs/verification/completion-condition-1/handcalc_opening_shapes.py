"""手計算（handcalc_general.py）の開口の読み（2026-11-19）を、手で出した期待値の小さな形で確かめる。製品のコードを使わない。
使い方: python3 -I handcalc_opening_shapes.py（終了値 0＝全部一致）

基準: 第4編第2章第2節 1(2)4)「開口部の内法の見付面積が 1 か所当たり 0.5㎡ 以下の場合は、開口部による型枠の欠除はないもの
とする」・「見込部分の型枠は計測の対象としない」。第1章第2節の壁「柱、梁、床板等に接する垂直材の内法部分…開口部を除く」。

期待値の出し方（すべて手で）:
  単独の壁 長さ 4・厚さ 0.2・高さ 3: 側面 2×12＝24、端 2×0.6＝1.2 → 25.20
  1 0.5㎡ ちょうど（1.0×0.5）: 差し引かない → 25.20
  2 少し上（1.0×0.51＝0.51）: 両面で 1.02 を引く → 24.18
  3 少し下（1.0×0.49）: 25.20
  4 1 か所 0.4㎡ が 2 か所（合計 0.8 でも 1 か所当たりで見る）: 25.20
  5 全幅の腰壁（下から 1.0 を残し、上 2.0 が開口）: 側面 2×4×1＝8、端 2×0.2×1＝0.4、見込（腰壁の天端）は数えない → 8.40
  6 真ん中の開口（offset_x 1・幅 2・offset_z 1・高さ 1＝2㎡）: 側面 2×(12−2)＝20、端 1.2 → 21.20
  7 南北の壁（長さの向きが y）の隅の開口（offset_x 0・幅 1・offset_z 0・高さ 1）: 側面 2×11＝22、端 0.6−0.2＋0.6＝1.0 → 23.00
  8 柱 2 本＋梁＋腰壁: 柱 0.6 角・高さ 3.8（x＝±2.3）、梁 5.2×0.4×0.8（下端 3.0）、壁 4×0.3×3（柱の面から面）、全幅の開口
    （offset_z 1・高さ 2）。壁 側面 2×4×1＝8（端は柱に接する）→ 8.00。梁 側面 2×4×0.8＝6.4（柱の中は柱）、底面 4×0.4＝1.6、
    腰壁は梁に届かないので底面を引かない → 8.00（開口を読まないと壁の天端 4×0.3＝1.2㎡＞1.0 で引いて 6.80）。
    柱 1 本 4×0.6×3.8＝9.12（梁の接続 0.32・壁の接続 0.3 は 1.0 以下で引かない）
  9 8 の開口を下（offset_z 0・高さ 2.5＝垂壁 0.5 が残る）: 壁 2×4×0.5＝4.00。梁の底面は垂壁が 1.2㎡ 接して引く → 6.80
  10 円形の開口: 手計算の対象外（期待値を出さない）
  11 --opening-min-m2 0（前の読み）で 5 を流すと開口を読まない → 25.20
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HC = os.path.join(HERE, "handcalc_general.py")
T = tempfile.mkdtemp()


def m(i, t, name, w, d, h, x, y, z, openings=None):
    row = {"id": f"{i:08d}-0000-0000-0000-000000000000", "project_id": "p", "type": t, "name": name, "width": w,
           "depth": d, "height": h, "pos_x": x, "pos_y": y, "pos_z": z, "elevation": 0, "floor_name": "1F",
           "bottom_face_policy": None, "is_deleted": False}
    if openings is not None:
        row["openings"] = openings
    return row


def op(ox, oz, w, h, **extra):
    return dict(offset_x=ox, offset_z=oz, width=w, height=h, **extra)


def wall(openings, d=0.2):
    return m(1, "WAL", "W1", 4, d, 3, 0, 0, 1.5, openings)


def frame(openings):
    return [m(2, "COL", "C1", 0.6, 0.6, 3.8, -2.3, 0, 1.9), m(3, "COL", "C2", 0.6, 0.6, 3.8, 2.3, 0, 1.9),
            m(4, "GIR", "G1", 5.2, 0.4, 0.8, 0, 0, 3.4), wall(openings, d=0.3)]


CASES = {
    "1 0.5㎡ ちょうど": ([wall([op(1, 1, 1.0, 0.5)])], {"W1": "25.20"}, []),
    "2 少し上 0.51㎡": ([wall([op(1, 1, 1.0, 0.51)])], {"W1": "24.18"}, []),
    "3 少し下 0.49㎡": ([wall([op(1, 1, 1.0, 0.49)])], {"W1": "25.20"}, []),
    "4 0.4㎡ が 2 か所": ([wall([op(0.5, 1, 0.8, 0.5), op(2.5, 1, 0.8, 0.5)])], {"W1": "25.20"}, []),
    "5 全幅の腰壁": ([wall([op(0, 1, 4, 2)])], {"W1": "8.40"}, []),
    "6 真ん中の開口": ([wall([op(1, 1, 2, 1)])], {"W1": "21.20"}, []),
    "7 南北の壁の隅": ([m(1, "WAL", "W1", 0.2, 4, 3, 0, 0, 1.5, [op(0, 0, 1, 1)])], {"W1": "23.00"}, []),
    "8 柱・梁・腰壁": (frame([op(0, 1, 4, 2)]), {"W1": "8.00", "G1": "8.00", "C1": "9.12", "C2": "9.12"}, []),
    "9 柱・梁・垂壁": (frame([op(0, 0, 4, 2.5)]), {"W1": "4.00", "G1": "6.80", "C1": "9.12", "C2": "9.12"}, []),
    "10 円形": ([wall([op(1, 1, 0, 0, shape="circle", diameter=1.0)])], {"W1": None}, []),
    "11 前の読み": ([wall([op(0, 1, 4, 2)])], {"W1": "25.20"}, ["--opening-min-m2", "0"]),
}


def run(rows, extra):
    path, out = os.path.join(T, "rows.json"), os.path.join(T, "out.json")
    with open(path, "w") as fh:
        json.dump(rows, fh)
    subprocess.run([sys.executable, "-I", HC, path, out, *extra], check=True, capture_output=True)
    with open(out) as fh:
        return {r["name"]: r.get("expected") for r in json.load(fh)["members"]}


def main():
    bad = 0
    for name, (rows, want, extra) in CASES.items():
        got = run(rows, extra)
        diff = {k: (v, got.get(k)) for k, v in want.items() if got.get(k) != v}
        print(("OK  " if not diff else "NG  ") + name + ("" if not diff else f"  期待と実際 {diff}"))
        bad += bool(diff)
    print(f"{len(CASES) - bad}/{len(CASES)} 一致")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
