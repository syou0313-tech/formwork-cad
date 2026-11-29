"""黄金の図の組に正解を付ける（板 T-G0 の (2)・2026-11-29 翔さん決定 18 の 2）。製品のコードを使わない（標準の Python と
poppler の pdftotext・pdftocairo だけ）。AI を使わない。ループが目で読んで決めた値を正解にしない。

正解にするのは、図の枠の中の文字の層の語と線の座標から、この道具の規則だけで決まる値。決まらない値は「確認待ち」として
理由つきで別に数える（翔さんの確認待ち・正解には入れない）。誤った正解（物差しの誤り）を作るより、確認待ちに回す側へ倒す。

値の種類（積算士が拾う物・拾う物の一覧 docs/PICKUP_LIST.md の P- の番号）:
- 部材の大きさ（b×D・□-500×500）: P-F2・P-G2・P-C2・P-B2。構造図の、表の図（符号表）か、部材の符号のすぐ隣にある物だけ。
  ほか（意匠図の点検口・扉・踏面×段数など）は確認待ち
- 厚さ（t=150・t150）: P-S2・P-W2。構造図だけ（意匠図の t は仕上げ・板の厚さが多い）。意匠図は確認待ち
- 高さの記号（FL±・SL・GL・天端の寄り。「FL」と「+1,200」が別の語に分かれた物は、すぐ右の語とつなぐ）: P-L1・P-F4・P-G3・
  P-B3・P-S3。同じ行の少し離れた所に符号つきの数字がある時は、つないでよいか決まらないので確認待ち
- 寸法（寸法線の上の数字）: P-F3・P-W6・P-W7・P-O2 など。数字の向きと同じ向きの線が数字のすぐ上かすぐ下（縦書きは左右）にあり、
  数字の幅以上に延び、その線の上で数字の左右の両側に止め（線と交わる別の向きの線・点）がある時だけ。寸法線の無い数字・
  止めの無い数字・分かれて入った数字（縦書きの「18」「7」など）・1 桁の数字は確認待ち。表の図（仕上表・符号表）では罫線と
  寸法線を規則で分けられないので、罫線の上の数字を「表の数字」として分ける
- 部材の符号（G1・FG1・2B3・C1・W15・S15 など。頭は MEMBER_PREFIXES）: 部材の名前（P-*1 の位置の手がかり）。構造図だけ。
  意匠図の符号（仕上げの記号の F1・C1 など）とほかの頭の符号（杭など）は「そのほかの符号」。鉄筋・材料（D13・SD345・LGS100）は対象外
- 通り芯（X1・Y3・YA4）: P-L2。丸（曲線の閉じた線）に囲まれた語だけ。囲みの無い X#・Y#（屋根の仕上げの記号など）は確認待ち
- 縮尺（1/100・S=1:50）: P-L3。図の中の縮尺が 1 つの値だけの時。2 つ以上（表題欄の A1 用と A3 用など）と、「勾配」の隣の
  1/100 は確認待ち
- 型枠の区分（打放・化粧打放）: P-S4
文字の層にあっても描いた頁に墨の無い語（隠れた文字・白い字）は確認待ち。
文字の層の無い図（画像の図面）・種類が確認待ちの図は、図ごと確認待ち（値を 1 つも正解にしない）。

座標: 語（pdftotext -bbox）と線（pdftocairo -svg）は、どちらも回した後の頁の pt（左上が原点・y は下向き）。回した頁では
words の html の page の width・height は回す前の値なので使わない（2026-11-29 の照合で、語と字形の位置が一致する事を確かめた）。

使い方:  python3 -I golden_truth.py <棚の golden の場所> <出力 truth-v2.json>（版 3 の出力は truth-v1.json）
  <棚>/figures-v1.json（golden_select.py）・<棚>/words/<図面>.html・<棚>/pdf/<図面>.pdf を読む。線は頁ごとに pdftocairo -svg。
出力（非公開の棚）: 図ごとの値（種類・文字・正規化した値・頁の枠 pt・規則）と、確認待ち（文字・理由）。標準出力には数だけ。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from golden_select import PENDING, read_words  # noqa: E402  （同じ棚の道具・製品のコードではない）

RULES_VERSION = 4
# 版 4（2026-11-30・板 T-G2）: Codex の独立照合 G19（正解 100 値を原図と 1 値ずつ照合・一致 78・不一致 19・保留 3）の型ごとに直した。
#   (a) 符号表の見出しに出る符号の頭（PG・CPG 等）は、同じ図面の部材の符号。頭が G・B で終わり（梁の名前の形）符号表に無い物は確認待ち
#   (b) 構造図の L＋数字（L1・L2＝寸法線の区間・定着や継手の長さの名前）は、数値の寸法に置き換えられないので確認待ち
#   (c) 材料・仕様の書き方（ALC100・H150）は符号にしない
#   (d) 枠が別の図にまたがる: 図の題（「…図」＋縮尺）のうち、この図の題（figures-v1 の title_bbox）でない題の縮尺は確認待ち。
#       枠のすぐ下（枠の外）に別の図の題がある時は、枠の下端の帯（その題の字の高さの BAND_SHARE 倍）の値を確認待ち
#   (e) 線だけで字の形の墨が無い語は、描いた図に字が見えない（隠れた文字）
#   (f) 通り芯の名前の終わりの大文字（Y7A）も通り芯の形
#   (g) すぐ近くに 1 違いの数字がある 2 桁の数字（階段の段の番号など）は確認待ち

# 値の種類 → 拾う物の一覧の番号（積算士がどこに使うか）
PICKUP = {
    "部材の大きさ": ["P-F2", "P-G2", "P-C2", "P-B2"],
    "厚さ": ["P-S2", "P-W2"],
    "高さの記号": ["P-L1", "P-F4", "P-G3", "P-B3", "P-S3"],
    "寸法": ["P-F3", "P-W6", "P-W7", "P-O2"],
    "部材の符号": ["P-F1", "P-G1", "P-C1", "P-B1", "P-W1", "P-S1"],
    "そのほかの符号": [],
    "表の数字": ["P-F2", "P-G2", "P-C2", "P-B2", "P-S2", "P-W2"],
    "通り芯": ["P-L2"],
    "縮尺": ["P-L3"],
    "型枠の区分": ["P-S4"],
}
STRUCTURAL = "構造図"

NUM = r"\d{1,3}(?:,\d{3})+|\d+"
SIZE = re.compile(rf"^[□口φΦ]?[-ｰ]?({NUM})[×xX*]({NUM})$")
THICK = re.compile(rf"^[tT]=?({NUM})$")
LEVEL_HEAD = r"(?:[BR]?\d{0,2}[FS]L|GL|BL|FH|CH|FL|SL)"
LEVEL = re.compile(rf"^▽?({LEVEL_HEAD})([±+\-−－](?:{NUM}))?$")
SIGNED = re.compile(rf"^[±+\-−－]({NUM})$")
SCALE = re.compile(r"^(?:S=|S＝)?1[/:：]({0})$".format(r"\d{1,4}"))
GRID = re.compile(r"^[XY][A-Z]?\d{1,2}[A-Za-z']?$")
CODE = re.compile(r"^\d?([A-Z]{1,3})\d{1,3}[A-Za-z]?$")
# 構造図の部材の符号の頭（一般の書き方: 基礎 F・基礎梁 FG・基礎の小梁 FB・基礎の床板 FS・大梁 G・小梁 B・片持ち CG/CB・
# 柱 C・壁 W/EW・床板 S/CS/DS・屋根の梁 RG/RB・壁梁 WG）。ほかの頭（杭 P・意匠の記号など）は「そのほかの符号」
MEMBER_PREFIXES = {"F", "FG", "FB", "FS", "G", "B", "CG", "CB", "C", "W", "EW", "S", "CS", "DS", "RG", "RB", "WG", "SB"}
NOT_CODE = re.compile(r"^(D\d{2}|SD\d{3}|SR\d{3}|Fc\d+|FC\d+|PL\d+|M\d{2}|HD\d+|SS\d{3}|SN\d{3}|SM\d{3}|BCR\d+|STK\d+|LGS\d+|ALC\d+|H\d{3,4})$")
DIMENSION = re.compile(rf"^\(?({NUM})\)?$")
FINISH = re.compile(r"(化粧打放|打放し?|打ち放し)")
SLOPE = re.compile(r"勾配")

# 寸法線の規則（数字の字の高さ size に対する割合。頁の pt）
LINE_GAP_SHARE = 0.9            # 数字の下端（上端）から線までの隙間がこれ以下
LINE_OVERLAP_SHARE = 0.3        # 線が数字の中へ食い込んでよい量
AXIS_TOLERANCE_PT = 0.3         # これ以下の傾きの線を水平・垂直とみる
MIN_SEGMENT_PT = 2.0
TICK_REACH_SHARE = 0.5          # 止めの線が寸法線にこの距離まで届けば、寸法線と交わるとみる
TICK_MIN_REACH_PT = 0.6
TICK_ANGLE_SIN = 0.34           # 止めは寸法線と 20° 以上の角をなす線
TICK_SEARCH_SHARE = 40.0        # 止めを探す範囲（数字の中心から寸法線に沿って）
TICK_SEARCH_MIN_PT = 30.0
TICK_INSIDE_SHARE = 0.25        # 止めが数字の端からこの量だけ内側にあってもよい
DOT_MAX_PT = 2.0                # これ以下の丸は寸法の止めの点
TABLE_KINDS = ("仕上表", "符号表")   # 表の図（罫線の上の数字は「表の数字」）
MIN_DIMENSION = 10              # 1 桁の数字（(1)・(2) の番号など）は寸法にしない
SPLIT_MAX_DIGITS = 2            # 隣り合う 2 つの数字の短い方がこの桁以下の時だけ、分かれて入った疑いにする
SPLIT_GAP_SHARE = 0.25          # 数字の隣（読む向き）に、これ以下の隙間で別の数字の語があれば「分かれて入った」
JOIN_GAP_SHARE = 0.6            # 高さの記号の頭と符号つきの数字をつなぐ隙間
JOIN_DOUBT_SHARE = 3.0          # この隙間までに符号つきの数字があれば、つないでよいか決まらない（確認待ち）
SIZE_CODE_REACH_SHARE = 4.0     # 部材の大きさの語から、部材の符号の語までの距離
RING_MIN_SHARE = 1.0            # 通り芯の丸の大きさ: 語の長い辺の 1 倍以上
RING_MAX_SHARE = 6.0            #                     字の高さの 6 倍以下
RING_CLOSE_PT = 0.5              # 曲線の終わりが始めの点からこの距離までなら閉じた丸
RING_ASPECT = 1.35              # 丸の縦横の比の上限
INK_DPI = 150                   # 墨を確かめる頁の画像の細かさ
INK_LEVEL = 200                 # これより暗い画素を墨とする
CELL_PT = 10.0                  # 線を探す格子の目
GLYPH_RUN_SHARE = 1.5           # 墨の画素を通る縦か横の連なりが語の長い辺のこの倍以上なら、字でなく線の墨
GLYPH_MIN_SIDE_PX = 6           # 語の箱の短い辺がこれ未満の小さな字は、画素で字の形を見分けられないので墨が 1 つでもあれば見える
GLYPH_EXIT_PX = 2               # 連なりが語の箱の外へこの画素以上続けば、語に重なる線の墨（字の画は箱の中で終わる）
GLYPH_MIN_PX = 3                # 線でない墨の画素がこれ以上あれば、字が見える
BEAM_ENDINGS = ("G", "B")       # 梁の名前の形（Girder・Beam）。部材の頭に無く符号表にも無い物は確認待ち
TITLE_REACH_SHARE = 4.0         # 図の題の「…図」から縮尺までの隙間（字の高さの倍）
TITLE_BELOW_SHARE = 3.0         # 枠のすぐ下の題: 枠の下端から字の高さのこの倍まで
BAND_SHARE = 1.5                # 枠のすぐ下に別の図の題がある時、枠の下端からこの倍（題の字の高さ）までの値は確認待ち
LENGTH_NAMES = ("L",)           # 構造図で区間・長さの名前に使う頭（L1・L2）。部材の符号でない
STEP_REACH_SHARE = 8.0          # 1 違いの数字を探す距離（字の高さの倍・段の番号の連なり）
STEP_MAX = 99                   # 段の番号の疑いを見る数字の上限


def norm(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).replace("−", "-").replace("－", "-")


def to_int(text: str) -> int:
    return int(text.replace(",", ""))


# ---- 線（pdftocairo -svg の描いた線） ----

_MATRIX = re.compile(r"matrix\(([^)]*)\)")
_TOKENS = re.compile(r"[MLCZHVmlczhv]|-?\d+(?:\.\d+)?(?:e-?\d+)?")


def _compose(a, b):
    """a の後に b（親 a・子 b）。行列は (a, b, c, d, e, f)"""
    a0, b0, c0, d0, e0, f0 = a
    a1, b1, c1, d1, e1, f1 = b
    return (a0 * a1 + c0 * b1, b0 * a1 + d0 * b1, a0 * c1 + c0 * d1, b0 * c1 + d0 * d1,
            a0 * e1 + c0 * f1 + e0, b0 * e1 + d0 * f1 + f0)


def _apply(m, x, y):
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


def parse_path(d: str, matrix=(1, 0, 0, 1, 0, 0)) -> tuple[list[tuple[float, float, float, float]], list[tuple]]:
    """パス → (直線の区間〈L・Z〉, 曲線を含む閉じた部分の外枠〈丸の候補〉)。曲線 C は線の区間にしない"""
    out, rings, tokens, i = [], [], _TOKENS.findall(d), 0
    cur = start = None
    command = None
    points: list[tuple[float, float]] = []
    curved = False

    def close_ring(explicit: bool = True):
        # Z で閉じた物と、Z が無くても始めの点へ戻った物（pdftocairo は丸を Z なしの 4 つの曲線で書く事がある）
        if not explicit and not (start and cur and math.dist(start, cur) <= RING_CLOSE_PT):
            return
        if curved and len(points) >= 3:
            xs, ys = [p[0] for p in points], [p[1] for p in points]
            rings.append((min(xs), min(ys), max(xs), max(ys)))

    while i < len(tokens):
        t = tokens[i]
        if t.isalpha():
            command = t
            i += 1
            if command in "Zz" and cur and start:
                out.append((*cur, *start))
                cur = start
                close_ring()
                points, curved = [], False
            continue
        if command in ("M", "L") and i + 1 < len(tokens):
            point = _apply(matrix, float(tokens[i]), float(tokens[i + 1]))
            if command == "M":
                close_ring(explicit=False)
                cur = start = point
                points, curved = [point], False
                command = "L"           # M の後に続く座標は L
            else:
                if cur:
                    out.append((*cur, *point))
                cur = point
                points.append(point)
            i += 2
        elif command == "C" and i + 5 < len(tokens):
            for k in (0, 2, 4):
                points.append(_apply(matrix, float(tokens[i + k]), float(tokens[i + k + 1])))
            cur = points[-1]
            curved = True
            i += 6
        else:
            i += 1                      # 相対の命令は pdftocairo が出さない（出たら読み飛ばす）
    close_ring(explicit=False)
    return out, rings


def path_segments(d: str, matrix=(1, 0, 0, 1, 0, 0)) -> list[tuple[float, float, float, float]]:
    return parse_path(d, matrix)[0]


def page_geometry(svg_text: str) -> dict:
    """頁の線: axis＝("h", y, x0, x1)／("v", x, y0, y1)・lines＝全部の直線・rings＝丸の外枠。文字の字形（defs の中）は除く"""
    root = ET.fromstring(svg_text)
    axis, lines, rings = [], [], []

    def walk(node, matrix):
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in ("defs", "clipPath", "mask", "pattern", "symbol"):
            return
        m = _MATRIX.search(node.get("transform") or "")
        if m:
            matrix = _compose(matrix, tuple(float(v) for v in re.split(r"[ ,]+", m.group(1).strip())))
        if tag == "path" and node.get("d"):
            segs, found_rings = parse_path(node.get("d"), matrix)
            rings.extend(found_rings)
            for x0, y0, x1, y1 in segs:
                if abs(x1 - x0) + abs(y1 - y0) < 1e-6:
                    continue
                lines.append((x0, y0, x1, y1))
                if abs(y1 - y0) <= AXIS_TOLERANCE_PT and abs(x1 - x0) >= MIN_SEGMENT_PT:
                    axis.append(("h", (y0 + y1) / 2, min(x0, x1), max(x0, x1)))
                elif abs(x1 - x0) <= AXIS_TOLERANCE_PT and abs(y1 - y0) >= MIN_SEGMENT_PT:
                    axis.append(("v", (x0 + x1) / 2, min(y0, y1), max(y0, y1)))
        for child in node:
            walk(child, matrix)

    walk(root, (1, 0, 0, 1, 0, 0))
    return geometry(axis, lines, rings)


def geometry(axis=(), lines=(), rings=()) -> dict:
    """線の格子の索引をつけた頁の線（試験は手で作った線をここへ渡す）"""
    index: dict[tuple[int, int], list[int]] = {}
    lines = list(lines)
    for n, (x0, y0, x1, y1) in enumerate(lines):
        for gx in range(int(min(x0, x1) // CELL_PT), int(max(x0, x1) // CELL_PT) + 1):
            for gy in range(int(min(y0, y1) // CELL_PT), int(max(y0, y1) // CELL_PT) + 1):
                index.setdefault((gx, gy), []).append(n)
    return {"axis": list(axis), "lines": lines, "rings": list(rings), "index": index}


def axis_segments(svg_text: str) -> list[tuple[str, float, float, float]]:
    return page_geometry(svg_text)["axis"]


def page_geometry_of(pdf: Path, page: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="golden-svg-") as directory:
        out = Path(directory) / "page.svg"
        subprocess.run(["pdftocairo", "-svg", "-f", str(page), "-l", str(page), str(pdf), str(out)],
                       check=True, capture_output=True, timeout=300)
        return page_geometry(out.read_text(encoding="utf-8", errors="ignore"))


# ---- 墨（描いた頁に字が見えるか） ----

def page_ink(pdf: Path, page: int, dpi: int = INK_DPI) -> dict:
    """頁を灰色の画像に描く（pdftoppm -gray。PGM を標準の Python で読む）"""
    with tempfile.TemporaryDirectory(prefix="golden-ink-") as directory:
        stem = Path(directory) / "p"
        subprocess.run(["pdftoppm", "-gray", "-r", str(dpi), "-f", str(page), "-l", str(page), "-singlefile",
                        str(pdf), str(stem)], check=True, capture_output=True, timeout=300)
        data = (stem.with_suffix(".pgm")).read_bytes()
    header = re.match(rb"P5\s+(\d+)\s+(\d+)\s+(\d+)\s", data)
    width, height = int(header.group(1)), int(header.group(2))
    return {"width": width, "height": height, "scale": dpi / 72.0, "pixels": data[header.end():]}


def has_ink(box, ink) -> bool:
    """語の箱の中に墨（INK_LEVEL より暗い画素）が 1 つでもあるか。ink が None（試験）なら見える物とする"""
    if ink is None:
        return True
    k, w, h, px = ink["scale"], ink["width"], ink["height"], ink["pixels"]
    x0, y0 = max(0, int(box[0] * k)), max(0, int(box[1] * k))
    x1, y1 = min(w, int(math.ceil(box[2] * k)) + 1), min(h, int(math.ceil(box[3] * k)) + 1)
    small = min(x1 - x0, y1 - y0) < GLYPH_MIN_SIDE_PX
    run = max(3, int(GLYPH_RUN_SHARE * max(x1 - x0, y1 - y0)))
    glyph = 0
    for y in range(y0, y1):
        row = px[y * w + x0: y * w + x1]
        if not row or min(row) >= INK_LEVEL:
            continue
        for dx, value in enumerate(row):
            if value >= INK_LEVEL:
                continue
            x = x0 + dx
            if small:
                return True             # 小さな字（版 3 までと同じ判定）
            box_px = (x0, y0, x1 - 1, y1 - 1)
            if _line(px, w, h, x, y, 1, 0, run, box_px) or _line(px, w, h, x, y, 0, 1, run, box_px):
                continue                # 語に重なる縦か横の線の墨（罫線・寸法線・壁の線）
            glyph += 1
            if glyph >= GLYPH_MIN_PX:
                return True
    return False


def _line(px, w, h, x, y, dx, dy, need, box) -> bool:
    """(x, y) を通る dx・dy の向きの墨の連なりが need 画素以上か、語の箱の外へ GLYPH_EXIT_PX 以上続くか（版 4 の (e)）"""
    count = 1
    for sign in (1, -1):
        a, b = x + sign * dx, y + sign * dy
        while 0 <= a < w and 0 <= b < h and px[b * w + a] < INK_LEVEL:
            count += 1
            outside = max(box[0] - a, a - box[2], box[1] - b, b - box[3])
            if count >= need or outside >= GLYPH_EXIT_PX:
                return True
            a, b = a + sign * dx, b + sign * dy
    return False


# ---- 寸法線 ----

def _lines_near(geo, x0, y0, x1, y1):
    seen = set()
    for gx in range(int(x0 // CELL_PT), int(x1 // CELL_PT) + 1):
        for gy in range(int(y0 // CELL_PT), int(y1 // CELL_PT) + 1):
            for n in geo["index"].get((gx, gy), ()):
                if n not in seen:
                    seen.add(n)
                    yield geo["lines"][n]


def _ticks(geo, axis: str, at: float, s0: float, s1: float, centre: float, size: float) -> list[float]:
    """寸法線（axis の向き・位置 at・範囲 s0〜s1）の上の止めの位置（線と交わる別の向きの線・小さな点）"""
    reach = max(TICK_MIN_REACH_PT, TICK_REACH_SHARE * size)
    span = max(TICK_SEARCH_MIN_PT, TICK_SEARCH_SHARE * size)
    lo, hi = max(s0, centre - span), min(s1, centre + span)
    if axis == "h":
        box = (lo - reach, at - reach, hi + reach, at + reach)
    else:
        box = (at - reach, lo - reach, at + reach, hi + reach)
    found = []
    for x0, y0, x1, y1 in _lines_near(geo, *box):
        if axis == "v":                 # 縦の寸法線は x と y を入れ替えて横と同じに扱う
            x0, y0, x1, y1 = y0, x0, y1, x1
        length = math.hypot(x1 - x0, y1 - y0)
        if abs(y1 - y0) < TICK_ANGLE_SIN * length:
            continue                    # 寸法線と平行に近い線は止めでない
        if min(y0, y1) - reach > at or max(y0, y1) + reach < at:
            continue
        t = x0 + (x1 - x0) * ((at - y0) / (y1 - y0))
        t = min(max(t, min(x0, x1)), max(x0, x1))
        if s0 - reach <= t <= s1 + reach:
            found.append(t)
    for r0, q0, r1, q1 in geo["rings"]:
        if max(r1 - r0, q1 - q0) > DOT_MAX_PT:
            continue
        cx, cy = (r0 + r1) / 2, (q0 + q1) / 2
        along, across = (cx, cy) if axis == "h" else (cy, cx)
        if abs(across - at) <= reach and s0 - reach <= along <= s1 + reach:
            found.append(along)
    return found


def dimension_line(box, geo) -> str | None:
    """寸法線の上の数字なら None、そうでなければ確認待ちの理由。数字の向きと同じ向きの線が、数字のすぐ上かすぐ下
    （縦書きは左右）にあり、数字の幅以上に延び、その線の上で数字の左右の両側に止めがある時だけ寸法とする"""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    vertical = h > 1.2 * w
    if vertical:                       # 縦に書いた数字: 字の高さは横の幅
        size, along0, along1, near0, near1, axis = w, y0, y1, x0, x1, "v"
    else:
        size, along0, along1, near0, near1, axis = h, x0, x1, y0, y1, "h"
    centre = (along0 + along1) / 2
    lined = False
    for kind, at, s0, s1 in geo["axis"]:
        if kind != axis or s1 - s0 < (along1 - along0) or not (s0 <= centre <= s1):
            continue
        below = near1 - LINE_OVERLAP_SHARE * size <= at <= near1 + LINE_GAP_SHARE * size
        above = near0 - LINE_GAP_SHARE * size <= at <= near0 + LINE_OVERLAP_SHARE * size
        if not (below or above):
            continue
        lined = True
        ticks = _ticks(geo, axis, at, s0, s1, centre, size)
        inside = TICK_INSIDE_SHARE * size
        if any(t <= along0 + inside for t in ticks) and any(t >= along1 - inside for t in ticks):
            return None
    if lined:
        return "数字の下に線はあるが、数字の左右の両側に止めが無い（寸法か注記か決まらない）"
    return "数字だが寸法線を規則で見つけられない（寸法か番号か決まらない）"


def on_dimension_line(box, geo) -> bool:
    return dimension_line(box, geo) is None


def _digits(text: str) -> int:
    return sum(ch.isdigit() for ch in norm(text))


def _split_neighbour(index: int, words, numeric: set[int]) -> bool:
    """読む向きのすぐ隣に、別の数字の語がある（1 つの数字が語に分かれて入った疑い）"""
    text, x0, y0, x1, y1 = words[index]
    vertical = (y1 - y0) > 1.2 * (x1 - x0) and len(norm(text)) > 1
    size = (x1 - x0) if vertical else (y1 - y0)
    reach = SPLIT_GAP_SHARE * size
    for j in numeric:
        if j == index:
            continue
        other, a0, b0, a1, b1 = words[j]
        if min(_digits(text), _digits(other)) > SPLIT_MAX_DIGITS:
            continue                    # 3 桁以上どうしは、寸法の連なりで隣り合う別の寸法（縦書きの 150・200 など）
        gap_x = max(a0 - x1, x0 - a1)
        gap_y = max(b0 - y1, y0 - b1)
        if not vertical and gap_y < 0 and gap_x <= reach:
            return True                 # 同じ行で右か左に続く
        if vertical and gap_x < 0 and gap_y <= reach:
            return True                 # 縦書きで上か下に続く
        if 0 < gap_x <= reach and 0 < gap_y <= reach:
            return True                 # 斜めに続く（回した字が斜めの塊で入る描き方）
    return False


# ---- 図 1 つの正解 ----

def _inside(word, frame) -> bool:
    _t, x0, y0, x1, y1 = word
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return frame[0] <= cx <= frame[2] and frame[1] <= cy <= frame[3]


def _same_line(words, index: int, reach_share: float, side: str = "right"):
    """同じ行で、右（左）へ字の高さ × reach_share までの語（近い順）"""
    _t, x0, y0, x1, y1 = words[index]
    h = y1 - y0
    found = []
    for j, (_u, a0, b0, a1, b1) in enumerate(words):
        if j == index or min(y1, b1) - max(y0, b0) <= 0.5 * min(h, b1 - b0):
            continue
        gap = a0 - x1 if side == "right" else x0 - a1
        if 0 <= gap <= reach_share * h:
            found.append((gap, j))
    return [j for _g, j in sorted(found)]


def _ringed(box, rings) -> bool:
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    long_side, height = max(x1 - x0, y1 - y0), min(x1 - x0, y1 - y0)
    for r0, q0, r1, q1 in rings:
        w, h = r1 - r0, q1 - q0
        if not (r0 <= cx <= r1 and q0 <= cy <= q1) or min(w, h) <= 0 or max(w, h) / min(w, h) > RING_ASPECT:
            continue
        if RING_MIN_SHARE * long_side <= min(w, h) and max(w, h) <= RING_MAX_SHARE * max(height, 1.0):
            return True
    return False


def _distance(a, b) -> float:
    gap_x = max(b[0] - a[2], a[0] - b[2], 0.0)
    gap_y = max(b[1] - a[3], a[1] - b[3], 0.0)
    return math.hypot(gap_x, gap_y)


def figure_titles(words, frame) -> list[dict]:
    """枠の中と枠のすぐ下の図の題（「…図」の語と、同じ行の右の縮尺）。版 4 の (d)。
    below は枠の外（すぐ下）の題、box は「…図」の語の箱、scale は縮尺の語"""
    titles = []
    for i, (t, x0, y0, x1, y1) in enumerate(words):
        if not SCALE.match(norm(t)):
            continue
        h = y1 - y0
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        within = frame[0] <= cx <= frame[2] and frame[1] <= cy <= frame[3] + TITLE_BELOW_SHARE * h
        if not within:
            continue
        heads = [j for j in _same_line(words, i, TITLE_REACH_SHARE, side="left") if norm(words[j][0]).endswith("図")]
        if heads:
            head = words[heads[0]]
            titles.append({"text": f"{head[0]} {t}", "box": list(head[1:]), "scale": words[i], "height": h,
                           "below": cy > frame[3]})
    return titles


def _overlaps(a, b, pad: float = 1.0) -> bool:
    return a[0] - pad <= b[2] and b[0] - pad <= a[2] and a[1] - pad <= b[3] and b[1] - pad <= a[3]


def _step_neighbour(index: int, words, numeric: set[int], texts) -> bool:
    """すぐ近くに 1 違いの数字がある（階段の段の番号などの連番の疑い）。版 4 の (g)"""
    value = to_int(DIMENSION.match(texts[index]).group(1))
    if value > STEP_MAX:
        return False
    box = words[index][1:]
    reach = STEP_REACH_SHARE * min(box[2] - box[0], box[3] - box[1])
    for j in numeric:
        if j != index and abs(to_int(DIMENSION.match(texts[j]).group(1)) - value) == 1 \
                and _distance(box, words[j][1:]) <= reach:
            return True
    return False


def code_prefix(text: str) -> str | None:
    t = norm(text)
    m = CODE.match(t)
    return m.group(1) if m and not NOT_CODE.match(t) else None


def figure_truth(words, frame, geo, *, document: str = STRUCTURAL, table: bool = False, ink=None,
                 defined_prefixes=frozenset(), title_bbox=None) -> dict:
    """図の枠の中の語 → 正解の値と確認待ち（規則だけ）。geo は page_geometry（試験は geometry() で作る）。
    document は資料の種類（構造図／意匠図）。table=True（仕上表・符号表）は、罫線の上の数字を寸法でなく「表の数字」にする。
    defined_prefixes は同じ図面の符号表に出る符号の頭（版 4 の (a)）。title_bbox はこの図の題の箱（版 4 の (d)・無ければ見ない）"""
    if isinstance(geo, list):
        geo = geometry(axis=geo)
    inside = [w for w in words if _inside(w, frame)]
    other_scales, band_top = set(), None   # 版 4 の (d)
    if title_bbox is not None:
        for title in figure_titles(words, frame):
            if _overlaps(title["box"], title_bbox):
                continue                # この図の題
            other_scales.add(tuple(title["scale"]))
            if title["below"]:
                top = frame[3] - BAND_SHARE * title["height"]
                band_top = top if band_top is None else min(band_top, top)
    texts = [norm(w[0]) for w in inside]
    structural = document == STRUCTURAL
    items, pending, used = [], [], set()
    numeric = {i for i, t in enumerate(texts) if DIMENSION.match(t)}
    members = MEMBER_PREFIXES | set(defined_prefixes)
    member_codes = [i for i, t in enumerate(texts)
                    if structural and (m := CODE.match(t)) and not NOT_CODE.match(t) and m.group(1) in members]

    def add(kind, i, value, rule, joined=None):
        box, text = list(inside[i][1:]), inside[i][0]
        if joined is not None:          # すぐ右の語とつないだ（「FL」＋「+1,200」）
            b = inside[joined][1:]
            box = [min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3])]
            text = f"{text} {inside[joined][0]}"
        items.append({"kind": kind, "text": text, "value": value, "bbox": [round(v, 2) for v in box], "rule": rule})

    def hold(i, reason, kind=None):
        pending.append({"text": inside[i][0], "bbox": [round(v, 2) for v in inside[i][1:]], "reason": reason,
                        **({"kind": kind} if kind else {})})

    def height(i):
        return inside[i][4] - inside[i][2]

    for i, t in enumerate(texts):
        if i in used:
            continue
        if tuple(inside[i]) in other_scales:
            hold(i, "別の図の題の縮尺（枠が別の図にまたがる・この図の縮尺でない）", "縮尺")
            continue
        if band_top is not None and (inside[i][2] + inside[i][4]) / 2 >= band_top:
            hold(i, "枠のすぐ下に別の図の題があり、枠の下端の帯の値（どの図の値か決まらない）")
            continue
        if not has_ink(inside[i][1:], ink):
            hold(i, "文字の層にあるが、描いた図に字が見えない（隠れた文字・白い字）")
            continue
        if m := SIZE.match(t):
            near_code = any(_distance(inside[i][1:], inside[j][1:]) <= SIZE_CODE_REACH_SHARE * height(i)
                            for j in member_codes)
            if structural and (table or near_code):
                add("部材の大きさ", i, [to_int(m.group(1)), to_int(m.group(2))], "SIZE")
            else:
                hold(i, "大きさの書き方だが、構造図の表か部材の符号の隣でない（部材の大きさか決まらない）", "部材の大きさ")
        elif m := THICK.match(t):
            if structural:
                add("厚さ", i, to_int(m.group(1)), "THICK")
            else:
                hold(i, "意匠図の厚さの書き方（仕上げ・板の厚さか、躯体の厚さか決まらない）", "厚さ")
        elif m := LEVEL.match(t):
            if m.group(2):
                add("高さの記号", i, f"{m.group(1)}{m.group(2)}", "LEVEL")
                continue
            near = [j for j in _same_line(inside, i, JOIN_DOUBT_SHARE) if j not in used and SIGNED.match(texts[j])]
            joinable = [j for j in near if inside[j][1] - inside[i][3] <= JOIN_GAP_SHARE * height(i)]
            if joinable:
                used.add(joinable[0])
                add("高さの記号", i, f"{m.group(1)}{texts[joinable[0]]}", "LEVEL_JOINED", joinable[0])
            elif near:
                hold(i, "高さの記号の頭の少し先に符号つきの数字がある（つないでよいか決まらない）", "高さの記号")
            else:
                add("高さの記号", i, m.group(1), "LEVEL")
        elif m := SCALE.match(t):
            if any(SLOPE.search(texts[j]) for j in _same_line(inside, i, JOIN_DOUBT_SHARE, side="left")):
                hold(i, "「勾配」の隣の比（縮尺でない）", "縮尺")
            else:
                add("縮尺", i, f"1/{m.group(1)}", "SCALE")
        elif GRID.match(t):
            if _ringed(inside[i][1:], geo["rings"]):
                add("通り芯", i, t, "GRID_RING")
            else:
                hold(i, "通り芯の名前の形だが、丸に囲まれていない（通り芯か記号か決まらない）", "通り芯")
        elif (m := CODE.match(t)) and not NOT_CODE.match(t):
            member = structural and m.group(1) in members
            if member:
                add("部材の符号", i, t, "CODE")
            elif structural and m.group(1).endswith(BEAM_ENDINGS):
                hold(i, "梁の名前の形だが、部材の頭にも同じ図面の符号表にも無い（部材の符号か決まらない）", "部材の符号")
            elif structural and m.group(1) in LENGTH_NAMES:
                hold(i, "区間・長さの名前（L1・L2 など。数値の寸法に置き換えられない）", "寸法")
            else:
                add("そのほかの符号", i, t, "CODE")
        elif m := FINISH.search(t):
            add("型枠の区分", i, m.group(1), "FINISH")
        elif i in numeric:
            value = to_int(DIMENSION.match(t).group(1))
            if value < MIN_DIMENSION:
                hold(i, "1 桁の数字（番号か寸法か決まらない）")
            elif _split_neighbour(i, inside, numeric):
                hold(i, "数字が語に分かれて入った疑い（つないで良いかを規則で決められない）")
            elif _step_neighbour(i, inside, numeric, texts):
                hold(i, "すぐ近くに 1 違いの数字がある（階段の段の番号などの連番か、寸法か決まらない）")
            elif (reason := dimension_line(inside[i][1:], geo)) is None:
                add("表の数字" if table else "寸法", i, value, "TABLE_RULE" if table else "DIMENSION_LINE")
            else:
                hold(i, reason)
    scales = {i["value"] for i in items if i["kind"] == "縮尺"}
    if len(scales) > 1:                # 表題欄の A1 用と A3 用など。どれがこの図の縮尺か決まらない
        for item in [i for i in items if i["kind"] == "縮尺"]:
            items.remove(item)
            pending.append({"text": item["text"], "bbox": item["bbox"], "kind": "縮尺",
                            "reason": "図の中に縮尺が 2 つ以上ある（A1 用と A3 用など・どれか決まらない）"})
    return {"words_in_frame": len(inside), "items": items, "pending": pending}


def counts_of(entries, key="kind") -> dict[str, int]:
    out: dict[str, int] = {}
    for e in entries:
        k = e.get(key) or "数字"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


def label(golden: Path) -> dict:
    figures_doc = json.loads((golden / "figures-v1.json").read_text(encoding="utf-8"))
    words_by_source, geo_cache, figures = {}, {}, []

    def page_words(source, page):
        if source not in words_by_source:
            words_by_source[source] = read_words((golden / "words" / f"{source}.html").read_text(
                encoding="utf-8", errors="ignore"))
        return words_by_source[source].get(page) or []

    defined: dict[str, set[str]] = {}   # 版 4 の (a): 図面ごとの、符号表の枠の中の符号の頭
    for f in figures_doc["figures"]:
        if f["kind"] in ("符号表",) and f["document"] == STRUCTURAL:
            defined.setdefault(f["source"], set()).update(
                p for w in page_words(f["source"], f["page"]) if _inside(w, f["frame"]) and (p := code_prefix(w[0])))
    for f in figures_doc["figures"]:
        source = f["source"]
        words = page_words(source, f["page"])
        entry = {"id": f["id"], "source": source, "case": f["case"], "document": f["document"],
                 "kind": f["kind"], "page": f["page"], "frame": f["frame"]}
        if f["kind"] == PENDING or not words:
            reason = "文字の層が無い（画像の図面）" if not words else "図の種類が確認待ち"
            entry.update(status=PENDING, reason=reason, items=[], pending=[], words_in_frame=0)
        else:
            key = (source, f["page"])
            if key not in geo_cache:
                geo_cache.clear()           # 頁の線は大きいので 1 頁分だけ持つ（組は頁の順に並ぶ）
                pdf = golden / "pdf" / f"{source}.pdf"
                geo_cache[key] = (page_geometry_of(pdf, f["page"]), page_ink(pdf, f["page"]))
            geo, ink = geo_cache[key]
            entry.update(status="規則で付けた", lines_on_page=len(geo["lines"]), rings_on_page=len(geo["rings"]),
                         **figure_truth(words, f["frame"], geo, document=f["document"],
                                        table=f["kind"] in TABLE_KINDS, ink=ink,
                                        defined_prefixes=defined.get(source, frozenset()),
                                        title_bbox=f.get("title_bbox")))
            if not entry["items"]:
                entry.update(status=PENDING, reason="規則で決まる値が 1 つも無い")
        entry["counts"] = counts_of(entry["items"])
        entry["pending_count"] = len(entry["pending"])
        figures.append(entry)
    ok = [e for e in figures if e["status"] != PENDING]
    total = counts_of([i for e in figures for i in e["items"]])
    return {"version": 1, "rules_version": RULES_VERSION, "pickup": PICKUP,
            "defined_prefixes": {k: sorted(v) for k, v in sorted(defined.items())},
            "figures_sha256": hashlib.sha256((golden / "figures-v1.json").read_bytes()).hexdigest(),
            "summary": {"figures": len(figures), "labelled": len(ok), "pending_figures": len(figures) - len(ok),
                        "values": sum(total.values()), "by_kind": total,
                        "pending_values": sum(e["pending_count"] for e in figures),
                        "pending_by_kind": counts_of([p for e in figures for p in e["pending"]]),
                        "by_figure_kind": {k: {"figures": sum(1 for e in ok if e["kind"] == k),
                                               "values": sum(len(e["items"]) for e in ok if e["kind"] == k),
                                               "pending_values": sum(e["pending_count"] for e in ok if e["kind"] == k)}
                                           for k in sorted({e["kind"] for e in ok})},
                        "by_case": {c: {"figures": sum(1 for e in figures if e["case"] == c),
                                        "labelled": sum(1 for e in ok if e["case"] == c),
                                        "values": sum(len(e["items"]) for e in figures if e["case"] == c)}
                                    for c in sorted({e["case"] for e in figures})}},
            "figures": figures}


def main() -> int:
    golden, out = Path(sys.argv[1]), Path(sys.argv[2])
    result = label(golden)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
