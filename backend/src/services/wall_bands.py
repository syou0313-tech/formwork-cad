"""伏図の線から、符号の無い壁の候補の帯を読む（2026-11-15・W1 の読みの部品・完成の条件 1）。AI を使わない（費用 0）。

岐阜の地上の壁は、符号の無い壁（腰壁・垂壁・全高の壁）が部材になっていない（1,460〜1,810㎡）。符号の文字が無いので、
符号の一覧を使う読取では拾えない。伏図の PDF の線から「壁の候補の帯」を読み、図面の文字を読む処理の記録に残す。
部材は作らない（候補を見張りの問いにし、人が高さなどを答えてから作る段は、読みの率を壁打ちが見てから）。

帯 = 同じ太さの 2 本の平行な線（白抜き）か、塗りの細長い形。幅が壁の厚さの窓に入る物だけ。
決めない事: 壁の種類（腰壁・全高・垂壁）と高さ。表し方（白抜き・塗り・網掛け）は残すが、それで種類を決めない
（描き方は図面ごとに違う。見上げの伏図・切る高さの違う伏図では逆や別の表し方になる。壁打ちの足す 5 点の 1）。

物差しと出どころ（外れた時は「帯を作らない」か「外した数を残す」側へ倒れる。黙って捨てない）:
| 物差し | 出どころ | 外れた時 |
|---|---|---|
| 縮尺（mm/pt） | 通り芯の寸法の文字と、頁の上の通り芯の記号の間隔（label_anchored と同じ決め方）。図枠の縮尺の文字（「A3：1/400」・この頁の用紙の物）があれば、4% の中で合う時だけ採る | 決まらない・合わない頁は帯を作らない（両方の値を理由に残す） |
| 図の範囲 | 通り芯の記号の位置（記号が片側だけの時は反対側へ同じ距離）と、通り芯の線の端の、両方の内側 | 範囲の外の帯は外し、数と長さを残す |
| 躯体の線の太さ | 図の範囲の中の線の相対（長さの 5% 以上を占める群のうち一番太い群）※。図枠・表題欄・表の線を入れない | 見分けられない頁は帯を作らない（理由と割合を残す） |
| 幅の窓 | 壁リストの厚さ（無ければ、注記の既定の符号の厚さ）± 躯体の線 1 本分の太さ（線の芯を面に置くか、縁を置くかの差） | 厚さの無い頁は帯を作らない |
| 帯の長さの下限 | 幅の窓の上の端（四角＝柱や壁の端の形と見分けられない物を帯にしない） | 外した数を残す |
| 通りからの距離 | 注記「腰壁面は、柱芯より N」（無ければ通りの上だけ: 厚さの半分＋線 1 本分）| 通りから離れた帯は「通りの外の候補」（外さない） |
| 階段の段・網掛け | 同じ太さの線が、幅の窓の中の等しい間隔で 3 本以上並ぶ所（壁の面の線は片側にしか壁が無い） | 外した数を残す |
| 梁・符号つきの壁 | 帯の脇の符号（符号表の種類）で、その部材の幅（壁は厚さ）と帯の幅が合う時 | 外した数と符号を残す（脇にあるだけでは外さない） |
| 鉄骨・筋かい | 躯体の線の太さ（鉄骨・筋かい・設備は細い線）。鉄骨が一番太い図では、符号表の鉄骨の符号が帯に接する時。筋かいは斜めの線で帯にならない | 帯にならない・外した数と符号を残す |
※ 2 現場（岐阜・排水処理棟）と公開環境の写しの伏図 18 枚から置いた数。3 現場目で見直す（REVIEW_AT_THIRD_SITE）。

製品の答えの棚の道具（docs/verification/answer-shelf/wall_band_check.py）とは別に書いた（棚の道具を import しない）。
"""
from __future__ import annotations

import math
import os
import re
import statistics
import subprocess
import tempfile
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree as ET

READER_VERSION = 4   # 版 2（2026-11-15）: 取込の対応・読む頁・通り芯の記号の書き方・斜めの線・細い群の帯
                     # 版 3（2026-11-21）: 帯の厚さは幅に一番近い厚さ（中ほどは決めずに候補）・窓の外の帯の数と長さ
                     # 版 4（2026-11-22）: 図枠の縮尺を寸法の文字で確かめて採る・X と Y の対の記号を先に採る・
                     #   通り芯の記号の誤記 1 つを外して記録（意匠の平面詳細図で縮尺と通り芯を取り違えた）
PDFTOCAIRO_TIMEOUT_SECONDS = 60          # 頁ごとの時間の上限（床板の凡例の読みと同じ）
MAX_SVG_BYTES = 50 * 1024 * 1024         # 頁ごとの SVG の大きさの上限
MAX_SEGMENTS = 300_000                   # 頁ごとに数える線分の上限（超えたら帯を作らない）
MAX_BANDS = 300                          # 頁ごとに記録に残す帯の数の上限（超えた数は bands_omitted に残す）
MAX_EXCLUDED_SAMPLES = 12                # 外した帯の例を、理由ごとに残す数（数と長さは全部）
# 帯の幅が 2 つの厚さのどちらに近いかを決めない差（mm）。幅の読みの丸め（記録は 1mm 単位）と図面の座標の精度の分。
# 2 つの厚さへの距離の差がこれ以内なら、どちらとも決めずに候補を残す（2026-11-21 C1 (1)・decided.md）
THICKNESS_TIE_MM = 5.0
# 厚さの窓の外の帯を「壁リストに無い厚さの壁の手がかり」として数える最短の長さ（mm）。柱の縁と壁の面の線の組（柱の大きさ
# までの長さ）を数えない。窓の中の帯の「四角」の見分け（窓の上限の幅まで）より長くする（2026-11-21 C1 (1)・decided.md）
OUTSIDE_MIN_LENGTH_MM = 1200.0
AXIS_SLOPE = 0.02                        # 軸に平行とみなす傾き（線分の向きの判定。2% ＝ 約 1.1°）
WEIGHT_STEP = 0.01                       # 線の太さの群の刻み（pt）

# --- 2 現場から置いた数（3 現場目で見直す。外れた時は「帯を作らない」側へ倒れる。試験で確かめる）---
REVIEW_AT_THIRD_SITE = (
    "MAJOR_SHARE", "INDISTINCT_SHARE", "SERIES_MIN_LINES", "SERIES_OVERLAP",
)
# 躯体の線の太さ: 長さの 5% 以上を占める群のうち一番太い群（岐阜 2 階 0.48pt 10%・排水ピット 0.6pt 12%・
# 排水棟 1 階 0.6pt 8%。5% 未満の太い線は図枠・切断の印など）
MAJOR_SHARE = 0.05
# その群が全体の 5 割を超える頁は、ほとんどの線が同じ太さで、躯体を線の太さで見分けられない（公開環境の写しの
# 伏図 18 枚: 見分けられる頁の最大 40%・見分けられない頁の最小 68% の間）
INDISTINCT_SHARE = 0.50
# 階段の段・網掛け: 等間隔の線の並びとみなす本数（2 本は壁の 2 本の線と見分けられない）
SERIES_MIN_LINES = 3
# 並びとみなす重なり: 隣り合う帯が、長い方の帯の半分以上で重なる（階段の段・網掛けは同じ長さで並ぶ）。
# 岐阜 2 階: 腰壁 17.9m の面の線に、全高の壁の小片 1.2m の縁が付く所を並びにして、腰壁を外していた（2026-11-15）
SERIES_OVERLAP = 0.5

_NUMBER = r"-?\d+(?:\.\d+)?(?:e-?\d+)?"
WALL_FACE_NOTE = re.compile(r"腰壁面は、?(?:柱芯|通り芯|芯)より(\d[\d,]*)")
_FAMILY = {"GIR": "beam", "BEM": "beam", "FGB": "beam", "CAN": "beam", "WAL": "wall", "STL": "steel",
           "COL": "column", "FND": "foundation", "SLB": "slab"}


class WallBandError(Exception):
    """頁の線を読めない理由（帯を作らない。記録の reason に出す文）"""


# ---------------------------------------------------------------------------------------------
# 入力の形
# ---------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Segment:
    """頁の上の線分（pt・左上が原点）。dashed は破線の指定のある線"""
    x0: float
    y0: float
    x1: float
    y1: float
    width: float
    dashed: bool = False


@dataclass
class PageLines:
    """1 頁の線（頁の大きさ・軸に平行な線分・斜めの線の中点・塗りの外接の箱・線の太さごとの長さ）"""
    size: tuple[float, float]
    axis: list[Segment] = field(default_factory=list)
    diagonals: list[tuple[float, float]] = field(default_factory=list)   # 30〜60° の線の中点（網掛けの数）
    fills: list[tuple[float, float, float, float]] = field(default_factory=list)
    lengths: dict[float, float] = field(default_factory=dict)              # 線の太さ（0.01pt 刻み）→ 長さの合計
    weighted: list[tuple[float, float, float, float]] = field(default_factory=list)  # 全部の線分の (中点 x, 中点 y, 太さの群, 長さ)
    slanted: list[tuple[float, float, float, float]] = field(default_factory=list)   # 軸に平行でない線分の (中点 x, 中点 y, 太さの群, 長さ)
    slanted_lines: list[Segment] = field(default_factory=list)   # 軸に平行でない線分そのもの（軸組図の網掛けの向きを読む・elevation_walls）
    segments: int = 0

    def lengths_in(self, box: list[float]) -> dict[float, float]:
        """図の範囲の中（線分の中点が中）の、線の太さごとの長さの合計"""
        x0, y0, x1, y1 = box
        out: dict[float, float] = defaultdict(float)
        for mx, my, weight, length in self.weighted:
            if x0 <= mx <= x1 and y0 <= my <= y1:
                out[weight] += length
        return dict(out)


@dataclass(frozen=True)
class WallSchedule:
    """壁の厚さの出どころと、帯の脇の符号を見分ける符号表（正規化した符号 → 種類・幅）"""
    thicknesses: dict[str, float]                  # 壁の符号 → 厚さ（mm）。壁リストから
    types: dict[str, set[str]] = field(default_factory=dict)   # 符号 → 種類（GIR・WAL・STL…）
    widths: dict[str, float] = field(default_factory=dict)     # 符号 → 幅 b（mm）。梁の幅の見分けに使う
    variants: dict[str, tuple[float, ...]] = field(default_factory=dict)  # 階ごとに違う厚さ（同じ符号の全部の厚さ）

    def thickness_values(self, symbol: str) -> tuple[float, ...]:
        """その符号の全部の厚さ（階ごとに違う厚さも）"""
        if symbol in self.variants:
            return self.variants[symbol]
        value = self.thicknesses.get(symbol)
        return (value,) if value else ()

    def key(self) -> list[list[Any]]:
        """記録に残す壁リストの鍵（符号と厚さ）。後で壁リストが変わったかを見分ける"""
        return [[symbol, list(self.thickness_values(symbol))] for symbol in sorted(self.thicknesses)]


# ---------------------------------------------------------------------------------------------
# 線の読み（SVG の流し読み）
# ---------------------------------------------------------------------------------------------
def _matrix(text: str | None) -> tuple[float, ...]:
    match = re.match(r"\s*matrix\(([^)]*)\)", text or "")
    if not match:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    values = [float(v) for v in re.split(r"[ ,]+", match.group(1).strip()) if v]
    return tuple(values) if len(values) == 6 else (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _compose(outer: tuple[float, ...], inner: tuple[float, ...]) -> tuple[float, ...]:
    a, b, c, d, e, f = outer
    A, B, C, D, E, F = inner
    return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D, a * E + c * F + e, b * E + d * F + f)


def _apply(m: tuple[float, ...], x: float, y: float) -> tuple[float, float]:
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def _is_white(color: str) -> bool:
    text = color.strip().lower()
    if text in ("white", "#fff", "#ffffff"):
        return True
    parts = re.findall(r"([\d.]+)%", text)
    return len(parts) == 3 and all(float(v) >= 95.0 for v in parts)


