"""軸組図の RC 壁の網掛けを、通りの区間（通り芯と通り芯の間）と階ごとに数える（答えの棚の道具・製品のコードを使わない・2026-11-14）。

符号の無い壁の読取の「人の答え」を作る時の下書き用。岐阜の軸組図（43〜47 頁）の凡例は「1. ／の網掛けの四角 印は、RC壁を示す」
「4. ×の網掛け 印は、増打ちを示す」。×の四角（対角線 2 本）と白い四角は壁ではない（開口・窓）。
道具は網掛け（細い ／ の短い線）の範囲を出すだけで、壁と決めない。人が頁の絵で区間ごとに確かめてから答えに入れる。

頁の文字（pdftotext -bbox）から、軸組図の題（「Y5通」「軸組図」）・その下の通り芯の名前（X13 など）・階の名前（1FL〜RFL）を取り、
網掛けの線を、階（下の階の線〜上の階の線）と区間（隣り合う通り芯の間）に振り分ける。
縮尺は、区間の寸法の文字（8,400 など）と通り芯の間隔（pt）から出す。

使い方: python3 -I elevation_wall_check.py <図面.pdf> <頁> [<頁> ...] [--story 2FL] [--out 結果.json]
"""
import argparse
import json
import math
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wall_band_check import segments  # noqa: E402  同じ線の取り出し（pdftocairo の SVG）

WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>')
TITLE = re.compile(r"^((?:X|Y)[A-Z]?\d+[a-z]?(?:[+-][\d,]+)?)通$")  # 「X4+1490通」「Y7+4395,8095通」のような通りからずれた線も
GRID = re.compile(r"^(?:X|Y)[A-Z]?\d+[a-z]?$")
FLOOR = re.compile(r"^(B?\d+FL|RFL|PHRFL)$")
DIMENSION = re.compile(r"^\d{1,2},\d{3}$")
FLOOR_ORDER = {"B1FL": -1, "1FL": 1, "2FL": 2, "3FL": 3, "4FL": 4, "5FL": 5, "6FL": 6, "RFL": 90, "PHRFL": 91}


def words(pdf, page):
    with tempfile.TemporaryDirectory() as folder:
        out = folder + "/w.html"
        subprocess.run(["pdftotext", "-f", str(page), "-l", str(page), "-bbox", pdf, out], check=True, timeout=300)
        html = Path(out).read_text(encoding="utf-8")
    return [(float(a), float(b), float(c), float(d), w) for a, b, c, d, w in WORD.findall(html)]


def elevations(found):
    """軸組図ごとに、題の位置・通り芯（名前と x）・階（名前と文字の y）をまとめる"""
    titles = [(w[0], w[1], TITLE.match(w[4]).group(1)) for w in found if TITLE.match(w[4])]
    grids = [((w[0] + w[2]) / 2, w[1], w[4]) for w in found if GRID.match(w[4])]
    floors = [(w[0], w[1], w[4]) for w in found if FLOOR.match(w[4])]
    result = []
    for tx, ty, name in titles:
        # 題の右下 30pt の中の行にある通り芯の名前で、その題が左に一番近い物
        row = [g for g in grids if -10 < g[1] - ty < 30 and g[0] > tx
               and max((t[0] for t in titles if abs(t[1] - g[1]) < 30 and t[0] < g[0]), default=None) == tx]
        if len(row) < 2:
            continue
        row.sort()
        left, right = row[0][0] - 60, row[-1][0] + 60
        # 階の名前: 題より上・前の軸組図の通り芯の行より下・題の x から右 150pt の中
        upper = max((g[1] for g in grids if g[1] < ty - 30 and left - 200 < g[0] < right), default=0)
        levels = [(f[1], f[2]) for f in floors if upper < f[1] < ty and tx - 10 < f[0] < tx + 150]
        levels.sort()
        result.append(dict(name=name, title=(tx, ty), grids=[(n, round(x, 2)) for x, _y, n in row],
                           x_range=(left, right), y_range=(upper, ty), floor_labels=levels))
    return result


def scale_mm_per_pt(found, elevation):
    """区間の寸法の文字（通り芯の間の中央）÷ 通り芯の間隔（pt）の中央値"""
    xs = [x for _n, x in elevation["grids"]]
    ratios = []
    for w in found:
        if not DIMENSION.match(w[4]):
            continue
        cx, cy = (w[0] + w[2]) / 2, w[1]
        if not elevation["y_range"][0] < cy < elevation["y_range"][1] + 10:
            continue
        for a, b in zip(xs, xs[1:]):
            if a < cx < b and abs(cx - (a + b) / 2) < 3:
                ratios.append(int(w[4].replace(",", "")) / (b - a))
    return statistics.median(ratios) if ratios else None


