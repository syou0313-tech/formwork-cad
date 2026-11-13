"""床板の天端の網掛けを、製品のコードを使わずに読む（答えの棚の照合・2026-11-13・反省の台帳 12）。

伏図の注記「スラブ天端は、下記による」の凡例（白・破線の斜線・実線の斜線の箱と、その右の「2FL-500」などの値）を読み、
頁の上の点がどの柄の中にあるかを答える。PDF の線（pdftocairo の SVG）と文字（pdftotext）だけを使う。
- 斜線は細い線（凡例の箱の中の線と同じ太さ）の 45°・135° の線分。実線の斜線は長い線分、破線の斜線は短い線分の並び
- 点の柄は、点のまわり（半径 RADIUS_PT）の斜線で決める（無ければ白）
棚は、製品の梁の符号の文字の位置（頁の割合）と梁の中心（平面の m）から、平面 → 頁の 1 次の変換を最小二乗で求め、
床板の中心の柄の値と、製品の床板の天端を比べる（shelf.py の slab_hatch_compare）。

使い方（単独）: python3 slab_hatch_check.py <図面.pdf> <頁> [x y …]（凡例と、頁の割合の点の柄を JSON で出す）
"""
import json
import math
import re
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET

NUM = r"-?\d+(?:\.\d+)?(?:e-?\d+)?"
RADIUS_PT = 9.0        # 点の柄を決める範囲（pt）。床板の中心は区画の縁から十分離れている
LONG_PT = 2.5          # これ以上の長さの斜線があれば実線の斜線
THIN = 0.2             # 斜線とみなす線の太さの上限（凡例の箱の中の線の太さに合わせて頁ごとに決め直す）
VALUE = re.compile(r"^(\d*[A-Z]*FL)\s*([-+])\s*([\d,]+)$")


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
    """頁の線分 [(x0, y0, x1, y1, 太さ)]（pt・回転した頁は回転後の向き）と頁の大きさ"""
    with tempfile.TemporaryDirectory() as folder:
        out = folder + "/p.svg"
        subprocess.run(["pdftocairo", "-svg", "-f", str(page), "-l", str(page), pdf, out], check=True, timeout=600)
        root = ET.parse(out).getroot()
    view = [float(v) for v in root.attrib.get("viewBox", "0 0 0 0").split()]
    found = []

    def walk(node, m):
        if "transform" in node.attrib:
            m = _mul(m, _matrix(node.attrib["transform"]))
        if node.tag.rsplit("}", 1)[-1] == "path" and node.attrib.get("stroke", "none") != "none" \
                and node.attrib.get("fill", "none") == "none":
            width = float(node.attrib.get("stroke-width") or 1.0) * math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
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
                        found.append((*cur, *nxt, width))
                    cur = nxt
                    i += 3
                elif t == "C":
                    cur = _apply(m, float(tokens[i + 5]), float(tokens[i + 6]))
                    i += 7
                elif t == "Z":
                    if cur and start and cur != start:
                        found.append((*cur, *start, width))
                    cur = start
                    i += 1
                else:
                    i += 1
        for child in node:
            walk(child, m)

    walk(root, (1, 0, 0, 1, 0, 0))
    return found, (view[2], view[3])


def lines(pdf, page):
    """頁の行 [(文字, x0, y0, x1, y1)]（pt）"""
    with tempfile.TemporaryDirectory() as folder:
        out = folder + "/w.html"
        subprocess.run(["pdftotext", "-bbox-layout", "-enc", "UTF-8", "-f", str(page), "-l", str(page), pdf, out],
                       check=True, timeout=600)
        root = ET.parse(out).getroot()
    found = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] != "line":
            continue
        words = [w for w in node.iter() if w.tag.rsplit("}", 1)[-1] == "word"]
        if not words:
            continue
        text = unicodedata.normalize("NFKC", " ".join("".join(w.itertext()).strip() for w in words)).strip()
        box = [float(words[0].attrib[k]) for k in ("xMin", "yMin")] + [float(words[-1].attrib[k]) for k in ("xMax", "yMax")]
        found.append((text, min(box[0], *(float(w.attrib["xMin"]) for w in words)),
                      min(box[1], *(float(w.attrib["yMin"]) for w in words)),
                      max(box[2], *(float(w.attrib["xMax"]) for w in words)),
                      max(box[3], *(float(w.attrib["yMax"]) for w in words))))
    return found


