"""取込の時の「頁の上の位置 → 図の座標」の対応を、取り込んだ部材から頁ごとに取り戻す（読むだけ・2026-11-15）。

図面の取込は、頁の上の通り芯の位置と、その通り芯の図の座標（寸法の文字から決めた位置）で部材を置く。
対応そのものは保存しないが、部材に次が残る（label_anchored_extraction_service の柱）:
  - 頁の箱（source_bbox・頁に対する割合）: 通り芯の交点に立つ柱は、交点の頁の位置を中心にした小さな箱
  - どの通り芯の上か（ai_extracted.input_evidence.placement の grid_x・grid_y）
  - 図の座標（pos_x・pos_y。取込の後の階の位置合わせ〈floor_origin_alignment〉で動いた分も入る）
この 3 つから、通り芯ごとに「頁の位置（割合）」と「図の座標（m）」の組が取り戻せる（取込の決めた対応そのもの）。

通り芯の名前の無い取込（AI が頁の画像から読んだ古い取込）は、柱・基礎の箱の中心と図の座標の当てはめだけを返す
（AI の箱は大まかなので、当てはめの外れ〈m〉を残す）。手で入れた部材（頁の箱が無い）からは何も返さない。

壁の候補の帯の読み（wall_bands）が、縮尺と通り芯の主な出どころに使う。頁の文字から決めた縮尺・通り芯は、
代わりと食い違いの確かめに回る（壁打ち 2026-11-15 の直し 1）。
"""
from __future__ import annotations

import statistics
from typing import Any, Iterable, Mapping

from src.services.grid_positions import ALIGNED_TOLERANCE_M as MODEL_SPREAD_M  # 同じ通り芯の図の座標の許し（1cm）
from src.services.grid_positions import _finite, _get

POINT_TYPES = ("COL", "FND")          # 頁の箱の中心が位置になる部材（線の部材は箱と位置の向きが合わない取込がある）
LABEL_SPREAD = 0.002                 # 同じ通り芯の名前の柱の箱の中心の散らばりの許し（頁に対する割合。A1 で約 1.7mm）
MIN_POINTS = 3                       # 名前の無い当てはめに要る柱・基礎の数
MIN_SPAN = 0.05                      # 当てはめに使う頁の位置の広がりの下限（頁に対する割合）。狭いと縮尺が決まらない


def _box(value) -> tuple[float, float, float, float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    numbers = [number for number in (_finite(v) for v in value) if number is not None]
    if len(numbers) != 4:
        return None
    x0, y0, x1, y1 = numbers
    if not (0.0 <= x0 <= x1 <= 1.0 and 0.0 <= y0 <= y1 <= 1.0):
        return None
    return x0, y0, x1, y1


def _placement(row: Any) -> dict[str, Any]:
    ai = _get(row, "ai_extracted") or {}
    evidence = ai.get("input_evidence") if isinstance(ai, Mapping) else None
    placement = evidence.get("placement") if isinstance(evidence, Mapping) else None
    return placement if isinstance(placement, Mapping) else {}


def _label(label: Any) -> str | None:
    """通り芯の名前（取込が残した書き方のまま。「XA3a」の小文字も残す。比べる時は呼ぶ側で正規化する）"""
    text = str(label).strip() if label is not None else ""
    return text or None


def fit_line(pairs: list[tuple[float, float]]) -> dict[str, float] | None:
    """図の座標 = slope × 頁の位置 + intercept の最小二乗。頁の位置が MIN_SPAN より狭ければ None。
    residual_m は当てはめの外れの最大（m）、span_m は使った点の図の上の広がり（m）"""
    if len(pairs) < 2:
        return None
    xs = [p[0] for p in pairs]
    if max(xs) - min(xs) < MIN_SPAN:
        return None
    mx, my = statistics.fmean(xs), statistics.fmean(p[1] for p in pairs)
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in pairs) / sxx
    intercept = my - slope * mx
    residual = max(abs(y - (slope * x + intercept)) for x, y in pairs)
    return {"slope": slope, "intercept": intercept, "residual_m": residual, "points": len(pairs),
            "span_m": abs(slope) * (max(xs) - min(xs))}


def _labelled(points: list[dict[str, Any]], axis: str) -> tuple[dict[str, float], dict[str, float], list[str]]:
    """通り芯の名前ごとの頁の位置（割合）と図の座標（m）。散らばりが許しを超える名前は使わない（名前を返す）"""
    by_label: dict[str, list[tuple[float, float]]] = {}
    for point in points:
        label = point["grid_" + axis]
        if label:
            by_label.setdefault(label, []).append((point["c" + axis], point["m" + axis]))
    ratios: dict[str, float] = {}
    models: dict[str, float] = {}
    dropped: list[str] = []
    for label, values in by_label.items():
        page_values = [v[0] for v in values]
        model_values = [v[1] for v in values]
        page_mid, model_mid = statistics.median(page_values), statistics.median(model_values)
        # 多数（半分より多く）が中央値の許しの中にあれば、その組を使う（動かした柱が 1 本あっても取り戻せる）
        agree = [v for v in values if abs(v[0] - page_mid) <= LABEL_SPREAD and abs(v[1] - model_mid) <= MODEL_SPREAD_M]
        if len(agree) * 2 <= len(values):
            dropped.append(label)
            continue
        ratios[label] = statistics.median(v[0] for v in agree)
        models[label] = statistics.median(v[1] for v in agree)
    return ratios, models, sorted(dropped)


