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


def filled_bands(pdf, page, min_pt, max_pt, min_len):
    """塗りつぶした細長い形（壁の切り口を灰色や黒で塗る描き方）を、帯と同じ形で出す（edges="fill"）。

    岐阜の 2 階伏図（2026-11-14）: 全高の壁は灰色の塗り（切り口）、腰壁は白抜きの 2 本線（見え掛かり）で描き分ける。
    柱の塗り（四角に近い）は長い辺が短い辺の 2.2 倍未満なので数えない。字の形（<defs> の中）は読まない。
    """
    with tempfile.TemporaryDirectory() as folder:
        out = folder + "/p.svg"
        subprocess.run(["pdftocairo", "-svg", "-f", str(page), "-l", str(page), pdf, out], check=True, timeout=600)
        root = ET.parse(out).getroot()
    found = []

    def walk(node, m):
        tag = node.tag.rsplit("}", 1)[-1]
        if tag == "defs":
            return
        if "transform" in node.attrib:
            m = _mul(m, _matrix(node.attrib["transform"]))
        fill = node.attrib.get("fill", "")
        if tag == "path" and fill not in ("", "none") and "100%, 100%, 100%" not in fill:
            tokens = re.findall(r"[MLCZ]|" + NUM, node.attrib.get("d", ""))
            points, i = [], 0
            while i < len(tokens):
                t = tokens[i]
                if t in ("M", "L"):
                    points.append(_apply(m, float(tokens[i + 1]), float(tokens[i + 2])))
                    i += 3
                elif t == "C":
                    points.append(_apply(m, float(tokens[i + 5]), float(tokens[i + 6])))
                    i += 7
                else:
                    i += 1
            if points:
                xs, ys = [p[0] for p in points], [p[1] for p in points]
                w, h = max(xs) - min(xs), max(ys) - min(ys)
                short, long_ = min(w, h), max(w, h)
                if min_pt <= short <= max_pt and long_ >= max(min_len, 2.2 * short):
                    horizontal = w >= h
                    a, b = (min(ys), max(ys)) if horizontal else (min(xs), max(xs))
                    lo, hi = (min(xs), max(xs)) if horizontal else (min(ys), max(ys))
                    found.append(dict(orient="h" if horizontal else "v", at=round((a + b) / 2, 2), width_pt=round(short, 3),
                                      lo=round(lo, 2), hi=round(hi, 2), length_pt=round(long_, 2), edges="fill",
                                      stroke=[0.0, 0.0], a=round(a, 2), b=round(b, 2), fill=fill))
        for child in node:
            walk(child, m)

    walk(root, (1, 0, 0, 1, 0, 0))
    # 同じ形を 2 回描く図面がある（岐阜は灰色の塗りがすべて 2 回）。位置と大きさが同じ物は 1 つにする
    unique = {}
    for band in found:
        unique.setdefault((band["orient"], round(band["at"], 1), round(band["lo"], 1), round(band["hi"], 1)), band)
    return list(unique.values())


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


def _subtract(span, taken):
    """区間 span から、取られた区間 taken の分を除いた残りの区間"""
    pieces = [span]
    for t_lo, t_hi in taken:
        rest = []
        for lo, hi in pieces:
            if t_hi <= lo or t_lo >= hi:
                rest.append((lo, hi))
                continue
            if lo < t_lo:
                rest.append((lo, t_lo))
            if t_hi < hi:
                rest.append((t_hi, hi))
        pieces = rest
    return pieces