def _points(tokens: list[str], m: tuple[float, ...]) -> list[tuple[str, tuple[float, float]]]:
    """path の d を (命令, 点) の並びにする（曲線は端点だけ。Z は始点に戻る印）"""
    out: list[tuple[str, tuple[float, float]]] = []
    i, start = 0, None
    while i < len(tokens):
        token = tokens[i]
        if token in ("M", "L") and i + 2 < len(tokens):
            point = _apply(m, float(tokens[i + 1]), float(tokens[i + 2]))
            if token == "M":
                start = point
            out.append((token, point))
            i += 3
        elif token == "C" and i + 6 < len(tokens):
            out.append(("C", _apply(m, float(tokens[i + 5]), float(tokens[i + 6]))))
            i += 7
        elif token == "Z":
            if start is not None:
                out.append(("Z", start))
            i += 1
        else:
            i += 1
    return out


def scan_svg(svg_path: Path) -> PageLines:
    """pdftocairo の SVG を流し読みし、線を集める。文字の形の定め（defs）の中は読まない。線分が上限を超えたら WallBandError"""
    stack: list[tuple[float, ...]] = [(1.0, 0.0, 0.0, 1.0, 0.0, 0.0)]
    dash_stack: list[str | None] = [None]
    page = PageLines(size=(0.0, 0.0))
    lengths: dict[float, float] = defaultdict(float)
    in_defs = 0
    for event, element in ET.iterparse(str(svg_path), events=("start", "end")):
        tag = element.tag.rsplit("}", 1)[-1]
        if event == "start":
            stack.append(_compose(stack[-1], _matrix(element.attrib.get("transform"))))
            dash_stack.append(element.attrib.get("stroke-dasharray", dash_stack[-1]))
            if tag == "defs":
                in_defs += 1
            elif tag == "svg" and page.size == (0.0, 0.0):
                view = [float(v) for v in re.split(r"[ ,]+", element.attrib.get("viewBox", "0 0 0 0").strip()) if v]
                if len(view) == 4:
                    page.size = (view[2], view[3])
            elif tag == "path" and not in_defs:
                m = stack[-1]
                tokens = re.findall(r"[MLCZ]|" + _NUMBER, element.attrib.get("d", ""))
                fill = element.attrib.get("fill", "none")
                stroked = element.attrib.get("stroke", "none") != "none"
                points = _points(tokens, m)
                if fill not in ("none", "") and not _is_white(fill) and len(points) >= 3:
                    # 1 つの塗りの path に複数の形（M で始まる部分）がある書き出しでは、形ごとに外接の箱を作る
                    # （階の壁の切り口を 1 つの path にまとめる CAD がある・2026-11-15 レビュー）
                    shape: list[tuple[float, float]] = []
                    for command, point in points + [("M", (0.0, 0.0))]:
                        if command == "M" and shape:
                            if len(shape) >= 3:
                                xs, ys = [p[0] for p in shape], [p[1] for p in shape]
                                page.fills.append((min(xs), min(ys), max(xs), max(ys)))
                            shape = []
                        shape.append(point)
                if stroked:
                    scale = math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
                    width = round(float(element.attrib.get("stroke-width") or 1.0) * scale, 3)
                    dash = dash_stack[-1]
                    dashed = bool(dash) and dash != "none"
                    previous = None
                    for command, point in points:
                        if command != "M" and previous is not None:
                            _add_segment(page, lengths, previous, point, width, dashed)
                        previous = point
                    if page.segments > MAX_SEGMENTS:
                        raise WallBandError(f"頁の線が多すぎる（{MAX_SEGMENTS:,} 本を超える）")
        else:
            if tag == "defs":
                in_defs -= 1
            stack.pop()
            dash_stack.pop()
            element.clear()      # 読んだ要素は捨てる（大きな頁でも手元に溜めない）
    page.lengths = dict(lengths)
    return page


def _add_segment(page: PageLines, lengths: dict[float, float], a: tuple[float, float], b: tuple[float, float],
                 width: float, dashed: bool) -> None:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length <= 0:
        return
    page.segments += 1
    weight = _weight_class(width)
    lengths[weight] += length
    page.weighted.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, weight, length))
    if abs(dy) <= AXIS_SLOPE * abs(dx) or abs(dx) <= AXIS_SLOPE * abs(dy):
        page.axis.append(Segment(a[0], a[1], b[0], b[1], width, dashed))
        return
    page.slanted.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, weight, length))
    page.slanted_lines.append(Segment(a[0], a[1], b[0], b[1], width, dashed))
    angle = math.degrees(math.atan2(abs(dy), abs(dx)))
    if 30.0 <= angle <= 60.0:
        page.diagonals.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))


def _weight_class(width: float) -> float:
    """線の太さの群（0.01pt 刻み）。躯体の線の太さの判定と、線を組む時の「同じ太さ」に同じ刻みを使う"""
    return round(round(width / WEIGHT_STEP) * WEIGHT_STEP, 3)


def lines_from_segments(size: tuple[float, float], segments: Iterable[Segment],
                        fills: Iterable[tuple[float, float, float, float]] = ()) -> PageLines:
    """線分の一覧から PageLines を作る（試験と、SVG を使わない呼び出し用）"""
    page = PageLines(size=size)
    lengths: dict[float, float] = defaultdict(float)
    for s in segments:
        _add_segment(page, lengths, (s.x0, s.y0), (s.x1, s.y1), s.width, s.dashed)
    page.fills = list(fills)
    page.lengths = dict(lengths)
    return page


# ---------------------------------------------------------------------------------------------
# 物差し
# ---------------------------------------------------------------------------------------------
def structural_weight(lengths: dict[float, float]) -> dict[str, Any]:
    """躯体の線の太さ（頁の中の相対）。{"weight": pt | None, "share": %, "classes": [[pt, %]], "reason": 文}"""
    total = sum(lengths.values())
    if total <= 0:
        return {"weight": None, "classes": [], "reason": "線の無い頁（画像の図面など）"}
    classes = sorted((weight, length / total) for weight, length in lengths.items())
    listed = [[weight, round(share * 100, 1)] for weight, share in classes if share >= 0.005]
    major = [(weight, share) for weight, share in classes if share >= MAJOR_SHARE]
    if not major:
        return {"weight": None, "classes": listed, "reason": f"長さの {round(MAJOR_SHARE * 100)}% 以上を占める線の群が無い"}
    weight, share = max(major)
    if share > INDISTINCT_SHARE:
        return {"weight": None, "classes": listed, "share": round(share * 100, 1),
                "reason": f"一番太い群 {weight}pt が線の長さの {round(share * 100)}%（線の太さで躯体を見分けられない）"}
    out = {"weight": weight, "classes": listed, "share": round(share * 100, 1)}
    thinner = [item for item in major if item[0] < weight]
    if thinner:
        # 2 番目に太い群（長さ 5% 以上）。この太さの 2 本線の帯は候補にせず、数と長さを残す（直し 4・排水処理棟の W15A は
        # 0.36pt で、ほかの壁 0.6pt より細い。候補にした時の得と誤りを棚で数えてから決める）
        out["second"] = max(thinner)[0]
    return out


_LABEL = re.compile(r"^([A-Za-z]{0,3})(\d{1,3})([a-z]?)$")
_LETTER = re.compile(r"^([A-Z])['’]?$")
IROHA = "いろはにほへとちりぬるをわかよたれそつねならむうゐのおくやまけふこえてあさきゆめみしゑひもせす"
# 数字だけ・英字 1 字・いろはの通り芯の記号（2026-11-15 壁打ちの直し 2）。寸法の文字（「75」「105」）や断面の印と
# 分けるため、数字だけは番号 DIGIT_LABEL_MAX まで、どれも並びの半分以上が 1 ずつ進む物だけを通り芯にする
DIGIT_LABEL_MAX = 60
LABEL_GAP_SIZES = 2.5      # 頭の文字の無い記号の間は、記号の字の幅（縦一列は高さ）のこの倍より離れる（注記の「イ・ロ・ハ」と分ける）
LABEL_KIND_NAMES = {"#数字": "数字だけ", "#英字": "英字 1 字", "#いろは": "いろは"}


def _label_key(text: str) -> tuple[str, int] | None:
    """通り芯の記号の候補の（書き方の種類, 並びの番号）。頭の文字つき（X1・XA5・Y2a）は頭の文字、数字だけは「#数字」、
    英字 1 字（A・B…）は「#英字」、いろは（い・ろ・は／イ・ロ・ハ）は「#いろは」。候補でなければ None"""
    match = _LABEL.match(text)
    if match:
        return (match.group(1).upper() or "#数字"), int(match.group(2))
    match = _LETTER.match(text)
    if match:
        return "#英字", ord(match.group(1)) - ord("A") + 1
    plain = unicodedata.normalize("NFKC", text).strip()
    if len(plain) == 1:
        hira = chr(ord(plain) - 0x60) if "ァ" <= plain <= "ヶ" else plain
        if hira in IROHA:
            return "#いろは", IROHA.index(hira) + 1
    return None


def _plain_kind_ok(kind: str, numbers: list[int], positions: list[float], sizes: list[float]) -> bool:
    """頭の文字の無い書き方（数字だけ・英字・いろは）は、番号が重ならずに順に進み、並びの半分以上が 1 ずつ進み、
    隣の記号と字の幅の LABEL_GAP_SIZES 倍より離れる物だけ。数字だけは番号の上限も見る（寸法の文字・部屋の番号と分ける）"""
    if not kind.startswith("#"):
        return True
    if kind == "#数字" and max(numbers) > DIGIT_LABEL_MAX:
        return False
    steps = [b - a for a, b in zip(numbers, numbers[1:])]
    if not steps or not (all(step > 0 for step in steps) or all(step < 0 for step in steps)):
        return False
    if sum(1 for step in steps if abs(step) == 1) * 2 < len(steps):
        return False
    return all(b - a > LABEL_GAP_SIZES * max(sa, sb)
               for (a, sa), (b, sb) in zip(zip(positions, sizes), list(zip(positions, sizes))[1:]))


def grid_label_lines(tokens: list[tuple[str, float, float, float, float]],
                     exclude: set[str]) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    """通り芯の記号の並び（横一列の記号 → 縦の通り芯・縦一列の記号 → 横の通り芯）。[(記号, 位置の割合)] を位置の順で返す。
    名前（X・Y）ではなく並びの向きで決めるので、図を回して X の記号が縦に並ぶ図面（則武）も読む。見つからない時の理由は
    grid_label_reason"""
    x_labels, y_labels, _reason, _outliers = _grid_label_lines(tokens, exclude)
    return x_labels, y_labels


