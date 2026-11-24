#!/usr/bin/env python3
"""段 0 の 1 の 2 回目の後の調べ（線を決めた後に足した。合否には使わない・AI は使わない）。

拡大・先に見る問いの答えのうち「RC の壁」「分からない」の形について、①正解の壁の形と合うか（正解の幅の許し） ②答えた左右の縦線と上の横線が、
絵の黒い線として実在し、下の端が合うか（規則だけで誤りに気づけるか）を数える。  python3 check_lines.py <私有の作業場所>
"""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

from PIL import Image

WORK = Path(sys.argv[1])
TRUTH = json.loads((WORK / "truth.json").read_text())
MM_PT = json.loads((WORK / "scale.json").read_text())["mm_per_pt"]
NEAR, GAP = 6, 12  # 画素（4000dpi で約 10mm・19mm）


def line_end(pixels, size, x, top):
    """絵の中で、x の近くを top から下へ続く黒い縦線の下の端（GAP を超えて途切れたら終わり）。top から始まらなければ None"""
    last, y = None, max(0, top - NEAR)
    while y < size[1]:
        dark = any(pixels[c, y] < 128 for c in range(max(0, x - NEAR), min(size[0], x + NEAR + 1)))
        if dark:
            last = y
        elif (last is None and y > top + NEAR) or (last is not None and y - last > GAP):
            return last
        y += 1
    return last


def main():
    total = defaultdict(Counter)
    for path in sorted((WORK / "out").glob("*-*@observe*.json")):
        if path.name.endswith(".failed.json"):
            continue
        d = json.loads(path.read_text())
        name = d["arm"].split("@")[0]
        meta = json.loads((WORK / "in" / f"{name}.json").read_text())
        mm, image = MM_PT * 72 / meta["dpi"], Image.open(WORK / "in" / f"{name}.png")
        pixels = image.load()
        truth, count = TRUTH[name[0]][name.split("-")[1]], total[d["model"]]
        for cut in d["result"]["cuts"]:
            for x in cut["shapes"]:
                if x["kind"] not in ("RC の壁", "分からない"):
                    count[f"{x['kind']}でない物（{x['kind']}）"] += 1
                    continue
                fits = truth["has_wall"] == "ある" and all(abs(v - truth[k]) <= t for v, k, t in (
                    ((x["right"] - x["left"]) * mm, "wall_thickness", 20), ((cut["floor_y"] - x["top"]) * mm, "top_above_floor", 25),
                    ((x["left_bottom_y"] - x["top"]) * mm, "left_height", 25), ((x["right_bottom_y"] - x["top"]) * mm, "right_height", 25)))
                ends = [line_end(pixels, image.size, x["left"], x["top"]), line_end(pixels, image.size, x["right"], x["top"])]
                backed = all(e is not None and abs(e - y) * mm <= 25 for e, y in zip(ends, (x["left_bottom_y"], x["right_bottom_y"])))
                where = "壁のある通り" if truth["has_wall"] == "ある" else "壁のない通り"
                count[f"{where}・{x['kind']}・形{'が正解' if fits else 'が違う'}・線の裏付け{'あり' if backed else 'なし'}"] += 1
                if not fits or not backed:
                    print(path.name, x["kind"], "形", fits, "裏付け", backed, "端", ends, (x["left"], x["right"], x["top"], x["left_bottom_y"], x["right_bottom_y"]), x["seen"][:80])
    for model, count in total.items():
        print(model)
        for k, v in sorted(count.items()):
            print("   ", v, k)
    (WORK / "lines.json").write_text(json.dumps(total, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
