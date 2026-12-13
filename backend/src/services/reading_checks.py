"""読取の検査。モデルの出来に頼らず、図面の文字と部材の形だけで「どこを見るべきか」を出す（2026-11-07）。

検査は人の確認を助けるもので、数量を変えない。結果は部材ごとに、理由を項目で返す。
error は確認できない（値が無い）。warn は見てほしい。info は AI の申し送り。
"""
from __future__ import annotations

import math
import re
import statistics
import unicodedata
from typing import Any

from src.services.drawing_text_reading import split_top_value, symbol_word
from src.services.member_input_requirements import missing_required_dimensions

BEAM_TYPES = ("GIR", "BEM", "FGB")
_SYMBOL_PATTERN = re.compile(r"^(?:(FCG|FCB|FG|FB|FS|FCS|F|C|G|B|S|W|EW|KW)\d+[A-Z]?|TC)$")
_TYPE_BY_PREFIX = {"FCG": "FGB", "FCB": "FGB", "FG": "FGB", "FB": "FGB", "FS": "SLB", "FCS": "SLB", "F": "FND",
                   "C": "COL", "G": "GIR", "B": "BEM", "S": "SLB", "W": "WAL", "EW": "WAL", "KW": "WAL"}
_MIN_WORDS_FOR_TEXT_CHECK = 30
_SYMBOL_NEAR_M = 2.5
# 通り芯の記号の文字が「同じ場所」にあるとみなす幅（頁に対する割合。A1 の長辺で約 4mm。線の両端の記号は同じ位置に並ぶ）
_GRID_LABEL_SAME_PLACE = 0.005
_END_TOUCH_M = 0.02
_NEAR_MARGIN = 0.04  # 読取範囲の周りで寸法の文字を探す幅（図面の幅と高さに対する比）
# 検査の内部で使う項目。人へ申し送る必要が無い
_INTERNAL_UNRESOLVED = re.compile(
    r"^(dimensions\.basis|level|level\.(reference|datum|value_m|center|floor_conversion|assumed|special)|name"
    r"|variable_height|height|width"
    r"|depth|length|direction|tile\.input_evidence|dimension_candidates\.truncated|placement\.line_not_labelled)$")


def _flag(code: str, severity: str, message: str, field: str | None = None) -> dict[str, Any]:
    return {"code": code, "severity": severity, "message": message, "field": field}


