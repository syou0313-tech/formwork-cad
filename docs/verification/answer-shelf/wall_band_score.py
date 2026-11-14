"""伏図の帯の読み（wall_band_check.py の結果）を、通り芯の区間ごとの壁の答えと突き合わせる（答えの棚の道具・製品のコードを使わない・2026-11-14）。

答え（非公開の棚の answers/<案件>/walls-*.json）: {"walls": [{"line": "Y7", "bays": ["X13-X12", ...], "kind": "腰壁", "partial_mm": 4000}, ...]}
通り芯の位置（同じ置き場の grid-*.json）: {"mm_per_pt": 141.2, "x": {"X13": 249.3, ...}, "y": {"Y1": 197.0, ...}}
  x の名前の通りは頁の上で縦の線（帯は v）、y の名前の通りは横の線（帯は h）。

数え方（物差しは引数で変えられる。岐阜の 1 現場だけで決めない）:
  - 壁の帯: 両側の線の太さが --min-stroke 以上（塗りの形 edges="fill" は線の太さを問わない）、幅が壁リストの厚さ（--thickness 180,200）± --window-mm の中。
  - 答えの壁を見つけた: 通りから --reach-mm の中にある壁の帯が、区間の長さ（一部の壁は partial_mm）の 5 割以上を覆う。
  - 答えに無い帯: 壁の帯のうち、答えの壁のどれとも重ならない物（通り芯からの位置を出す。梁・階段・凡例の網掛けなどを人が絵で分ける）。

使い方: python3 -I wall_band_score.py <帯.json> <答え.json> <通り芯.json> [--kinds 腰壁,全高] [--out 結果.json]
"""
import argparse
import json
from pathlib import Path


def _bay_span(grid, bay):
    a, b = bay.split("-")
    axis = "x" if a in grid["x"] else "y"
    lo, hi = sorted((grid[axis][a], grid[axis][b]))
    return lo, hi


def _line_at(grid, line):
    for axis in ("x", "y"):
        if line in grid[axis]:
            return axis, grid[axis][line]
    # 「X4+1490」のような通りからずれた線（ずれの向きは頁で決まらないので両方を見る）
    if "+" in line:
        base, offset = line.split("+", 1)
        axis, at = _line_at(grid, base)
        if axis:
            return axis, (at, float(offset.split(",")[0]) / grid["mm_per_pt"])
    return None, None


def _overlap(lo1, hi1, lo2, hi2):
    return max(0.0, min(hi1, hi2) - max(lo1, lo2))


