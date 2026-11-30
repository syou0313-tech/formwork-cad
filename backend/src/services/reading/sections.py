"""頁の中の断面の図を、通りごとの読みへ渡す（読取のハーネス 段 2 の D・作業指示書 W5 の (5) の 2・2026-11-28）。

図の検出（`figures.py`）が「断面」と決めた図ごとに、AI を使わない規則で次を決め、`figure_reading.read_section_async`
へ渡す。名前と枠は文字の層から決める（AI に作らせない・段 0 の決まり 3）。

1. 通り芯の記号: 図の枠（と少し外）の語のうち、通り芯の書き方（X1・Y2・数字だけ・英字・いろは）で、一列にそろい、
   番号が順に進む並び。横一列 → 縦の通り芯、縦一列 → 横の通り芯（縦に描いた図）。
2. 縮尺（頁の 1pt が実物の何 mm か）: 隣の通り芯の記号の中ほどにある寸法の文字 ÷ 記号の間の距離。通りの間ごとに
   求め、3% の中でそろう時だけ使う。図の中に無ければ、同じ頁のほかの断面の図の縮尺を借りる（借りた時は寸法を
   推奨にとどめる）。どれも無ければ縮尺は決めない（形は読むが寸法は人に聞く）。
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
SPAN_MARGIN_SHARE = 0.05      # 軸組図の通りの間の切り出しの余白（通りの間の距離に対する割合・柱の面を入れる）
READ_KINDS = ("section", "detail", "elevation")   # 図ごとに読む図の種類（W5 の (6)）
EMBEDDED_KINDS = ("section",)  # 取込の伏図の頁で読む種類（W5 の (5)・費用を今のままにする）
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
        if key is None or not (key[0] in GRID_HEADS or key[0].startswith("#")):
            continue
        groups.setdefault(key[0], []).append((_norm(text), key[1], x, y))
    found = []
    for head, items in groups.items():
        named = head in GRID_HEADS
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


def plan_section(figure: dict[str, Any], words: list[tuple[str, float, float]]) -> dict[str, Any]:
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


def plan_elevation(figure: dict[str, Any], words: list[tuple[str, float, float]]) -> dict[str, Any]:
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


def plan_figure(figure: dict[str, Any], words: list[tuple[str, float, float]]) -> dict[str, Any]:
    """図の種類ごとの読み方"""
    kind = figure.get("kind")
    if kind == "detail":
        return plan_detail(figure)
    if kind == "elevation":
        return plan_elevation(figure, words)
    return plan_section(figure, words)


def plan_page(figures: list[dict[str, Any]], words: list[dict[str, Any]] | None,
              size: tuple[float, float], kinds: tuple[str, ...] = EMBEDDED_KINDS) -> list[dict[str, Any]]:
    """頁の図ごとの読み方（kinds の種類の、範囲の分かる図）。図の中で縮尺が決まらない図は、同じ頁の同じ種類の
    ほかの図の縮尺が 3% の中でそろえば借りる（詳細図は図ごとに縮尺が違うので借りない）"""
    points = _page_words(words, size)
    plans = [plan_figure(figure, points) for figure in figures
             if figure.get("kind") in kinds and figure.get("kind") in READ_KINDS and figure.get("bbox")]
    borrowed: dict[str, float] = {}
    for kind in ("section", "elevation"):
        own = [p["scale"]["mm_per_page_point"] for p in plans if p["kind"] == kind and p["scale"]
               and p["scale"].get("mm_per_page_point")]
        if own:
            middle = statistics.median(own)
            if all(abs(v - middle) <= middle * SCALE_AGREEMENT for v in own):
                borrowed[kind] = round(middle, 4)
    for index, plan in enumerate(plans):
        own_scale = plan["scale"].get("mm_per_page_point") if plan["scale"] else None
        if own_scale and len(plan["scale"]["spans"]) >= 2:
            plan.update(mm_per_page_point=own_scale, scale_basis="figure_grid_dimensions", scale_confirmed=True)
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
                             kinds: tuple[str, ...] = EMBEDDED_KINDS, whole_page: bool = False) -> dict[str, Any]:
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
    whole = whole_page_figure(figures, words, size, kinds) if whole_page else None
    if whole is not None:
        figures = [f for f in figures if not (f.get("kind") in kinds and not f.get("bbox"))] + [whole]
    plans = plan_page(figures, words, size, kinds)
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
        out["figures"].append(entry)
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
            scale_confirmed=plan["scale_confirmed"], figure_kind=plan["kind"])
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
                              words_by_page: dict[int, list[dict[str, Any]]] | None = None,
                              kinds: tuple[str, ...] = READ_KINDS) -> dict[str, Any]:
    """図面 1 つの全頁（pages を渡せばその頁）の断面・詳細・軸組の図を読む（試験・道具・後の段の入口）。
    独立した頁で図の範囲が決まらない時は頁の全体で読む。文字の層の無い頁は読まずに理由を残す（画像だけの図面の
    図の検出は後の段）"""
    from src.services.watches.drawing_words import document_words

    with tempfile.TemporaryDirectory(prefix="cad-sections-src-") as directory:
        if isinstance(pdf, (str, Path)):
            path = Path(pdf)
        else:
            path = Path(directory) / "source.pdf"
            path.write_bytes(bytes(pdf))
        if words_by_page is None:
            count = await asyncio.to_thread(_page_count, path)
            words_by_page = await asyncio.to_thread(document_words, path.read_bytes(), count)
        result: dict[str, Any] = {"version": ROUTER_VERSION, "knowledge": _knowledge.stamp(), "pages": {},
                                  "readings": [], "candidates": [], "questions": [], "excluded": []}
        for page in pages or sorted(words_by_page):
            words = words_by_page.get(page)
            if not words:
                result["pages"][str(page)] = {"status": "skipped", "reason": "文字の層が無い頁"}
                continue
            read = await read_page_sections(path, page, words, visual_reader=visual_reader, kinds=kinds,
                                            whole_page=True)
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


def _compact(read: dict[str, Any], drawing_id, floor_id, at: str) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "drawing_id": str(drawing_id) if drawing_id else None, "floor_id": str(floor_id) if floor_id else None,
        "page": read["page"], "at": at, "version": read["version"], "reader": figure_reading.READER_VERSION,
        "knowledge": read["knowledge"], "prompt_version": _role.sent_versions(),
        "provisional_kinds": sorted(_prov.enabled_kinds()), "status": read["status"],
        **({"reason": read["reason"]} if read.get("reason") else {}),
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
    reader = figure_reading.SectionReader(provider)
    with tempfile.TemporaryDirectory(prefix="cad-sections-import-") as directory:
        path = Path(directory) / "source.pdf"
        path.write_bytes(bytes(content))
        read = await read_page_sections(path, int(page), words, visual_reader=reader,
                                        ensure_active=getattr(progress, "ensure_active", None))
    figures = read.get("figures") or []
    if read.get("status") == "ok" and not figures:
        return None                                   # 断面の図の無い頁は記録しない
    await record_sections(db, project_id, _compact(read, drawing_id, floor_id,
                                                   datetime.now(timezone.utc).isoformat()))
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
        reader = figure_reading.SectionReader(provider)
        with tempfile.TemporaryDirectory(prefix="cad-figures-import-") as directory:
            path = Path(directory) / "source.pdf"
            path.write_bytes(bytes(content))
            read = await read_page_sections(path, int(page), words, visual_reader=reader,
                                            ensure_active=getattr(progress, "ensure_active", None),
                                            kinds=READ_KINDS, whole_page=True)
        if read.get("status") == "ok" and not read.get("figures"):
            read.update(status="error", reason="頁の中に断面・詳細・軸組の図が見つからない（図の題も頁の題も読む種類でない）")
    await record_sections(db, project_id, _compact(read, drawing_id, floor_id, datetime.now(timezone.utc).isoformat()))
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