def _grid_label_lines(tokens, exclude):
    """通り芯の記号は、同じ書き方（頭の文字 X・XA・Y・YA…／数字だけ／英字／いろは）で、並びの順に番号が増える（減る）。
    梁・床の符号（b1・cb150b・S1）も縦や横に並ぶことがあるので、書き方ごとに並びを探し、番号が順に並ぶ物だけを採る
    （2026-11-15: 基準の 157 部材の図で、梁の符号の縦の並びを Y の通り芯と取り違えた）。符号表の符号（exclude）は外す。
    横一列と縦一列が同じ書き方の時は、どちらの向きの通り芯か決められないので読まない（理由を返す）"""
    from src.services.member_schedule_service import normalize_symbol

    groups: dict[str, list[tuple[str, int, float, float, float, float]]] = defaultdict(list)
    for text, cx, cy, w, h in tokens:
        key = _label_key(text)
        if key is None or normalize_symbol(text) in exclude:
            continue
        groups[key[0]].append((text, key[1], cx, cy, w, h))

    def repeats(items, row, row_across: float, across: int, along: int) -> int:
        """並びの記号のうち、図の反対の端（並びの向きの同じ位置・別の行）にも同じ記号がある数"""
        return sum(1 for text, (_n, position, _s) in row
                   if any(item[0] == text and abs(item[along] - position) <= 0.008 and abs(item[across] - row_across) > 0.05
                          for item in items))

    def candidates(across: int, along: int) -> list[tuple[tuple[int, int], str, list[tuple[str, float]], float, str | None]]:
        """書き方ごとに、across の向きにそろう（頁の 0.8% の中）並びで、番号が順に並ぶ物の候補（順位・書き方・記号・行の位置）"""
        found = []
        seen: set[tuple[str, tuple]] = set()
        for prefix, items in groups.items():
            ordered = sorted(items, key=lambda item: item[across])
            start = 0
            for end in range(len(ordered)):
                while ordered[end][across] - ordered[start][across] > 0.008:
                    start += 1
                line: dict[str, tuple[int, float, float]] = {}
                for text, number, *position in ordered[start:end + 1]:
                    # position = [cx, cy, w, h]。並びの向きの位置と、その向きの字の大きさ
                    line.setdefault(text, (number, position[along - 2], position[along]))
                row = sorted(line.items(), key=lambda kv: kv[1][1])
                numbers = [n for _t, (n, _p, _s) in row]
                steps = [b - a for a, b in zip(numbers, numbers[1:])]
                monotonic = all(step >= 0 for step in steps) or all(step <= 0 for step in steps)
                outlier: str | None = None
                if not monotonic and not prefix.startswith("#"):
                    rescued = _drop_one_misnumbered(row)
                    if rescued is not None:
                        row, outlier = rescued
                        numbers = [n for _t, (n, _p, _s) in row]
                        monotonic = True
                if len(row) < 2 or len(set(numbers)) < 2 or not monotonic:
                    continue
                if not _plain_kind_ok(prefix, numbers, [p for _t, (_n, p, _s) in row], [s for _t, (_n, _p, s) in row]):
                    continue
                labels = tuple((text, position) for text, (_n, position, _s) in row)
                if (prefix, labels) in seen:
                    continue             # ずらした窓で同じ並び（同じ記号の組）は 1 つにまとめる
                seen.add((prefix, labels))
                row_across = statistics.median(item[across] for item in ordered[start:end + 1])
                found.append(((len(row), repeats(items, row, row_across, across, along)), prefix, list(labels), row_across,
                              outlier))
        found.sort(key=lambda c: c[0], reverse=True)
        return found

    def outside(row_across: float, labels: list[tuple[str, float]]) -> bool:
        """記号の行が、反対の向きの通り芯の並びの外（図の外）にある"""
        positions = [position for _text, position in labels]
        return row_across < min(positions) - 0.005 or row_across > max(positions) + 0.005

    # 横一列（同じ高さ cy）に並ぶ記号 → 縦の通り芯の位置は cx。縦一列（同じ横位置 cx）に並ぶ記号 → 横の通り芯の位置は cy。
    # 通り芯の記号は図の外（反対の向きの通り芯の並びの外）に書くので、互いに外にある組の中で順位の高い組を採る
    # （則武: 図の中の基礎梁の符号 FG3・FG4 の並びを、Y1・Y2 と同じ数・両端の記号で取り違えた）。数が多く、同じ数なら
    # 図の反対の端にも同じ記号がある並び
    rows, columns = candidates(3, 2), candidates(2, 3)
    pairs = [(x[0], y[0], x, y) for x in rows for y in columns
             if x[1] != y[1] and outside(x[3], y[2]) and outside(y[3], x[2])]
    if pairs:
        # 頭の文字つきの書き方の向きの数（通り芯と分かる書き方）→ 記号の数の合計 → 両端の記号の順。注記の番号の
        # 縦の並び（1〜10）が Y1〜Y5 に数で勝たないようにする（2026-11-15 レビュー）
        # 頭の文字が X と Y の対（X・Y／XA・YA）の組は、その次に先にする（意匠図の壁種別記号 L1・L4a・L6a が図の両端に
        # 繰り返され、YA5〜YA7 と同じ数で「反対の端にも同じ記号」の順位で勝った・岐阜の平面詳細図 2026-11-22）
        _xr, _yr, x_best, y_best = max(pairs, key=lambda item: (
            (not item[2][1].startswith("#")) + (not item[3][1].startswith("#")),
            _xy_pair(item[2][1], item[3][1]),
            item[0][0] + item[1][0], item[0], item[1]))
    else:
        x_best, y_best = (rows[0] if rows else None), (columns[0] if columns else None)
    x_prefix, x_labels = (x_best[1], x_best[2]) if x_best else ("", [])
    y_prefix, y_labels = (y_best[1], y_best[2]) if y_best else ("", [])
    outliers = [best[4] for best in (x_best, y_best) if best and best[4]]
    if x_labels and y_labels and x_prefix == y_prefix:
        kind = LABEL_KIND_NAMES.get(x_prefix, f"頭の文字「{x_prefix}」")
        return [], [], (f"縦と横の通り芯の記号が同じ書き方（{kind}）で、どちらの向きの通り芯か決められない"
                         "（横一列の記号と縦一列の記号が別の書き方の図面だけ読む）"), []
    if len(x_labels) < 2 or len(y_labels) < 2:
        missing = "横一列（縦の通り芯）" if len(x_labels) < 2 else "縦一列（横の通り芯）"
        return [], [], f"通り芯の記号の{missing}の並び（2 つ以上・番号が順に並ぶ）が見つからない", []
    return x_labels, y_labels, None, outliers


def _xy_pair(a: str, b: str) -> bool:
    """2 つの記号の頭の文字が X と Y の対（X・Y／XA・YA）"""
    return {a[:1], b[:1]} == {"X", "Y"} and a[1:] == b[1:]


def _drop_one_misnumbered(row: list[tuple[str, tuple[int, float, float]]]) \
        -> tuple[list[tuple[str, tuple[int, float, float]]], str] | None:
    """位置の順の記号の並びで、1 つだけ番号の合わない記号（図面の誤記。岐阜の平面詳細図 51 頁は XA12 の位置に XA16）を外す。
    外した残りが 3 つ以上で、位置の順に 1 ずつ（外した記号の場所も 1 つと数えて）進む時だけ。外し方が 1 通りに決まらなければ
    None（番号の飛ぶ梁の符号の並びを通り芯にしない守りはそのまま）"""
    if len(row) < 4:
        return None
    found = []
    for skip in range(len(row)):
        slots = [i for i in range(len(row)) if i != skip]
        numbers = [row[i][1][0] for i in slots]
        for step in (1, -1):
            if all(n - numbers[0] == step * (slot - slots[0]) for n, slot in zip(numbers, slots)):
                found.append(skip)
                break
    if len(found) != 1:
        return None
    return [item for i, item in enumerate(row) if i != found[0]], row[found[0]][0]


def page_grid(words: list[dict[str, Any]], size: tuple[float, float],
              column_symbols: set[str] | None = None,
              labels: tuple[list, list, str | None] | None = None) -> dict[str, Any] | None:
    """頁の上の通り芯（記号の文字の位置・pt）と、図の範囲（通り芯の記号の位置の内側）。見つからなければ None。

    X の記号（横一列）は縦の通り芯の位置、Y の記号（縦一列）は横の通り芯の位置。図の範囲は、記号の並びの
    両端の列（上下の X の記号の行・左右の Y の記号の列）の内側。記号が片側だけの時は、反対側へ同じ距離をとる。
    """
    from src.services.drawing_text_reading import _tokens

    tokens = _tokens(words)
    x_labels, y_labels, _reason, _outliers = labels if labels is not None else _grid_label_lines(tokens, column_symbols or set())
    if len(x_labels) < 2 or len(y_labels) < 2:
        return None
    width, height = size
    xs = {label: ratio * width for label, ratio in x_labels}
    ys = {label: ratio * height for label, ratio in y_labels}
    # 記号の行（X の記号が書かれた高さ）と列（Y の記号が書かれた横位置）を、同じ文字の全部の出どころから集める
    rows = _label_rows([(text, cy * height) for text, cx, cy, _w, _h in tokens if text in xs], len(xs), 0.008 * height)
    columns = _label_rows([(text, cx * width) for text, cx, cy, _w, _h in tokens if text in ys], len(ys), 0.008 * width)
    line_x0, line_x1 = min(xs.values()), max(xs.values())
    line_y0, line_y1 = min(ys.values()), max(ys.values())

    def extent(marks: list[float], low: float, high: float) -> tuple[float, float] | None:
        """記号の列の位置から、図の範囲の両端。列が通り芯の外の片側だけなら、反対側へ同じ距離"""
        before = [m for m in marks if m < low]
        after = [m for m in marks if m > high]
        if before and after:
            return max(before), min(after)
        if before:
            return max(before), high + (low - max(before))
        if after:
            return low - (min(after) - high), min(after)
        return None

    box_x = extent(columns, line_x0, line_x1)
    box_y = extent(rows, line_y0, line_y1)
    if box_x is None or box_y is None:
        return None
    return {"x": xs, "y": ys, "box": [round(box_x[0], 2), round(box_y[0], 2), round(box_x[1], 2), round(box_y[1], 2)]}


def _label_rows(marks: list[tuple[str, float]], names: int, band: float) -> list[float]:
    """記号の行（横の行なら高さ・縦の列なら横位置）。記号の名前の半分以上（2 つ以上）が幅 band の中に並ぶ所だけ。
    注記や詳細図の題の中の同じ文字（「XA4+1490 軸組」など）を行にしない"""
    ordered = sorted(marks, key=lambda item: item[1])
    rows: list[float] = []
    start = 0
    need = max(2, math.ceil(names * 0.5))
    while start < len(ordered):
        end = start
        while end + 1 < len(ordered) and ordered[end + 1][1] - ordered[start][1] <= band:
            end += 1
        group = ordered[start:end + 1]
        if len({text for text, _ in group}) >= need:
            rows.append(statistics.median(position for _text, position in group))
        start = end + 1
    return rows


def grid_line_extent(page: PageLines, grid: dict[str, Any], near_pt: float = 0.3) -> list[float] | None:
    """通り芯の線（記号の位置にある線）の端から決めた図の範囲 [x0, y0, x1, y1]（pt）。

    縦の通り芯（X の記号）の位置にある縦の線分の上下の端と、横の通り芯（Y の記号）の位置にある横の線分の左右の端。
    通り芯は図の外まで伸び、端に記号の丸が付く。記号が片側だけの頁でも、線の反対側の端で図の範囲が決まる。
    線が見つからない向きがあれば None（記号の位置の範囲のまま）。near_pt: 記号の中心と線の位置の差の許し"""
    xs, ys = list(grid["x"].values()), list(grid["y"].values())
    tops, bottoms, lefts, rights = [], [], [], []
    for s in page.axis:
        if abs(s.x1 - s.x0) <= abs(s.y1 - s.y0):          # 縦の線分
            x = (s.x0 + s.x1) / 2
            if any(abs(x - gx) <= near_pt for gx in xs):
                tops.append(min(s.y0, s.y1))
                bottoms.append(max(s.y0, s.y1))
        else:
            y = (s.y0 + s.y1) / 2
            if any(abs(y - gy) <= near_pt for gy in ys):
                lefts.append(min(s.x0, s.x1))
                rights.append(max(s.x0, s.x1))
    if not (tops and lefts):
        return None
    return [round(min(lefts), 2), round(min(tops), 2), round(max(rights), 2), round(max(bottoms), 2)]


