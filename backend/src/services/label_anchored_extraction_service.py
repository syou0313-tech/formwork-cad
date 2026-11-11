"""符号の一覧を使う伏図の読取（2026-11-11）。

なぜ要るか:
  従来の読取は、1 頁の全部材を、根拠つきの長い形で 1 回で答えさせる。実務の伏図（1 枚に符号が 150〜400 個）
  では応答が出力の上限で切れ、その頁が失敗する（実測: 2 階伏図 1 頁で 65,536 トークンに達して 0 件。
  66 部材の図面でも上限の 82%）。

やること:
  1. PDF に入っている文字（CAD が書き出した符号と位置）から、部材の符号の候補を取り出す（AI を使わない）。
  2. AI には、頁の画像と候補の一覧を渡し、番号ごとに「種類・向き・両端の位置」だけを短く答えさせる。
     通り芯と柱の位置は、別の 1 回で答えさせる。符号が多い頁は一覧を分けて聞く。
  3. 両端を通り芯へ寄せ、長さと位置は通り芯の寸法（図面の寸法の文字）から計算する。
     AI の座標は「どこからどこまで」のつながりを決めるためだけに使う（精度は ±数画素）。
  4. 従来の読取と同じ形（通り芯の表・部材の一覧）にして返す。検査・保存・符号表の引き当て・読取確認は従来どおり。

種類は符号表（断面リストの表の見出し）で決める。AI の答えた種類は、符号表に無い符号にだけ使う
（実測: 同じ B1 を 2 階では大梁、4 階では小梁と答えた）。

実測（実務の構造図・伏図 6 枚・製品の外の探り）: 符号 1,482 個中 1,390 個（93.8%）が文字の位置と一致。
記録は docs/verification/2026-11-11-real-reading/README.md。
"""
from __future__ import annotations

import asyncio
import logging
import math
import re
import statistics
import unicodedata
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from src.config import settings
from src.core.error_codes import user_message
from src.services.member_schedule_service import STEEL_TYPE, normalize_symbol

logger = logging.getLogger(__name__)

# 符号だけで 1 語になっている文字（B1・b70B・【b70】・<b80>・PG1A・FS65A）。文の中の符号は 1 語にならないので入らない
SYMBOL_PATTERN = re.compile(r"^[\[<【(〔〈]?([A-Za-z]{1,4}\d{1,3}[A-Za-z]{0,2})[\]>】)〕〉]?$")
_BRACKETS = re.compile(r"^[\[<【(〔〈]|[\]>】)〕〉]$")
# 寸法の文字（8,400・100,800・6000）。通り芯の間隔に使う
DIMENSION_PATTERN = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d{3,6})$")

_LINE_KINDS = {"GIR", "BEM", "CAN", "WAL", "FGB"}
# AI の答えの種類 → 製品の種類（符号表に無い符号にだけ使う）。片持ち梁は梁として数える
_AI_KIND_TO_TYPE = {"GIR": "GIR", "BEM": "BEM", "CAN": "BEM", "FGB": "FGB", "SLB": "SLB", "WAL": "WAL"}
_TYPES_FROM_SCHEDULE = ("GIR", "BEM", "FGB", "SLB", "WAL", "COL", "FND")


@dataclass(frozen=True)
class PlanLabel:
    """図面に書かれた部材の符号 1 つ（PDF の文字から）"""
    index: int                 # AI へ渡す番号
    text: str                  # 図面の文字そのまま（括弧つき）
    symbol: str                # 括弧を外した符号（図面どおりの大文字・小文字）
    x: float                   # 文字の中心（頁の幅に対する割合）
    y: float                   # 文字の中心（頁の高さに対する割合）
    vertical: bool             # 縦書き（90 度回した文字）
    schedule_type: str | None  # 符号表での種類。符号表に無ければ None


