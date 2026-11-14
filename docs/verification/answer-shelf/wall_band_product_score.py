"""製品の壁の帯の読み（backend/src/services/wall_bands.py の結果）を、独立の答えと突き合わせる（答えの棚の道具・2026-11-15）。

製品のコードを使わない（製品が書いた結果の JSON だけを読む）。答えは 2 つの形:
- 通り芯の区間の答え（岐阜の軸組図を人が読んだ walls-*-elevations.json）と、人が測った通り芯の位置（grid-pNN.json・頁の pt）
- 部材の長方形の答え（排水処理棟の壁の部材を、通り芯で頁へ写した walls-plan-pages.json）

数え方:
- 答えの壁（区間）を見つけた: 同じ向きで、通りから --reach-mm の中にある製品の帯が、区間の長さの 5 割以上を覆う
  （一部の壁は partial_mm）。部材の長方形の答えは、長方形に重なる帯が長さの 5 割以上を覆う
- 「要確認」の答え（confidence=要確認）は率の分母から外し、別に数える（壁打ちの決め 2026-11-14）
- 立上り（roof_upstands）・伏図だけの壁（plan_only）は本物の RC だが、その階の壁の答えの外。帯が重なれば「本物（答えの外）」
- 答えに重ならない帯は「誤りの候補」。通り芯からの位置と長さを出す（人が絵で梁・鉄骨・図の外・その他に分ける）

- 答えに重ならない帯は、人が絵で分けた置き場（--categories・wall-bands-not-in-answers.json）があれば、その分け方で数える
  （頁・通り・向きが同じで、ずれの差 100mm・長さの差 1 割の中）。分けていない帯は「分けていない」

使い方: python3 -I wall_band_product_score.py <製品の結果.json> <案件の答えの置き場> <頁:答え[:通り芯]>... [--reach-mm 1100]
        [--categories 分け方.json] [--out 結果.json]
  例: ... gifu.json answers/structural-set-2093 38:walls-1f-elevations.json:grid-p38.json 39:walls-2f-elevations.json:grid-p39.json
"""
import argparse
import json
import unicodedata
from pathlib import Path


def _overlap(lo1, hi1, lo2, hi2):
    return max(0.0, min(hi1, hi2) - max(lo1, lo2))


def bands_in_pt(result):
    """製品の帯（頁に対する割合の箱）を pt の帯 {orient, at, lo, hi, a, b, width_pt, ...} にする"""
    width, height = result["size_pt"]
    out = []
    for band in result.get("bands") or []:
        x0, y0, x1, y1 = band["box"]
        x0, x1, y0, y1 = x0 * width, x1 * width, y0 * height, y1 * height
        if band["orient"] == "h":
            item = dict(lo=x0, hi=x1, a=y0, b=y1)
        else:
            item = dict(lo=y0, hi=y1, a=x0, b=x1)
        item.update(orient=band["orient"], at=(item["a"] + item["b"]) / 2, width_pt=item["b"] - item["a"],
                    length_mm=band["length_mm"], width_mm=band["width_mm"], kind=band["kind"], place=band.get("place"),
                    line=band["line"], offset_mm=band["offset_mm"], hatch=band.get("hatch"))
        out.append(item)
    return out


def _line_at(grid, line):
    for axis in ("x", "y"):
        if line in grid[axis]:
            return axis, [grid[axis][line]]
    if "+" in line:      # 「XA4+1490」通りからずれた線（ずれの向きは頁で決まらないので両方を見る）
        base, offset = line.split("+", 1)
        axis, at = _line_at(grid, base)
        if axis:
            shift = float(offset.split(",")[0]) / grid["mm_per_pt"]
            return axis, [at[0] - shift, at[0] + shift]
    return None, None


def _bay_span(grid, bay):
    a, b = bay.split("-")
    axis = "x" if a in grid["x"] else "y"
    return sorted((grid[axis][a], grid[axis][b]))