def score(bands, answer, grid, kinds, thickness_mm, window_mm, min_stroke, reach_mm):
    scale = grid["mm_per_pt"]
    windows = [((t - window_mm) / scale, (t + window_mm) / scale) for t in thickness_mm]
    walls = [b for b in bands if (b.get("edges") == "fill" or min(b["stroke"]) >= min_stroke)
             and any(lo <= b["width_pt"] <= hi for lo, hi in windows)]
    reach = reach_mm / scale
    rows, used = [], set()
    for wall in answer["walls"]:
        axis, at = _line_at(grid, wall["line"])
        if axis is None:
            rows.append(dict(wall, found=None, reason="通り芯の位置が無い"))
            continue
        positions = [at[0] - at[1], at[0] + at[1]] if isinstance(at, tuple) else [at]
        orient = "v" if axis == "x" else "h"
        for bay in wall["bays"]:
            lo, hi = _bay_span(grid, bay)
            need = min(hi - lo, wall["partial_mm"] / scale) if wall.get("partial_mm") else hi - lo
            near = [i for i, b in enumerate(walls) if b["orient"] == orient and any(abs(b["at"] - p) <= reach for p in positions)
                    and _overlap(b["lo"], b["hi"], lo, hi) > 0]
            covered = sum(_overlap(walls[i]["lo"], walls[i]["hi"], lo, hi) for i in near)
            used.update(near)
            rows.append(dict(line=wall["line"], bay=bay, kind=wall["kind"], need_mm=round(need * scale),
                             covered_mm=round(covered * scale), found=covered >= 0.5 * need,
                             bands=[dict(at=walls[i]["at"], width_mm=round(walls[i]["width_pt"] * scale), edges=walls[i].get("edges"),
                                         offset_mm=round(min(abs(walls[i]["at"] - p) for p in positions) * scale))
                                    for i in near]))
    others = []
    for i, b in enumerate(walls):
        if i in used:
            continue
        axis = "y" if b["orient"] == "h" else "x"
        name, at = min(grid[axis].items(), key=lambda item: abs(item[1] - b["at"]))
        cross = "x" if axis == "y" else "y"
        spans = [n for n, v in grid[cross].items() if b["lo"] - 1 <= v <= b["hi"] + 1]
        others.append(dict(orient=b["orient"], at=b["at"], lo=b["lo"], hi=b["hi"], width_mm=round(b["width_pt"] * scale),
                           length_mm=round(b["length_pt"] * scale), hatch=b.get("hatch"), stroke=b["stroke"], edges=b.get("edges"),
                           near_line=name, offset_mm=round((b["at"] - at) * scale), crosses=spans))
    summary = {}
    for kind in kinds:
        chosen = [r for r in rows if r["kind"] == kind and r.get("found") is not None]
        summary[kind] = dict(found=sum(r["found"] for r in chosen), total=len(chosen))
    return dict(wall_bands=len(walls), wall_band_length_mm=round(sum(b["length_pt"] for b in walls) * scale),
                summary=summary, rows=rows, unmatched=others,
                unmatched_length_mm=round(sum(o["length_mm"] for o in others)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bands")
    parser.add_argument("answer")
    parser.add_argument("grid")
    parser.add_argument("--kinds", default="腰壁,全高,垂壁")
    parser.add_argument("--thickness", default="180", help="壁リストの厚さ mm（カンマ区切り）")
    parser.add_argument("--window-mm", type=float, default=35.0)
    parser.add_argument("--min-stroke", default="0.3", help="両側の線の太さの下限 pt、または relative（頁の躯体の線の太さ）")
    parser.add_argument("--reach-mm", type=float, default=1100.0, help="通り芯から帯の芯までの許し（岐阜の腰壁面は柱芯から 730）")
    parser.add_argument("--out")
    args = parser.parse_args()
    loaded = json.loads(Path(args.bands).read_text(encoding="utf-8"))
    bands = loaded["items"]
    answer = json.loads(Path(args.answer).read_text(encoding="utf-8"))
    grid = json.loads(Path(args.grid).read_text(encoding="utf-8"))
    if args.min_stroke == "relative":
        # 頁の躯体の線の太さ（wall_band_check.line_weights）。見分けられない頁は塗りの形だけを証拠にする
        weights = loaded.get("weights") or {}
        min_stroke = weights["wall_stroke"] - 0.05 if weights.get("wall_stroke") else float("inf")
        print("躯体の線の太さ:", weights.get("wall_stroke"), weights.get("reason", ""), weights.get("classes"))
    else:
        min_stroke = float(args.min_stroke)
    result = score(bands, answer, grid, args.kinds.split(","), [float(t) for t in args.thickness.split(",")],
                   args.window_mm, min_stroke, args.reach_mm)
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(dict(wall_bands=result["wall_bands"], wall_band_length_mm=result["wall_band_length_mm"],
                          summary=result["summary"], unmatched=len(result["unmatched"]),
                          unmatched_length_mm=result["unmatched_length_mm"]), ensure_ascii=False))
    for row in result["rows"]:
        print(f"  {row['line']:9s} {row.get('bay', ''):11s} {row['kind']}  {'○' if row.get('found') else '×'}  "
              f"覆う {row.get('covered_mm')}/{row.get('need_mm')}mm  帯 {[(b['width_mm'], b['offset_mm']) for b in row.get('bands', [])]}")


if __name__ == "__main__":
    main()
