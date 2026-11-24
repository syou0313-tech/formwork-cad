#!/usr/bin/env python3
"""段 0 の 1 の 2 回目の採点（AI は使わない）。画素 → mm は規則（切り出しの dpi × 図面の縮尺）で計算する。

  python3 score2.py <私有の作業場所>

線（読ませる前に決めた。1 回目と同じ幅）: 有無 9/9・厚さ ±20mm・床からの上端 ±25mm・左右の面の高さ ±25mm（どれも 5/5）・余分 0。3 回とも満たした時だけ「読める」。
「分からない」と答えた物は、人への質問になるので「黙った見落とし」に数えない（有無は不正解のまま）。
拡大（@observe・@old で名前に - のある物）は、通りの名前を規則（文字の層）で与える前提なので、通りの読みは採点しない。
"""
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

WORK = Path(sys.argv[1])
TRUTH = json.loads((WORK / "truth.json").read_text())
MM_PT = json.loads((WORK / "scale.json").read_text())["mm_per_pt"]


def judge(truth, walls, unknown, errors, tag, s):
    has = truth["has_wall"] == "ある"
    s["壁"] += has
    good = (len(walls) == 1) if has else not walls
    s["有無"] += good
    if len(walls) > (1 if has else 0):
        s["余分"] += len(walls) - (1 if has else 0)
        errors.append(f"{tag} 余分な壁 {len(walls)}")
    if has and not walls:
        s["質問になる" if unknown else "黙った見落とし"] += 1
        errors.append(f"{tag} 壁を挙げていない（{'分からない と答えた' if unknown else '黙った見落とし'}）")
    if has and walls:
        w = walls[0]
        for name, tol in (("wall_thickness", 20), ("top_above_floor", 25), ("left_height", 25), ("right_height", 25)):
            ok = w[name] is not None and abs(w[name] - truth[name]) <= tol
            s[name] += ok
            s["誤差 " + name] = max(s["誤差 " + name], abs(w[name] - truth[name]) if w[name] is not None else 0)
            if not ok:
                errors.append(f"{tag} {name} {w[name]}（正 {truth[name]}）")


def main():
    groups = defaultdict(list)
    for path in sorted((WORK / "out").glob("*@*.json")):
        if not path.name.endswith(".failed.json"):
            d = json.loads(path.read_text())
            name, way = d["arm"].split("@")
            groups[(("拡大" if "-" in name else "図 1 枚") + ("・先に見る問い" if way == "observe" else "・1 回目の問い"), d["model"], d["run"])].append(d)
    rows = []
    for (way, model, run), docs in sorted(groups.items()):
        s, errors, cuts = defaultdict(float), [], 0
        for d in docs:
            name, kind = d["arm"].split("@")
            meta = json.loads((WORK / "in" / f"{name}.json").read_text())
            mm = MM_PT * 72 / meta["dpi"]
            sec = name[0]
            for cut in d["result"]["cuts"]:
                grid = name.split("-")[1] if "-" in name else re.sub(r"[^A-Z0-9]", "", cut["grid"].upper())
                truth = TRUTH[sec].get(grid)
                if truth is None:
                    s["余分"] += 1
                    errors.append(f"{sec}:{grid} 無い通り")
                    continue
                cuts += 1
                if kind == "old":
                    walls = [] if cut["has_wall"] != "ある" else [{k: cut[k]["value_mm"] for k in (
                        "wall_thickness", "top_above_floor", "left_height", "right_height")}]
                    unknown = cut["has_wall"] == "分からない"
                else:
                    walls = [{"wall_thickness": round((x["right"] - x["left"]) * mm), "top_above_floor": round((cut["floor_y"] - x["top"]) * mm),
                              "left_height": round((x["left_bottom_y"] - x["top"]) * mm),
                              "right_height": round((x["right_bottom_y"] - x["top"]) * mm)} for x in cut["shapes"] if x["kind"] == "RC の壁"]
                    unknown = any(x["kind"] == "分からない" for x in cut["shapes"])
                judge(truth, walls, unknown, errors, f"{sec}:{grid}", s)
        n = int(s["壁"])
        row = {"way": way, "model": model, "run": run, "読めた": cuts == 9 and s["有無"] == cuts and not s["余分"] and all(
                   s[k] == n for k in ("wall_thickness", "top_above_floor", "left_height", "right_height")),
               "有無": f"{int(s['有無'])}/{cuts}", "厚さ": f"{int(s['wall_thickness'])}/{n}", "上端": f"{int(s['top_above_floor'])}/{n}",
               "左の面": f"{int(s['left_height'])}/{n}", "右の面": f"{int(s['right_height'])}/{n}", "余分": int(s["余分"]),
               "黙った見落とし": int(s["黙った見落とし"]), "質問になる": int(s["質問になる"]),
               "誤差の最大mm": {k[3:]: int(v) for k, v in s.items() if k.startswith("誤差")},
               "usd": round(sum(d["usd"] for d in docs), 3), "秒": round(sum(d["wall_s"] for d in docs)), "違い": errors}
        rows.append(row)
        print({k: v for k, v in row.items() if k != "違い"})
        for e in errors:
            print("     ", e)
    (WORK / "score2.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