def score_grid(bands, answer, grid, reach_mm):
    """通り芯の区間の答え。戻り値: 行（区間ごと）と、使った帯の番号"""
    scale = grid["mm_per_pt"]
    reach = reach_mm / scale
    rows, used = [], set()

    def match(entry, group):
        axis, positions = _line_at(grid, entry["line"])
        if axis is None:
            rows.append(dict(group=group, line=entry["line"], kind=entry.get("kind"), found=None, reason="通り芯の位置が無い"))
            return
        orient = "v" if axis == "x" else "h"
        for bay in entry["bays"]:
            if bay.split("-")[0] not in grid["x"] and bay.split("-")[0] not in grid["y"]:
                rows.append(dict(group=group, line=entry["line"], bay=bay, kind=entry.get("kind"), found=None,
                                 reason="区間の通り芯の位置が無い"))
                continue
            lo, hi = _bay_span(grid, bay)
            need = min(hi - lo, entry["partial_mm"] / scale) if entry.get("partial_mm") else hi - lo
            near = [i for i, b in enumerate(bands) if b["orient"] == orient
                    and any(abs(b["at"] - p) <= reach for p in positions) and _overlap(b["lo"], b["hi"], lo, hi) > 0]
            covered = sum(_overlap(bands[i]["lo"], bands[i]["hi"], lo, hi) for i in near)
            used.update(near)
            rows.append(dict(group=group, line=entry["line"], bay=bay, kind=entry.get("kind"),
                             uncertain=entry.get("confidence") == "要確認", need_mm=round(need * scale),
                             covered_mm=round(covered * scale), found=covered >= 0.5 * need,
                             places=sorted({bands[i]["place"] for i in near if bands[i]["place"]}),
                             widths_mm=sorted({bands[i]["width_mm"] for i in near})))

    for wall in answer.get("walls") or []:
        match(wall, "wall")
    for upstand in answer.get("roof_upstands") or []:
        match(upstand, "upstand")
    for extra in answer.get("plan_only") or []:
        # 伏図だけの壁: 通りの近く・区間の中・長さ length_mm。通りから「折れる」壁もあるので向きは問わない
        line = extra.get("near_line")
        axis, positions = _line_at(grid, line) if line else (None, None)
        if axis is None:
            continue
        lo, hi = _bay_span(grid, extra["between"])
        near = []
        for i, b in enumerate(bands):
            if abs(b["length_mm"] - extra["length_mm"]) > 0.5 * extra["length_mm"]:
                continue
            same = (b["orient"] == "v") == (axis == "x")
            # 同じ向き: 通りの近くで区間に重なる。直交: 帯の位置が区間の中で、帯の範囲が通りの近くに掛かる
            if same and any(abs(b["at"] - p) <= reach * 4 for p in positions) and _overlap(b["lo"], b["hi"], lo, hi) > 0:
                near.append(i)
            elif not same and lo <= b["at"] <= hi and any(b["lo"] - reach * 4 <= p <= b["hi"] + reach * 4 for p in positions):
                near.append(i)
        used.update(near)
        rows.append(dict(group="plan_only", line=line, bay=extra["between"], kind=extra.get("kind"), found=bool(near)))
    return rows, used


def score_rects(bands, answer, page):
    """部材の長方形の答え（頁の pt・{name, x0, y0, x1, y1}）"""
    rows, used = [], set()
    for wall in answer["pages"][str(page)]["walls"]:
        x0, y0, x1, y1 = wall["x0"], wall["y0"], wall["x1"], wall["y1"]
        horizontal = (x1 - x0) >= (y1 - y0)
        length = (x1 - x0) if horizontal else (y1 - y0)
        pad = answer.get("pad_pt", 3.0)
        near = []
        for i, b in enumerate(bands):
            if (b["orient"] == "h") != horizontal:
                continue
            if horizontal and b["a"] < y1 + pad and b["b"] > y0 - pad and _overlap(b["lo"], b["hi"], x0, x1) > 0:
                near.append(i)
            if not horizontal and b["a"] < x1 + pad and b["b"] > x0 - pad and _overlap(b["lo"], b["hi"], y0, y1) > 0:
                near.append(i)
        covered = sum(_overlap(bands[i]["lo"], bands[i]["hi"], *((x0, x1) if horizontal else (y0, y1))) for i in near)
        used.update(near)
        rows.append(dict(group="wall", line=wall["name"], kind=wall.get("kind", "壁"), need_mm=round(length * answer["mm_per_pt"]),
                         covered_mm=round(covered * answer["mm_per_pt"]), found=covered >= 0.5 * length,
                         places=sorted({bands[i]["place"] for i in near if bands[i]["place"]}),
                         widths_mm=sorted({bands[i]["width_mm"] for i in near})))
    return rows, used


