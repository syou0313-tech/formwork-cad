"""壁の帯の読みの試し（答えの棚の道具・製品のコードを使わない・2026-11-14・符号の無い壁の最初の一歩）。

伏図の PDF の線（pdftocairo の SVG）から、軸に平行な 2 本の平行な線の「帯」を拾い、帯ごとに
幅（pt）・長さ（pt）・両側の線の種類（実線／破線）・線の太さ・帯の中の斜線（網掛け）の数を出す。
壁か梁か鉄骨かは決めない（その見分けの物差しを、2 つ以上の現場で確かめてから決めるための材料）。

使い方: python3 -I wall_band_check.py <図面.pdf> <頁> [--min-pt 0.6] [--max-pt 6] [--min-len 8] [--out 帯.json]
"""
import argparse
import json
import math
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from collections import defaultdict

NUM = r"-?\d+(?:\.\d+)?(?:e-?\d+)?"


def _matrix(text):
    match = re.match(r"matrix\(([^)]*)\)", text or "")
    return tuple(float(v) for v in re.split(r"[ ,]+", match.group(1).strip())) if match else (1, 0, 0, 1, 0, 0)


def _mul(m1, m2):
    a, b, c, d, e, f = m1
    A, B, C, D, E, F = m2
    return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D, a * E + c * F + e, b * E + d * F + f)


def _apply(m, x, y):
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def segments(pdf, page):
    """線分 [(x0, y0, x1, y1, 太さ, 破線か)]（pt）と頁の大きさ。曲線は端点だけを結ばない（直線だけ）"""
    with tempfile.TemporaryDirectory() as folder:
        out = folder + "/p.svg"
        subprocess.run(["pdftocairo", "-svg", "-f", str(page), "-l", str(page), pdf, out], check=True, timeout=600)
        root = ET.parse(out).getroot()
    view = [float(v) for v in root.attrib.get("viewBox", "0 0 0 0").split()]
    found = []

    def walk(node, m, dash):
        if "transform" in node.attrib:
            m = _mul(m, _matrix(node.attrib["transform"]))
        dash = node.attrib.get("stroke-dasharray", dash)
        if node.tag.rsplit("}", 1)[-1] == "path" and node.attrib.get("stroke", "none") != "none":
            width = float(node.attrib.get("stroke-width") or 1.0) * math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
            dashed = bool(dash) and dash != "none"
            tokens = re.findall(r"[MLCZ]|" + NUM, node.attrib.get("d", ""))
            i, cur, start = 0, None, None
            while i < len(tokens):
                t = tokens[i]
                if t == "M":
                    cur = start = _apply(m, float(tokens[i + 1]), float(tokens[i + 2]))
                    i += 3
                elif t == "L":
                    nxt = _apply(m, float(tokens[i + 1]), float(tokens[i + 2]))
                    if cur is not None:
                        found.append((*cur, *nxt, width, dashed))
                    cur = nxt
                    i += 3
                elif t == "C":
                    cur = _apply(m, float(tokens[i + 5]), float(tokens[i + 6]))
                    i += 7
                elif t == "Z":
                    if cur and start and cur != start:
                        found.append((*cur, *start, width, dashed))
                    cur = start
                    i += 1
                else:
                    i += 1
        for child in node:
            walk(child, m, dash)

    walk(root, (1, 0, 0, 1, 0, 0), None)
    return found, (view[2], view[3])


def _lines(segs, horizontal):
    """軸に平行な線分を、位置（0.1pt）・線の種類・太さ（0.05pt）ごとに、長さの向きの区間へまとめる（0.5pt のすき間はつなぐ）"""
    groups = defaultdict(list)
    for x0, y0, x1, y1, w, dashed in segs:
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy)
        if length < 0.3:
            continue
        if horizontal and abs(dy) <= 0.02 * abs(dx):
            key = (round((y0 + y1) / 2, 1), dashed, round(w, 2))
            groups[key].append((min(x0, x1), max(x0, x1)))
        elif not horizontal and abs(dx) <= 0.02 * abs(dy):
            key = (round((x0 + x1) / 2, 1), dashed, round(w, 2))
            groups[key].append((min(y0, y1), max(y0, y1)))
    lines = []
    for (pos, dashed, w), spans in groups.items():
        spans.sort()
        cur = list(spans[0])
        pieces = 1
        for a, b in spans[1:]:
            if a <= cur[1] + 0.5:
                cur[1] = max(cur[1], b)
                pieces += 1
            else:
                lines.append((pos, cur[0], cur[1], dashed, w, pieces))
                cur, pieces = [a, b], 1
        lines.append((pos, cur[0], cur[1], dashed, w, pieces))
    return lines