def legend_pages(pdf):
    """注記「スラブ天端は、下記による」のある頁の番号（文字を 1 回だけ読む）"""
    with tempfile.TemporaryDirectory() as folder:
        out = folder + "/w.html"
        subprocess.run(["pdftotext", "-bbox-layout", "-enc", "UTF-8", pdf, out], check=True, timeout=900)
        root = ET.parse(out).getroot()
    pages = [n for n in root.iter() if n.tag.rsplit("}", 1)[-1] == "page"]
    found = []
    for number, page in enumerate(pages, 1):
        for node in page.iter():
            if node.tag.rsplit("}", 1)[-1] == "line":
                text = unicodedata.normalize("NFKC", "".join("".join(w.itertext()) for w in node.iter()
                                                              if w.tag.rsplit("}", 1)[-1] == "word"))
                if "スラブ天端" in text and "下記" in text:
                    found.append(number)
                    break
    return found


def _diagonal(seg, thin):
    x0, y0, x1, y1, width = seg
    if width > thin:
        return None
    length = math.hypot(x1 - x0, y1 - y0)
    if length < 0.3:
        return None
    angle = round(math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180)
    return length if angle in (44, 45, 46, 134, 135, 136) else None


def pattern(segs, x0, y0, x1, y1, thin):
    """箱の中の斜線の柄（"blank"・"dashed"・"solid"）"""
    lengths = [length for seg in segs
               if x0 <= (seg[0] + seg[2]) / 2 <= x1 and y0 <= (seg[1] + seg[3]) / 2 <= y1
               and (length := _diagonal(seg, thin)) is not None]
    if not lengths:
        return "blank"
    return "solid" if max(lengths) >= LONG_PT else "dashed"


def legend(pdf, page, segs=None):
    """凡例 {"heading": 文, "rows": [{"value": "2FL-500", "datum": "2FL", "offset_m": -0.5, "pattern": "solid"}], "thin": 太さ}
    無ければ None。箱は値の文字の左にある長方形（細い線の縁）"""
    found = lines(pdf, page)
    heading = next((ln for ln in found if "スラブ天端" in ln[0] and "下記" in ln[0]), None)
    if heading is None:
        return None
    if segs is None:
        segs, _size = segments(pdf, page)
    rows = []
    _text, head_x0, _head_y0, _head_x1, head_y1 = heading
    for text, x0, y0, x1, y1 in found:
        compact = text.replace(" ", "")
        match = VALUE.match(compact)
        if not match or not (head_y1 - 2 <= y0 <= head_y1 + 60) or not (head_x0 - 5 <= x0 <= head_x0 + 160):
            continue
        sign = -1 if match.group(2) == "-" else 1
        rows.append({"value": compact, "datum": match.group(1), "offset_m": sign * int(match.group(3).replace(",", "")) / 1000,
                     "box": (x0 - 26.0, y0 - 1.5, x0 - 1.5, y1 + 1.5)})
    # 斜線の太さ: 凡例の箱の中の斜線の太さ（無ければ既定）
    widths = sorted(seg[4] for row in rows for seg in segs
                    if row["box"][0] <= (seg[0] + seg[2]) / 2 <= row["box"][2]
                    and row["box"][1] <= (seg[1] + seg[3]) / 2 <= row["box"][3] and _diagonal(seg, 10.0) is not None)
    thin = (max(widths) * 1.5) if widths else THIN
    for row in rows:
        row["pattern"] = pattern(segs, *row["box"], thin)
        row["box"] = [round(v, 1) for v in row["box"]]
    if not rows or len({row["pattern"] for row in rows}) != len(rows):
        return {"heading": heading[0], "rows": rows, "thin": thin, "usable": False}
    return {"heading": heading[0], "rows": rows, "thin": thin, "usable": True}