@dataclass(frozen=True)
class GridLine:
    label: str
    pixel: float     # 画像上の位置（X の線なら x、Y の線なら y。画素）
    position: float  # 実寸の位置（m。X は左端が 0、Y は下端が 0）
    measured: bool   # 図面の寸法の文字から決まったか（False は縮尺からの計算）


def _failure(code: str, message: str | None = None, **extra: Any) -> dict[str, Any]:
    return {"success": False, "step": "AI_VISION", "error_code": code,
            "error": message or user_message(code), "members": [], **extra}


def schedule_types_by_symbol(rows: list[Any]) -> dict[str, set[str]]:
    """符号表の行 → {正規化した符号: 種類の集合}（階をまたいで集める）"""
    result: dict[str, set[str]] = {}
    for row in rows:
        result.setdefault(row.symbol, set()).add(row.member_type)
    return result


class LabelAnchoredExtractionService:
    """文字の層がある PDF の伏図を、符号の一覧を手がかりに読む"""

    def __init__(self, labels_per_request: int | None = None, concurrency: int | None = None):
        self.labels_per_request = max(10, int(labels_per_request or settings.LABEL_READING_LABELS_PER_REQUEST))
        self.concurrency = max(1, int(concurrency or settings.LABEL_READING_CONCURRENCY))

    # ------------------------------------------------------------------ 1. 符号の候補（AI を使わない）
    @staticmethod
    def candidate_labels(
        words: list[dict[str, Any]], schedule_types: dict[str, set[str]],
    ) -> tuple[list[PlanLabel], dict[str, Any]]:
        """PDF の文字から部材の符号の候補を取り出す。

        候補にするもの: 符号表にある符号、または符号の形をした 1 語。
        候補にしないもの: 符号表で鉄骨の部材になっている符号（型枠の対象外。件数と符号を返す）。
        """
        found: list[tuple[float, float, str, str, bool, str | None]] = []
        steel: list[str] = []
        for word in words or []:
            text = unicodedata.normalize("NFKC", str(word.get("text") or "")).strip()
            box = word.get("bbox_2d")
            if not text or not isinstance(box, (list, tuple)) or len(box) != 4:
                continue
            match = SYMBOL_PATTERN.match(text)
            bare = match.group(1) if match else _BRACKETS.sub("", _BRACKETS.sub("", text))
            types = schedule_types.get(normalize_symbol(bare))
            if types is None and not match:
                continue
            if types and types <= {STEEL_TYPE}:
                steel.append(bare)
                continue
            x0, y0, x1, y1 = (float(v) for v in box)
            vertical = len(text) >= 2 and (y1 - y0) > (x1 - x0) * 1.3
            schedule_type = None
            if types:
                kinds = sorted(t for t in types if t != STEEL_TYPE)
                schedule_type = kinds[0] if len(kinds) == 1 else None
            found.append(((y0 + y1) / 2, (x0 + x1) / 2, text, bare, vertical, schedule_type))
        found.sort(key=lambda item: (round(item[0], 3), item[1]))
        labels = [PlanLabel(index=i, text=text, symbol=bare, x=round(x, 5), y=round(y, 5),
                            vertical=vertical, schedule_type=schedule_type)
                  for i, (y, x, text, bare, vertical, schedule_type) in enumerate(found)]
        stats = {"labels": len(labels), "in_schedule": sum(1 for label in labels if label.schedule_type),
                 "steel_skipped": len(steel), "steel_symbols": sorted(set(steel))}
        return labels, stats

    @staticmethod
    def applicable(labels: list[PlanLabel]) -> bool:
        """この読み方を選ぶか。符号が少ない頁は従来の読取（独立基礎・土間なども 1 回で読める）のまま"""
        return bool(settings.LABEL_READING_ENABLED) and len(labels) >= int(settings.LABEL_READING_MIN_LABELS)

    # ------------------------------------------------------------------ 3. 通り芯の位置（寸法の文字から）
    @staticmethod
    def _refine_line_pixels(
        raw_lines: list[dict[str, Any]], words: list[dict[str, Any]], axis: str, size: tuple[int, int],
    ) -> list[tuple[str, float]]:
        """AI が答えた通り芯の位置を、同じ記号の文字の位置（±数画素で正確）で置き換える。

        同じ記号が別の小さな図にもあることがあるので、AI の答えに最も近い文字を選ぶ。
        見つからなければ AI の答えのまま使う。
        """
        length = size[0] if axis == "X" else size[1]
        key = "px" if axis == "X" else "py"
        tokens: dict[str, list[float]] = {}
        for word in words or []:
            box = word.get("bbox_2d")
            if isinstance(box, (list, tuple)) and len(box) == 4:
                center = (float(box[0]) + float(box[2])) / 2 if axis == "X" else (float(box[1]) + float(box[3])) / 2
                tokens.setdefault(normalize_symbol(str(word.get("text") or "")), []).append(center * length)
        lines: dict[str, float] = {}
        for item in raw_lines or []:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label") or "").strip()
            value = item.get(key)
            if not label or isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            if not math.isfinite(float(value)) or not 0.0 <= float(value) <= 1.0:
                continue
            pixel = float(value) * length
            near = [t for t in tokens.get(normalize_symbol(label), []) if abs(t - pixel) <= length * 0.012]
            if near:
                pixel = min(near, key=lambda t: abs(t - pixel))
            lines.setdefault(label, pixel)
        return sorted(lines.items(), key=lambda kv: kv[1])

    @staticmethod
    def _dimension_tokens(words: list[dict[str, Any]], size: tuple[int, int]) -> list[tuple[float, float, float]]:
        tokens = []
        for word in words or []:
            text = unicodedata.normalize("NFKC", str(word.get("text") or "")).strip()
            box = word.get("bbox_2d")
            if not DIMENSION_PATTERN.match(text) or not isinstance(box, (list, tuple)) or len(box) != 4:
                continue
            value = float(text.replace(",", ""))
            if 100.0 <= value <= 300_000.0:
                tokens.append((value, (float(box[0]) + float(box[2])) / 2 * size[0],
                               (float(box[1]) + float(box[3])) / 2 * size[1]))
        return tokens

    @classmethod
    def grid_lines(
        cls, x_pixels: list[tuple[str, float]], y_pixels: list[tuple[str, float]],
        words: list[dict[str, Any]], size: tuple[int, int],
    ) -> tuple[list[GridLine], list[GridLine], dict[str, Any]] | None:
        """通り芯の実寸の位置を、図面の寸法の文字から決める。

        隣り合う通り芯の間にある寸法の文字（8,400 など）と、その間の画素数の比（1 画素あたりの mm）を集め、
        いちばん多くの間隔で成り立つ比を図面の縮尺とみなす。各間隔の寸法は、その比に合う文字があればその値
        （図面どおりの値）、無ければ画素数 × 比（10mm 単位に丸める。measured=False）。
        縮尺を決められなければ None（この読み方をやめる）。
        """
        tokens = cls._dimension_tokens(words, size)
        pairs: list[tuple[str, int, float, list[float]]] = []  # (軸, 番号, 画素数, 間にある寸法の文字の値)
        for axis, lines in (("X", x_pixels), ("Y", y_pixels)):
            for i in range(len(lines) - 1):
                low, high = lines[i][1], lines[i + 1][1]
                gap = high - low
                if gap <= 2.0:
                    continue
                margin = gap * 0.12
                between = [value for value, cx, cy in tokens
                           if low + margin <= (cx if axis == "X" else cy) <= high - margin]
                pairs.append((axis, i, gap, between))
        ratios = sorted((value / gap, axis, i) for axis, i, gap, between in pairs for value in between)
        best: tuple[int, float] | None = None
        for start, (ratio, _, _) in enumerate(ratios):
            window = [item for item in ratios[start:] if item[0] <= ratio * 1.04]
            support = len({(axis, i) for _, axis, i in window})
            if best is None or support > best[0]:
                best = (support, statistics.median(item[0] for item in window))
        needed = max(2, math.ceil(len(pairs) * 0.3))
        if best is None or best[0] < needed:
            return None
        mm_per_pixel = best[1]

        def build(axis: str, lines: list[tuple[str, float]]) -> list[GridLine]:
            spans: list[tuple[float, bool]] = []
            for i in range(len(lines) - 1):
                gap = lines[i + 1][1] - lines[i][1]
                between = next((b for a, n, _, b in pairs if a == axis and n == i), [])
                expected = gap * mm_per_pixel
                fitting = [v for v in between if abs(v - expected) <= expected * 0.04]
                if fitting:
                    spans.append((min(fitting, key=lambda v: abs(v - expected)), True))
                else:
                    spans.append((round(expected / 10.0) * 10.0, False))
            if axis == "Y":
                # 画像は上が小さい。実寸は下端（南）を 0 にして上へ数える
                ordered = list(reversed(lines))
                spans = list(reversed(spans))
            else:
                ordered = lines
            result, position = [], 0.0
            for i, (label, pixel) in enumerate(ordered):
                measured = True if i == 0 else spans[i - 1][1]
                if i > 0:
                    position += spans[i - 1][0] / 1000.0
                result.append(GridLine(label=label, pixel=pixel, position=round(position, 6), measured=measured))
            return result

        x_lines, y_lines = build("X", x_pixels), build("Y", y_pixels)
        info = {"mm_per_pixel": round(mm_per_pixel, 4), "supporting_spans": best[0], "spans": len(pairs),
                "estimated_spans": sum(1 for line in x_lines + y_lines if not line.measured)}
        return x_lines, y_lines, info

    # ------------------------------------------------------------------ 画素 → 実寸
    @staticmethod
    def _world(pixel: float, lines: list[GridLine], mm_per_pixel: float, axis: str) -> float:
        """画像上の位置 → 実寸の位置（m）。通り芯の間は按分、外側は縮尺で延長する"""
        ordered = sorted(lines, key=lambda line: line.pixel)
        sign = 1.0 if axis == "X" else -1.0   # Y は画像の下向きが実寸の負の向き
        if pixel <= ordered[0].pixel:
            return ordered[0].position + sign * (pixel - ordered[0].pixel) * mm_per_pixel / 1000.0
        if pixel >= ordered[-1].pixel:
            return ordered[-1].position + sign * (pixel - ordered[-1].pixel) * mm_per_pixel / 1000.0
        for low, high in zip(ordered, ordered[1:]):
            if low.pixel <= pixel <= high.pixel:
                share = (pixel - low.pixel) / (high.pixel - low.pixel)
                return low.position + (high.position - low.position) * share
        return ordered[-1].position

    @staticmethod
    def _snap(pixel: float, lines: list[GridLine], tolerance: float) -> GridLine | None:
        nearest = min(lines, key=lambda line: abs(line.pixel - pixel), default=None)
        return nearest if nearest is not None and abs(nearest.pixel - pixel) <= tolerance else None

    # ------------------------------------------------------------------ 2. AI への依頼
    @staticmethod
    def _point(value: Any) -> tuple[float, float] | None:
        if (isinstance(value, (list, tuple)) and len(value) == 2
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))
                        and -0.05 <= float(v) <= 1.05 for v in value)):
            return float(value[0]), float(value[1])
        return None

    async def _read_labels(
        self, ai_service: Any, page_png: bytes, labels: list[PlanLabel], progress: Any, total: int,
        done: list[int],
    ) -> tuple[dict[int, dict[str, Any]], dict[str, Any] | None]:
        """一覧を分けて AI に聞く。途中で切れた組は半分に分けてもう一度だけ聞く。失敗は頁の失敗として返す"""
        answers: dict[int, dict[str, Any]] = {}
        chunks = [labels[i:i + self.labels_per_request] for i in range(0, len(labels), self.labels_per_request)]
        semaphore = asyncio.Semaphore(self.concurrency)
        failure: dict[str, Any] | None = None

        async def ask(chunk: list[PlanLabel], may_split: bool) -> None:
            nonlocal failure
            if failure is not None:
                return
            async with semaphore:
                result = await ai_service.read_plan_labels(page_png, [
                    {"i": label.index, "s": label.text, "x": round(label.x, 4), "y": round(label.y, 4),
                     "r": 1 if label.vertical else 0} for label in chunk])
            if not result.get("success"):
                if result.get("error_code") == "E_AI_TRUNCATED" and may_split and len(chunk) >= 20:
                    half = len(chunk) // 2
                    await asyncio.gather(ask(chunk[:half], False), ask(chunk[half:], False))
                    return
                failure = failure or result
                return
            allowed = {label.index for label in chunk}
            for item in result.get("members") or []:
                if isinstance(item, dict) and item.get("i") in allowed and item["i"] not in answers:
                    answers[item["i"]] = item
            done[0] += len(chunk)
            if progress is not None:
                await progress.report("AI_EXTRACT", 15 + int(28 * done[0] / max(total, 1)),
                                      f"AIが図面の符号 {done[0]}/{total} 個の位置を読んでいます")

        await asyncio.gather(*(ask(chunk, True) for chunk in chunks))
        return answers, failure

    # ------------------------------------------------------------------ 本体
    async def extract(
        self, page_png: bytes, image_size: tuple[int, int], words: list[dict[str, Any]],
        labels: list[PlanLabel], label_stats: dict[str, Any], ai_service: Any, project_id: UUID,
        progress: Any | None = None,
    ) -> dict[str, Any]:
        """1 頁を読み、従来の読取と同じ形で返す（DB には触らない）"""
        logger.info("符号の一覧を使う読取: project=%s 符号=%d", project_id, len(labels))
        if progress is not None:
            await progress.report("AI_EXTRACT", 12, "AIが通り芯と柱の位置を読んでいます")
        # 通り芯を先に読む: 通り芯の記号（X1・YA3 など）は符号の形をしているので、一覧から外してから聞く
        layout = await ai_service.read_plan_layout(page_png)
        if not layout.get("success"):
            return _failure(layout.get("error_code") or "E_AI_PARSE", layout.get("error"))
        width_px, height_px = image_size
        x_pixels = self._refine_line_pixels(layout.get("grid_x") or [], words, "X", image_size)
        y_pixels = self._refine_line_pixels(layout.get("grid_y") or [], words, "Y", image_size)
        if len(x_pixels) < 2 or len(y_pixels) < 2:
            return _failure("E_GRID_NONE")
        grid_names = {normalize_symbol(label) for label, _ in x_pixels + y_pixels}
        all_labels = labels
        # 符号表にある符号は、通り芯と同じ文字でも残す（どちらかは AI が見分ける）
        labels = [label for label in all_labels
                  if label.schedule_type is not None or normalize_symbol(label.symbol) not in grid_names]
        done = [0]
        answers, failure = await self._read_labels(ai_service, page_png, labels, progress, len(labels), done)
        if failure is not None:
            return _failure(failure.get("error_code") or "E_AI_PARSE", failure.get("error"))
        grid = self.grid_lines(x_pixels, y_pixels, words, image_size)
        if grid is None:
            return _failure("E_LABEL_READING_SCALE")
        x_lines, y_lines, grid_info = grid
        mm_per_pixel = grid_info["mm_per_pixel"]
        tolerance = max(6.0, 0.003 * max(width_px, height_px))

        def world_x(px: float) -> float:
            return self._world(px, x_lines, mm_per_pixel, "X")

        def world_y(py: float) -> float:
            return self._world(py, y_lines, mm_per_pixel, "Y")

        # --- 柱（通り芯の交点）。南側の一番右をアンカーにする（従来の読取と同じ決まり） ---
        x_by_label = {normalize_symbol(line.label): line for line in x_lines}
        y_by_label = {normalize_symbol(line.label): line for line in y_lines}
        columns: list[dict[str, Any]] = []
        seen_columns: set[tuple[str, str]] = set()
        for item in layout.get("columns") or []:
            if not isinstance(item, dict):
                continue
            gx = x_by_label.get(normalize_symbol(str(item.get("x") or "")))
            gy = y_by_label.get(normalize_symbol(str(item.get("y") or "")))
            if gx is None or gy is None or (gx.label, gy.label) in seen_columns:
                continue
            seen_columns.add((gx.label, gy.label))
            half = 0.006
            columns.append({
                "type": "COL", "name": "C", "width": None, "depth": None, "height": None,
                "grid_x": gx.label, "grid_y": gy.label, "grid_location": f"{gx.label}-{gy.label}",
                "_x": gx.position, "_y": gy.position, "confidence": 0.5,
                "bbox_2d": [max(0.0, gx.pixel / width_px - half), max(0.0, gy.pixel / height_px - half),
                            min(1.0, gx.pixel / width_px + half), min(1.0, gy.pixel / height_px + half)],
                "input_evidence": {"source_text": None, "unresolved_fields": ["name"],
                                   "placement": {"grid_x": gx.label, "grid_y": gy.label}},
            })
        if not columns:
            return _failure("E_LABEL_READING_NO_COLUMNS")
        anchor = min(columns, key=lambda c: (round(c["_y"], 3), -c["_x"]))
        anchor["is_anchor"] = True
        anchor_x, anchor_y = anchor["_x"], anchor["_y"]

        # --- 符号つきの部材 ---
        members: list[dict[str, Any]] = []
        not_member: list[str] = []
        unplaced: list[str] = []
        unknown_symbols: set[str] = set()
        for label in labels:
            answer = answers.get(label.index)
            kind = str((answer or {}).get("t") or "").upper()
            if answer is None or kind in ("UNK", ""):
                unplaced.append(label.text)
                continue
            if kind in ("NOT", "STL"):
                not_member.append(label.text)
                continue
            member_type = label.schedule_type if label.schedule_type in _TYPES_FROM_SCHEDULE else None
            if member_type is None:
                member_type = _AI_KIND_TO_TYPE.get(kind)
                if label.schedule_type is None:
                    unknown_symbols.add(label.symbol)
            if member_type is None or member_type in ("COL", "FND"):
                # 柱・基礎の符号は、柱の位置（通り芯の交点）の読取で扱う。ここでは部材にしない
                not_member.append(label.text)
                continue
            a, b = self._point(answer.get("a")), self._point(answer.get("b"))
            if a is None or b is None:
                unplaced.append(label.text)
                continue
            ax, ay, bx, by = a[0] * width_px, a[1] * height_px, b[0] * width_px, b[1] * height_px
            base = {
                "type": member_type, "name": label.symbol, "width": None, "depth": None, "height": None,
                "confidence": 0.6,
                "input_evidence": {"source_text": label.text, "unresolved_fields": [],
                                   "placement": {}},
            }
            pad = 0.004
            if member_type == "SLB":
                left, right = sorted((world_x(ax), world_x(bx)))
                low, high = sorted((world_y(ay), world_y(by)))
                if right - left < 0.05 or high - low < 0.05:
                    unplaced.append(label.text)
                    continue
                base.update({
                    "width": round(right - left, 3), "depth": round(high - low, 3),
                    "_x": (left + right) / 2, "_y": (low + high) / 2,
                    "bbox_2d": [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])],
                })
                members.append(base)
                continue
            direction = "X" if abs(ax - bx) >= abs(ay - by) else "Y"
            if direction == "X":
                along_lines, across_lines = x_lines, y_lines
                start, end, across = sorted((ax, bx))[0], sorted((ax, bx))[1], (ay + by) / 2
                to_world_along, to_world_across = world_x, world_y
            else:
                along_lines, across_lines = y_lines, x_lines
                start, end, across = sorted((ay, by))[0], sorted((ay, by))[1], (ax + bx) / 2
                to_world_along, to_world_across = world_y, world_x
            if end - start < tolerance:
                unplaced.append(label.text)
                continue
            on_line = self._snap(across, across_lines, tolerance)
            first, last = self._snap(start, along_lines, tolerance), self._snap(end, along_lines, tolerance)
            across_world = on_line.position if on_line else to_world_across(across)
            base["direction"] = direction
            placement = base["input_evidence"]["placement"]
            placement["direction"] = direction
            if on_line is not None:
                key = "grid_y" if direction == "X" else "grid_x"
                base[key] = on_line.label
                placement[key] = on_line.label
            if first is not None and last is not None and first.label != last.label:
                base["from_grid"], base["to_grid"] = first.label, last.label
                placement["from_grid"], placement["to_grid"] = first.label, last.label
                along_world = (first.position + last.position) / 2
            else:
                low_w, high_w = sorted((to_world_along(start), to_world_along(end)))
                base["length_m"] = round(high_w - low_w, 2)
                along_world = (low_w + high_w) / 2
                base["confidence"] = 0.5
            if direction == "X":
                base["_x"], base["_y"] = along_world, across_world
                base["bbox_2d"] = [min(a[0], b[0]), max(0.0, across / height_px - pad),
                                   max(a[0], b[0]), min(1.0, across / height_px + pad)]
            else:
                base["_x"], base["_y"] = across_world, along_world
                base["bbox_2d"] = [max(0.0, across / width_px - pad), min(a[1], b[1]),
                                   min(1.0, across / width_px + pad), max(a[1], b[1])]
            members.append(base)

        # --- アンカーからの距離と拾い順 ---
        result_members: list[dict[str, Any]] = []
        for order, member in enumerate(columns + members, start=1):
            x, y = member.pop("_x"), member.pop("_y")
            member["relative_x"] = round(x - anchor_x, 4)
            member["relative_y"] = round(y - anchor_y, 4)
            member["pickup_order"] = order
            member.setdefault("is_anchor", False)
            result_members.append(member)

        x_sorted = sorted(x_lines, key=lambda line: line.position)
        y_sorted = sorted(y_lines, key=lambda line: line.position)
        reading = {
            **label_stats,
            "labels": len(labels), "grid_labels_dropped": len(all_labels) - len(labels),
            "answered": len(answers), "members": len(members), "columns": len(columns),
            "not_member": len(not_member), "unplaced": len(unplaced),
            "unplaced_symbols": sorted(set(unplaced))[:50],
            "symbols_not_in_schedule": sorted(unknown_symbols)[:100],
            "requests": 1 + math.ceil(len(labels) / self.labels_per_request),
            **grid_info,
        }
        logger.info("符号の一覧を使う読取の結果: %s", {k: v for k, v in reading.items() if not isinstance(v, list)})
        return {
            "success": True, "page_type": "FLOOR_PLAN",
            "page_type_reason": "図面の文字に部材の符号が多数あり、通り芯が読めたため",
            "scale_info": {"unit": "mm", "scale": f"1 画素あたり {mm_per_pixel:.2f} mm（寸法の文字から）"},
            "building_dimensions": {
                "width": round(x_sorted[-1].position - x_sorted[0].position, 3),
                "depth": round(y_sorted[-1].position - y_sorted[0].position, 3),
                "grid_spacings_x": [round(b.position - a.position, 3) for a, b in zip(x_sorted, x_sorted[1:])],
                "grid_spacings_y": [round(b.position - a.position, 3) for a, b in zip(y_sorted, y_sorted[1:])],
                "grid_labels_x": [{"label": line.label, "position": line.position} for line in x_sorted],
                "grid_labels_y": [{"label": line.label, "position": line.position} for line in y_sorted],
            },
            "members": result_members,
            "model_used": layout.get("model_used"), "model_fallback": False,
            "label_reading": reading,
        }