def _number(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _evidence(member: dict) -> dict:
    extracted = member.get("ai_extracted")
    evidence = extracted.get("input_evidence") if isinstance(extracted, dict) else None
    return evidence if isinstance(evidence, dict) else {}


def _review(member: dict) -> dict:
    properties = member.get("properties")
    review = properties.get("input_review") if isinstance(properties, dict) else None
    return review if isinstance(review, dict) else {}


def _rect(member: dict) -> tuple[float, float, float, float]:
    x, y = _number(member.get("pos_x")), _number(member.get("pos_y"))
    w, d = _number(member.get("width")), _number(member.get("depth"))
    return x - w / 2, x + w / 2, y - d / 2, y + d / 2


def _fit_line(pairs: list[tuple[float, float]]) -> tuple[float, float] | None:
    """図面座標 = a × 実座標 + b を最小二乗で求める。座標が 1 種類なら決められない。"""
    if len({round(p[0], 6) for p in pairs}) < 2:
        return None
    mean_x = sum(p[0] for p in pairs) / len(pairs)
    mean_y = sum(p[1] for p in pairs) / len(pairs)
    denominator = sum((p[0] - mean_x) ** 2 for p in pairs)
    if denominator <= 0:
        return None
    slope = sum((p[0] - mean_x) * (p[1] - mean_y) for p in pairs) / denominator
    if abs(slope) < 1e-9:
        return None
    return slope, mean_y - slope * mean_x


def _word_center(word: dict) -> tuple[float, float]:
    box = word["bbox_2d"]
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def _normalize_text(value: Any) -> str:
    return unicodedata.normalize("NFKC", str(value or "")).strip()


def overlay_from_grid_labels(words: list[dict], members: list[dict]) -> dict | None:
    """図面の文字にある通り芯の記号の位置から、図面と部材の座標を対応付ける。

    通り芯の位置は、その通り芯で位置が決まる部材だけから取る（grid_positions.grids_from_placements と同じ決まり）:
    交点に立つ柱・基礎は両方向、線の部材（梁・壁）は直交する方向だけ、読めた偏心は引く。
    線の部材の中心は、長さの方向では通り芯の上に無い（東西に走る梁の中心は 2 本の通り芯の間にある）。

    通り芯の記号と同じ文字は、図面の別の場所（凡例・注記・キープラン）にも書かれていることがある。
    同じ記号が離れた 2 か所にある時にその中央を使っていたため、実務の構造図の 2 階で、13 本のうち 1 本
    （XA7）と 7 本のうち 1 本（YA4）が引っ張り、重ね合わせが東西 約 2.5m・南北 約 2.3m ずれた。
    図面の符号 24 か所が「部材が無い」と誤って出た（どれも近くに同じ符号の部材があった。2026-11-11 実測）。
    1 か所に決まる記号で対応付けを作り、複数ある記号はそれに最も近い文字を採り、外れた記号を 1 回除く。
    1 か所に決まる記号だけでは決められない時（記号が少ない・全部の記号が 2 か所に書かれている）は、
    部材の読取範囲からの対応付け（overlay_from_members）を手がかりに近い文字を採る。それも無ければ、
    通り芯の記号からは作らない（どの文字が正しいかを推測しない）。
    """
    from src.services.grid_positions import grids_from_placements

    def placed(member: dict) -> dict:
        # relative_x・relative_y は通り芯の位置そのもの（読めた偏心は別の列で、pos_x にだけ入っている）。
        # grids_from_placements は「位置 − 読めた偏心」で通り芯を出すので、偏心を渡すと 2 回引いてしまう
        placement = _evidence(member).get("placement")
        if isinstance(placement, dict):
            placement = {key: value for key, value in placement.items() if key not in ("offset_x_m", "offset_y_m")}
        return {"floor_id": "page", "type": member.get("type"), "pos_x": member.get("relative_x"),
                "pos_y": member.get("relative_y"), "placement": placement}

    lines = grids_from_placements(placed(member) for member in members).get("page", {})
    hint = None   # 部材の読取範囲からの対応付け（要る時にだけ作る）

    def fit(axis: str, index: int) -> tuple[float, float] | None:
        nonlocal hint
        settled: list[tuple[float, float]] = []          # 文字の位置が 1 か所に決まる記号
        scattered: list[tuple[float, list[float]]] = []  # 離れた複数の場所に書かれている記号
        for label, coordinate in (lines.get(axis) or {}).items():
            name = _normalize_text(label)
            centers = [_word_center(w)[index] for w in words if _normalize_text(w.get("text")) == name]
            if not centers:
                continue
            if max(centers) - min(centers) <= _GRID_LABEL_SAME_PLACE:
                settled.append((coordinate, statistics.median(centers)))
            else:
                scattered.append((coordinate, centers))
        line = _fit_line(settled)
        if line is None:
            if not scattered:
                return None
            # 1 か所に決まる記号だけでは決められない。離れた 2 か所の中央から仮に決めると、どちらの文字が
            # 採られるかが並び順で決まってしまう。部材の読取範囲からの対応付けを手がかりにする
            if hint is None:
                hint = overlay_from_members(members) or {}
            if not hint:
                return None
            line = (hint["x_scale"], hint["x_offset"]) if axis == "X" else (hint["y_scale"], hint["y_offset"])
        chosen = settled + [
            (coordinate, min(centers, key=lambda center: abs(line[0] * coordinate + line[1] - center)))
            for coordinate, centers in scattered]
        line = _fit_line(chosen) or line
        residuals = [abs(line[0] * coordinate + line[1] - center) for coordinate, center in chosen]
        limit = max(statistics.median(residuals) * 3, _GRID_LABEL_SAME_PLACE)
        kept = [pair for pair, residual in zip(chosen, residuals) if residual <= limit]
        return _fit_line(kept) or line

    fit_x, fit_y = fit("X", 0), fit("Y", 1)
    if not fit_x or not fit_y:
        return None
    return {"x_scale": fit_x[0], "x_offset": fit_x[1], "y_scale": fit_y[0], "y_offset": fit_y[1], "source": "grid_labels"}


def overlay_from_members(members: list[dict]) -> dict | None:
    """図面の文字が使えない時は、読取範囲の中心と部材の位置から対応付ける。外れ値は 1 回除く。"""
    points = []
    for member in members:
        box = member.get("source_bbox")
        if (isinstance(box, list) and len(box) == 4 and member.get("relative_x") is not None
                and member.get("relative_y") is not None):
            points.append((_number(member.get("pos_x")), _number(member.get("pos_y")),
                           (box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
    if len(points) < 3:
        return None

    def fit(index_from: int, index_to: int) -> tuple[float, float] | None:
        line = _fit_line([(p[index_from], p[index_to]) for p in points])
        if not line:
            return None
        residuals = [abs(line[0] * p[index_from] + line[1] - p[index_to]) for p in points]
        limit = max(statistics.median(residuals) * 3, 0.005)
        kept = [(p[index_from], p[index_to]) for p, r in zip(points, residuals) if r <= limit]
        return _fit_line(kept) or line

    fit_x, fit_y = fit(0, 2), fit(1, 3)
    if not fit_x or not fit_y:
        return None
    return {"x_scale": fit_x[0], "x_offset": fit_x[1], "y_scale": fit_y[0], "y_offset": fit_y[1], "source": "members"}


def _page_numbers(words: list[dict]) -> set[int]:
    numbers: set[int] = set()
    for word in words:
        text = _normalize_text(word.get("text")).replace(",", "")
        numbers.update(int(token) for token in re.findall(r"\d+", text) if len(token) <= 6)
    return numbers


def _near_numbers(words: list[dict], box: Any) -> list[int]:
    """部材の読取範囲の周りにある図面の数字。範囲が無ければ空（比べない）。"""
    if not (isinstance(box, list) and len(box) == 4):
        return []
    numbers: list[int] = []
    for word in words:
        center_x, center_y = _word_center(word)
        if (box[0] - _NEAR_MARGIN <= center_x <= box[2] + _NEAR_MARGIN
                and box[1] - _NEAR_MARGIN <= center_y <= box[3] + _NEAR_MARGIN):
            text = _normalize_text(word.get("text")).replace(",", "")
            numbers.extend(int(token) for token in re.findall(r"\d+", text) if len(token) <= 6)
    return list(dict.fromkeys(numbers))


def _checked_dimensions(member: dict) -> list[tuple[str, str, float]]:
    """図面の文字と照らす寸法。通り芯から導いた長さや、床の平面寸法は図面に文字が無いので外す。"""
    kind = member.get("type")
    width, depth, height = (_number(member.get(k)) for k in ("width", "depth", "height"))
    split = bool(_evidence(member).get("split_from_variable_height"))
    result: list[tuple[str, str, float]] = []
    if kind in BEAM_TYPES:
        result.append(("width", "幅", min(width, depth)))
        if not split:
            result.append(("height", "せい", height))
    elif kind == "WAL":
        result.append(("width", "厚さ", min(width, depth)))
    elif kind == "SLB":
        result.append(("height", "厚さ", height))
    elif kind == "COL":
        result += [("width", "東西の寸法", width), ("depth", "南北の寸法", depth)]
    elif kind in ("FND", "PIT"):
        result += [("width", "東西の寸法", width), ("depth", "南北の寸法", depth), ("height", "高さ", height)]
    return [item for item in result if item[2] > 0]


def _section_key(member: dict) -> tuple[float, ...]:
    width, depth, height = (_number(member.get(k)) for k in ("width", "depth", "height"))
    if member.get("type") in BEAM_TYPES:
        return (min(width, depth), height)
    if member.get("type") == "WAL":
        return (min(width, depth),)
    if member.get("type") in ("COL", "FND", "PIT"):
        return tuple(sorted((width, depth)))
    return ()


def _sections_differ(first: tuple[float, ...], second: tuple[float, ...], kind: str) -> bool:
    # 同じ符号でも梁せいは天端の段差で、壁の厚さは増打で少し変わるので、大きく違う時だけ知らせる
    limit = 0.10 if kind in BEAM_TYPES else 0.30 if kind == "WAL" else 0.05
    return any(abs(a - b) > limit * max(a, b) for a, b in zip(first, second) if a > 0 and b > 0)


_SECTION_PAIR = re.compile(r"(\d[\d,]*)\s*[x×X]\s*(\d[\d,]*)")


def section_variants(remarks: str | None) -> list[tuple[int, int]]:
    """断面リストの備考（寸法表記の原文）に書かれた断面（幅 × せい・mm）。同じ断面は 1 つにまとめる。

    端部と中央で断面が違う梁（ハンチ付きの梁）は、備考に「端部 950x1,300 / 中央 750x1,300」のように
    2 つ以上の断面が書かれている。「350x600 (端部／中央)」のように断面が 1 つなら、違いは配筋だけ。
    """
    found: list[tuple[int, int]] = []
    for width, depth in _SECTION_PAIR.findall(unicodedata.normalize("NFKC", remarks or "")):
        pair = (int(width.replace(",", "")), int(depth.replace(",", "")))
        if pair not in found:
            found.append(pair)
    return found


def run_checks(members: list[dict], words: list[dict], overlay: dict | None,
               other_floor_names: frozenset[str] = frozenset(),
               page_member_ids: set[str] | None = None,
               schedule_remarks: dict[str, str] | None = None,
               label_members: list[dict] | None = None, additional: list[dict] | None = None) -> dict[str, Any]:
    """page_member_ids は words と overlay の頁から読んだ部材。他の頁の部材を別の図面の文字と比べない。

    schedule_remarks: 部材 ID → その部材の断面を引き当てた断面リストの行の備考（寸法表記の原文）。
    """
    flags: dict[str, list[dict]] = {str(m["id"]): [] for m in members}
    page_numbers = _page_numbers(words) if len(words) >= _MIN_WORDS_FOR_TEXT_CHECK else None

    groups: dict[tuple[str, str], list[dict]] = {}
    for member in members:
        groups.setdefault((str(member.get("type")), str(member.get("name"))), []).append(member)

    for member in members:
        mid, kind = str(member["id"]), str(member.get("type"))
        items = flags[mid]
        width, depth, height = (_number(member.get(k)) for k in ("width", "depth", "height"))
        evidence, review = _evidence(member), _review(member)
        on_page = page_member_ids is None or mid in page_member_ids

        # 1. 必須の値が無い
        missing = missing_required_dimensions(kind, member.get("width"), member.get("depth"), member.get("height"),
                                              member.get("properties"))
        if kind in BEAM_TYPES + ("WAL",):
            if "height" in missing:
                items.append(_flag("MISSING", "error", "高さが読めていません" if kind == "WAL" else "せいが読めていません", "height"))
            if width > 0 and depth > 0:
                pass
            elif width > 0 or depth > 0:
                items.append(_flag("MISSING", "error", "長さが読めていません", "length"))
            elif {"width", "depth"} & set(missing):
                items.append(_flag("MISSING", "error", "幅と長さが読めていません", "width"))
        else:
            labels = {"width": "東西の寸法", "depth": "南北の寸法", "height": "厚さ" if kind == "SLB" else "高さ"}
            for field in missing:
                items.append(_flag("MISSING", "error", f"{labels.get(field, field)}が読めていません", field))

        extracted = member.get("ai_extracted")
        level_source = extracted.get("level_source") if isinstance(extracted, dict) else None
        unknown = level_source == "unresolved" or (level_source is None and not _number(member.get("pos_z")))
        if unknown and review.get("level_value_m") is None:
            items.append(_flag("LEVEL_MISSING", "error", "天端が読めていません", "top"))
        unresolved_keys = {field for field in evidence.get("unresolved_fields") or [] if isinstance(field, str)}
        if "name" in unresolved_keys:
            items.append(_flag("NAME_MISSING", "error", "符号が入っていません。図面で確かめて入力してください", "name"))
        if "level.assumed" in unresolved_keys and review.get("level_value_m") is None:
            # 取込が入れた既定の高さ（図面の記載ではない）。根拠の文は読取の記録に残っている
            raw_level = (evidence.get("raw_input_evidence") or {}).get("level") or {}
            basis = str(raw_level.get("source_text") or "既定").replace("既定: ", "")
            items.append(_flag("LEVEL_ASSUMED", "warn", f"高さの基準は既定値です（{basis}）。図面で確かめてください", "top"))
        if "level.special" in unresolved_keys and review.get("level_value_m") is None:
            items.append(_flag("LEVEL_SPECIAL", "warn", "括弧つきの符号です。梁の天端は、伏図の注記の決まりで決めてください", "top"))

        # 2. 図面上の読取範囲と長さが合わない
        box = member.get("source_bbox")
        if (on_page and overlay and kind in BEAM_TYPES + ("WAL",) and isinstance(box, list) and len(box) == 4
                and width > 0 and depth > 0):
            read_x = abs(box[2] - box[0]) / abs(overlay["x_scale"])
            read_y = abs(box[3] - box[1]) / abs(overlay["y_scale"])
            read_length, length = max(read_x, read_y), max(width, depth)
            if abs(read_length - length) > max(0.5, 0.25 * read_length):
                items.append(_flag("LENGTH_BBOX", "warn",
                                   f"図面の読取範囲は約 {read_length:.2f}m ですが、長さは {length:.2f}m です", "length"))

        # 3. 同じ符号なのに断面が違う
        others = groups[(kind, str(member.get("name")))]
        if len(others) > 1 and _section_key(member):
            key = _section_key(member)
            different = [o for o in others if _sections_differ(key, _section_key(o), kind)]
            if different:
                shown = "、".join(sorted({"×".join(f"{v:g}" for v in _section_key(o)) for o in others}))
                items.append(_flag("SAME_SYMBOL", "warn", f"同じ符号で寸法が違います（{shown}）", None))

        # 4. 数値が図面の文字に無い
        if on_page and page_numbers is not None:
            near_numbers = _near_numbers(words, box)
            nearby = set(near_numbers)   # 全組の足し算を作らず、相手の数があるかを引く（1390+1390 も数える）
            # 平面の寸法は「925+1375」のように分けて書かれるので足し算も見る。せいや厚さは足し算で認めない
            summed = kind in ("COL", "FND", "PIT")
            for field, label, value in _checked_dimensions(member):
                millimetres = round(value * 1000)
                in_sums = (summed and field in ("width", "depth")
                           and any(millimetres - n in nearby for n in nearby))
                if millimetres not in page_numbers and not in_sums:
                    items.append(_flag("NOT_IN_TEXT", "warn", f"{label} {millimetres} は図面の文字にありません", field))
                elif near_numbers and millimetres not in near_numbers and not in_sums:
                    items.append(_flag("NOT_NEAR", "warn", f"{label} {millimetres} は部材の近くの文字にありません", field))

        # 6. 梁の端がどこにも繋がらない
        if kind in BEAM_TYPES and width > 0 and depth > 0:
            x0, x1, y0, y1 = _rect(member)
            along_x = width >= depth
            ends = ((x0, "西"), (x1, "東")) if along_x else ((y0, "南"), (y1, "北"))
            for position, side in ends:
                touched = False
                for other in members:
                    if other is member or _number(other.get("width")) <= 0 or _number(other.get("depth")) <= 0:
                        continue
                    ox0, ox1, oy0, oy1 = _rect(other)
                    if along_x:
                        touched = (ox0 - _END_TOUCH_M <= position <= ox1 + _END_TOUCH_M and ox0 < x1 and ox1 > x0
                                   and oy0 < y1 and oy1 > y0)
                    else:
                        touched = (oy0 - _END_TOUCH_M <= position <= oy1 + _END_TOUCH_M and oy0 < y1 and oy1 > y0
                                   and ox0 < x1 and ox1 > x0)
                    if touched:
                        break
                if not touched:
                    items.append(_flag("DANGLING", "warn", f"{side}の端がどこにも繋がっていません", "length"))

        # 端部と中央で断面が違う梁（計画の追記 2 の確認 3-7・2026-11-11）。表の断面は 1 つしか持てない。
        # 断面リストの行に 2 つ以上の断面が書かれていれば、原文を見せて、どちらで数えているかを知らせる。
        # 途中で変わる形（ハンチ）そのものは計算に入れない（表せない形）
        variants = section_variants((schedule_remarks or {}).get(mid)) if kind in BEAM_TYPES else []
        if len(variants) >= 2:
            section = min(width, depth) if width > 0 and depth > 0 else max(width, depth)
            used = f"幅 {round(section * 1000)}×せい {round(height * 1000)}" if section > 0 and height > 0 else "未入力"
            items.append(_flag(
                "SECTION_VARIES", "warn",
                "端部と中央で断面が違います（断面リスト: "
                + "／".join(f"{w}×{d}" for w, d in variants)
                + f"）。今の断面は {used} です。別の断面で数える時は、この行の幅・せいを直してください。"
                  "途中で変わる形（ハンチ）は数量に入りません", "height"))

        variable = evidence.get("variable_height")
        if isinstance(variable, dict) and height > 0:
            text = variable.get("source_text") or "図面の注記"
            items.append(_flag("VARIABLE_HEIGHT", "warn", f"高さが場所で変わります（{text}）。採用した高さを確かめてください", "height"))

        if (kind in ("SLB", "SLA") and member.get("bottom_face_policy") is None
                and re.search("土間|耐圧", str(member.get("name") or ""))):
            items.append(_flag("ON_GROUND", "warn", "土間の底面を型枠に数える設定です", None))

        for field in evidence.get("unresolved_fields") or []:
            if isinstance(field, str) and not _INTERNAL_UNRESOLVED.match(field):
                items.append(_flag("AI_NOTE", "info", f"AI の申し送り: {field}", None))

    if label_members is None:
        label_members = [m for m in members if page_member_ids is None or str(m["id"]) in page_member_ids]
    return {"flags": flags, "missing_symbols": _missing_symbols(
        label_members, words, overlay, other_floor_names, additional)}


def _missing_symbols(members: list[dict], words: list[dict], overlay: dict | None,
                     other_floor_names: frozenset[str] = frozenset(),
                     additional: list[dict] | None = None) -> list[dict]:
    """平面図の範囲にある符号の文字のうち、近くに同じ符号の部材が無いもの（読み落としの候補）。

    この階に 1 つも無く別の階にある符号は、参考で描かれた他の階の部材なので出さない。
    """
    if not overlay or not members:
        return []
    rects = [_rect(m) for m in members]
    min_x = min(r[0] for r in rects) - _SYMBOL_NEAR_M
    max_x = max(r[1] for r in rects) + _SYMBOL_NEAR_M
    min_y = min(r[2] for r in rects) - _SYMBOL_NEAR_M
    max_y = max(r[3] for r in rects) + _SYMBOL_NEAR_M
    by_name: dict[str, list[dict]] = {}
    for member in [*members, *(additional or [])]:
        by_name.setdefault(_normalize_text(member.get("name")), []).append(member)

    found: list[dict] = []
    for word in words:
        # 「B1(-100)」（符号の後ろの丸括弧の数＝梁の天端・描き方の知識 39）も B1 として読み落としを探す
        text = symbol_word(word.get("text")) or split_top_value(_normalize_text(word.get("text")))[0]
        match = _SYMBOL_PATTERN.match(text)
        if not match:
            continue
        center_x, center_y = _word_center(word)
        x = (center_x - overlay["x_offset"]) / overlay["x_scale"]
        y = (center_y - overlay["y_offset"]) / overlay["y_scale"]
        if not (min_x <= x <= max_x and min_y <= y <= max_y):
            continue  # 断面図や凡例の文字
        same = by_name.get(text, [])
        if not same and text in other_floor_names:
            continue
        near = False
        for member in same:
            x0, x1, y0, y1 = _rect(member)
            distance = math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1))
            if distance <= _SYMBOL_NEAR_M:
                near = True
                break
        if near:
            continue
        kind = _TYPE_BY_PREFIX.get(match.group(1) or "", "FND")
        sample = same[0] if same else None
        found.append({"symbol": text, "type": sample.get("type") if sample else kind,
                      "x": round(x, 3), "y": round(y, 3), "bbox_2d": word["bbox_2d"],
                      "sample_member_id": str(sample["id"]) if sample else None})
    return found