def page_scale(grid: dict[str, Any], words: list[dict[str, Any]], size: tuple[float, float]) -> dict[str, Any] | None:
    """縮尺（mm/pt）を、通り芯の間の寸法の文字から決める（読取の通り芯の決め方と同じ部品）。決まらなければ None"""
    from src.services.label_anchored_extraction_service import LabelAnchoredExtractionService

    x_pixels = sorted(grid["x"].items(), key=lambda kv: kv[1])
    y_pixels = sorted(grid["y"].items(), key=lambda kv: kv[1])
    found = LabelAnchoredExtractionService.grid_lines(x_pixels, y_pixels, words, size)
    if found is None:
        return None
    _x, _y, info = found
    return {"mm_per_pt": info["mm_per_pixel"], "supporting_spans": info["supporting_spans"], "spans": info["spans"]}


def title_dimension_support(grid: dict[str, Any], words: list[dict[str, Any]], size: tuple[float, float],
                            titles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """図枠の縮尺ごとに、その縮尺で通り芯の間の長さに合う（SCALE_AGREEMENT の中）寸法の文字がある間の数と、合った比の中央値。

    寸法の文字の多い頁（平面詳細図: 間ごとに 50〜160 の寸法）では、文字だけの多数決（page_scale）は同じ数の間で成り立つ比が
    いくつもでき、外れた比を採る（岐阜の意匠図 56 頁は 12 の比が全部の間で成り立った）。図枠の縮尺が寸法の文字でも確かめ
    られれば、2 つの出どころが合う値として choose_scale が採る"""
    from src.services.label_anchored_extraction_service import LabelAnchoredExtractionService

    if not titles:
        return []
    x_pixels = sorted(grid["x"].items(), key=lambda kv: kv[1])
    y_pixels = sorted(grid["y"].items(), key=lambda kv: kv[1])
    pairs = LabelAnchoredExtractionService.dimension_spans(x_pixels, y_pixels, words, size)
    out = []
    for title in titles:
        ratios = []
        for _axis, _index, gap, between in pairs:
            fitting = [value / gap for value in between if _agree(value / gap, title["mm_per_pt"])]
            if fitting:
                ratios.append(min(fitting, key=lambda ratio: abs(ratio - title["mm_per_pt"])))
        out.append({"text": title["text"], "title_mm_per_pt": title["mm_per_pt"], "supporting_spans": len(ratios),
                    "spans": len(pairs), "mm_per_pt": round(statistics.median(ratios), 4) if ratios else None})
    return out


TITLE_SUPPORT_SHARE = 0.5   # 図枠の縮尺を寸法の文字で確かめたとみなす、合う寸法の文字のある間の割合（2 つ以上）


def _title_confirmed(support: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """寸法の文字で確かめられた図枠の縮尺（間の TITLE_SUPPORT_SHARE 以上・2 つ以上）。2 つの縮尺が同じ数で並べば None"""
    enough = [s for s in support or []
              if s["mm_per_pt"] is not None and s["supporting_spans"] >= max(2, math.ceil(s["spans"] * TITLE_SUPPORT_SHARE))]
    if not enough:
        return None
    enough.sort(key=lambda s: s["supporting_spans"], reverse=True)
    if len(enough) > 1 and enough[1]["supporting_spans"] == enough[0]["supporting_spans"]:
        return None
    return enough[0]


SCALE_TEXT = re.compile(r"(?:(A[0-4])\s*[:：=]\s*)?(?:S\s*=\s*)?(?<![\d./])1\s*[/:：]\s*(\d{2,4})(?![\d/:：])")
SLOPE_WORDS = re.compile(r"勾配")
MM_PER_PT_ON_PAPER = 25.4 / 72.0                  # 紙の上の 1pt（mm）
PAPER_LONG_SIDE_PT = {"A4": 842.0, "A3": 1191.0, "A2": 1684.0, "A1": 2384.0, "A0": 3370.0}
SCALE_AGREEMENT = 0.04                           # 寸法の文字の縮尺と図枠の縮尺が合うとみなす差（通り芯の寸法の読みと同じ 4%）


def paper_size(size: tuple[float, float]) -> str | None:
    """頁の大きさ（pt）から用紙の名前（長い辺が 2% の中で合う物）"""
    long_side = max(size)
    return next((name for name, side in PAPER_LONG_SIDE_PT.items() if abs(long_side - side) <= 0.02 * side), None)


def title_scales(words: list[dict[str, Any]], size: tuple[float, float]) -> list[dict[str, Any]]:
    """図枠・図の題の縮尺の文字（「A3：1/400」「1/100」「S=1:50」）から、この頁の大きさでの mm/pt。
    用紙の名前つきの文字は、この頁の用紙と同じ物だけを採る（「A1：1/200」は A3 の頁では使わない）"""
    paper = paper_size(size)
    found: dict[float, str] = {}
    for line in _lines_of(_pair_paper_scales(words, size)):
        text = unicodedata.normalize("NFKC", line).replace(" ", "")
        for match in SCALE_TEXT.finditer(text):
            if match.group(1) and match.group(1) != paper:
                continue
            if SLOPE_WORDS.search(text[max(0, match.start() - 6):match.start()]):
                continue           # 「水勾配 1/100」は縮尺でない（2026-11-15 レビュー）
            denominator = int(match.group(2))
            found.setdefault(round(denominator * MM_PER_PT_ON_PAPER, 4), match.group(0))
    return [{"mm_per_pt": value, "text": text} for value, text in sorted(found.items())]


PAPER_WORD = re.compile(r"^(A[0-4])\s*[:：=]?$")
SCALE_WORD = re.compile(r"^(?:S\s*=\s*)?1\s*[/:：]\s*\d{2,4}$")
PAPER_SCALE_GAP_HEIGHTS = 6.0     # 用紙の名前と縮尺を組にする、右への隙間の上限（字の高さの倍）


def _pair_paper_scales(words: list[dict[str, Any]], size: tuple[float, float]) -> list[dict[str, Any]]:
    """図枠で用紙の名前と縮尺を離して書く形（「A1：」「A3：」の右に間をあけて「1/100」「1/200」を 2 段に）を、
    1 つの語「A1：1/100」にまとめる。同じ行（高さの差が字の高さの半分の中）で右に PAPER_SCALE_GAP_HEIGHTS の中の
    いちばん近い縮尺だけ。まとまらない語はそのまま（岐阜の意匠図・2026-11-22）"""
    def box(item: dict[str, Any]) -> list[float] | None:
        value = item.get("bbox_2d")
        return list(value) if isinstance(value, (list, tuple)) and len(value) == 4 else None

    def word_text(item: dict[str, Any]) -> str:
        return unicodedata.normalize("NFKC", str(item.get("text") or "")).strip()

    papers = [i for i, item in enumerate(words) if box(item) and PAPER_WORD.match(word_text(item))]
    scales = [i for i, item in enumerate(words) if box(item) and SCALE_WORD.match(word_text(item))]
    if not papers or not scales:
        return words
    used: set[int] = set()
    merged: list[dict[str, Any]] = []
    for i in papers:
        x0, y0, x1, y1 = box(words[i])
        height = (y1 - y0) * size[1]                     # pt
        best = None
        for j in scales:
            if j in used:
                continue
            a0, b0, a1, b1 = box(words[j])
            gap = (a0 - x1) * size[0]                      # pt
            rise = abs((b0 + b1) / 2 - (y0 + y1) / 2) * size[1]
            if rise <= 0.5 * height and 0 <= gap <= PAPER_SCALE_GAP_HEIGHTS * height:
                if best is None or gap < best[0]:
                    best = (gap, j)
        if best is not None:
            j = best[1]
            used.update((i, j))
            a0, b0, a1, b1 = box(words[j])
            merged.append({"text": f"{word_text(words[i]).rstrip(':：=')}：{word_text(words[j])}",
                           "bbox_2d": [x0, min(y0, b0), a1, max(y1, b1)]})
    if not merged:
        return words
    return [item for k, item in enumerate(words) if k not in used] + merged


# 取込の対応（page_frames）を縮尺の主にする条件（2026-11-15 壁打ちの直し 1）:
#   - 頁の柱・基礎の箱から、通り芯の名前つき（import_grid）か、柱・基礎 3 本以上の当てはめ（import_points）で取り戻せる
#   - 横と縦の縮尺が SCALE_AGREEMENT の中で合う
#   - 当てはめの外れ（m）が躯体の線 FRAME_RESIDUAL_LINES 本分の中（取込が線の上に部材を置いた）
#   - ほかの出どころ（寸法の文字・図枠の縮尺）があれば、少なくとも 1 つと合う（3 つが食い違う時は取込を黙って信じない）
# 外れが線の太さを超える取込（AI が頁の画像から読んだ古い取込の大まかな箱）は、ほかの出どころの食い違いを決める時の
# 3 つ目の値にだけ使う（import_approx）。
FRAME_RESIDUAL_LINES = 1.0


def frame_measures(frame: dict[str, Any], size: tuple[float, float]) -> dict[str, Any]:
    """取込の対応（page_frames の 1 頁分）から、頁の縮尺（mm/pt）と頁の上の通り芯の位置（pt）。
    使えない時は usable False と理由（帯は頁の文字の出どころで読む）"""
    width, height = size
    out: dict[str, Any] = {"source": frame.get("source"), "points": frame.get("points"),
                           "members": frame.get("members"), "from_deleted": bool(frame.get("from_deleted"))}
    if not frame.get("source"):
        return {**out, "usable": False,
                "reason": "取り込んだ部材に、図面と建物の位置の対応を取り戻せる柱・基礎が足りない"}
    scales: dict[str, float] = {}
    residuals: list[float] = []
    for axis, dim in (("x", width), ("y", height)):
        fit = frame.get("fit_" + axis) or {}
        if fit.get("slope") and dim > 0:
            scales[axis] = abs(float(fit["slope"])) * 1000.0 / dim
            residuals.append(float(fit.get("residual_m") or 0.0) * 1000.0)
    out["mm_per_pt_axes"] = {axis: round(value, 4) for axis, value in scales.items()}
    out["residual_mm"] = round(max(residuals), 1) if residuals else None
    if not scales:
        return {**out, "usable": False, "reason": "取り込んだ柱の頁の上の広がりが狭く、縮尺が決まらない"}
    if len(scales) == 2 and abs(scales["x"] - scales["y"]) > SCALE_AGREEMENT * max(scales.values()):
        return {**out, "usable": False,
                "reason": f"取込の対応の横と縦の縮尺が合わない（横 {scales['x']:.2f}・縦 {scales['y']:.2f}mm/pt）"}
    out["mm_per_pt"] = round(statistics.fmean(scales.values()), 4)
    out["usable"] = True
    if frame.get("source") == "import_grid" and frame.get("x") and frame.get("y"):
        out["grid"] = {"x": {str(label): float(ratio) * width for label, ratio in frame["x"].items()},
                       "y": {str(label): float(ratio) * height for label, ratio in frame["y"].items()}}
    return out


def _agree(value: float, reference: float) -> bool:
    return abs(value - reference) <= SCALE_AGREEMENT * reference


def choose_scale(imported: dict[str, Any] | None, text_scale: dict[str, Any] | None,
                 titles: list[dict[str, Any]], weight_pt: float, paper: str | None,
                 title_support: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], str | None]:
    """縮尺を、取込の対応・寸法の文字・図枠の縮尺の文字を照らして 1 つ決める（純な関数）。

    戻り値 (scale, 理由)。理由が None でなければ決めない（scale_conflict か no_scale・scale に全部の値を残す）。
      1. 取込の対応が線の上（外れが躯体の線の中）: ほかの出どころが無いか、1 つでも合えば取込の値。取込だけが外れ、
         寸法の文字と図枠が合う時は文字の値（import_disagrees の印。取込の部材の位置の誤りの疑いの材料）
      2. そうでなければ寸法の文字: 図枠の縮尺が無いか合えば文字の値。合わない時は、大まかな取込が文字か図枠の
         どちらかと合えば、合った 2 つの側（文字の値・図枠の値）。どれも合わなければ決めない
         それでも決まらない時、図枠の縮尺が寸法の文字で確かめられれば（title_support・間の半分以上）、その値（title_text）。
         文字だけの多数決は寸法の多い頁で外れた比を採るので、図枠と寸法の文字の 2 つが合う値を先にする（2026-11-22）
      3. 寸法の文字も無い: 大まかな取込と図枠の縮尺が合えば図枠の値。ほかは決めない"""
    exact = approx = None
    if imported and imported.get("usable"):
        residual = imported.get("residual_mm")
        line_mm = weight_pt * imported["mm_per_pt"] * FRAME_RESIDUAL_LINES
        if residual is not None and residual <= line_mm:
            exact = imported["mm_per_pt"]
        else:
            approx = imported["mm_per_pt"]
    text = text_scale["mm_per_pt"] if text_scale else None
    record: dict[str, Any] = {"paper": paper, "title_scales": [t["text"] for t in titles],
                              "checks": {k: v for k, v in (("import", exact), ("import_approx", approx), ("text", text))
                                         if v is not None}}
    if text_scale:
        record.update({k: text_scale[k] for k in ("supporting_spans", "spans") if k in text_scale})

    def chosen(value: float, source: str) -> tuple[dict[str, Any], None]:
        agrees = [name for name, other in (("import", exact), ("import_approx", approx), ("text", text))
                  if other is not None and name != source and _agree(other, value)]
        agrees += [t["text"] for t in titles if _agree(value, t["mm_per_pt"])]
        return {**record, "mm_per_pt": value, "source": source, "agrees": agrees,
                "agrees_with_title": any(_agree(value, t["mm_per_pt"]) for t in titles)}, None

    if exact is not None:
        others = ([text] if text is not None else []) + [t["mm_per_pt"] for t in titles]
        if not others or any(_agree(exact, other) for other in others):
            return chosen(exact, "import")
        if text is not None and any(_agree(text, t["mm_per_pt"]) for t in titles):
            # 寸法の文字と図枠が合い、取込だけ外れる（取込の縮尺・位置の誤りの恐れ）。合った 2 つで読み、食い違いを残す
            scale, _none = chosen(text, "text")
            return {**scale, "import_disagrees": True}, None
    elif text is not None:
        if not titles and (approx is None or _agree(text, approx)):
            return chosen(text, "text")
        if any(_agree(text, t["mm_per_pt"]) for t in titles):
            return chosen(text, "text")
        if approx is not None and _agree(text, approx):
            return chosen(text, "text")
        title = next((t for t in titles if approx is not None and _agree(approx, t["mm_per_pt"])), None)
        if title is not None:
            return chosen(title["mm_per_pt"], "title")
        confirmed = _title_confirmed(title_support)
        if confirmed is not None and (approx is None or _agree(approx, confirmed["mm_per_pt"])):
            scale, _none = chosen(confirmed["mm_per_pt"], "title_text")
            return {**scale, "title_support": {"supporting_spans": confirmed["supporting_spans"],
                                               "spans": confirmed["spans"]}}, None
    else:
        title = next((t for t in titles if approx is not None and _agree(approx, t["mm_per_pt"])), None)
        if title is not None:
            return chosen(title["mm_per_pt"], "title")
        if approx is None and not titles:
            return record, "通り芯の間の寸法の文字から縮尺が決まらない"
        if approx is None:
            return record, "通り芯の間の寸法の文字から縮尺が決まらない（図枠の縮尺の文字だけでは決めない）"
        return record, (f"取込の対応は大まか（外れ {imported['residual_mm']:.0f}mm が躯体の線の太さを超える）で、"
                        "確かめる寸法の文字が無い")
    shown = []
    if exact is not None or approx is not None:
        shown.append(f"取込の部材の位置 {(exact or approx):.1f}mm/pt（柱 {imported.get('points')} 本・外れ "
                     f"{imported.get('residual_mm'):.0f}mm）")
    if text is not None:
        shown.append(f"寸法の文字 {text:.1f}mm/pt")
    shown += [f"図枠の縮尺 {t['text']}（{t['mm_per_pt']:.1f}mm/pt）" for t in titles]
    return {**record, "conflict": True}, "縮尺の読みが合わない: " + "・".join(shown)


GRID_AGREEMENT_PT = 1.0     # 頁の文字の通り芯と取込の通り芯が合うとみなす位置の差（pt。躯体の線 2 本分ほど）


def _add_text_only_lines(text_grid: dict[str, Any], grid: dict[str, Any]) -> list[str]:
    """頁の文字の通り芯のうち、取込の通り芯に無い名前を足す（足した名前を返す）"""
    from src.services.member_schedule_service import normalize_symbol

    added: list[str] = []
    for axis in ("x", "y"):
        known = {normalize_symbol(k) for k in grid[axis]}
        for label, position in text_grid[axis].items():
            if normalize_symbol(label) not in known:
                grid[axis][label] = position
                added.append(label)
    return added


def _grid_check(text_grid: dict[str, Any], grid: dict[str, Any]) -> dict[str, Any]:
    """頁の文字の通り芯と取込の通り芯の、同じ名前の頁の上の位置の差（pt）。名前は正規化して比べる"""
    from src.services.member_schedule_service import normalize_symbol

    out: dict[str, Any] = {"common": 0, "max_diff_pt": None, "text_only": [], "import_only": []}
    diffs: list[float] = []
    for axis in ("x", "y"):
        text = {normalize_symbol(k): v for k, v in text_grid[axis].items()}
        imported = {normalize_symbol(k): v for k, v in grid[axis].items()}
        for key in sorted(set(text) & set(imported)):
            diffs.append(abs(text[key] - imported[key]))
        out["text_only"] += sorted(set(text) - set(imported))
        out["import_only"] += sorted(set(imported) - set(text))
    out["common"] = len(diffs)
    out["max_diff_pt"] = round(max(diffs), 2) if diffs else None
    out["text_only"], out["import_only"] = out["text_only"][:12], out["import_only"][:12]
    return out


# 躯体の太さの線のうち、斜めの線の割合がこれを超える頁は注意を残す（2026-11-15 壁打ちの直し 5）。帯は軸に平行な
# 2 本線だけを読むので、斜めに振った建物・斜めの壁は読まない（読まなかった事を数で残す）
SLANTED_WARN = 0.10


def slanted_share(page: PageLines, box: list[float], weight: float) -> dict[str, Any]:
    """図の範囲の中の、躯体の太さ（weight の群）の線の長さのうち、軸に平行でない線の割合（0〜1）と長さ（pt）"""
    x0, y0, x1, y1 = box
    inside = lambda item: x0 <= item[0] <= x1 and y0 <= item[1] <= y1 and item[2] == weight  # noqa: E731
    total = sum(item[3] for item in page.weighted if inside(item))
    slanted = sum(item[3] for item in page.slanted if inside(item))
    return {"share": round(slanted / total, 4) if total > 0 else 0.0, "length_pt": round(slanted, 1)}


def _lines_of(words: list[dict[str, Any]]) -> list[str]:
    from src.services.drawing_text_reading import _lines, _tokens

    return _lines(_tokens(words))


def pick_windows(width_mm: float, windows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """帯の幅が入る窓のうち、厚さが幅に一番近い窓（2026-11-21 C1 (1)）。窓は厚さ ± 躯体の線 1 本分で、近い厚さの窓は
    重なる（壁 150・180・200 で幅 180 の帯は 150 の窓にも入る）。最初に入った窓ではなく、一番近い厚さを取る。
    一番近い厚さと次に近い厚さの距離の差が ``THICKNESS_TIE_MM`` 以内の時は、その全部を返す（どちらとも決めない）。
    どの窓にも入らない時は空"""
    inside = sorted((w for w in windows if w["low_mm"] <= width_mm <= w["high_mm"]),
                    key=lambda w: (abs(w["thickness_mm"] - width_mm), w["thickness_mm"]))
    if not inside:
        return []
    nearest = abs(inside[0]["thickness_mm"] - width_mm)
    return [w for w in inside if abs(w["thickness_mm"] - width_mm) - nearest <= THICKNESS_TIE_MM]


def thickness_windows(schedule: WallSchedule, weight_mm: float) -> list[dict[str, Any]]:
    """壁の厚さの窓（mm）。壁リストの厚さ ± 躯体の線 1 本分（線の芯を面に置くか、縁を置くかの差）。
    壁リストが無い時は窓が無い（符号の数字「W18」から厚さを決めない）"""
    windows: dict[float, list[str]] = defaultdict(list)
    for symbol in sorted(schedule.thicknesses):
        for thickness in schedule.thickness_values(symbol):
            if thickness and thickness > 0 and symbol not in windows[round(float(thickness), 1)]:
                windows[round(float(thickness), 1)].append(symbol)
    return [{"thickness_mm": t, "symbols": symbols, "low_mm": round(t - weight_mm, 1), "high_mm": round(t + weight_mm, 1)}
            for t, symbols in sorted(windows.items())]


def wall_face_offset(words: list[dict[str, Any]]) -> dict[str, Any] | None:
    """注記「腰壁面は、柱芯より 730 とする」の距離（mm）と文。2 通りに書かれていたら None（決められない）"""
    from src.services.drawing_text_reading import _lines, _note_text, _tokens

    found: dict[float, str] = {}
    for line in _lines(_tokens(words)):
        text = _note_text(unicodedata.normalize("NFKC", line))
        for match in WALL_FACE_NOTE.finditer(text):
            found.setdefault(float(match.group(1).replace(",", "")), match.group(0))
    if len(found) != 1:
        return None
    value, source = next(iter(found.items()))
    return {"mm": value, "source_text": source[:40]}


# ---------------------------------------------------------------------------------------------
# 帯
# ---------------------------------------------------------------------------------------------
@dataclass
class Line:
    """軸に平行な線（同じ位置・同じ太さ・同じ線の種類の線分を、長さの向きにつないだ物）"""
    orient: str        # "h"（横）・"v"（縦）
    at: float          # 横の線なら y、縦の線なら x（pt）
    lo: float
    hi: float
    width: float
    dashed: bool


def _join(page: PageLines, weight: float, only: bool = False) -> list[Line]:
    """躯体の太さ（以上。only なら その太さだけ）の軸に平行な線分を、位置（0.05pt）・太さ・線の種類ごとに長さの向きへ
    つなぐ（すき間は線の太さまで）"""
    groups: dict[tuple[str, float, float, bool], list[tuple[float, float]]] = defaultdict(list)
    positions: dict[tuple[str, float, float, bool], list[float]] = defaultdict(list)
    for s in page.axis:
        width = _weight_class(s.width)
        if width + 1e-9 < weight or (only and width > weight + 1e-9):
            continue
        # 束ねる鍵は 0.05pt 刻みの位置。線の位置は実際の位置の平均（丸めた位置で帯の幅を測ると 1/400 で最大 7mm ずれる）
        if abs(s.y1 - s.y0) <= abs(s.x1 - s.x0):
            at = (s.y0 + s.y1) / 2
            key = ("h", round(at / 0.05) * 0.05, width, s.dashed)
            groups[key].append((min(s.x0, s.x1), max(s.x0, s.x1)))
        else:
            at = (s.x0 + s.x1) / 2
            key = ("v", round(at / 0.05) * 0.05, width, s.dashed)
            groups[key].append((min(s.y0, s.y1), max(s.y0, s.y1)))
        positions[key].append(at)
    lines: list[Line] = []
    for key, spans in groups.items():
        orient, _rounded, width, dashed = key
        at = sum(positions[key]) / len(positions[key])
        spans.sort()
        cur = list(spans[0])
        for lo, hi in spans[1:]:
            if lo <= cur[1] + width:
                cur[1] = max(cur[1], hi)
            else:
                lines.append(Line(orient, at, cur[0], cur[1], width, dashed))
                cur = [lo, hi]
        lines.append(Line(orient, at, cur[0], cur[1], width, dashed))
    return lines


def _subtract(span: tuple[float, float], taken: list[tuple[float, float]]) -> list[tuple[float, float]]:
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


def _pair(lines: list[Line], low_pt: float, high_pt: float) -> list[dict[str, Any]]:
    """2 本の平行な同じ太さの線（間が low_pt〜high_pt）の重なる区間。各所で、組む相手はその所を覆う一番近い線。

    柱の縁のような短い線が一番近くにあっても、それが覆う所だけを取り、ほかの所は先の線と組む（棚の試しの直し 1）。
    太さの違う線（芯の線など）とは組まず、間にあっても数えない。"""
    found: list[dict[str, Any]] = []
    for orient in ("h", "v"):
        ordered = sorted((line for line in lines if line.orient == orient), key=lambda line: line.at)
        for i, a in enumerate(ordered):
            candidates = []
            for b in ordered[i + 1:]:
                gap = b.at - a.at
                if gap > high_pt:
                    break
                if gap < low_pt or abs(a.width - b.width) > WEIGHT_STEP / 2:
                    continue
                lo, hi = max(a.lo, b.lo), min(a.hi, b.hi)
                if hi > lo:
                    candidates.append((gap, b, lo, hi))
            taken: list[tuple[float, float]] = []
            for _gap, b, lo, hi in sorted(candidates, key=lambda c: c[0]):
                for f_lo, f_hi in _subtract((lo, hi), taken):
                    if f_hi > f_lo:
                        found.append({"orient": orient, "a": a, "b": b, "lo": f_lo, "hi": f_hi, "kind": "outline"})
                taken.append((lo, hi))
    return found


def _fill_bands(page: PageLines, low_pt: float, high_pt: float) -> list[dict[str, Any]]:
    """塗りの細長い形（壁の切り口を塗る描き方）。短い辺が幅の窓に入り、長い辺が短い辺より長い物。同じ形は 1 つ"""
    unique: dict[tuple, dict[str, Any]] = {}
    for x0, y0, x1, y1 in page.fills:
        w, h = x1 - x0, y1 - y0
        short, long_ = min(w, h), max(w, h)
        if not (low_pt <= short <= high_pt) or long_ <= short:
            continue
        horizontal = w >= h
        a, b = (y0, y1) if horizontal else (x0, x1)
        lo, hi = (x0, x1) if horizontal else (y0, y1)
        key = ("h" if horizontal else "v", round(a, 1), round(b, 1), round(lo, 1), round(hi, 1))
        unique.setdefault(key, {"orient": key[0], "a_at": a, "b_at": b, "lo": lo, "hi": hi, "kind": "fill"})
    return list(unique.values())


def _hatch_count(band: dict[str, Any], diagonals: list[tuple[float, float]]) -> int:
    lo, hi, a, b = band["lo"], band["hi"], band["a_at"], band["b_at"]
    if band["orient"] == "h":
        return sum(1 for x, y in diagonals if lo <= x <= hi and a <= y <= b)
    return sum(1 for x, y in diagonals if lo <= y <= hi and a <= x <= b)


def _series(bands: list[dict[str, Any]], tolerance_pt: float) -> set[int]:
    """等間隔の線の並び（階段の段・網掛け）に入る帯の番号。

    壁の面の線は、片側にしか壁が無い。同じ線が両側の帯（同じ幅・重なる区間）の縁になっている所をつなぎ、
    つながった帯の線が SERIES_MIN_LINES 本以上の物（2 つの帯なら 3 本）を並びとする。同じ幅とみなすのは、
    幅の差が躯体の線の半分まで（見て分からない差）。"""
    parent = list(range(len(bands)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    by_line: dict[int, dict[str, list[int]]] = defaultdict(lambda: {"a": [], "b": []})
    for index, band in enumerate(bands):
        if band["kind"] != "outline":
            continue
        by_line[id(band["a"])]["a"].append(index)    # この線から始まる帯（線の先の側）
        by_line[id(band["b"])]["b"].append(index)    # この線で終わる帯（線の手前の側）
    for sides in by_line.values():
        for i in sides["b"]:
            for j in sides["a"]:
                first, second = bands[i], bands[j]
                overlap = min(first["hi"], second["hi"]) - max(first["lo"], second["lo"])
                longer = max(first["hi"] - first["lo"], second["hi"] - second["lo"])
                if overlap >= SERIES_OVERLAP * longer and abs(first["width_pt"] - second["width_pt"]) <= tolerance_pt:
                    parent[find(i)] = find(j)
    members: dict[int, list[int]] = defaultdict(list)
    for index, band in enumerate(bands):
        if band["kind"] == "outline":
            members[find(index)].append(index)
    return {i for group in members.values() if len(group) + 1 >= SERIES_MIN_LINES and len(group) >= 2 for i in group}


# ---------------------------------------------------------------------------------------------
# 帯の脇の符号
# ---------------------------------------------------------------------------------------------
def _schedule_labels(tokens: list[tuple[str, float, float, float, float]], schedule: WallSchedule) \
        -> list[tuple[str, set[str], float, float, float, float]]:
    """頁の文字のうち符号表の符号だけ（符号・種類・中心 x・中心 y・幅・高さの割合）。頁ごとに 1 回だけ作る"""
    from src.services.member_schedule_service import normalize_symbol

    out = []
    for text, cx, cy, w, h in tokens:
        symbol = normalize_symbol(text.strip("[]<>【】()〔〕〈〉≪≫《》"))
        types = schedule.types.get(symbol)
        if types:
            out.append((symbol, types, cx, cy, w, h))
    return out


def _labels_near(band: dict[str, Any], labels: list[tuple[str, set[str], float, float, float, float]],
                 size: tuple[float, float], touching: bool = False) -> list[tuple[str, str]]:
    """帯の脇（帯の縁から文字の高さ 1 つ分まで・帯の長さの中）にある、符号表の符号（符号, 種類の家族）。
    符号は部材の線のすぐ脇に書かれる。通りから離れた腰壁の帯に、通りの上の梁の符号を拾わない"""
    out = []
    width, height = size
    for symbol, types, cx, cy, w, h in labels:
        x, y = cx * width, cy * height
        text_height = min(w * width, h * height)
        # touching: 帯の中か縁のすぐ脇（文字の高さの半分まで）。部材の 2 本線の間や縁に書いた符号
        reach = (band["b_at"] - band["a_at"]) / 2 + (0.5 if touching else 1.0) * text_height
        along, across = (x, y) if band["orient"] == "h" else (y, x)
        center = (band["a_at"] + band["b_at"]) / 2
        if band["lo"] <= along <= band["hi"] and abs(across - center) <= reach:
            families = {_FAMILY.get(t, "other") for t in types}
            out.extend((symbol, family) for family in sorted(families))
    return out


# ---------------------------------------------------------------------------------------------
# 1 頁の読み（純な関数）
# ---------------------------------------------------------------------------------------------
def _nearest(lines: dict[str, float], value: float) -> tuple[str, float]:
    name, at = min(lines.items(), key=lambda kv: abs(kv[1] - value))
    return name, value - at


def wall_bands_from_lines(page: PageLines, words: list[dict[str, Any]] | None, schedule: WallSchedule,
                          grid_hint: dict[str, Any] | None = None, frame: dict[str, Any] | None = None) -> dict[str, Any]:
    """1 頁の線と文字から、壁の候補の帯を読む（純な関数・入出力なし）。

    戻り値: {"status": "ok" | 理由の鍵, "reason": 文（ok でない時）, "measures": 物差しと出どころ,
             "bands": [帯], "excluded": {理由: {"count", "length_mm", "samples"}}, "bands_omitted": 数}
    帯 = {"orient", "line", "offset_mm", "from", "to", "length_mm", "width_mm", "thickness_mm", "symbols",
          "kind"（outline・fill）, "hatch", "edges"（solid・dashed）, "weight_pt", "place", "box"（頁に対する割合）}
    """
    words = words or []
    base: dict[str, Any] = {"version": READER_VERSION, "bands": [], "excluded": {}, "measures": {}}
    if page.size[0] <= 0 or page.size[1] <= 0:
        return {**base, "status": "no_size", "reason": "頁の大きさが分からない"}
    if not page.lengths:
        return {**base, "status": "no_lines", "reason": "線の無い頁（画像の図面など）"}
    # 通り芯の記号の並びを探す時、符号表の符号（G1・B1・C1…）は記号の候補から外す。並びは 1 回だけ探す（理由も同じ結果から）
    labels = _grid_label_lines(_tokens_of(words), set(schedule.types)) if words else None
    text_grid = page_grid(words, page.size, set(schedule.types), labels) if words else None
    text_scale = page_scale(text_grid, words, page.size) if text_grid is not None else None
    # 取込の対応（部材から取り戻した頁と図の対応・page_frames）。通り芯と縮尺の主な出どころ（2026-11-15 直し 1）
    imported = frame_measures(frame, page.size) if frame else None
    if imported is not None:
        base["measures"]["frame"] = {k: v for k, v in imported.items() if k != "grid"}
    grid: dict[str, Any] | None = None
    hinted_scale: dict[str, Any] | None = None
    if imported and imported.get("usable") and imported.get("grid"):
        grid = {"x": dict(imported["grid"]["x"]), "y": dict(imported["grid"]["y"]),
                "box": list(text_grid["box"]) if text_grid is not None else None}
        base["measures"]["grid_source"] = "import_grid"
        if text_grid is not None:
            check = _grid_check(text_grid, grid)
            # 柱の無い通り（外周の通り・上の階で終わる通り）は取込の通り芯に入らない。頁の文字の通り芯が取込の通り芯と
            # 同じ名前の所で線の太さの中で合う時だけ、文字だけの通り芯を足す（帯の通りの名前を、遠い通りにしない）
            if check["common"] >= 2 and check["max_diff_pt"] is not None and check["max_diff_pt"] <= GRID_AGREEMENT_PT:
                added = _add_text_only_lines(text_grid, grid)
                if added:
                    check["added_from_text"] = added[:12]
            base["measures"]["grid_check"] = check
    elif text_grid is not None:
        grid = text_grid
    elif grid_hint:
        # 頁の文字からも取込からも決まらない時だけ、別の出どころの通り芯と縮尺を使う（出どころを物差しの表に残す）
        grid = {"x": dict(grid_hint["x"]), "y": dict(grid_hint["y"]), "box": list(grid_hint["box"])}
        hinted_scale = {"mm_per_pt": float(grid_hint["mm_per_pt"]), "source": grid_hint.get("source", "given")}
        base["measures"]["grid_source"] = grid_hint.get("source", "given")
    if grid is None:
        if frame is None:
            known = "この図面からは部材を取り込んでいないので、図面と建物の位置の対応が分かりません"
        elif not (imported or {}).get("usable"):
            known = f"取り込んだ部材から図面と建物の位置の対応を取り戻せません（{(imported or {}).get('reason')}）"
        else:
            known = "取り込んだ部材に通り芯の名前が無く、頁の上の通り芯を決められません"
        if not words:
            return {**base, "status": "no_text",
                    "reason": f"{known}。頁に文字の層が無い（文字が線で描かれている）ので、通り芯の記号と寸法の文字も読めない"}
        why = (labels[2] if labels else None) or "通り芯の記号の並び（縦・横それぞれ 2 本以上）・図の範囲が見つからない"
        return {**base, "status": "no_grid", "reason": f"{known}。頁の文字からも決まらない: {why}"}
    # 図の範囲は、記号の位置から決めた範囲と、通り芯の線の端から決めた範囲の両方の内側（2026-11-15 岐阜）。
    # 記号が片側だけの頁は、記号の範囲を反対側へ写すので広すぎることがあり、線の端は表題欄・詳細図の線が通り芯と
    # 同じ位置に来ると伸びる。両方の内側なら、どちらかの外れを、もう片方が抑える（通り芯そのものは必ず内側）。
    # 取込の通り芯で、頁に通り芯の記号の文字が無い時は、線の端だけで決める
    extent = grid_line_extent(page, grid) if hinted_scale is None else None
    xs, ys = list(grid["x"].values()), list(grid["y"].values())
    if grid["box"] is None:
        if extent is None or not (extent[0] <= min(xs) and extent[2] >= max(xs)
                                  and extent[1] <= min(ys) and extent[3] >= max(ys)):
            return {**base, "status": "no_grid",
                    "reason": "取込の通り芯はあるが、図の範囲（通り芯の記号の位置・通り芯の線の端）が決まらない"}
        grid["box"] = extent
        box_source = "grid_lines"
    elif extent is not None:
        label_box = grid["box"]
        merged = [max(label_box[0], extent[0]), max(label_box[1], extent[1]),
                  min(label_box[2], extent[2]), min(label_box[3], extent[3])]
        if merged[0] <= min(xs) and merged[2] >= max(xs) and merged[1] <= min(ys) and merged[3] >= max(ys):
            grid["box"] = merged
        box_source = "labels_and_grid_lines"
    else:
        box_source = base["measures"].get("grid_source") if hinted_scale is not None else "labels"
    base["measures"]["grid"] = {"x": len(grid["x"]), "y": len(grid["y"]), "box_pt": grid["box"], "box_source": box_source}
    if labels and labels[3]:
        # 並びの中の番号の合わない記号（図面の誤記の疑い）は外して読み、記号を残す（黙って捨てない）
        base["measures"]["grid"]["label_outliers"] = list(labels[3])
    # 躯体の線の太さは、図の範囲の中の線で決める（2026-11-15: 文字の少ない頁で、図枠・表の太い線を躯体の線と取り違えた）。
    # 取込の対応が線の上かを、この太さで見るので、縮尺より先に決める
    weights = structural_weight(page.lengths_in(grid["box"]))
    base["measures"]["weight"] = weights
    if weights["weight"] is None:
        return {**base, "status": "weights_indistinct" if weights.get("classes") else "no_lines", "reason": weights["reason"]}
    weight = weights["weight"]
    if hinted_scale is not None:
        scale = hinted_scale
    else:
        # 縮尺は、取込の対応・寸法の文字・図枠の縮尺の文字を照らして決める（2026-11-15: 排水処理棟の文字のある版で、
        # 寸法の文字の多数決が 4 倍外れた。則武は 3 つとも食い違う）。決まらない時は帯を作らずに、全部の値を残す
        titles = title_scales(words, page.size) if words else []
        support = (title_dimension_support(text_grid, words, page.size, titles)
                   if text_grid is not None and text_scale is not None else None)
        scale, problem = choose_scale(imported, text_scale, titles, weight, paper_size(page.size), support)
        if problem is not None:
            base["measures"]["scale"] = scale
            return {**base, "status": "scale_conflict" if scale.get("conflict") else "no_scale", "reason": problem}
    mm_per_pt = scale["mm_per_pt"]
    base["measures"]["scale"] = scale
    weight_mm = weight * mm_per_pt
    slant = slanted_share(page, grid["box"], weight)
    base["measures"]["slanted"] = {"share": slant["share"], "length_mm": round(slant["length_pt"] * mm_per_pt)}
    if slant["share"] > SLANTED_WARN:
        base.setdefault("warnings", []).append(
            f"躯体の太さの線の {slant['share'] * 100:.0f}%（{slant['length_pt'] * mm_per_pt / 1000:.1f}m）が斜め。"
            "軸に平行な帯だけを読むので、斜めの壁は候補にならない")
    windows = thickness_windows(schedule, weight_mm)
    base["measures"]["windows"] = windows
    base["measures"]["default_wall"] = _default_wall(words, schedule)
    if not windows:
        return {**base, "status": "no_thickness",
                "reason": "壁の厚さの出どころ（壁リストの厚さ）が無い。符号の数字から厚さを決めない"}
    face = wall_face_offset(words)
    base["measures"]["wall_face"] = face
    low_pt = min(w["low_mm"] for w in windows) / mm_per_pt
    high_pt = max(w["high_mm"] for w in windows) / mm_per_pt

    raw = _pair(_join(page, weight), max(low_pt, 0.0), high_pt)
    for band in raw:
        band["a_at"], band["b_at"] = band["a"].at, band["b"].at
        band["width_pt"] = band["b_at"] - band["a_at"]
        band["weight_pt"] = band["a"].width
        band["edges"] = "dashed" if (band["a"].dashed or band["b"].dashed) else "solid"
    fills = _fill_bands(page, max(low_pt, 0.0), high_pt)
    for band in fills:
        band["width_pt"] = band["b_at"] - band["a_at"]
        band["weight_pt"] = None
        band["edges"] = "fill"
    second = weights.get("second")
    thin = _pair(_join(page, second, only=True), max(low_pt, 0.0), high_pt) if second else []
    for band in thin:
        band["a_at"], band["b_at"] = band["a"].at, band["b"].at
        band["width_pt"] = band["b_at"] - band["a_at"]
        band["weight_pt"] = band["a"].width
        band["edges"] = "dashed" if (band["a"].dashed or band["b"].dashed) else "solid"
        band["thin"] = True
    # 細い群の帯は最後に見る（躯体の太さの帯と同じ所の物は、その帯の一部として数えない）
    candidates = raw + fills + thin
    series = _series(candidates, weight / 2)
    labels = _schedule_labels(_tokens_of(words), schedule)
    box = grid["box"]
    kept: list[dict[str, Any]] = []
    excluded: dict[str, dict[str, Any]] = {}

    def drop(reason: str, band: dict[str, Any], note: str | None = None) -> None:
        if band.get("thin") and reason != "thinner_lines":
            # 細い群の帯は、躯体の太さなら残る物を thinner_lines に、ほかの理由で外れる物は thinner_lines_other に
            # 数と長さだけ残す（ほかの理由の数は躯体の太さの帯のまま・黙って捨てない）
            reason, note = "thinner_lines_other", reason
        entry = excluded.setdefault(reason, {"count": 0, "length_mm": 0.0, "samples": []})
        entry["count"] += 1
        entry["length_mm"] += (band["hi"] - band["lo"]) * mm_per_pt
        if len(entry["samples"]) < MAX_EXCLUDED_SAMPLES and reason != "thinner_lines_other":
            entry["samples"].append(_public(band, grid, mm_per_pt, page.size, note=note))

    for index, band in enumerate(candidates):
        width_mm = band["width_pt"] * mm_per_pt
        picked = pick_windows(width_mm, windows)
        length_mm = (band["hi"] - band["lo"]) * mm_per_pt
        mid_along = (band["lo"] + band["hi"]) / 2
        mid_across = (band["a_at"] + band["b_at"]) / 2
        x, y = (mid_along, mid_across) if band["orient"] == "h" else (mid_across, mid_along)
        inside_figure = box[0] <= x <= box[2] and box[1] <= y <= box[3]
        if not picked:
            # 幅が壁の厚さの窓の外（壁の候補にしない）。図の中の実線の、四角より長い帯は、壁リストに無い厚さの壁の
            # 見落としの手がかりとして数と長さを残す（2026-11-21 C1 (1)。図の外・細い群・破線・等間隔の並び・柱の大きさまでの組は
            # 壁の手がかりにならないので数えない）
            if (inside_figure and not band.get("thin") and band["edges"] != "dashed" and index not in series
                    and length_mm > max(OUTSIDE_MIN_LENGTH_MM, width_mm + weight_mm)):
                drop("outside_windows", band)
            continue
        window = picked[0]
        band["window"] = window
        if len(picked) > 1:
            band["choices"] = sorted(w["thickness_mm"] for w in picked)   # 2 つの厚さの中ほど（決めずに候補を残す）
        if not inside_figure:
            drop("out_of_figure", band)
            continue
        if band["edges"] == "dashed":
            drop("dashed", band)         # 破線の帯は見え隠れの線（床の下の梁など）。壁の切り口・見え掛かりではない
            continue
        if length_mm <= window["high_mm"]:
            drop("short", band)          # 四角（柱・壁の端の形）と見分けられない長さ
            continue
        if index in series:
            drop("series", band)         # 等間隔の線の並び（階段の段・網掛けなど）
            continue
        # 帯の脇の符号（符号表の種類）。その符号の部材の幅と帯の幅が合う時だけ、その部材の線とみなして外す。
        # 脇にあるだけでは外さない（岐阜: 腰壁の脇に鉄骨梁 SB35・別の壁 W46 の符号があり、腰壁を外していた）
        near = _labels_near(band, labels, page.size)
        same_width = [(s, f) for s, f in near
                      if any(abs(w - width_mm) <= weight_mm
                             for w in (schedule.thickness_values(s) if f == "wall" else
                                       ((schedule.widths[s],) if s in schedule.widths else ())))]
        beams = sorted({s for s, f in same_width if f == "beam"})
        walls = sorted({s for s, f in same_width if f == "wall"})
        # 鉄骨: 符号表の鉄骨の符号が帯に接する時（鉄骨の部材の 2 本線の間や縁に書いた符号）。符号表の鉄骨の幅は空が多いので
        # 幅では見ない。帯から離れた鉄骨の符号では外さない（岐阜: 腰壁から約 0.6m 離れた鉄骨梁 SB35 の符号）
        steel = sorted({s for s, f in _labels_near(band, labels, page.size, touching=True) if f == "steel"})
        if steel:
            drop("steel", band, note="・".join(steel))
            continue
        if beams:
            drop("beam", band, note="・".join(beams))
            continue
        if walls:
            drop("coded_wall", band, note="・".join(walls))
            continue
        if band.get("thin"):
            if not any(_same_place(band, other, weight) for other in kept):
                drop("thinner_lines", band, note=f"{band['weight_pt']}pt")   # 躯体より細い線の帯（候補にしない・数を残す）
            continue
        band["hatch"] = _hatch_count(band, page.diagonals)
        band["labels_near"] = sorted({s for s, _f in near})[:6]
        kept.append(band)

    for entry in excluded.values():
        entry["length_mm"] = round(entry["length_mm"])
    kept = _unique(kept, weight / 2)
    kept.sort(key=lambda band: -(band["hi"] - band["lo"]))
    public = [_public(band, grid, mm_per_pt, page.size, face=face, weight_mm=weight_mm) for band in kept]
    result = {**base, "status": "ok", "bands": public[:MAX_BANDS], "excluded": excluded,
              "grid": {"x": {k: round(v, 2) for k, v in grid["x"].items()},
                       "y": {k: round(v, 2) for k, v in grid["y"].items()}},
              "size_pt": [round(page.size[0], 2), round(page.size[1], 2)]}
    ambiguous = [b for b in public if b.get("thickness_choices")]
    if ambiguous:
        # 厚さを決めなかった帯（2 つの厚さの中ほど）の数と長さ。区間を作る側は厚さを聞く（wall_sections.wall_section）
        result["thickness_ambiguous"] = {"count": len(ambiguous), "length_mm": round(sum(b["length_mm"] for b in ambiguous))}
    if len(public) > MAX_BANDS:
        result["bands_omitted"] = len(public) - MAX_BANDS     # 黙って捨てない（見張りが聞く側に回す）
        result["omitted_length_mm"] = round(sum(b["length_mm"] for b in public[MAX_BANDS:]))
    result["total_length_mm"] = round(sum(b["length_mm"] for b in public[:MAX_BANDS]))
    return result


def _same_place(band: dict[str, Any], other: dict[str, Any], tolerance_pt: float) -> bool:
    """細い群の帯が、残した帯と同じ所（向きが同じ・細い帯の芯が残した帯の幅の中〈躯体の線 1 本分の余裕〉・
    長さの半分以上が重なる）。躯体の壁の中の細い線（仕上げの線など）を別の壁に数えない"""
    if other["orient"] != band["orient"]:
        return False
    center = (band["a_at"] + band["b_at"]) / 2
    if not other["a_at"] - tolerance_pt <= center <= other["b_at"] + tolerance_pt:
        return False
    return min(other["hi"], band["hi"]) - max(other["lo"], band["lo"]) >= 0.5 * (band["hi"] - band["lo"])


def _default_wall(words: list[dict[str, Any]], schedule: WallSchedule) -> dict[str, Any] | None:
    """注記の既定の壁の符号（「壁は、W18とする」）と、壁リストのその厚さ（無ければ None）"""
    from src.services.drawing_text_reading import plan_notes
    from src.services.member_schedule_service import normalize_symbol

    default = plan_notes(words).get("default_wall")
    if not default:
        return None
    symbol = normalize_symbol(default["symbol"])
    return {"symbol": symbol, "thickness_mm": schedule.thicknesses.get(symbol),
            "source_text": unicodedata.normalize("NFKC", default["source_text"])[:40]}


def _unique(bands: list[dict[str, Any]], tolerance_pt: float) -> list[dict[str, Any]]:
    """ほぼ同じ帯（向きが同じで、両側の位置の差が躯体の線の半分まで・長さの 9 割以上が重なる）は 1 つにする。
    同じ線を 2 回描く図面（岐阜は灰色の塗りがすべて 2 回）と、塗りの縁を同じ太さの線で描く図面（塗りと白抜きが重なる）で、
    同じ壁を 2 本に数えない。塗りと白抜きが重なる時は塗りを残し、白抜きの縁もあった事を edges_also に残す"""
    out: list[dict[str, Any]] = []
    for band in sorted(bands, key=lambda b: (-(b["hi"] - b["lo"]), b["kind"] != "fill")):
        same = next((other for other in out
                     if other["orient"] == band["orient"]
                     and abs(other["a_at"] - band["a_at"]) <= tolerance_pt and abs(other["b_at"] - band["b_at"]) <= tolerance_pt
                     and min(other["hi"], band["hi"]) - max(other["lo"], band["lo"]) >= 0.9 * (band["hi"] - band["lo"])), None)
        if same is None:
            out.append(band)
        elif same["kind"] != band["kind"]:
            same["edges_also"] = band["edges"]
    return out


def _tokens_of(words: list[dict[str, Any]]):
    from src.services.drawing_text_reading import _tokens

    return _tokens(words)


def _public(band: dict[str, Any], grid: dict[str, Any], mm_per_pt: float, size: tuple[float, float],
            face: dict[str, Any] | None = None, weight_mm: float | None = None, note: str | None = None) -> dict[str, Any]:
    """記録に残す帯の形（通り芯からの位置・mm・頁に対する割合の箱）"""
    across = grid["y"] if band["orient"] == "h" else grid["x"]
    along = grid["x"] if band["orient"] == "h" else grid["y"]
    center = (band["a_at"] + band["b_at"]) / 2
    line, offset = _nearest(across, center)
    start, start_offset = _nearest(along, band["lo"])
    end, end_offset = _nearest(along, band["hi"])
    width_mm = band["width_pt"] * mm_per_pt
    window = band.get("window") or {}
    out: dict[str, Any] = {
        "orient": band["orient"], "line": line, "offset_mm": round(offset * mm_per_pt),
        "from": [start, round(start_offset * mm_per_pt)], "to": [end, round(end_offset * mm_per_pt)],
        "length_mm": round((band["hi"] - band["lo"]) * mm_per_pt), "width_mm": round(width_mm),
        "thickness_mm": window.get("thickness_mm"), "symbols": window.get("symbols"),
        "kind": band["kind"], "edges": band["edges"], "weight_pt": band.get("weight_pt"),
    }
    choices = band.get("choices")
    if choices:
        # 2 つの厚さの中ほど: 厚さと符号を決めない（推測で片方に寄せない）。候補の厚さを残す
        out["thickness_mm"], out["symbols"], out["thickness_choices"] = None, None, list(choices)
    if "hatch" in band:
        out["hatch"] = band["hatch"]
    if band.get("labels_near"):
        out["labels_near"] = band["labels_near"]
    if band.get("edges_also"):
        out["edges_also"] = band["edges_also"]
    if band["orient"] == "h":
        x0, x1, y0, y1 = band["lo"], band["hi"], band["a_at"], band["b_at"]
    else:
        x0, x1, y0, y1 = band["a_at"], band["b_at"], band["lo"], band["hi"]
    out["box"] = [round(x0 / size[0], 5), round(y0 / size[1], 5), round(x1 / size[0], 5), round(y1 / size[1], 5)]
    if weight_mm is not None and window.get("thickness_mm"):
        half = max(choices or [window["thickness_mm"]]) / 2 + weight_mm
        distance = abs(offset * mm_per_pt)
        if distance <= half:
            out["place"] = "on_line"            # 通りの上の壁
        elif face and distance <= face["mm"] + half:
            out["place"] = "wall_face"          # 注記の腰壁面までの壁（外周の腰壁など）
        else:
            out["place"] = "off_line"           # 通りから離れた壁の候補（区間の名前を付けずに聞く）
    if note:
        out["note"] = note
    return out


# ---------------------------------------------------------------------------------------------
# 頁を読む（入出力つき）
# ---------------------------------------------------------------------------------------------
def read_page_wall_bands(pdf_path: Path, page: int, words: list[dict[str, Any]] | None,
                         schedule: WallSchedule, grid_hint: dict[str, Any] | None = None,
                         frame: dict[str, Any] | None = None) -> dict[str, Any]:
    """伏図の 1 頁の線を pdftocairo で読み、壁の候補の帯を返す。失敗は status と reason に残す（ほかの頁は読み続ける）"""
    with tempfile.TemporaryDirectory(prefix="cad-walls-") as directory:
        target = Path(directory) / "page.svg"
        try:
            subprocess.run(["pdftocairo", "-svg", "-f", str(page), "-l", str(page), str(pdf_path), str(target)],
                           check=True, timeout=PDFTOCAIRO_TIMEOUT_SECONDS, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return _failed("timeout", f"頁の線を {PDFTOCAIRO_TIMEOUT_SECONDS} 秒で読み終えられない")
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed("error", f"頁の線を読めない（{type(exc).__name__}）")
        try:
            if not target.exists():
                raise WallBandError("頁の線を書き出せない")
            if os.path.getsize(target) > MAX_SVG_BYTES:
                raise WallBandError(f"頁の線が大きすぎる（{MAX_SVG_BYTES // (1024 * 1024)}MB を超える）")
            lines = scan_svg(target)
        except WallBandError as exc:
            return _failed("too_large", str(exc))
        except ET.ParseError:
            return _failed("error", "頁の線を読めない（SVG の形が壊れている）")
    result = wall_bands_from_lines(lines, words, schedule, grid_hint, frame)
    result["segments"] = lines.segments
    return result


def _failed(status: str, reason: str) -> dict[str, Any]:
    return {"version": READER_VERSION, "status": status, "reason": reason, "bands": [], "excluded": {}, "measures": {}}


BAND_COLUMNS = ("orient", "line", "offset_mm", "from", "to", "length_mm", "width_mm", "thickness_mm", "kind", "place",
                "hatch", "box", "labels_near", "edges_also", "thickness_choices")


def compact_record(result: dict[str, Any]) -> dict[str, Any]:
    """案件の設定（図面の文字の記録）に残す形。帯は列の名前と行の並び（小さく保つ）。外した帯は理由ごとの数と長さだけ"""
    measures = result.get("measures") or {}
    scale = measures.get("scale") or {}
    weight = measures.get("weight") or {}
    out: dict[str, Any] = {"version": result.get("version", READER_VERSION), "status": result.get("status")}
    if result.get("reason"):
        out["reason"] = result["reason"]
    frame = measures.get("frame") or {}
    kept = {
        "scale": {k: scale.get(k) for k in ("mm_per_pt", "supporting_spans", "spans", "paper", "title_scales",
                                            "agrees_with_title", "source", "checks", "agrees", "conflict", "import_disagrees",
                                            "title_support")
                  if scale.get(k) is not None} or None,
        "frame": {k: frame.get(k) for k in ("source", "points", "members", "from_deleted", "mm_per_pt", "mm_per_pt_axes",
                                            "residual_mm", "usable", "reason") if frame.get(k) is not None} or None,
        "grid_check": measures.get("grid_check"),
        "slanted": measures.get("slanted"),
        "weight": {k: weight.get(k) for k in ("weight", "share", "classes") if weight.get(k) is not None} or None,
        "windows": [[w["thickness_mm"], w["low_mm"], w["high_mm"], w["symbols"]] for w in measures.get("windows") or []] or None,
        "wall_face": measures.get("wall_face"),
        "default_wall": measures.get("default_wall"),
        "grid_box": (measures.get("grid") or {}).get("box_pt"),
        "grid_source": measures.get("grid_source"),
        "grid_label_outliers": (measures.get("grid") or {}).get("label_outliers"),
    }
    out["measures"] = {k: v for k, v in kept.items() if v is not None}
    if result.get("warnings"):
        out["warnings"] = result["warnings"]
    if result.get("grid"):
        out["grid"] = result["grid"]
    if result.get("size_pt"):
        out["size_pt"] = result["size_pt"]
    bands = result.get("bands") or []
    if bands:
        out["band_columns"] = list(BAND_COLUMNS)
        out["bands"] = [[band.get(column) for column in BAND_COLUMNS] for band in bands]
        out["total_length_mm"] = result.get("total_length_mm")
    if result.get("thickness_ambiguous"):
        out["thickness_ambiguous"] = [result["thickness_ambiguous"]["count"], result["thickness_ambiguous"]["length_mm"]]
    if result.get("bands_omitted"):
        out["bands_omitted"] = result["bands_omitted"]
        out["omitted_length_mm"] = result.get("omitted_length_mm")
    excluded = {reason: [entry["count"], entry["length_mm"]] for reason, entry in (result.get("excluded") or {}).items()}
    if excluded:
        out["excluded"] = excluded
    if result.get("segments") is not None:
        out["segments"] = result["segments"]
    return out


def schedule_from_rows(rows: Iterable[Any]) -> WallSchedule:
    """符号表の行（member_schedules）から WallSchedule を作る。幅・厚さは m で保存されているので mm にする"""
    from src.services.member_schedule_service import normalize_symbol

    types: dict[str, set[str]] = defaultdict(set)
    walls: dict[str, set[float]] = defaultdict(set)
    beams: dict[str, set[float]] = defaultdict(set)

    def value(row, key):
        return row.get(key) if isinstance(row, dict) else getattr(row, key, None)

    for row in rows:
        symbol = normalize_symbol(str(value(row, "symbol") or ""))
        member_type = str(value(row, "member_type") or "").upper()
        if not symbol or not member_type:
            continue
        types[symbol].add(member_type)
        width = value(row, "width")
        if isinstance(width, (int, float)) and math.isfinite(width) and width > 0:
            # 階ごとに違う厚さ（幅）が書かれた時は、全部を持つ（読み違いを狭めない・行の順で結果を変えない）
            (walls if member_type == "WAL" else beams)[symbol].add(round(width * 1000.0, 1))
    thicknesses = {symbol: min(values) for symbol, values in walls.items()}
    variants = {symbol: tuple(sorted(values)) for symbol, values in walls.items() if len(values) > 1}
    widths = {symbol: min(values) for symbol, values in beams.items()}
    return WallSchedule(thicknesses=thicknesses, types=dict(types), widths=widths, variants=variants)


__all__ = [
    "BAND_COLUMNS", "PageLines", "Segment", "WallSchedule", "WallBandError", "compact_record", "lines_from_segments",
    "page_grid", "page_scale", "title_scales", "grid_label_lines",
    "read_page_wall_bands", "scan_svg", "schedule_from_rows", "structural_weight", "thickness_windows",
    "wall_bands_from_lines", "wall_face_offset", "REVIEW_AT_THIRD_SITE", "MAJOR_SHARE", "INDISTINCT_SHARE",
    "SERIES_MIN_LINES",
]