def page_frames(rows: Iterable[Any]) -> dict[str, dict[int, dict[str, Any]]]:
    """取り込んだ部材から、図面・頁ごとの対応 {図面の id: {頁: frame}}。

    frame = {"source": "import_grid"（通り芯の名前つき）| "import_points"（柱・基礎の箱の当てはめだけ）| None（足りない）,
             "floor_id", "floors"（頁の柱・基礎のある階の数）, "members"（頁の外していない部材の数）,
             "points"（使った柱・基礎）, "from_deleted"（外した柱・基礎だけから取り戻した）,
             "x"・"y": {通り芯の名前: 頁の位置（割合）}（import_grid だけ）, "model_x"・"model_y": {名前: 図の座標 m},
             "fit_x"・"fit_y": fit_line の結果（頁の位置〈割合〉→ 図の座標 m）, "dropped_labels": [使わなかった名前]}
    使う柱・基礎は、外していない物。頁に外していない柱・基礎が無い時だけ、外した柱・基礎を使う
    （基礎の階の柱を外した岐阜の基礎伏図など。頁の上の位置と縮尺は変わらないが、図の座標は位置合わせの前の古い値の
    恐れがあるので from_deleted に印）。頁の柱・基礎がほかの階にもある時は、多い階の対応を使う
    （階の位置合わせは階ごとに平行移動なので、縮尺と頁の上の通り芯の位置は同じ）。"""
    groups: dict[tuple[str, int], dict[str, Any]] = {}
    for row in rows:
        drawing = _get(row, "source_drawing_id")
        page = _get(row, "source_page")
        if drawing is None or isinstance(page, bool) or not isinstance(page, int) or page < 1:
            continue
        deleted = bool(_get(row, "is_deleted", False))
        group = groups.setdefault((str(drawing), page), {"members": 0, "live": {}, "deleted": {}})
        if not deleted:
            group["members"] += 1
        if str(_get(row, "type") or "").upper() not in POINT_TYPES:
            continue
        box = _box(_get(row, "source_bbox"))
        mx, my = _finite(_get(row, "pos_x")), _finite(_get(row, "pos_y"))
        if box is None or mx is None or my is None:
            continue
        placement = _placement(row)
        group["deleted" if deleted else "live"].setdefault(str(_get(row, "floor_id")), []).append({
            "cx": (box[0] + box[2]) / 2, "cy": (box[1] + box[3]) / 2, "mx": mx, "my": my,
            "grid_x": _label(placement.get("grid_x")), "grid_y": _label(placement.get("grid_y")),
        })
    out: dict[str, dict[int, dict[str, Any]]] = {}
    for (drawing, page), group in groups.items():
        by_floor = group["live"] or group["deleted"]
        frame: dict[str, Any] = {"members": group["members"], "floors": len(by_floor),
                                 "from_deleted": not group["live"] and bool(group["deleted"])}
        points: list[dict[str, Any]] = []
        if by_floor:
            frame["floor_id"], points = max(by_floor.items(), key=lambda item: (len(item[1]), item[0]))
            # 部材の行の順（DB の返す順）で当てはめの和の順が変わり、結果の末の桁と記録の鍵が揺れないように、
            # 点を正規の順に並べてから使う（2026-11-18 残作業 03）
            points = sorted(points, key=lambda p: (p["cx"], p["cy"], p["mx"], p["my"],
                                                   p["grid_x"] or "", p["grid_y"] or ""))
        frame["points"] = len(points)
        x_ratios, x_models, x_dropped = _labelled(points, "x")
        y_ratios, y_models, y_dropped = _labelled(points, "y")
        frame["dropped_labels"] = x_dropped + y_dropped
        if len(x_ratios) >= 2 and len(y_ratios) >= 2:
            frame.update({"source": "import_grid", "x": x_ratios, "y": y_ratios,
                          "model_x": x_models, "model_y": y_models,
                          "fit_x": fit_line([(x_ratios[k], x_models[k]) for k in sorted(x_ratios)]),
                          "fit_y": fit_line([(y_ratios[k], y_models[k]) for k in sorted(y_ratios)])})
        elif len(points) >= MIN_POINTS:
            frame.update({"source": "import_points",
                          "fit_x": fit_line([(p["cx"], p["mx"]) for p in points]),
                          "fit_y": fit_line([(p["cy"], p["my"]) for p in points])})
        else:
            frame["source"] = None          # 頁に部材はあるが、対応を取り戻せる柱・基礎が足りない
        out.setdefault(drawing, {})[page] = frame
    return out


async def load_page_frames(db, project_id) -> dict[str, dict[int, dict[str, Any]]]:
    """案件の部材から page_frames を作る（読むだけ）"""
    from sqlalchemy import select

    from src.db.models import Floor, Member

    rows = (await db.execute(
        select(Member.type, Member.source_drawing_id, Member.source_page, Member.source_bbox, Member.ai_extracted,
               Member.pos_x, Member.pos_y, Member.floor_id, Member.is_deleted)
        .join(Floor, Floor.id == Member.floor_id)
        .where(Floor.project_id == project_id, Member.source_drawing_id.is_not(None))
    )).mappings().all()
    return page_frames(rows)