def bands(segs, min_pt, max_pt, min_len, horizontal):
    """2 本の平行な線（間が min_pt〜max_pt）の重なる区間が min_len 以上の帯。

    線 a の長さの向きの各所で、組む相手はその所を覆う同じ太さの一番近い線（近い線から順に、自分が覆う所を取る）。
    - 壁の 2 本の線は同じ太さで描かれる（排水処理棟: 外 0.6・芯 0.12・内 0.6）。太さの違う線（芯の線など）とは組まず、間にあっても数えない。
    - 内の線が開口や交差で切れていても、外の 1 本の線とそれぞれ組む（2026-11-14）。
    - 柱の縁のような短い線が一番近くにあっても、それが覆う所だけを取り、ほかの所は先の線と組む（岐阜 2 階のある通りの腰壁: 0.48pt の 2 本・
      間 1.3pt。柱の縁 0.48pt が間に 1.05pt の所にあり、前の「一番近い位置の線とだけ組む」では 5 区間を落とした・2026-11-14）。
    """
    lines = sorted(_lines(segs, horizontal), key=lambda l: l[0])
    found = []
    for i, a in enumerate(lines):
        if a[2] - a[1] < min_len:
            continue
        candidates = []
        for b in lines[i + 1:]:
            gap = b[0] - a[0]
            if gap > max_pt:
                break
            if gap < min_pt or b[2] - b[1] < min_len or abs(a[4] - b[4]) > 0.05:
                continue
            lo, hi = max(a[1], b[1]), min(a[2], b[2])
            if hi > lo:
                candidates.append((gap, b, lo, hi))
        taken = []
        for _gap, b, lo, hi in sorted(candidates, key=lambda c: c[0]):
            free = _subtract((lo, hi), taken)
            taken.append((lo, hi))
            for f_lo, f_hi in free:
                if f_hi - f_lo < min_len:
                    continue
                found.append(dict(orient="h" if horizontal else "v", at=round((a[0] + b[0]) / 2, 2), width_pt=round(b[0] - a[0], 3),
                                  lo=round(f_lo, 2), hi=round(f_hi, 2), length_pt=round(f_hi - f_lo, 2),
                                  edges=("dashed" if a[3] else "solid") + "/" + ("dashed" if b[3] else "solid"),
                                  stroke=[a[4], b[4]], a=a[0], b=b[0]))
    return found


def line_weights(segs, major_share=0.05, minority_share=0.50):
    """頁の線の太さの分布と、躯体の線の太さ（相対の物差し・2026-11-14）。

    躯体の線＝長さの 5% 以上を占める群のうち一番太い群。ただしその群が全体の 5 割を超える頁は、ほとんどの線が同じ太さで
    躯体を太さで見分けられないので None（帯を作らずに量つきで聞く側）。5 割は、見分けられる頁の最大 40%（公開環境の写し）と
    見分けられない頁の最小 68% の間の真ん中。外れた時: 見分けられない頁を見分けられると読むと候補の帯が増える（作らずに聞くので
    人の確かめで止まる）。見分けられる頁を見分けられないと読むと帯を作らず量つきで聞く。どちらも「作らずに聞く」側へ倒れる。
    確かめた頁: 岐阜 2 階 0.48pt（10%）・排水ピット 0.6pt（12%）・排水棟 1 階 0.6pt（8%・0.96pt は 1%）。
    公開環境の写しの伏図 18 枚のうち 14 枚が 4 割以下、4 枚は 1 つの太さが 68〜85%。
    """
    lengths = defaultdict(float)
    for x0, y0, x1, y1, w, _d in segs:
        lengths[round(w, 2)] += math.hypot(x1 - x0, y1 - y0)
    total = sum(lengths.values())
    if not total:
        return dict(classes=[], wall_stroke=None, reason="線の無い頁（画像）")
    classes = [(w, length / total) for w, length in sorted(lengths.items()) if length / total >= 0.005]
    listed = [[w, round(s * 100, 1)] for w, s in classes]
    major = [(w, share) for w, share in classes if share >= major_share]
    if not major:
        return dict(classes=listed, wall_stroke=None, reason="長さの 5% 以上を占める線の群が無い")
    wall, share = max(major)
    if share > minority_share:
        return dict(classes=listed, wall_stroke=None,
                    reason=f"一番太い群 {wall}pt が全体の {round(share * 100)}%（線の太さで躯体を見分けられない）")
    return dict(classes=listed, wall_stroke=wall, share=round(share * 100, 1))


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
    found += filled_bands(args.pdf, args.page, args.min_pt, args.max_pt, args.min_len)
    for band in found:
        band["hatch"] = hatch_inside(band, segs)
    widths = defaultdict(lambda: [0, 0.0])
    for band in found:
        key = (round(band["width_pt"] * 4) / 4, band["edges"], band["hatch"] > 0)
        widths[key][0] += 1
        widths[key][1] += band["length_pt"]
    summary = sorted(([k[0], k[1], k[2], n, round(length, 1)] for k, (n, length) in widths.items()), key=lambda r: -r[4])
    out = dict(page=args.page, size=size, segments=len(segs), bands=len(found), weights=line_weights(segs),
               by_width=[dict(width_pt=w, edges=e, hatched=h, count=n, length_pt=length) for w, e, h, n, length in summary])
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(dict(out, items=found), handle, ensure_ascii=False)
    print(json.dumps(out, ensure_ascii=False, indent=1)[:6000])


if __name__ == "__main__":
    main()