def floor_lines(segs, elevation):
    """階の名前の文字の下 12pt の中で、軸組図の幅の 3 割以上の長さの水平線の y（無ければ文字の y + 8.5）"""
    left, right = elevation["x_range"]
    lines = {}
    for label_y, name in elevation["floor_labels"]:
        best = None
        for x0, y0, x1, y1, _w, _d in segs:
            if abs(y0 - y1) > 0.05 or not 0 < y0 - label_y < 12:
                continue
            if abs(x1 - x0) < 0.3 * (right - left):
                continue
            if best is None or y0 < best:
                best = y0
        lines[name] = round(best if best is not None else label_y + 8.5, 2)
    return lines


def hatch_cells(segs, elevation, lines, scale):
    """網掛け（細い ／ の短い線: 角度 30〜55°・太さ 0.1pt 以下・長さ 25pt 以下）を階と区間に振り分け、範囲と本数を出す"""
    names = sorted(lines, key=lambda n: FLOOR_ORDER.get(n, 50))
    levels = [(n, lines[n]) for n in names]
    grids = elevation["grids"]
    cells = {}
    crosses = {}
    for x0, y0, x1, y1, w, _d in segs:
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy)
        if length < 0.3 or w > 0.1:
            continue
        angle = math.degrees(math.atan2(-dy, dx)) % 180
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        if not elevation["x_range"][0] < mx < elevation["x_range"][1]:
            continue
        story = None
        for (name, y), (_upper, upper_y) in zip(levels, levels[1:]):
            if upper_y - 0.3 <= my <= y + 0.3:
                story = name
        if story is None:
            continue
        bay = None
        for (a, ax), (b, bx) in zip(grids, grids[1:]):
            if ax <= mx <= bx:
                bay = f"{a}-{b}"
        if bay is None:
            continue
        key = (story, bay)
        if 30 <= angle <= 55 and length <= 25:
            cells.setdefault(key, []).append((min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)))
        elif length > 25 and (10 <= angle <= 80 or 100 <= angle <= 170):
            crosses[key] = crosses.get(key, 0) + 1
    out = []
    for (story, bay), hatch in sorted(cells.items()):
        floor_y = lines[story]
        for piece in _pieces(hatch):
            out.append(dict(story=story, bay=bay, hatch_lines=piece["count"],
                            x_from_pt=round(piece["x"][0], 2), x_to_pt=round(piece["x"][1], 2),
                            length_mm=round((piece["x"][1] - piece["x"][0]) * scale) if scale else None,
                            bottom_above_floor_mm=round((floor_y - piece["y"][1]) * scale) if scale else None,
                            top_above_floor_mm=round((floor_y - piece["y"][0]) * scale) if scale else None,
                            long_diagonals=crosses.get((story, bay), 0)))
    for (story, bay), count in sorted(crosses.items()):
        if (story, bay) not in cells:
            out.append(dict(story=story, bay=bay, hatch_lines=0, long_diagonals=count))
    return out


def _pieces(hatch):
    """1 つの区間の網掛けの線を、高さの重なる組（腰壁・垂壁など）に分け、組の中は横に 16pt（約 2.3m）より離れた所で分ける"""
    hatch = sorted(hatch, key=lambda h: h[2])
    bands = []
    for h in hatch:
        if bands and h[2] <= bands[-1]["y"][1] + 0.5:
            bands[-1]["lines"].append(h)
            bands[-1]["y"][1] = max(bands[-1]["y"][1], h[3])
        else:
            bands.append(dict(lines=[h], y=[h[2], h[3]]))
    pieces = []
    for band in bands:
        lines = sorted(band["lines"])
        group = [lines[0]]
        for h in lines[1:]:
            if h[0] - max(g[1] for g in group) > 16:
                pieces.append(group)
                group = []
            group.append(h)
        pieces.append(group)
    return [dict(count=len(g), x=[min(h[0] for h in g), max(h[1] for h in g)],
                 y=[min(h[2] for h in g), max(h[3] for h in g)]) for g in pieces]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf")
    parser.add_argument("pages", type=int, nargs="+")
    parser.add_argument("--story", help="この階だけを出す（例 2FL）")
    parser.add_argument("--out")
    args = parser.parse_args()
    report = []
    for page in args.pages:
        found = words(args.pdf, page)
        segs, _size = segments(args.pdf, page)
        for elevation in elevations(found):
            scale = scale_mm_per_pt(found, elevation)
            lines = floor_lines(segs, elevation)
            cells = hatch_cells(segs, elevation, lines, scale)
            if args.story:
                cells = [c for c in cells if c["story"] == args.story]
            report.append(dict(page=page, elevation=elevation["name"], grids=elevation["grids"],
                               mm_per_pt=round(scale, 2) if scale else None, floor_lines=lines, cells=cells))
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for item in report:
        print(f"== {item['page']} 頁 {item['elevation']}通 縮尺 {item['mm_per_pt']} mm/pt 階 {item['floor_lines']}")
        for cell in item["cells"]:
            print("   ", cell)


if __name__ == "__main__":
    main()