class Page:
    """頁の網掛けを読んで、点の柄と天端の値を答える"""

    def __init__(self, pdf, page):
        self.segs, self.size = segments(pdf, page)          # 頁の線の変換（pdftocairo）は 1 回だけ
        self.legend = legend(pdf, page, self.segs)
        self.thin = (self.legend or {}).get("thin", THIN)
        self.diagonals = [(seg, length) for seg in self.segs if (length := _diagonal(seg, self.thin)) is not None]

    def pattern_at(self, x, y):
        """頁の点（pt）の柄"""
        near = [length for seg, length in self.diagonals
                if math.hypot((seg[0] + seg[2]) / 2 - x, (seg[1] + seg[3]) / 2 - y) <= RADIUS_PT]
        if not near:
            return "blank"
        return "solid" if max(near) >= LONG_PT else "dashed"

    def value_at(self, fx, fy):
        """頁の割合の点の凡例の値（凡例が無い・柄が凡例に無い時は None）"""
        if not (self.legend and self.legend.get("usable")):
            return None
        found = self.pattern_at(fx * self.size[0], fy * self.size[1])
        return next((row for row in self.legend["rows"] if row["pattern"] == found), None)


def fit_affine(pairs):
    """平面 (X, Y) → 頁の割合 (x, y) の 1 次の変換を最小二乗で求める。pairs = [((X, Y), (x, y))]。
    外れた組（梁の中心から離れて書かれた符号）を 1 回除いて解き直す。戻り値 (変換, 残差の中央値)"""
    def solve(items):
        rows = [(X, Y, 1.0) for (X, Y), _p in items]
        out = []
        for k in (0, 1):
            ata = [[sum(r[i] * r[j] for r in rows) for j in range(3)] for i in range(3)]
            atb = [sum(r[i] * p[k] for r, (_q, p) in zip(rows, items)) for i in range(3)]
            out.append(_solve3(ata, atb))
        return out

    def residuals(coef, items):
        return [math.hypot(coef[0][0] * X + coef[0][1] * Y + coef[0][2] - x, coef[1][0] * X + coef[1][1] * Y + coef[1][2] - y)
                for (X, Y), (x, y) in items]

    if len(pairs) < 6:
        return None, None
    coef = solve(pairs)
    errors = residuals(coef, pairs)
    middle = sorted(errors)[len(errors) // 2]
    kept = [pair for pair, error in zip(pairs, errors) if error <= max(3 * middle, 0.004)]
    if len(kept) >= 6:
        coef = solve(kept)
        errors = residuals(coef, kept)
    return coef, sorted(errors)[len(errors) // 2]


def _solve3(a, b):
    m = [row[:] + [value] for row, value in zip(a, b)]
    for col in range(3):
        pivot = max(range(col, 3), key=lambda r: abs(m[r][col]))
        if abs(m[pivot][col]) < 1e-12:
            raise ValueError("変換が解けない（梁の位置が 1 列に並んでいる）")
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(3):
            if r != col:
                factor = m[r][col] / m[col][col]
                m[r] = [v - factor * w for v, w in zip(m[r], m[col])]
    return [m[i][3] / m[i][i] for i in range(3)]


def to_page(coef, X, Y):
    return coef[0][0] * X + coef[0][1] * Y + coef[0][2], coef[1][0] * X + coef[1][1] * Y + coef[1][2]


if __name__ == "__main__":
    pdf, number = sys.argv[1], int(sys.argv[2])
    page = Page(pdf, number)
    points = [float(v) for v in sys.argv[3:]]
    print(json.dumps({"legend": page.legend, "size": page.size,
                      "points": [{"at": [x, y], "value": (page.value_at(x, y) or {}).get("value"),
                                  "pattern": page.pattern_at(x * page.size[0], y * page.size[1])}
                                 for x, y in zip(points[0::2], points[1::2])]}, ensure_ascii=False, indent=1))
