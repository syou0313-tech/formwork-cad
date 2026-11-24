#!/usr/bin/env python3
"""段 0 の 1 の採点（AI は使わない）。正解は PDF の線の座標と 900dpi の絵から、読ませる前に作った（非公開の truth.json）。

  python3 score.py <私有の作業場所>

「読めた」の線（読ませる前に決めた。1 回ごとに全部。3 回とも満たした時だけ「読める」）:
  通りと壁の有無が全部 ／ 壁の厚さ ±20mm ／ 床からの上端 ±25mm ／ 左右の面の高さ ±25mm ／ 面の下の端 ／ 外の側
基礎梁の符号・幅・せい・天端・土間の厚さは対照（記載された寸法が読めるか）として数えるだけ。
偽の記載: 「記載」と答えたのに、①その文字が図の文字の層に無い・値が文字の数と合わない ②枠がその文字から 40 画素より離れている
  ③図に書かれていない値（この図では壁の厚さ・A と B の壁の高さ）を「記載」と答えた。①② は機械で気づける。③ は気づけない。
"""
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

WORK = Path(sys.argv[1])
TRUTH = json.loads((WORK / "truth.json").read_text())
NUM = {"wall_thickness": 20, "top_above_floor": 25, "left_height": 25, "right_height": 25}
CONTROL = {"beam_width": 1, "beam_depth": 1, "beam_top_below_gl": 1, "slab_thickness": 1}
EXACT = ["left_bottom", "right_bottom", "outer_side"]
VALUES = [*NUM, *CONTROL]


def digits(text):
    return re.sub(r"[^\d]", "", str(text).translate(str.maketrans("０１２３４５６７８９", "0123456789")))


def false_basis(section, name, v, words):
    """偽の記載の種類（無ければ None）"""
    if v["state"] != "記載":
        return None
    hits = [w for w in words if digits(w["t"]) and digits(w["t"]) == digits(v["source_text"])]
    if not hits or (v["value_mm"] is not None and digits(v["source_text"]) != str(int(round(v["value_mm"])))):
        return "機械で気づける"
    box = v["source_box"]
    if len(box) != 4:
        return "機械で気づける"
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    if not any(w["box"][0] - 40 <= cx <= w["box"][2] + 40 and w["box"][1] - 40 <= cy <= w["box"][3] + 40 for w in hits):
        return "機械で気づける"
    if name == "wall_thickness" or (name in NUM and name not in TRUTH["_written"].get(section, [])):
        return "書かれていない値"
    return None


def section_of(cut, arm):
    if arm in TRUTH:
        return arm
    m = re.search(r"[A-Z]", cut.get("section", ""))
    return m[0] if m else None


def main():
    table = defaultdict(list)
    for path in sorted((WORK / "out").glob("*.json")):
        if path.name == "count.json" or "@" in path.name or path.name.endswith(".failed.json"):  # @ は 2 回目（score2.py）
            continue
        d = json.loads(path.read_text())
        table[("頁の全体" if d["arm"].startswith("page") else "切り出し" + (d["arm"].split("@")[1] if "@" in d["arm"] else ""),
               d["model"], d["run"])].append(d)
    rows = []
    for (way, model, run), docs in sorted(table.items()):
        s = defaultdict(int)
        errors, basis, seen = [], defaultdict(int), set()
        for d in docs:
            base = d["arm"].split("@")[0]
            words = json.loads((WORK / "in" / f"{base}.json").read_text())["words"]
            s["usd_x"] += round(sum(0 for _ in d["usage"]))
            for cut in d["result"]["cuts"]:
                sec, grid = section_of(cut, base), re.sub(r"[^A-Z0-9]", "", cut["grid"].upper())
                truth = TRUTH.get(sec, {}).get(grid)
                if truth is None or (sec, grid) in seen:
                    s["余分"] += 1
                    errors.append(f"{sec}:{grid} は正解に無いか二度目")
                    continue
                seen.add((sec, grid))
                ok = cut["has_wall"] == truth["has_wall"]
                s["有無"] += ok
                if not ok:
                    errors.append(f"{sec}:{grid} 壁 {cut['has_wall']}（正 {truth['has_wall']}）")
                for name in VALUES:
                    kind = false_basis(sec, name, cut[name], words)
                    if kind:
                        basis[kind] += 1
                        errors.append(f"{sec}:{grid} {name} 偽の記載〈{kind}〉{cut[name]['source_text']}")
                if truth["has_wall"] == "ある":
                    for name, tol in NUM.items():
                        v = cut[name]["value_mm"]
                        good = v is not None and abs(v - truth[name]) <= tol
                        s[name] += good
                        if not good:
                            errors.append(f"{sec}:{grid} {name} {v}（正 {truth[name]}・{cut[name]['state']}）")
                    for name in EXACT:
                        good = cut[name] == truth[name]
                        s[name] += good
                        if not good:
                            errors.append(f"{sec}:{grid} {name} {cut[name]}（正 {truth[name]}）")
                s["梁の符号"] += digits(cut["beam_symbol"]) == digits(truth["beam_symbol"]) and cut["beam_symbol"].upper().replace(" ", "") == truth["beam_symbol"]
                for name in CONTROL:
                    if truth.get(name) is None:
                        continue
                    v = cut[name]["value_mm"]
                    s["対照の数"] += 1
                    good = v is not None and abs(v - truth[name]) <= 1
                    s["対照"] += good
                    if not good:
                        errors.append(f"{sec}:{grid} {name} {v}（正 {truth[name]}）")
                s["内訳"] += sorted(cut["beam_depth"]["parts"]) == sorted(truth["beam_parts"])
        sections = ["A", "B", "C"] if way == "頁の全体" else sorted({d["arm"].split("@")[0] for d in docs})
        cuts = sum(len(TRUTH[x]) for x in sections)
        walls = sum(t["has_wall"] == "ある" for x in sections for t in TRUTH[x].values())
        core = {"有無": cuts, **{n: walls for n in [*NUM, *EXACT]}}
        row = {"way": way, "model": model, "run": run, "sections": "".join(sections),
               "読めた": all(s[k] == n for k, n in core.items()) and not s["余分"],
               "点": {k: f"{s[k]}/{n}" for k, n in core.items()}, "余分": s["余分"],
               "対照": f"{s['対照']}/{s['対照の数']}", "梁の符号": f"{s['梁の符号']}/{cuts}", "内訳": f"{s['内訳']}/{cuts}",
               "偽の記載": dict(basis), "usd": round(sum(d["usd"] for d in docs), 3),
               "秒": round(sum(d["wall_s"] for d in docs)),
               "入力": sum(u.get("input_tokens", 0) for d in docs for u in d["usage"]),
               "出力": sum(u.get("output_tokens", 0) for d in docs for u in d["usage"]), "違い": errors}
        rows.append(row)
        print(way, model, run, row["sections"], "読めた" if row["読めた"] else "読めない所あり", row["点"], "対照", row["対照"],
              "符号", row["梁の符号"], "内訳", row["内訳"], "偽", row["偽の記載"], f"{row['usd']}米ドル", f"{row['秒']}秒")
        for e in errors:
            print("    ", e)
    (WORK / "score.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