def summarize(rows, bands, used):
    kinds = {}
    for row in rows:
        if row["group"] != "wall" or row.get("found") is None:
            continue
        key = row["kind"] + ("（要確認）" if row.get("uncertain") else "")
        entry = kinds.setdefault(key, {"found": 0, "total": 0})
        entry["total"] += 1
        entry["found"] += bool(row["found"])
    real_outside = [r for r in rows if r["group"] in ("upstand", "plan_only")]
    unmatched = [dict(line=b["line"], offset_mm=b["offset_mm"], orient=b["orient"], length_mm=b["length_mm"],
                      width_mm=b["width_mm"], kind=b["kind"], place=b["place"], hatch=b["hatch"])
                 for i, b in enumerate(bands) if i not in used]
    return dict(kinds=kinds, real_outside_found=sum(bool(r.get("found")) for r in real_outside),
                real_outside_total=len(real_outside), bands=len(bands),
                band_length_mm=round(sum(b["length_mm"] for b in bands)),
                unmatched=len(unmatched), unmatched_length_mm=round(sum(u["length_mm"] for u in unmatched)),
                unmatched_items=sorted(unmatched, key=lambda u: -u["length_mm"]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("result")
    parser.add_argument("answers")
    parser.add_argument("pages", nargs="+", help="頁:答えのファイル[:通り芯のファイル]")
    parser.add_argument("--reach-mm", type=float, default=1100.0, help="通り芯から帯の芯までの許し（岐阜の腰壁面は柱芯から 730）")
    parser.add_argument("--categories", help="答えに重ならない帯を人が分けた置き場（wall-bands-not-in-answers.json）")
    parser.add_argument("--out")
    args = parser.parse_args()
    results = json.loads(Path(args.result).read_text(encoding="utf-8"))["pages"]
    known = json.loads(Path(args.categories).read_text(encoding="utf-8"))["items"] if args.categories else []

    def same_line(a, b):
        # 通り芯の名前は大文字・半角にそろえて比べる（取込の通り芯は「YA2A」、頁の文字は「YA2a」と書くことがある）
        return unicodedata.normalize("NFKC", str(a)).upper() == unicodedata.normalize("NFKC", str(b)).upper()

    def category_of(page, item):
        for entry in known:
            if (str(entry["page"]) == str(page) and same_line(entry["line"], item["line"]) and entry["orient"] == item["orient"]
                    and abs(entry["offset_mm"] - item["offset_mm"]) <= 100
                    and abs(entry["length_mm"] - item["length_mm"]) <= 0.1 * max(entry["length_mm"], 1)):
                return entry["category"]
        return "分けていない"
    folder = Path(args.answers)
    report = {}
    for spec in args.pages:
        parts = spec.split(":")
        page, answer_name = parts[0], parts[1]
        result = results[page]
        answer = json.loads((folder / answer_name).read_text(encoding="utf-8"))
        if result.get("status") != "ok":
            report[page] = dict(status=result.get("status"), reason=result.get("reason"))
            print(page, result.get("status"), result.get("reason"))
            continue
        bands = bands_in_pt(result)
        if len(parts) > 2:
            grid = json.loads((folder / parts[2]).read_text(encoding="utf-8"))
            rows, used = score_grid(bands, answer, grid, args.reach_mm)
        else:
            rows, used = score_rects(bands, answer, page)
        summary = summarize(rows, bands, used)
        summary["excluded"] = {k: [v["count"], v["length_mm"]] for k, v in (result.get("excluded") or {}).items()}
        summary["seconds"] = result.get("seconds")
        summary["measures"] = {k: result["measures"].get(k) for k in ("scale", "wall_face", "default_wall")}
        summary["missed"] = [r for r in rows if r["group"] == "wall" and r.get("found") is False]
        categories = {}
        for item in summary["unmatched_items"]:
            item["category"] = category_of(page, item)
            entry = categories.setdefault(item["category"], [0, 0])
            entry[0] += 1
            entry[1] += item["length_mm"]
        summary["unmatched_categories"] = categories
        report[page] = summary
        print(f"== 頁 {page}: 帯 {summary['bands']} 本 {summary['band_length_mm'] / 1000:.1f}m・"
              f"種類ごと {summary['kinds']}・本物（答えの外）{summary['real_outside_found']}/{summary['real_outside_total']}・"
              f"答えに重ならない帯 {summary['unmatched']} 本 {summary['unmatched_length_mm'] / 1000:.1f}m・"
              f"外した {summary['excluded']}・{summary['seconds']} 秒")
        for name, (count, length) in sorted(categories.items(), key=lambda kv: -kv[1][1]):
            print(f"   答えの外の帯の分け方: {name} {count} 本 {length / 1000:.1f}m")
        for row in summary["missed"]:
            print(f"   見つからない: {row['line']} {row.get('bay', '')} {row['kind']} 覆う {row['covered_mm']}/{row['need_mm']}mm")
        for item in [i for i in summary["unmatched_items"] if i["category"] == "分けていない"][:15]:
            print(f"   分けていない帯: {item['line']} {item['offset_mm']:+}mm {item['orient']} 長さ {item['length_mm']} "
                  f"幅 {item['width_mm']} {item['kind']} {item['place']} 網掛け {item['hatch']}")
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