def bands(segs, min_pt, max_pt, min_len, horizontal):
    """2 本の平行な線（間が min_pt〜max_pt）の重なる区間が min_len 以上の帯。間に別の線がある組は取らない（一番近い組だけ）"""
    lines = sorted(_lines(segs, horizontal), key=lambda l: l[0])
    found = []
    for i, a in enumerate(lines):
        if a[2] - a[1] < min_len:
            continue
        best = None
        for b in lines[i + 1:]:
            gap = b[0] - a[0]
            if gap > max_pt:
                break
            if gap < min_pt or b[2] - b[1] < min_len:
                continue
            # 壁の 2 本の線は同じ太さで描かれる（排水処理棟: 外 0.6・芯 0.12・内 0.6）。太さの違う線とは組まない
            if abs(a[4] - b[4]) > 0.05:
                continue
            lo, hi = max(a[1], b[1]), min(a[2], b[2])
            if hi - lo < min_len:
                continue
            # 間に同じ太さで同じ範囲を覆う線があれば、外側の組ではない（芯の線など太さの違う線は数えない）
            between = [c for c in lines if a[0] < c[0] < b[0] and abs(c[4] - a[4]) <= 0.05
                       and min(c[2], hi) - max(c[1], lo) >= 0.5 * (hi - lo)]
            if between:
                continue
            best = (b, lo, hi)
            break
        if best is None:
            continue
        b, lo, hi = best
        found.append(dict(orient="h" if horizontal else "v", at=round((a[0] + b[0]) / 2, 2), width_pt=round(b[0] - a[0], 3),
                          lo=round(lo, 2), hi=round(hi, 2), length_pt=round(hi - lo, 2),
                          edges=("dashed" if a[3] else "solid") + "/" + ("dashed" if b[3] else "solid"),
                          stroke=[a[4], b[4]], a=a[0], b=b[0]))
    return found


def hatch_inside(band, segs):
    """帯の中の斜線（30〜60° と 120〜150°）の数"""
    count = 0
    for x0, y0, x1, y1, _w, _d in segs:
        dx, dy = x1 - x0, y1 - y0
        if math.hypot(dx, dy) < 0.3:
            continue
        angle = math.degrees(math.atan2(abs(dy), abs(dx)))
        if not 30 <= angle <= 60:
            continue
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        if band["orient"] == "h":
            inside = band["lo"] <= mx <= band["hi"] and band["a"] <= my <= band["b"]
        else:
            inside = band["lo"] <= my <= band["hi"] and band["a"] <= mx <= band["b"]
        count += inside
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf")
    parser.add_argument("page", type=int)
    parser.add_argument("--min-pt", type=float, default=0.6)
    parser.add_argument("--max-pt", type=float, default=14.0)
    parser.add_argument("--min-len", type=float, default=8.0)
    parser.add_argument("--out")
    args = parser.parse_args()
    segs, size = segments(args.pdf, args.page)
    found = bands(segs, args.min_pt, args.max_pt, args.min_len, True) + bands(segs, args.min_pt, args.max_pt, args.min_len, False)
    for band in found:
        band["hatch"] = hatch_inside(band, segs)
    widths = defaultdict(lambda: [0, 0.0])
    for band in found:
        key = (round(band["width_pt"] * 4) / 4, band["edges"], band["hatch"] > 0)
        widths[key][0] += 1
        widths[key][1] += band["length_pt"]
    summary = sorted(([k[0], k[1], k[2], n, round(length, 1)] for k, (n, length) in widths.items()), key=lambda r: -r[4])
    out = dict(page=args.page, size=size, segments=len(segs), bands=len(found),
               by_width=[dict(width_pt=w, edges=e, hatched=h, count=n, length_pt=length) for w, e, h, n, length in summary])
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(dict(out, items=found), handle, ensure_ascii=False)
    print(json.dumps(out, ensure_ascii=False, indent=1)[:6000])


if __name__ == "__main__":
    main()
