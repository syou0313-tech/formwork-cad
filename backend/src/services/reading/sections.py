"""頁の中の断面の図を、通りごとの読みへ渡す（読取のハーネス 段 2 の D・作業指示書 W5 の (5) の 2・2026-11-28）。

図の検出（`figures.py`）が「断面」と決めた図ごとに、AI を使わない規則で次を決め、`figure_reading.read_section_async`
へ渡す。名前と枠は文字の層から決める（AI に作らせない・段 0 の決まり 3）。

1. 通り芯の記号: 図の枠（と少し外）の語のうち、通り芯の書き方（X1・Y2・数字だけ・英字・いろは）で、一列にそろい、
   番号が順に進む並び。横一列 → 縦の通り芯、縦一列 → 横の通り芯（縦に描いた図）。
2. 縮尺（頁の 1pt が実物の何 mm か）: 隣の通り芯の記号の中ほどにある寸法の文字 ÷ 記号の間の距離。通りの間ごとに
   求め、3% の中でそろう時だけ使う。図の中に無ければ、同じ頁のほかの断面の図の縮尺を借りる（借りた時は寸法を
   推奨にとどめる）。どれも無ければ縮尺は決めない（形は読むが寸法は人に聞く）。
   図の題の右の縮尺の文字・表題欄の縮尺（板 T-S0・ER-DRW-41）と照らし、合えば確定・印刷の大きさ違いなら通りの寸法・
   合わなければ図面の質疑。通りの寸法が無い図は、題の縮尺か表題欄の縮尺を仮に置く（`reconcile_scale`）。
3. 通りごとの切り出しの枠: 通り芯の線を中心に、実物で ±1,250mm（縮尺が無い時は記号の間の 15%）。図の厚み
   の向きは図の枠の全部。縦に描いた図は、記号が図の左にあれば反時計回り 90 度・右にあれば 270 度回して送る。
4. 通り芯の記号が読めない図は、図の全体を 1 つの切り出し（通りの名前は無し）として読む（黙って落とさない）。

読んだ結果は観察と導出だけで、部材の数量の列は書き換えない（`record_sections` が案件の設定に残すだけ）。

断面図・詳細図・軸組図の頁へ広げる（W5 の (6) の 1・2026-11-28）。読む種類は呼び出し側が `kinds` で選ぶ
（取込の伏図の頁は今まで通り断面だけ＝`EMBEDDED_KINDS`。図面全体を読む `read_document` は 3 種類＝`READ_KINDS`）:
- 詳細図: 部分を大きく描いた図で、通り芯の記号が無いか、あっても局所の物なので、図の全体を 1 つで読む。縮尺は
  詳細図ごとに違うので、ほかの図から借りない（図の中で決まらなければ寸法は人に聞く）。
- 軸組図: 通りを正面から見た図で、壁は通り芯の間を埋めるので、隣り合う通り芯の記号の間（「X1-X2」）ごとに切り出す。
  形の横の幅は通りに沿った長さ。縮尺は同じ頁のほかの軸組図からだけ借りる。
- 独立した頁（頁の題が断面図・詳細図・軸組図、または題の欄が無く図がその種類の題だけ）で、題に結べる図の塊が
  1 つも無い時は、表題欄を除いた頁の全体を 1 つの図として読む（`whole_page`。題だけ拾えて範囲の決まらない図を
  黙って落とさない）。伏図の頁では使わない（伏図を断面として読まない）。
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import statistics
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any

from src.services.reading import figure_reading
from src.services.reading import knowledge as _knowledge
from src.services.reading import estimator_role as _role
from src.services.reading import provisional as _prov

ROUTER_VERSION = 1

LABEL_MARGIN_PT = 20          # 通り芯の記号は図の枠の少し外（下・横）に描くことが多い
LABEL_ALIGN_PT = 3.0          # 並びの記号の、並びと直交する向きのずれの上限
DIMENSION_WINDOW = 0.08       # 寸法の文字を探す幅（記号の間の距離に対する割合・中ほどから ±）
SCALE_AGREEMENT = 0.03        # 通りの間ごとの縮尺がそろうとみる差
MM_PER_PT_RANGE = (0.3, 200.0)   # 1/1〜1/500 程度
WINDOW_MM = 1250              # 通り芯から切り出す幅（実物・片側）。段 0 の手で決めた枠（8,500 の間で ±14pt）と同じ
WINDOW_SHARE = 0.15           # 縮尺の無い時の片側の幅（記号の間の距離に対する割合）
SINGLE_WINDOW_PT = 14.0       # 記号が 1 つで縮尺も無い時の片側の幅
MAX_CROPS_PER_PAGE = 24       # 1 頁で送る切り出しの上限（超えた図は読まずに理由を残す・費用と時間の守り）
PAGE_BUDGET_SECONDS = 420     # 1 頁の断面の読みの時間の上限（超えた図は読まずに理由を残す）
GRID_HEADS = ("X", "Y")       # 頭の文字のある通り芯の書き方（部材の符号 C・F・FG・G などは通り芯にしない）
# 頭の文字が X・Y に英字 1 字の続く書き方（XA1・YB2＝建物・工区ごとの通りの組）も通り芯（判断表 ER-DRW-42・描き方の知識 63）
_GRID_HEAD = re.compile(r"^[XY][A-Z]?$")
SPAN_MARGIN_SHARE = 0.05      # 軸組図の通りの間の切り出しの余白（通りの間の距離に対する割合・柱の面を入れる）
READ_KINDS = ("section", "detail", "elevation")   # 図ごとに読む図の種類（W5 の (6)）
EMBEDDED_KINDS = ("section",)  # 取込の伏図の頁で読む種類（W5 の (5)・費用を今のままにする）
TITLE_SCALE_REACH = 8.0       # 図の題の右端から縮尺の文字（「S=1/50」）までの隙間の上限（字の高さの倍・板 T-S0）
PRINT_RATIOS = (2 ** 0.5, 2.0, 2 * 2 ** 0.5, 4.0)   # 用紙の縮み（A1→A2 √2・A1→A3 2・A0→A3 2√2・A1→A5 4）。逆向きも見る
PT_MM = 25.4 / 72.0           # 紙の上の 1pt（mm）
PLAIN_MIN_LABELS = 3          # 頭の文字の無い書き方（数字だけ・英字・いろは）は 3 つ以上並ぶ時だけ（「FG1」が割れた「F」などと分ける）

_NUMBER = re.compile(r"^\d{1,3}(?:,\d{3})+$|^\d{3,6}$")


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).replace(" ", "").replace("　", "")


def _number(text: Any) -> int | None:
    plain = _norm(text).replace("，", ",")
    if not _NUMBER.match(plain):
        return None
    return int(plain.replace(",", ""))


def _page_words(words: list[dict[str, Any]] | None, size: tuple[float, float]) -> list[tuple[str, float, float]]:
    """文字の層の語（割合）→ (文字, 中心 x, 中心 y)（頁の pt）"""
    width, height = size
    out = []
    for word in words or []:
        box, text = word.get("bbox_2d"), str(word.get("text") or "").strip()
        if not text or not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        out.append((text, (float(box[0]) + float(box[2])) / 2 * width, (float(box[1]) + float(box[3])) / 2 * height))
    return out


def _near(bbox, margin: float, x: float, y: float) -> bool:
    return bbox[0] - margin <= x <= bbox[2] + margin and bbox[1] - margin <= y <= bbox[3] + margin


def grid_labels(figure_bbox, words: list[tuple[str, float, float]]) -> dict[str, Any] | None:
    """図の通り芯の記号の並び。{"labels": [(記号, 並びの位置 pt)], "axis": "x"|"y", "across": 並びの位置（直交）}。
    axis="x" は横一列（縦の通り芯）。読めなければ None"""
    from src.services.wall_bands import _label_key

    groups: dict[str, list[tuple[str, int, float, float]]] = {}
    for text, x, y in words:
        if not _near(figure_bbox, LABEL_MARGIN_PT, x, y):
            continue
        key = _label_key(_norm(text))
        if key is None or not (_grid_head(key[0]) or key[0].startswith("#")):
            continue
        groups.setdefault(key[0], []).append((_norm(text), key[1], x, y))
    found = []
    for head, items in groups.items():
        named = _grid_head(head)
        for axis, along, across in (("x", 2, 3), ("y", 3, 2)):
            # 同じ書き方でも、別の図の記号（伏図の脇の X1〜X7 など）が近くにあるので、一列ごとに分けて見る
            for line in _lines(items, across):
                ordered = sorted(line, key=lambda item: item[along])
                if len(ordered) >= 2:
                    if len(ordered) < (2 if named else PLAIN_MIN_LABELS):
                        continue
                    if max(i[along] for i in ordered) - min(i[along] for i in ordered) <= LABEL_ALIGN_PT:
                        continue
                    steps = [b[1] - a[1] for a, b in zip(ordered, ordered[1:])]
                    if not (all(s > 0 for s in steps) or all(s < 0 for s in steps)):
                        continue
                    if not named and not _plain_ok(head, ordered, steps):
                        continue
                    if len({i[0] for i in ordered}) != len(ordered):
                        continue
                elif not named:
                    continue
                else:
                    # 記号が 1 つ: 向きは図の形で決める（横長 → 縦の通り芯）
                    wide = (figure_bbox[2] - figure_bbox[0]) >= (figure_bbox[3] - figure_bbox[1])
                    if (axis == "x") != wide:
                        continue
                found.append((named, len(ordered), head, axis, ordered, along, across))
    if not found:
        return None
    _named, _count, head, axis, ordered, along, across = max(found, key=lambda f: (f[0], f[1]))
    return {"head": head, "axis": axis, "labels": [(i[0], round(i[along], 2)) for i in ordered],
            "across": round(statistics.median(i[across] for i in ordered), 2)}


def _grid_head(head: str) -> bool:
    """頭の文字のある通り芯の書き方か（X・Y・XA・YB など）"""
    return head in GRID_HEADS or bool(_GRID_HEAD.match(head))


def _plain_ok(head: str, ordered, steps: list[int]) -> bool:
    """頭の文字の無い書き方は、番号の半分以上が 1 ずつ進み、数字だけは番号が通り芯の上限まで（寸法の文字 150・200・250
    などと分ける・wall_bands と同じ上限）"""
    from src.services.wall_bands import DIGIT_LABEL_MAX

    if head == "#数字" and max(item[1] for item in ordered) > DIGIT_LABEL_MAX:
        return False
    return sum(1 for step in steps if abs(step) == 1) * 2 >= len(steps)


def _lines(items, across: int) -> list[list[tuple[str, int, float, float]]]:
    """直交の向きの位置が LABEL_ALIGN_PT の中で続く記号を一列にまとめる"""
    ordered = sorted(items, key=lambda item: item[across])
    lines: list[list[tuple[str, int, float, float]]] = []
    for item in ordered:
        if lines and item[across] - lines[-1][-1][across] <= LABEL_ALIGN_PT:
            lines[-1].append(item)
        else:
            lines.append([item])
    return lines


def figure_scale(figure_bbox, labels: dict[str, Any], words: list[tuple[str, float, float]]) -> dict[str, Any] | None:
    """隣の記号の中ほどの寸法の文字から縮尺（mm/pt）。{"mm_per_page_point", "spans": [...]}。決まらなければ None"""
    positions = labels["labels"]
    if len(positions) < 2:
        return None
    along = 1 if labels["axis"] == "x" else 2
    spans = []
    for (a, pa), (b, pb) in zip(positions, positions[1:]):
        distance = abs(pb - pa)
        if distance <= 0:
            continue
        middle, window = (pa + pb) / 2, distance * DIMENSION_WINDOW
        values = [_number(w[0]) for w in words
                  if _near(figure_bbox, LABEL_MARGIN_PT, w[1], w[2]) and abs(w[along] - middle) <= window]
        values = [v for v in values if v]
        if not values:
            continue
        value = max(values)
        ratio = value / distance
        if MM_PER_PT_RANGE[0] <= ratio <= MM_PER_PT_RANGE[1]:
            spans.append({"from": a, "to": b, "mm": value, "pt": round(distance, 2), "mm_per_pt": round(ratio, 4)})
    if not spans:
        return None
    middle = statistics.median(s["mm_per_pt"] for s in spans)
    if any(abs(s["mm_per_pt"] - middle) > middle * SCALE_AGREEMENT for s in spans):
        return {"mm_per_page_point": None, "spans": spans, "reason": "通りの間ごとの寸法の文字から求めた縮尺が食い違う"}
    return {"mm_per_page_point": round(middle, 4), "spans": spans}


def known_grid_scale(labels: dict[str, Any], known_grids: dict[str, dict[str, float]] | None) -> dict[str, Any] | None:
    """取込の道が伏図から決めた通り芯の位置（名前 → m・`grid_positions.project_lines`）の間 ÷ 図の記号の間の距離から
    縮尺（mm/pt）。図の中に通りの寸法の文字が無い図の (b)（判断表 ER-DRW-42・板 T-M0）。通りの間ごとに求め、3% の中で
    そろう間が 2 つ以上で、比べられた間の半分を超える時だけ使う（途中を省略して詰めて描いた図の間は外して残す）。
    比べられる間が無ければ None"""
    if not known_grids:
        return None
    positions = labels["labels"]
    spans = []
    for (a, pa), (b, pb) in zip(positions, positions[1:]):
        axes = [axis for axis, lines in known_grids.items() if a in (lines or {}) and b in (lines or {})]
        distance = abs(pb - pa)
        if len(axes) != 1 or distance <= 0:
            continue
        mm = abs(known_grids[axes[0]][b] - known_grids[axes[0]][a]) * 1000
        ratio = mm / distance if mm > 0 else 0
        if MM_PER_PT_RANGE[0] <= ratio <= MM_PER_PT_RANGE[1]:
            spans.append({"from": a, "to": b, "mm": round(mm, 1), "pt": round(distance, 2), "mm_per_pt": round(ratio, 4)})
    if not spans:
        return None
    groups = [[s for s in spans if abs(s["mm_per_pt"] - r["mm_per_pt"]) <= r["mm_per_pt"] * SCALE_AGREEMENT]
              for r in spans]
    group = max(groups, key=len)
    out: dict[str, Any] = {"basis": "import_grid_positions", "spans": group if len(group) >= 2 else spans}
    if len(group) < 2 or len(group) * 2 <= len(spans):
        out.update(mm_per_page_point=None,
                   reason="取込の通り芯の位置から求めた縮尺が、通りの間の半分を超えてそろわない")
        return out
    out["mm_per_page_point"] = round(statistics.median(s["mm_per_pt"] for s in group), 4)
    skipped = [s for s in spans if s not in group]
    if skipped:
        out["skipped_spans"] = skipped        # 省略して詰めた間など（縮尺に使わない）
    return out


def _with_known_scale(plan: dict[str, Any], labels: dict[str, Any], known_grids) -> None:
    """図の中の通りの寸法で縮尺が決まらない時、取込の道の通り芯の位置で決める（決まれば plan["scale"] を置き換える）"""
    if plan.get("scale") and plan["scale"].get("mm_per_page_point"):
        return
    known = known_grid_scale(labels, known_grids)
    if known is None:
        return
    if known.get("mm_per_page_point"):
        plan["scale"] = known
        plan["notes"].append("縮尺は取込の通り芯の位置（伏図の通りの間の寸法）と図の記号の間の距離から求めた")
    else:
        plan["import_grid_scale"] = known      # そろわなかった事も残す（黙って捨てない）


def plan_section(figure: dict[str, Any], words: list[tuple[str, float, float]],
                 known_grids: dict[str, dict[str, float]] | None = None) -> dict[str, Any]:
    """断面の図 1 つの読み方（通りの切り出し・縮尺・回す角度）。縮尺は図の中から決まらなければ None（呼び出し側が
    同じ頁のほかの図から借りるか決める）"""
    bbox = tuple(float(v) for v in figure["bbox"])
    plan: dict[str, Any] = {"kind": "section", "figure_bbox": bbox, "title": figure.get("title"), "rotation": 0,
                            "grid_crops": {None: bbox}, "grid_basis": "none", "scale": None, "notes": []}
    labels = grid_labels(bbox, words)
    if labels is None:
        plan["notes"].append("通り芯の記号が読めない（図の全体を 1 つで読む）")
        return plan
    plan["grid_basis"] = "pdf_text"
    plan["labels"] = labels["labels"]
    scale = figure_scale(bbox, labels, words)
    if scale is not None:
        plan["scale"] = scale
    _with_known_scale(plan, labels, known_grids)
    scale = plan["scale"]
    mm_per_pt = scale.get("mm_per_page_point") if scale else None
    positions = [p for _, p in labels["labels"]]
    gaps = [b - a for a, b in zip(positions, positions[1:]) if b > a]
    if mm_per_pt:
        half = WINDOW_MM / mm_per_pt
    elif gaps:
        half = min(gaps) * WINDOW_SHARE
    else:
        half = SINGLE_WINDOW_PT
    if gaps:
        half = min(half, min(gaps) / 2)
    crops = {}
    for name, position in labels["labels"]:
        if labels["axis"] == "x":
            crops[name] = (round(max(position - half, bbox[0] - LABEL_MARGIN_PT), 2), bbox[1],
                           round(min(position + half, bbox[2] + LABEL_MARGIN_PT), 2), bbox[3])
        else:
            crops[name] = (bbox[0], round(max(position - half, bbox[1] - LABEL_MARGIN_PT), 2),
                           bbox[2], round(min(position + half, bbox[3] + LABEL_MARGIN_PT), 2))
    plan["grid_crops"] = crops
    if labels["axis"] == "y":
        # 縦に描いた図: 記号のある側を下にして、文字が立つ向きへ回す
        plan["rotation"] = 90 if labels["across"] <= (bbox[0] + bbox[2]) / 2 else 270
    return plan


def plan_detail(figure: dict[str, Any]) -> dict[str, Any]:
    """詳細図 1 つの読み方: 図の全体を 1 つで読む（通り芯で切らない・縮尺は図の中の通りの寸法でしか決めない）"""
    bbox = tuple(float(v) for v in figure["bbox"])
    return {"kind": "detail", "figure_bbox": bbox, "title": figure.get("title"), "rotation": 0,
            "grid_crops": {None: bbox}, "grid_basis": "none", "scale": None,
            "notes": ["詳細図は図の全体を 1 つで読む"]}


def plan_elevation(figure: dict[str, Any], words: list[tuple[str, float, float]],
                   known_grids: dict[str, dict[str, float]] | None = None) -> dict[str, Any]:
    """軸組図 1 つの読み方: 横に並ぶ通り芯の記号の、隣り合う 2 つの間（「X1-X2」）ごとに切り出す（壁は通りの間を
    埋める）。記号が横に 2 つ以上並ばない図は、図の全体を 1 つで読む"""
    bbox = tuple(float(v) for v in figure["bbox"])
    plan: dict[str, Any] = {"kind": "elevation", "figure_bbox": bbox, "title": figure.get("title"), "rotation": 0,
                            "grid_crops": {None: bbox}, "grid_basis": "none", "scale": None, "notes": []}
    labels = grid_labels(bbox, words)
    if labels is None or labels["axis"] != "x" or len(labels["labels"]) < 2:
        plan["notes"].append("通り芯の記号が横に 2 つ以上並ばない（図の全体を 1 つで読む）")
        return plan
    plan["grid_basis"] = "pdf_text"
    plan["labels"] = labels["labels"]
    scale = figure_scale(bbox, labels, words)
    if scale is not None:
        plan["scale"] = scale
    _with_known_scale(plan, labels, known_grids)
    crops = {}
    for (left, x0), (right, x1) in zip(labels["labels"], labels["labels"][1:]):
        if x1 <= x0:
            continue
        margin = (x1 - x0) * SPAN_MARGIN_SHARE
        crops[f"{left}-{right}"] = (round(max(x0 - margin, bbox[0] - LABEL_MARGIN_PT), 2), bbox[1],
                                    round(min(x1 + margin, bbox[2] + LABEL_MARGIN_PT), 2), bbox[3])
    if crops:
        plan["grid_crops"] = crops
    else:
        plan["grid_basis"] = "none"
        plan["notes"].append("通り芯の記号の並びから通りの間を作れない（図の全体を 1 つで読む）")
    return plan


def plan_figure(figure: dict[str, Any], words: list[tuple[str, float, float]],
                known_grids: dict[str, dict[str, float]] | None = None) -> dict[str, Any]:
    """図の種類ごとの読み方。known_grids は取込の道の通り芯の位置（{"X"|"Y": {名前: m}}・無ければ None）"""
    kind = figure.get("kind")
    if kind == "detail":
        return plan_detail(figure)
    if kind == "elevation":
        return plan_elevation(figure, words, known_grids)
    return plan_section(figure, words, known_grids)


# ---- 縮尺を図面から決める（板 T-S0・判断表 ER-DRW-41） ----
# 縮尺は 2 つの道で決める: (a) 図の題の右の縮尺の文字（「S=1/50」「1/200」）を、表題欄の用紙つきの縮尺（「A1：1/200」
# 「A3：1/400」）でこの頁の用紙に直した値、(b) 通り芯の間の寸法の文字 ÷ 記号の間の距離（figure_scale）。
# 2 つが 3% の中で合えば確定。合わない時は印刷の大きさ違い（比が √2・2・2√2・4）を先に疑い、合えば (b) を正とする。
# それでも合わなければ (b) を仮にして図面の質疑（責任者へ）に出す。(a) だけ・表題欄の既定だけの縮尺は仮（決定 22）。


def _word_boxes(words: list[dict[str, Any]] | None, size: tuple[float, float]) -> list[tuple[str, float, float, float, float]]:
    width, height = size
    out = []
    for word in words or []:
        box, text = word.get("bbox_2d"), _norm(word.get("text"))
        if text and isinstance(box, (list, tuple)) and len(box) == 4:
            x0, y0, x1, y1 = (float(v) for v in box)
            out.append((text, x0 * width, y0 * height, x1 * width, y1 * height))
    return out


def title_scale_text(figure: dict[str, Any], words: list[dict[str, Any]] | None,
                     size: tuple[float, float]) -> dict[str, Any] | None:
    """図の題の右（同じ行・TITLE_SCALE_REACH の中）の縮尺の文字。{"denominator", "paper", "text", "bbox"}。無ければ None"""
    from src.services.wall_bands import SCALE_TEXT, SLOPE_WORDS

    box = figure.get("title_bbox")
    if not box or len(box) != 4:
        return None
    x0, y0, x1, y1 = (float(v) for v in box)
    height = max(y1 - y0, 1.0)
    middle = (y0 + y1) / 2
    row = sorted((b for b in _word_boxes(words, size)
                  if abs((b[2] + b[4]) / 2 - middle) <= 0.6 * height and x1 - 0.5 * height <= b[1]
                  and b[1] - x1 <= TITLE_SCALE_REACH * height), key=lambda b: b[1])
    text, boxes, last = "", [], x1
    for item in row:
        if item[1] - last > TITLE_SCALE_REACH * height:
            break
        text, last = text + item[0], item[3]
        boxes.append(item)
        match = next((m for m in SCALE_TEXT.finditer(text)
                      if not SLOPE_WORDS.search(text[max(0, m.start() - 6):m.start()])), None)   # 「勾配 1/100」は縮尺でない
        if match:
            return {"denominator": int(match.group(2)), "paper": match.group(1), "text": match.group(0),
                    "bbox": (round(x0, 2), round(y0, 2), round(max(b[3] for b in boxes), 2),
                             round(max(y1, *(b[4] for b in boxes)), 2))}
    return None


_PAPER_HEAD = re.compile(r"^(A[0-4])[:：=](.*)$")   # 区切りの無い「A1」は通り芯の記号のことがあるので採らない
_SCALE_LIST = re.compile(r"^(?:S=)?1[/:：](\d{2,4})((?:,\d{2,4})*)$")
PAPER_ROW_GAP_HEIGHTS = 6.0   # 用紙の名前の右に並ぶ縮尺の語どうしの隙間の上限（字の高さの倍・wall_bands と同じ）


def paper_scales(words: list[dict[str, Any]] | None, size: tuple[float, float]) -> dict[str, list[int]]:
    """表題欄などの用紙つきの縮尺（「A1：1/200」「A3：1/400」・「A1：1/50 1/30」・「A1：1/200,50」）。
    用紙の名前 → 分母の並び（書かれた順）。用紙の名前の右に同じ行で続く縮尺の語を全部採る"""
    boxes = _word_boxes(words, size)
    found: dict[str, list[int]] = {}

    def take(paper: str, text: str) -> bool:
        match = _SCALE_LIST.match(text)
        if not match:
            return False
        values = found.setdefault(paper, [])
        for value in [match.group(1), *[v for v in match.group(2).split(",") if v]]:
            if int(value) not in values:
                values.append(int(value))
        return True

    for text, x0, y0, x1, y1 in boxes:
        head = _PAPER_HEAD.match(text)
        if not head:
            continue
        paper, rest = head.group(1), head.group(2)
        if rest:
            take(paper, rest)
        height, middle, last = max(y1 - y0, 1.0), (y0 + y1) / 2, x1
        row = sorted((b for b in boxes if abs((b[2] + b[4]) / 2 - middle) <= 0.5 * height and b[1] >= x1 - 0.1 * height),
                     key=lambda b: b[1])
        for item in row:
            if item[1] - last > PAPER_ROW_GAP_HEIGHTS * height or _PAPER_HEAD.match(item[0]):
                break
            if not take(paper, item[0]):
                break
            last = item[3]
    return found


PAPER_STEPS = {"A0": 0, "A1": 1, "A2": 2, "A3": 3, "A4": 4}


def _paper_factor(drawn: str, page: str) -> float:
    """drawn の用紙の縮尺の図を page の用紙に縮めた（伸ばした）時の、実物の長さの倍（A 判は 1 つで √2）"""
    return 2 ** ((PAPER_STEPS[page] - PAPER_STEPS[drawn]) / 2)


def written_scale(found: dict[str, Any], papers: dict[str, list[int]], size: tuple[float, float]) -> dict[str, Any]:
    """図の題の縮尺の文字を、この頁の大きさの mm/pt に直す（描き方の知識 26: 用紙の名前の無い縮尺は元の大きな用紙の
    縮尺のことがある）。{"mm_per_page_point", "text", "note"}"""
    from src.services.wall_bands import paper_size

    page = paper_size(size)
    n, named = found["denominator"], found.get("paper")
    raw = round(n * PT_MM, 4)
    out = {"text": found["text"], "denominator": n, "raw_mm_per_page_point": raw}
    if named and page and named != page and named in PAPER_STEPS:
        factor = _paper_factor(named, page)
        return {**out, "mm_per_page_point": round(raw * factor, 4),
                "note": f"題の縮尺は {named} の物なので、この頁の {page} の大きさに直した"}
    if named or not page or not papers:
        return {**out, "mm_per_page_point": raw, "note": "題の縮尺の文字のまま"}
    if n in papers.get(page, []):
        return {**out, "mm_per_page_point": raw, "note": f"表題欄の {page} の縮尺と同じ"}
    others = [p for p in papers if p != page and p in PAPER_STEPS]
    listed = [p for p in others if n in papers[p]]
    if listed:
        factor = _paper_factor(listed[0], page)
        return {**out, "mm_per_page_point": round(raw * factor, 4),
                "note": f"表題欄で {listed[0]} の縮尺なので、この頁の {page} の大きさに直した"}
    if page in papers and len(others) == 1:
        # 表題欄が元の用紙とこの頁の用紙の縮尺を並べる図面（A1：1/50・A3：1/100）は、題の縮尺を元の用紙の物とみる
        factor = _paper_factor(others[0], page)
        return {**out, "mm_per_page_point": round(raw * factor, 4),
                "note": f"表題欄が {others[0]} と {page} の縮尺を並べるので、題の縮尺を {others[0]} の物とみて直した"}
    return {**out, "mm_per_page_point": raw, "note": "題の縮尺の文字のまま（表題欄と照らせない）"}


def _print_ratio(a: float, b: float) -> float | None:
    """a / b が用紙の縮みの比（PRINT_RATIOS とその逆）に 3% の中で合えば、その比"""
    ratio = a / b
    for value in PRINT_RATIOS:
        for candidate in (value, 1 / value):
            if abs(ratio - candidate) <= candidate * SCALE_AGREEMENT:
                return round(candidate, 4)
    return None


def _grid_basis(plan: dict[str, Any]) -> str:
    """(b) の出どころの名前: 図の中の通りの寸法の文字か、取込の道の通り芯の位置か"""
    return "import_grid_positions" if (plan.get("scale") or {}).get("basis") == "import_grid_positions" \
        else "grid_dimensions"


def _own_basis(plan: dict[str, Any]) -> str:
    return "import_grid_positions" if _grid_basis(plan) == "import_grid_positions" else "figure_grid_dimensions"


def reconcile_scale(plan: dict[str, Any], written: dict[str, Any] | None) -> bool:
    """(a) 題の縮尺と (b) 通りの寸法の縮尺を照らす。決めた時は plan を書き換えて True（決まらなければ何もしない）"""
    if written is None:
        return False
    plan["written_scale"] = written
    written_basis = "title_block" if written.get("source") == "title_block" else "figure_title_text"
    grid = plan["scale"].get("mm_per_page_point") if plan.get("scale") else None
    grid_basis = _grid_basis(plan)
    title = written["mm_per_page_point"]
    if grid is None:
        if written.get("source") == "title_block":
            return False           # 同じ頁のほかの図の通りの寸法を先に借り、無ければ表題欄を仮に置く（plan_page）
        plan.update(mm_per_page_point=title, scale_basis="figure_title_text", scale_confirmed=False,
                    unconfirmed_reason="scale_from_title")
        plan["notes"].append(f"縮尺は図の題の「{written['text']}」から仮に決めた（{written['note']}・通りの寸法で確かめられない）")
        return True
    if abs(grid - title) <= title * SCALE_AGREEMENT:
        plan.update(mm_per_page_point=grid, scale_basis=f"{written_basis}_and_{grid_basis}", scale_confirmed=True)
        plan["notes"].append(f"縮尺は「{written['text']}」（{written['note']}）と通りの寸法が合うので確定")
        return True
    ratio = _print_ratio(grid, written["raw_mm_per_page_point"]) or _print_ratio(grid, title)
    if ratio:
        plan.update(mm_per_page_point=grid, scale_basis=f"{grid_basis}_over_printed_title", scale_confirmed=True)
        plan["notes"].append(f"「{written['text']}」と通りの寸法の縮尺の比が {ratio} で、印刷の大きさ違いなので"
                             "通りの寸法を正とした")
        return True
    # 合わない: 通りの間が 2 つ以上そろう寸法の縮尺を仮にする（1 つだけの間は拾った文字が寸法か確かめられないので
    # 文字の縮尺を仮にする）。どちらが正しいかは図面の質疑で責任者へ（読みの確かめと混ぜない・決定 21）
    by_grid = len(plan["scale"].get("spans") or []) >= 2
    plan.update(mm_per_page_point=grid if by_grid else title,
                scale_basis=_own_basis(plan) if by_grid else written_basis, scale_confirmed=False,
                unconfirmed_reason="scale_conflict")
    plan["scale_query"] = {"title_text": written["text"], "title_mm_per_page_point": title,
                           "grid_mm_per_page_point": grid, "title_bbox": plan.get("title_bbox")}
    plan["notes"].append(f"「{written['text']}」と通りの寸法の縮尺が合わない（"
                         f"{'通りの寸法' if by_grid else '文字の縮尺'}を仮にして図面の質疑）")
    return True


def plan_page(figures: list[dict[str, Any]], words: list[dict[str, Any]] | None,
              size: tuple[float, float], kinds: tuple[str, ...] = EMBEDDED_KINDS,
              known_grids: dict[str, dict[str, float]] | None = None) -> list[dict[str, Any]]:
    """頁の図ごとの読み方（kinds の種類の、範囲の分かる図）。図の中で縮尺が決まらない図は、同じ頁の同じ種類の
    ほかの図の縮尺が 3% の中でそろえば借りる（詳細図は図ごとに縮尺が違うので借りない）"""
    from src.services.wall_bands import title_scales

    points = _page_words(words, size)
    chosen = [figure for figure in figures
              if figure.get("kind") in kinds and figure.get("kind") in READ_KINDS and figure.get("bbox")]
    plans = [plan_figure(figure, points, known_grids) for figure in chosen]
    from src.services.wall_bands import paper_size

    papers = paper_scales(words, size)
    page_paper = paper_size(size)
    if page_paper in papers:
        block = [{"mm_per_pt": round(n * PT_MM, 4), "text": f"{page_paper}:1/{n}"} for n in papers[page_paper]]
    else:
        block = [] if papers else title_scales(list(words or []), size)
    written_of = []
    for figure, plan in zip(chosen, plans):
        plan["title_bbox"] = figure.get("title_bbox")
        found = title_scale_text(figure, words, size)
        if found:
            written_of.append({**written_scale(found, papers, size), "source": "figure_title"})
        elif len(block) == 1 and plan["kind"] != "detail":
            # 題に縮尺の無い図は、表題欄のこの頁の用紙の縮尺（1 つだけの時）を (a) にする（詳細図は図ごとに違うので使わない）
            written_of.append({"text": block[0]["text"], "mm_per_page_point": block[0]["mm_per_pt"],
                               "raw_mm_per_page_point": block[0]["mm_per_pt"], "note": "表題欄のこの頁の用紙の縮尺",
                               "source": "title_block"})
        else:
            written_of.append(None)
    borrowed: dict[str, float] = {}
    for kind in ("section", "elevation"):
        own = [p["scale"]["mm_per_page_point"] for p in plans if p["kind"] == kind and p["scale"]
               and p["scale"].get("mm_per_page_point")]
        if own:
            middle = statistics.median(own)
            if all(abs(v - middle) <= middle * SCALE_AGREEMENT for v in own):
                borrowed[kind] = round(middle, 4)
    for index, plan in enumerate(plans):
        plan.setdefault("unconfirmed_reason", "scale_from_other_figure")
        if reconcile_scale(plan, written_of[index]):
            continue
        own_scale = plan["scale"].get("mm_per_page_point") if plan["scale"] else None
        if own_scale and len(plan["scale"]["spans"]) >= 2:
            plan.update(mm_per_page_point=own_scale, scale_basis=_own_basis(plan), scale_confirmed=True)
        elif own_scale:
            # 通りの間が 1 つだけ: 拾った文字が通りの間の寸法か突き合わせられない。ほかの図の縮尺と 3% の中で合う時だけ確定
            others = [p["scale"]["mm_per_page_point"] for i, p in enumerate(plans) if i != index and p["scale"]
                      and p["kind"] == plan["kind"] and p["scale"].get("mm_per_page_point")]
            agreed = any(abs(own_scale - v) <= v * SCALE_AGREEMENT for v in others)
            plan.update(mm_per_page_point=own_scale, scale_basis="figure_grid_dimensions", scale_confirmed=agreed)
            if not agreed:
                plan["notes"].append("通りの間の寸法が 1 つだけで、ほかの図と突き合わせられない（寸法は推奨にとどめる）")
        elif borrowed.get(plan["kind"]):
            plan.update(mm_per_page_point=borrowed[plan["kind"]], scale_basis="other_figures_on_page",
                        scale_confirmed=False)
            plan["notes"].append("縮尺は同じ頁の同じ種類のほかの図から借りた（寸法は推奨にとどめる）")
        elif len(block) == 1 and plan["kind"] != "detail":
            # 図の中にも題にも縮尺が無い: 表題欄のこの頁の用紙の縮尺を仮に置き、寸法の読みを止めない（決定 22）
            plan.update(mm_per_page_point=block[0]["mm_per_pt"], scale_basis="title_block", scale_confirmed=False,
                        unconfirmed_reason="scale_from_title_block")
            plan["notes"].append(f"縮尺は表題欄の「{block[0]['text']}」を仮に置いた（図の中に縮尺の手がかりが無い）")
        else:
            plan.update(mm_per_page_point=None, scale_basis=None, scale_confirmed=False)
            plan["notes"].append("縮尺が決まらない（形は読むが寸法は人に聞く）")
    return plans


def unread_sections(figures: list[dict[str, Any]], kinds: tuple[str, ...] = EMBEDDED_KINDS) -> list[dict[str, Any]]:
    """読む種類と分かるのに読めない図（範囲の分からない図・読む種類の題を含む種類の違う題の塊）。黙って落とさず質問にする"""
    from src.services.reading.figures import figure_kind

    out = []
    for figure in figures:
        if figure.get("kind") in kinds and not figure.get("bbox"):
            out.append(figure)
        elif figure.get("kind") == "mixed" and any(figure_kind(t) in kinds for t in figure.get("titles") or []):
            out.append(figure)
    return out


def whole_page_figure(figures: list[dict[str, Any]], words: list[dict[str, Any]] | None,
                      size: tuple[float, float], kinds: tuple[str, ...] = READ_KINDS) -> dict[str, Any] | None:
    """独立した頁（断面図・詳細図・軸組図の頁）で、読む種類の図の範囲が 1 つも決まらない時に、表題欄を除いた頁の全体を
    1 つの図にする。頁の種類は、図名の欄の文字（頁の題）の種類。題の欄が無い頁は、頁の図が全部同じ種類の範囲の
    分からない図の時だけ（題の無い塊・伏図などがある頁では決めない＝伏図を断面として読まない）。決まらなければ None"""
    from src.services.drawing_text_reading import page_title
    from src.services.reading.figures import figure_kind, title_block_area

    if any(f.get("kind") in kinds and f.get("bbox") for f in figures):
        return None
    missing = [f for f in figures if f.get("kind") in kinds and not f.get("bbox")]
    title = page_title(words) if words else None
    page_kind = figure_kind(title) if title else None
    if page_kind in kinds:
        kind = page_kind
    elif title is None and missing and len(missing) == len(figures) and len({f["kind"] for f in missing}) == 1:
        kind = missing[0]["kind"]
    else:
        return None
    width, height = size
    box = (0.0, 0.0, float(width), float(height))
    area = title_block_area(words, size)
    if area is not None:
        if area[1] >= height / 2:
            box = (0.0, 0.0, float(width), float(area[1]))
        elif area[0] >= width / 2:
            box = (0.0, 0.0, float(area[0]), float(height))
    names = [f.get("title") for f in missing if f.get("title")]
    return {"kind": kind, "title": title or "・".join(names) or None, "titles": names or None, "bbox": box,
            "bbox_source": "whole_page", "title_source": "title_block" if title else "pdf_text",
            "covers": len(missing)}


def _crop_count(plan: dict[str, Any]) -> int:
    return len(plan["grid_crops"])


async def read_page_sections(pdf_path: Path, page: int, words: list[dict[str, Any]] | None, *,
                             visual_reader, figures: list[dict[str, Any]] | None = None,
                             max_crops: int = MAX_CROPS_PER_PAGE,
                             budget_seconds: float = PAGE_BUDGET_SECONDS, ensure_active=None,
                             kinds: tuple[str, ...] = EMBEDDED_KINDS, whole_page: bool = False,
                             known_grids: dict[str, dict[str, float]] | None = None) -> dict[str, Any]:
    """頁 1 枚の kinds の種類の図を全部読む。図の検出の結果（figures）を渡さなければ検出する。whole_page が真なら、
    独立した頁で範囲の決まらない図を、頁の全体で読む（`whole_page_figure`）。
    返す形: {"page", "status", "figures": [読み方と結果], "candidates", "questions", "excluded"}（平らな一覧は図の題と種類つき）"""
    from src.services.reading.figures import figures_on_page

    out: dict[str, Any] = {"version": ROUTER_VERSION, "page": page, "status": "ok", "knowledge": _knowledge.stamp(),
                           "figures": [], "candidates": [], "questions": [], "excluded": []}
    if figures is None:
        found = await asyncio.to_thread(figures_on_page, pdf_path, page, words)
        if found.get("status") != "ok":
            out.update(status="error", reason=found.get("reason") or "図を検出できない")
            return out
        figures = found["figures"]
    try:
        size = await asyncio.to_thread(figure_reading.page_size_pt, pdf_path, page)
    except ValueError as exc:
        out.update(status="error", reason=str(exc))
        return out
    out["page_size"] = [round(float(size[0]), 3), round(float(size[1]), 3)]   # 頁の点の大きさ（枠を頁の割合へ直す・T-M0）
    whole = whole_page_figure(figures, words, size, kinds) if whole_page else None
    if whole is not None:
        figures = [f for f in figures if not (f.get("kind") in kinds and not f.get("bbox"))] + [whole]
    plans = plan_page(figures, words, size, kinds, known_grids)
    if whole is not None:
        for plan in plans:
            if plan["figure_bbox"] == whole["bbox"]:
                plan["notes"].append("図の範囲が決まらないので、表題欄を除いた頁の全体を 1 つの図として読む")
    for figure in unread_sections(figures, kinds):
        reason = figure.get("reason") or ("種類の違う題が 1 つの塊に入った図（断面の範囲が分からない）"
                                          if figure.get("kind") == "mixed" else "図の範囲が分からない")
        out["figures"].append({"title": figure.get("title"), "titles": figure.get("titles"),
                               "figure_bbox": tuple(figure["bbox"]) if figure.get("bbox") else None,
                               "status": "skipped", "reason": reason, "grids": []})
        out["questions"].append({"grid": None, "shape_id": None, "reason": "figure_not_read", "detail": reason,
                                 "figure_title": figure.get("title") or "・".join(figure.get("titles") or []),
                                 "evidence": {"page": page, "page_bbox": tuple(figure["bbox"]) if figure.get("bbox")
                                              else None}})
    started, sent = time.monotonic(), 0
    for plan in plans:
        entry = {key: plan[key] for key in ("kind", "title", "figure_bbox", "rotation", "grid_basis", "scale_basis",
                                            "mm_per_page_point", "scale_confirmed", "notes")}
        entry["scale"] = plan["scale"]
        entry["grids"] = [name for name in plan["grid_crops"]]
        if plan.get("written_scale"):
            entry["written_scale"] = plan["written_scale"]
        out["figures"].append(entry)
        if plan.get("scale_query"):
            # 図面の質疑（読みの確かめと混ぜない・決定 21）: 図の題の縮尺と通りの寸法が食い違う
            query = plan["scale_query"]
            out["questions"].append({
                "grid": None, "shape_id": None, "reason": "scale_conflict", "query": "drawing",
                "detail": (f"図面ではこの図の縮尺が「{query['title_text']}」（この頁の大きさで 1/"
                           f"{round(query['title_mm_per_page_point'] / PT_MM)}）ですが、通り芯の寸法からは約 1/"
                           f"{round(query['grid_mm_per_page_point'] / PT_MM)} です。どちらが正しいですか"),
                "figure_title": plan["title"], "suggested_mm_per_page_point": plan["mm_per_page_point"],
                "candidates_mm_per_page_point": [query["title_mm_per_page_point"], query["grid_mm_per_page_point"]],
                "evidence": {"page": page, "page_bbox": tuple(query["title_bbox"]) if query.get("title_bbox")
                             else plan["figure_bbox"]}})
        skip = None
        if sent + _crop_count(plan) > max_crops:
            skip = f"1 頁で送る切り出しの上限（{max_crops}）を超える"
        elif time.monotonic() - started > budget_seconds:
            skip = f"1 頁の断面の読みの時間（{budget_seconds:.0f} 秒）を超えた"
        if skip:
            entry.update(status="skipped", reason=skip)
            out["questions"].append({"grid": None, "shape_id": None, "reason": "figure_not_read", "detail": skip,
                                     "figure_title": plan["title"],
                                     "evidence": {"page": page, "page_bbox": plan["figure_bbox"]}})
            continue
        if ensure_active is not None:
            await ensure_active()          # 取り消された取込では、残りの図を送らない（費用を止める）
        sent += _crop_count(plan)
        reading = await figure_reading.read_section_async(
            pdf_path, page, plan["figure_bbox"], plan["grid_crops"], visual_reader=visual_reader,
            mm_per_page_point=plan["mm_per_page_point"], words=words, rotation=plan["rotation"],
            scale_confirmed=plan["scale_confirmed"], figure_kind=plan["kind"],
            unconfirmed_reason=plan.get("unconfirmed_reason", "scale_from_other_figure"))
        entry.update(status="read", grid_status=reading["grids"])
        if reading.get("scale_basis") == "ai_scale_cues":
            # 図の中の通りから縮尺が決まらず、AI の手がかりをコードが照合して決めた（板 T-P1 の (3)）
            entry.update(mm_per_page_point=reading["mm_per_page_point"], scale_confirmed=reading["scale_confirmed"],
                         scale_basis="ai_scale_cues")
        if (reading.get("scale_cues") or {}).get("asked"):
            entry["scale_cues"] = reading["scale_cues"]
        if (reading.get("relevance") or {}).get("asked"):
            # 型枠に関係しないと AI が答えて測らなかった切り出し（板 T-P1 の (3)・reading/relevance.py・黙って捨てない）
            entry["relevance"] = reading["relevance"]
        for key in ("candidates", "questions", "excluded"):
            for item in reading[key]:
                out[key].append({**item, "figure_title": plan["title"], "figure_kind": plan["kind"]})
    return out


async def read_document_async(pdf: bytes | str | Path, *, visual_reader, pages: list[int] | None = None,
                              filename: str | None = None, material_kind: str | None = None, allow_ai: bool | None = None,
                              words_by_page: dict[int, list[dict[str, Any]]] | None = None,
                              kinds: tuple[str, ...] = READ_KINDS,
                              known_grids: dict[str, dict[str, float]] | None = None) -> dict[str, Any]:
    """図面 1 つの全頁（pages を渡せばその頁）の断面・詳細・軸組の図を読む（試験・道具・後の段の入口）。
    known_grids は取込の道の通り芯の位置（{"X"|"Y": {名前: m}}。図の中に通りの寸法が無い図の縮尺に使う）。
    独立した頁で図の範囲が決まらない時は頁の全体で読む。文字の層の無い頁は読まずに理由を残す（画像だけの図面の
    図の検出は後の段）"""
    from src.services.watches.drawing_words import document_words

    with tempfile.TemporaryDirectory(prefix="cad-sections-src-") as directory:
        if isinstance(pdf, (str, Path)):
            path = Path(pdf)
        else:
            path = Path(directory) / "source.pdf"
            path.write_bytes(bytes(pdf))
        count = None
        if words_by_page is None:
            count = await asyncio.to_thread(_page_count, path)
            words_by_page = await asyncio.to_thread(document_words, path.read_bytes(), count)
        result: dict[str, Any] = {"version": ROUTER_VERSION, "knowledge": _knowledge.stamp(), "pages": {},
                                  "readings": [], "candidates": [], "questions": [], "excluded": []}
        if filename is not None or material_kind is not None or allow_ai is not None:
            from src.services.reading.material_plan import plan_from_words

            count = count if count is not None else await asyncio.to_thread(_page_count, path)
            registration = plan_from_words(filename or path.name, words_by_page, count,
                                           material_kind=material_kind, allow_ai=allow_ai)
            result.update({key: registration[key] for key in ("material_kind", "allow_ai", "workflow", "questions")})
            if not registration["allow_ai"] or not registration["workflow"]["detect_figures"]:
                # 比較用資料・原文照合専用資料・人が許可しない資料は画像の読取担当へ渡さない。
                for page in registration["pages"]:
                    if pages is None or page["page"] in pages:
                        result["pages"][str(page["page"])] = {"status": "local_only", "reason": page["reason"]}
                return result
        for page in pages or sorted(words_by_page):
            words = words_by_page.get(page)
            if not words:
                result["pages"][str(page)] = {"status": "skipped", "reason": "文字の層が無い頁"}
                continue
            read = await read_page_sections(path, page, words, visual_reader=visual_reader, kinds=kinds,
                                            whole_page=True, known_grids=known_grids)
            result["pages"][str(page)] = {k: read[k] for k in ("status", "figures") if k in read}
            for figure in read["figures"]:
                if figure.get("status") == "read":
                    result["readings"].append({"page": page, "title": figure["title"], "kind": figure["kind"],
                                               "knowledge_version": _knowledge.VERSION,
                                               "prompt_version": _role.sent_version(figure["kind"])})
            for key in ("candidates", "questions", "excluded"):
                result[key].extend({**item, "page": page} for item in read[key])
    return result


def read_document(pdf, **options) -> dict[str, Any]:
    """read_document_async の同期の入口（試験・道具用）"""
    return asyncio.run(read_document_async(pdf, **options))


def _page_count(path: Path) -> int:
    import subprocess

    info = subprocess.run(["pdfinfo", str(path)], check=True, timeout=120, capture_output=True, text=True).stdout
    match = re.search(r"^Pages:\s+(\d+)", info, re.MULTILINE)
    if not match:
        raise ValueError("頁の数を読めない")
    return int(match.group(1))


# ---- 取込の入口（W5 の (5) の 2） ----

SETTING_SECTIONS = "section_readings"        # 案件の設定の鍵（頁ごとの断面の読みの記録・新しい順に残す）
SETTING_SECTIONS_OMITTED = "section_readings_omitted"   # 上限で外した古い頁の数
SETTING_SECTIONS_OFF = "section_reading_off"  # 案件の設定でこれが true なら、取込で断面の図を読まない（費用を止める入口）
MAX_SECTION_ENTRIES = 60                     # 残す頁の数（超えた古い頁は数だけ残す）
MAX_ITEMS = 200                              # 頁 1 つで残す候補・質問・外した物の上限（超えた分は数だけ残す）


def _compact(read: dict[str, Any], drawing_id, floor_id, at: str, *,
             source_sha256: str | None = None) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "drawing_id": str(drawing_id) if drawing_id else None, "floor_id": str(floor_id) if floor_id else None,
        **({"source_sha256": source_sha256} if source_sha256 else {}),
        "page": read["page"], "at": at, "version": read["version"], "reader": figure_reading.READER_VERSION,
        "knowledge": read["knowledge"], "prompt_version": _role.sent_versions(),
        "provisional_kinds": sorted(_prov.enabled_kinds()), "status": read["status"],
        **({"reason": read["reason"]} if read.get("reason") else {}),
        **({"page_size": read["page_size"]} if read.get("page_size") else {}),
        "figures": [{key: value for key, value in figure.items() if key != "grid_status"}
                    for figure in read["figures"]],
    }
    for key in ("candidates", "questions", "excluded"):
        items = read[key]
        entry[key] = items[:MAX_ITEMS]
        if len(items) > MAX_ITEMS:
            entry[f"{key}_omitted"] = len(items) - MAX_ITEMS
    return entry


async def record_sections(db, project_id, entry: dict[str, Any]) -> None:
    """頁の断面の読みを案件の設定に残す（行の鍵を取って読み直す。同じ図面・頁の分を置き換える）"""
    from sqlalchemy import select
    from sqlalchemy.orm.attributes import flag_modified

    from src.db.models import Project

    project = (await db.execute(select(Project).where(Project.id == project_id).with_for_update()
                                .execution_options(populate_existing=True))).scalar_one()
    settings = dict(project.settings or {})
    # 同じ図面・頁の分だけ置き換える（保管しない都度の取込〈図面の id が無い〉は、別のファイルの記録を消さない）
    saved = [e for e in settings.get(SETTING_SECTIONS) or [] if isinstance(e, dict)
             and not (entry["drawing_id"] and e.get("drawing_id") == entry["drawing_id"]
                      and e.get("page") == entry["page"])]
    saved.append(entry)
    omitted = int(settings.get(SETTING_SECTIONS_OMITTED) or 0)
    if len(saved) > MAX_SECTION_ENTRIES:
        omitted += len(saved) - MAX_SECTION_ENTRIES
        saved = saved[-MAX_SECTION_ENTRIES:]
        settings[SETTING_SECTIONS_OMITTED] = omitted
    settings[SETTING_SECTIONS] = saved
    project.settings = settings
    flag_modified(project, "settings")
    await db.commit()


def summary_warning(read: dict[str, Any]) -> dict[str, Any] | None:
    """取込の結果の警告（読んだ図・候補・質問の数）。断面の図が無い頁は None"""
    figures = read.get("figures") or []
    if read.get("status") != "ok":
        return {"code": "W_SECTION_READING_FAILED", "severity": "review",
                "message": f"図面の中の断面の図を読めませんでした（{read.get('reason') or '理由不明'}）。"
                           "断面の腰壁・立上りは読取確認で確かめてください",
                "detail": {"page": read["page"], "reason": read.get("reason")}}
    if not figures:
        return None
    reasons: dict[str, int] = {}
    for question in read["questions"]:
        reasons[question["reason"]] = reasons.get(question["reason"], 0) + 1
    read_count = sum(1 for figure in figures if figure.get("status") == "read")
    return {"code": "W_SECTION_READING", "severity": "review" if read["questions"] else "info",
            "message": (f"図面の中の断面の図 {len(figures)} つのうち {read_count} つを通りごとに読みました"
                        f"（立上り・腰壁などの候補 {len(read['candidates'])}・確かめが要る形 {len(read['questions'])}）。"
                        "候補は確定前の読みで、数量にはまだ入れていません"),
            "detail": {"page": read["page"], "figures": len(figures), "read": read_count,
                       "candidates": len(read["candidates"]), "questions": len(read["questions"]),
                       "excluded": len(read["excluded"]), "question_reasons": dict(sorted(reasons.items()))}}


async def import_grid_lines(db, project_id) -> dict[str, dict[str, float]] | None:
    """取込の道が部材に残した通り芯の位置（階をまたいだ中央値・{"X"|"Y": {名前: m}}）。図ごとの読みの縮尺の
    手がかりに渡す（板 T-M0・読むだけ）。通り芯が 1 本も無ければ None。この後で AI を待つので取引を閉じる"""
    from src.services.grid_positions import load_grids, project_lines

    lines = project_lines(await load_grids(db, project_id))
    await db.commit()
    return lines if any(lines.values()) else None


async def read_import_page(db, project_id, drawing_id, floor_id, page: int, content: bytes,
                           words: list[dict[str, Any]] | None, ai_service, progress=None) -> dict[str, Any] | None:
    """取込の 1 頁の中の断面の図を、通りごとに実際の AI で読み、案件の設定に記録して、取込の警告を返す。
    読取の AI が Anthropic の時だけ（費用の上限の番が付く・Gemini には単価の表が無い）。案件の設定
    `section_reading_off` が true なら読まない。数量の列・部材は変えない"""
    from datetime import datetime, timezone

    from sqlalchemy import select

    from src.db.models import Project
    from src.services.anthropic_service import AnthropicService

    if not words:
        return None
    provider = getattr(ai_service, "gemini", None)
    if not isinstance(provider, AnthropicService):
        return None
    settings = (await db.execute(select(Project.settings).where(Project.id == project_id))).scalar_one_or_none() or {}
    await db.commit()          # AI を待つ間、取引（projects の共有の鍵）を開いたままにしない
    if settings.get(SETTING_SECTIONS_OFF) is True:
        return None
    known_grids = await import_grid_lines(db, project_id)
    reader = figure_reading.SectionReader(provider)
    with tempfile.TemporaryDirectory(prefix="cad-sections-import-") as directory:
        path = Path(directory) / "source.pdf"
        path.write_bytes(bytes(content))
        read = await read_page_sections(path, int(page), words, visual_reader=reader,
                                        ensure_active=getattr(progress, "ensure_active", None),
                                        known_grids=known_grids)
    figures = read.get("figures") or []
    if read.get("status") == "ok" and not figures:
        return None                                   # 断面の図の無い頁は記録しない
    source = await asyncio.to_thread(hashlib.sha256, content)
    await record_sections(db, project_id, _compact(
        read, drawing_id, floor_id, datetime.now(timezone.utc).isoformat(), source_sha256=source.hexdigest()))
    return summary_warning(read)


# ---- 一括取込の断面図・詳細図の頁（W5 の (6) の 2・2026-11-28） ----
# 仕分けが「軸組図・断面図・矩計（SECTION）」「詳細図・配筋図・架構図（DETAIL）」とした頁を、一括取込の実行計画に
# 載せて、頁の全部の断面・詳細・軸組の図を図ごとに読む（`read_document` と同じ読み方・独立した頁は頁の全体でも読む）。
# 部材と数量の列は変えない。読めなかった時も理由を記録に残す（頁の行き先の台帳が「読んだ」と「読めなかった理由」を分ける）。

FIGURE_PAGE_ROLES = ("SECTION", "DETAIL")     # 一括取込で図ごとに読む頁の役割（`api/import_routes.py` の BatchPageEntry）


def _not_read(page: int, reason: str) -> dict[str, Any]:
    return {"version": ROUTER_VERSION, "page": page, "status": "error", "reason": reason, "knowledge": _knowledge.stamp(),
            "figures": [], "candidates": [], "questions": [], "excluded": []}


def figure_page_result(read: dict[str, Any]) -> dict[str, Any]:
    """一括取込の頁ごとの結果の欄（status は done。読めなかった時も、理由を記録して警告に出す）"""
    figures = read.get("figures") or []
    read_count = sum(1 for figure in figures if figure.get("status") == "read")
    counts = {"figures": len(figures), "read": read_count, "candidates": len(read.get("candidates") or []),
              "questions": len(read.get("questions") or []), "excluded": len(read.get("excluded") or [])}
    if read.get("status") != "ok":
        warning = {"code": "W_FIGURE_PAGE_NOT_READ", "severity": "review",
                   "message": f"{read['page']}頁目の断面図・詳細図を読めませんでした（{read.get('reason') or '理由不明'}）。"
                              "この頁の腰壁・立上り・壁は読取確認で確かめてください",
                   "detail": {"page": read["page"], "reason": read.get("reason")}}
        return {"status": "done", "reason": read.get("reason"), **counts, "warnings": [warning]}
    reasons: dict[str, int] = {}
    for question in read.get("questions") or []:
        reasons[question["reason"]] = reasons.get(question["reason"], 0) + 1
    warning = {"code": "W_FIGURE_PAGE_READING", "severity": "review" if counts["questions"] else "info",
               "message": (f"{read['page']}頁目の図 {counts['figures']} つのうち {read_count} つを図ごとに読みました"
                           f"（腰壁・立上り・壁などの候補 {counts['candidates']}・確かめが要る形 {counts['questions']}）。"
                           "候補は確定前の読みで、数量にはまだ入れていません"),
               "detail": {"page": read["page"], **counts, "question_reasons": dict(sorted(reasons.items()))}}
    return {"status": "done", **counts, "warnings": [warning]}


async def read_figure_import_page(db, project_id, drawing_id, floor_id, page: int, content: bytes, ai_service,
                                  progress=None) -> dict[str, Any]:
    """一括取込の 1 頁（役割 SECTION・DETAIL）の断面・詳細・軸組の図を、図ごとに実際の AI で読み、案件の設定
    section_readings に記録して、頁ごとの結果の欄を返す。案件の設定 `section_reading_off` が true なら読まない
    （status skipped・記録しない）。読取の AI が Anthropic でない時（費用の上限の番が付かない）と、文字の層の無い頁
    （画像だけの図面の図の検出は後の段）は読まずに、理由を記録する。費用の上限の番は ai_service に付いている物を使う"""
    from datetime import datetime, timezone

    from sqlalchemy import select

    from src.db.models import Project
    from src.services.anthropic_service import AnthropicService
    from src.services.import_pipeline_service import ImportPipelineService

    settings = (await db.execute(select(Project.settings).where(Project.id == project_id))).scalar_one_or_none() or {}
    await db.commit()          # AI を待つ間、取引（projects の共有の鍵）を開いたままにしない
    if settings.get(SETTING_SECTIONS_OFF) is True:
        return {"status": "skipped", "reason": "案件の設定で、断面の図の読みを止めている",
                "warnings": [{"code": "W_FIGURE_PAGE_OFF", "severity": "info",
                              "message": f"{page}頁目の断面図・詳細図は、案件の設定で読みを止めているので読みませんでした",
                              "detail": {"page": page}}]}
    words = await asyncio.to_thread(ImportPipelineService._extract_pdf_text_evidence, content, int(page), True)
    provider = getattr(ai_service, "gemini", None)
    if not words:
        read = _not_read(int(page), "文字の層が無い頁（画像だけの図面の図の検出は後の段）")
    elif not isinstance(provider, AnthropicService):
        read = _not_read(int(page), "読取の AI が図ごとの読みに対応していない（費用の上限の番が付く AI だけで読む）")
    else:
        known_grids = await import_grid_lines(db, project_id)
        reader = figure_reading.SectionReader(provider)
        with tempfile.TemporaryDirectory(prefix="cad-figures-import-") as directory:
            path = Path(directory) / "source.pdf"
            path.write_bytes(bytes(content))
            read = await read_page_sections(path, int(page), words, visual_reader=reader,
                                            ensure_active=getattr(progress, "ensure_active", None),
                                            kinds=READ_KINDS, whole_page=True, known_grids=known_grids)
        if read.get("status") == "ok" and not read.get("figures"):
            read.update(status="error", reason="頁の中に断面・詳細・軸組の図が見つからない（図の題も頁の題も読む種類でない）")
    source = await asyncio.to_thread(hashlib.sha256, content)
    await record_sections(db, project_id, _compact(
        read, drawing_id, floor_id, datetime.now(timezone.utc).isoformat(), source_sha256=source.hexdigest()))
    return figure_page_result(read)


# ---- 人に見せる（W5 の (5) の残り・2026-11-28 第 150 回） ----
# 取込が残した読み（section_readings）を、見張り「伏図の頁の断面の図」の根拠と内訳の文にする。AI を使わない・
# 数量の列を変えない。候補は確定前（導出）の読みなので、人が答えた時だけ部材になる（watches/section_walls_fix.py）。

QUESTION_REASONS = {
    "kind_unknown": "種類（腰壁・立上り・柱など）を決められない",
    "kind_provisional": "種類を仮に決めた（確かめ待ち）",
    "missing_line_support": "左右の縦の線が図に見つからない（読み違いの恐れ）",
    "too_narrow_to_verify": "細すぎて線で確かめられない",
    "scale_unknown": "縮尺が分からず寸法を出せない",
    "scale_from_other_figure": "縮尺を同じ頁のほかの断面の図から借りた（寸法は推奨）",
    "scale_from_cue": "縮尺を図の縮尺の文字・寸法の文字から仮に決めた（寸法は推奨）",
    "scale_from_title": "縮尺を図の題の縮尺の文字から仮に決めた（通りの寸法で確かめられない・寸法は仮）",
    "scale_from_title_block": "縮尺を表題欄の縮尺から仮に置いた（図の中に手がかりが無い・寸法は仮）",
    "scale_conflict": "図の題の縮尺と通りの寸法が合わない（図面の質疑・寸法は仮）",
    "drawn_too_coarse": "図の縮尺が小さく、図から計った寸法は仮（寸法の書き込みか詳細図で確かめる）",
    "not_measured": "形を挙げたが寸法を答えなかった",
    "invalid_bbox": "答えた枠が画像の外",
    "invalid_crop": "通りの切り出しを作れない",
    "reader_failed": "通りを読めなかった",
    "missing_id": "どの形の答えか決められない",
    "duplicate_answer": "同じ形に答えが 2 つある",
    "figure_not_read": "図を読まなかった",
}
MAX_DETAIL_LINES = 12          # 内訳に並べる行の上限（超えた分は数だけ）


def find_reading(readings: list[dict[str, Any]] | None, drawing_id, page: int) -> dict[str, Any] | None:
    """案件の設定の読み（section_readings）から、図面と頁の読みを返す（同じ頁が 2 つあれば新しい方）"""
    found = None
    for entry in readings or []:
        if (isinstance(entry, dict) and entry.get("drawing_id") is not None
                and str(entry.get("drawing_id")) == str(drawing_id) and str(entry.get("page")) == str(page)):
            found = entry
    return found


def _mm(value) -> str:
    return f"{round(float(value)):d}" if isinstance(value, (int, float)) else "?"


def _across(item: dict[str, Any], prefix: str = "") -> str:
    """形の横の幅の文（軸組図は通りに沿った長さ・断面図と詳細図は厚さ）"""
    if f"{prefix}length_mm" in item:
        return f"長さ {_mm(item.get(prefix + 'length_mm'))}"
    return f"厚さ {_mm(item.get(prefix + 'thickness_mm'))}"


def _where(item: dict[str, Any]) -> str:
    title = item.get("figure_title") or "断面の図"
    return f"{title}の通り {item['grid']}" if item.get("grid") else str(title)


def reading_lines(entry: dict[str, Any]) -> dict[str, Any]:
    """1 頁の読みを、根拠の文（evidence）・内訳の行（details）・候補の数にする。
    候補は「どの図のどの通りに、何が、高さ×厚さ（mm）」。質問は「どこで、何が、なぜ確かめが要るか（推奨の寸法）」"""
    if entry.get("status") != "ok":
        return {"evidence": (f"ソフトはこの頁の断面の図を読もうとしましたが、読めませんでした"
                             f"（{entry.get('reason') or '理由不明'}）。"),
                "details": (), "candidates": 0, "questions": 0}
    candidates = [c for c in entry.get("candidates") or [] if isinstance(c, dict)]
    questions = [q for q in entry.get("questions") or [] if isinstance(q, dict)]
    excluded = [e for e in entry.get("excluded") or [] if isinstance(e, dict)]
    n_candidates = len(candidates) + int(entry.get("candidates_omitted") or 0)
    n_questions = len(questions) + int(entry.get("questions_omitted") or 0)
    n_excluded = len(excluded) + int(entry.get("excluded_omitted") or 0)
    figures = [f for f in entry.get("figures") or [] if isinstance(f, dict)]
    read = sum(1 for f in figures if f.get("status") == "read")
    lines: list[str] = []
    for c in candidates:
        name = figure_reading.KIND_NAMES.get(c.get("kind"), "壁")
        lines.append(f"候補（確定前）: {_where(c)} に{name} 高さ {_mm(c.get('height_mm'))}・{_across(c)}mm")
    for q in questions:
        reason = QUESTION_REASONS.get(q.get("reason"), str(q.get("reason") or "理由不明"))
        kind = figure_reading.KIND_NAMES.get(q.get("kind")) if q.get("kind") else None
        size = ""
        if q.get("suggested_height_mm") is not None or q.get("suggested_thickness_mm") is not None \
                or q.get("suggested_length_mm") is not None:
            size = f"（推奨 高さ {_mm(q.get('suggested_height_mm'))}・{_across(q, 'suggested_')}mm）"
        detail = f"・{q['detail']}" if q.get("detail") and q.get("reason") == "figure_not_read" else ""
        lines.append(f"確かめが要る形: {_where(q)}{'の' + kind if kind else ''}・{reason}{detail}{size}")
    shown = lines[:MAX_DETAIL_LINES]
    rest = len(lines) - len(shown) + (n_candidates - len(candidates)) + (n_questions - len(questions))
    if rest > 0:
        shown.append(f"ほか {rest} 件（読取の記録 section_readings に残っています）")
    evidence = (f"ソフトはこの頁の断面の図 {len(figures)} つのうち {read} つを通りごとに読みました"
                f"（読取 {entry.get('reader') or '?'}・{str(entry.get('at') or '')[:10]}）: 腰壁・立上りなどの候補 "
                f"{n_candidates}・確かめが要る形 {n_questions}・型枠の壁でないと外した形 {n_excluded}。"
                "候補はソフトの確定前の読みで、数量には入れていません。下の内訳を断面の図で確かめ、"
                "長さ（伏図の通りの長さ）を入れて壁を作ってください。")
    return {"evidence": evidence, "details": tuple(shown), "candidates": n_candidates, "questions": n_questions}
