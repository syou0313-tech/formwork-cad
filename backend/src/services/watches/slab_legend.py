"""床板の天端の凡例の見張り（2026-11-13・反省の台帳 12 の次の段・案 B）。AI を使わない（費用 0）。

図面の文字を読む仕事（drawing_words の版 3）が残した、頁ごとの凡例（値と柄）と網掛けの升目（services/slab_legend.py）から、
床板ごとに凡例の値を引き、床板の天端と比べる。

- 頁と部材の位置合わせ: その頁の梁の符号の文字の位置（取込が残した input_evidence.label・梁の天端の見張りと同じ物）と、
  梁の中心から、平面 → 頁の 1 次の変換を最小二乗で求める（この 1 か所だけ。外れた梁を 1 回除いて解き直す）
- 床板の中心の升目と、まわりの升目が全部同じ柄なら「はっきり」、混ざれば「境目」
- 質問は「頁（階）× 凡例の値」で 1 つ: はっきりした床板で、天端が凡例と違う物を「凡例の値に直す（◯枚）」。
  推奨を付けるのは、梁の天端の既定（注記）と凡例の白が同じ基準の時だけ（基準が確かめられない時は推奨なし）。
  基準が違う頁は、床板だけを動かさず聞くだけにする（梁と床板を一緒に確かめる）
- 境目の床板・凡例に値の無い柄の床板は、値を入れずに聞く（推奨なし）
- 凡例どおりの床板は聞かない（確かめた項目に「凡例どおり ◯枚」）。はっきりした床板は「梁と床板の上下」の見張りから外す
  （凡例が答えを持つので、二重に聞かない）
- 直した結果、まわりの梁がすべて床板の天端より上に出る床板は、同じ質問の内訳に「梁の天端より ◯mm 下になる」と出す
  （それだけで別の質問は重ねない）
- 位置合わせの梁が足りない・残差が大きい・凡例が読めない頁は「取れない範囲」として確かめた項目に出す（黙って合格にしない）
直すのは人の答え（見張りの「直す」→ 部材の更新の決まった道。取り消せる）。数量の列は書き換えない。
"""
from __future__ import annotations

import math
import unicodedata
from typing import Any

from .core import Option, Suspicion, fingerprint_of
from .floor_coverage import Box

KIND = "slab_legend"
LABEL = "床板の天端（凡例）"
CONVENTION = 18
SLAB_TYPES = ("SLB", "SLA", "DOM")      # 凡例は床板の天端（土間も含む）
BEAM_TYPES = ("GIR", "BEM", "FGB")
MIN_BEAMS = 6                            # 位置合わせに使う梁の下限
MAX_RESIDUAL = 0.006                     # 位置合わせの残差（頁に対する割合）の中央値の上限
TOP_TOLERANCE_M = 0.005                  # 凡例どおりとみなす天端の差
EDGE_TOLERANCE_M = 0.002
MIN_RUN_M = 0.1
FAMILY_LABELS = {"45": "右下がりの", "135": "右上がりの", "x": "交差の"}
KIND_LABELS = {"solid": "実線の斜線", "dashed": "破線の斜線", "mixed": "実線と破線の斜線"}


def pattern_label(name: Any) -> str:
    """柄の名前（"135-solid"）を人が読む言葉に（「右上がりの実線の斜線」）"""
    if name == "blank":
        return "白"
    family, _, kind = str(name).partition("-")
    return FAMILY_LABELS.get(family, "") + KIND_LABELS.get(kind, str(name))
MAX_LISTED = 8


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(float(value)) else None


def _mm(value_m: float) -> str:
    mm = round(value_m * 1000)
    return f"{'+' if mm > 0 else '-' if mm < 0 else '±'}{abs(mm):,}"


def fit_plan_to_page(pairs: list[tuple[tuple[float, float], tuple[float, float]]]) -> tuple[list[list[float]] | None, float | None]:
    """平面 (X, Y) → 頁の割合 (x, y) の 1 次の変換（最小二乗）。外れた組を 1 回除いて解き直す。
    戻り値 (変換 [[a, b, c], [d, e, f]], 残差の中央値)。解けなければ (None, None)"""
    def solve(items):
        out = []
        for k in (0, 1):
            ata = [[0.0] * 3 for _ in range(3)]
            atb = [0.0] * 3
            for (X, Y), page in items:
                row = (X, Y, 1.0)
                for i in range(3):
                    atb[i] += row[i] * page[k]
                    for j in range(3):
                        ata[i][j] += row[i] * row[j]
            solved = _solve3(ata, atb)
            if solved is None:
                return None
            out.append(solved)
        return out

    def residuals(coef, items):
        return [math.hypot(coef[0][0] * X + coef[0][1] * Y + coef[0][2] - x, coef[1][0] * X + coef[1][1] * Y + coef[1][2] - y)
                for (X, Y), (x, y) in items]

    if len(pairs) < MIN_BEAMS:
        return None, None
    coef = solve(pairs)
    if coef is None:
        return None, None
    errors = residuals(coef, pairs)
    middle = sorted(errors)[len(errors) // 2]
    kept = [pair for pair, error in zip(pairs, errors) if error <= max(3 * middle, 0.004)]
    if len(kept) >= MIN_BEAMS:
        again = solve(kept)
        if again is not None:
            coef, errors = again, residuals(again, kept)
    return coef, sorted(errors)[len(errors) // 2]


def _solve3(a: list[list[float]], b: list[float]) -> list[float] | None:
    m = [row[:] + [value] for row, value in zip(a, b)]
    for col in range(3):
        pivot = max(range(col, 3), key=lambda r: abs(m[r][col]))
        if abs(m[pivot][col]) < 1e-9:
            return None              # 梁が 1 列に並ぶなど、変換が決まらない
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(3):
            if r != col:
                factor = m[r][col] / m[col][col]
                m[r] = [v - factor * w for v, w in zip(m[r], m[col])]
    return [m[i][3] / m[i][i] for i in range(3)]


def _label_at(member: dict) -> tuple[float, float] | None:
    reading = member.get("beam_reading")
    label = reading.get("label") if isinstance(reading, dict) else None
    if not isinstance(label, dict):
        return None
    x, y = _number(label.get("x")), _number(label.get("y"))
    return (x, y) if x is not None and y is not None else None


def _top_rel(member: dict) -> float | None:
    pos_z, height = _number(member.get("pos_z")), _number(member.get("height"))
    if pos_z is None or height is None or height <= 0:
        return None
    return round(pos_z + height / 2, 4)


def _codes_at(grid: list[list[int]], col: int, row: int) -> tuple[int | None, bool]:
    """升目の柄の番号と、まわり（上下左右と斜めの 8 つ）も同じか"""
    if row < 0 or row >= len(grid) or col < 0 or col >= len(grid[row]):
        return None, False
    code = grid[row][col]
    clear = True
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            r, c = row + dr, col + dc
            if r < 0 or r >= len(grid) or c < 0 or c >= len(grid[r]) or grid[r][c] != code:
                clear = False
    return code, clear


def _plan_near(slab: Box, beam: Box) -> bool:
    ox = min(slab.x1, beam.x1) - max(slab.x0, beam.x0)
    oy = min(slab.y1, beam.y1) - max(slab.y0, beam.y0)
    run, cross = (ox, oy) if beam.x1 - beam.x0 >= beam.y1 - beam.y0 else (oy, ox)
    return run >= MIN_RUN_M and cross >= -EDGE_TOLERANCE_M


def _symbols(members: list[dict]) -> str:
    counts: dict[str, int] = {}
    for member in members:
        name = _norm(member.get("name")) or "床板"
        counts[name] = counts.get(name, 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    text = "・".join(f"{name} {count}" for name, count in ordered[:MAX_LISTED])
    return text + (f" ほか {len(ordered) - MAX_LISTED} 種類" if len(ordered) > MAX_LISTED else "")


def _legend_text(rows: list[dict]) -> str:
    return "・".join(f"{pattern_label(row.get('pattern'))}＝{row.get('text')}" for row in rows)


def slab_legend(drawings: list[dict], records: dict[str, dict], members: list[dict], floors: list[dict],
                boxes: list[Box]) -> tuple[list[Suspicion], list[dict], set[str]]:
    """凡例の値と違う床板の質問・確かめた項目と、凡例が答えを持つ床板（はっきりした床板）の番号"""
    from src.services.drawing_text_reading import SUBJECT_TYPES, datum_elevation
    from src.services.slab_legend import NAMES, cell_codes

    from .drawing_set import normalize_floor

    suspicions: list[Suspicion] = []
    checks: list[dict] = []
    answered: set[str] = set()
    names = {str(d["id"]): str(d.get("filename") or "図面") for d in drawings}
    floor_by_id = {str(f["id"]): f for f in floors}
    elevations = {normalize_floor(f.get("name")): float(f.get("elevation") or 0.0) for f in floors}
    box_by_id = {b.id: b for b in boxes}
    beams_by_page: dict[tuple[str, int], list[dict]] = {}
    for member in members:
        if member.get("type") in BEAM_TYPES and member.get("source_drawing_id") and isinstance(member.get("source_page"), int):
            beams_by_page.setdefault((str(member["source_drawing_id"]), int(member["source_page"])), []).append(member)
    for drawing_id, record in sorted(records.items()):
        for page_key, entry in sorted((record.get("pages") or {}).items(), key=lambda kv: int(kv[0])):
            legend = entry.get("slab_legend") if isinstance(entry, dict) else None
            if not isinstance(legend, dict):
                continue
            page = int(page_key)
            target = f"{names.get(drawing_id, '図面')} の {page} 頁" + (f"（{entry['title']}）" if entry.get("title") else "")
            rows = [row for row in legend.get("rows") or [] if isinstance(row, dict)]
            if legend.get("error"):
                checks.append(dict(watch=KIND, label=LABEL, target=target, result="skipped",
                                   detail=f"取れない範囲: {legend['error']}（床板の天端は凡例と比べていない）"))
                continue
            beams = [m for m in beams_by_page.get((drawing_id, page), [])
                     if _label_at(m) is not None and _number(m.get("pos_x")) is not None and _number(m.get("pos_y")) is not None]
            coef, residual = fit_plan_to_page([((float(m["pos_x"]), float(m["pos_y"])), _label_at(m)) for m in beams])
            if coef is None or residual is None or residual > MAX_RESIDUAL:
                reason = (f"位置合わせの梁が足りない（符号の文字の位置がある梁 {len(beams)} 本・{MIN_BEAMS} 本から）"
                          if len(beams) < MIN_BEAMS else
                          "位置合わせが決まらない（梁の位置が 1 列に並ぶ）" if coef is None else
                          f"位置合わせの残差が大きい（頁の {residual * 100:.1f}%）")
                checks.append(dict(watch=KIND, label=LABEL, target=target, result="skipped",
                                   detail=f"取れない範囲: {reason}（床板の天端は凡例と比べていない）"))
                continue
            floor_id = max({str(m.get("floor_id")) for m in beams},
                           key=lambda fid: sum(1 for m in beams if str(m.get("floor_id")) == fid))
            floor = floor_by_id.get(floor_id) or {}
            own = float(floor.get("elevation") or 0.0)
            notes = entry.get("top_notes") or {}
            relations = list(notes.get("relations") or [])
            by_pattern = {row.get("pattern"): row for row in rows}
            row_rel: dict[str, float] = {}
            for row in rows:
                datum_abs = datum_elevation(str(row.get("datum")), relations, elevations, own)
                if datum_abs is not None and _number(row.get("offset_m")) is not None:
                    row_rel[str(row.get("text"))] = round(datum_abs + float(row["offset_m"]) - own, 4)
            # 梁の天端の基準: 注記の既定（大梁・小梁）と凡例の白
            beam_default = None
            for rule in notes.get("default") or []:
                if set(SUBJECT_TYPES.get(rule.get("subject"), ())) & {"GIR", "BEM"}:
                    datum_abs = datum_elevation(str(rule.get("datum")), relations, elevations, own)
                    if datum_abs is not None:
                        beam_default = round(datum_abs + float(rule.get("offset_m") or 0.0) - own, 4)
                        break
            blank = by_pattern.get("blank")
            blank_rel = row_rel.get(str(blank.get("text"))) if blank else None
            if beam_default is not None and blank_rel is not None:
                datum_state = "same" if abs(beam_default - blank_rel) <= 0.001 else "different"
            else:
                datum_state = "unknown"
            grid = cell_codes(legend.get("grid") or [])
            size = legend.get("size") or [0, 0]
            cell = float(legend.get("cell_pt") or 6.0)
            slabs = [m for m in members if m.get("type") in SLAB_TYPES and str(m.get("floor_id")) == floor_id]
            matched, outside, no_value = [], [], []
            clear_by_row: dict[str, list[dict]] = {}
            edge_by_row: dict[str, list[dict]] = {}
            for slab in slabs:
                x, y, top = _number(slab.get("pos_x")), _number(slab.get("pos_y")), _top_rel(slab)
                if x is None or y is None or top is None:
                    continue
                fx = coef[0][0] * x + coef[0][1] * y + coef[0][2]
                fy = coef[1][0] * x + coef[1][1] * y + coef[1][2]
                if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0) or not size[0] or not size[1]:
                    outside.append(slab)
                    continue
                code, clear = _codes_at(grid, int(fx * size[0] // cell), int(fy * size[1] // cell))
                row = by_pattern.get(NAMES.get(code)) if code is not None else None
                if row is None or str(row.get("text")) not in row_rel:
                    no_value.append(slab)
                    continue
                expected = row_rel[str(row.get("text"))]
                item = {"member": slab, "from": top, "to": expected, "row": row}
                if clear:
                    answered.add(str(slab["id"]))
                    if abs(top - expected) <= TOP_TOLERANCE_M:
                        matched.append(slab)
                    else:
                        clear_by_row.setdefault(str(row.get("text")), []).append(item)
                elif abs(top - expected) > TOP_TOLERANCE_M:
                    edge_by_row.setdefault(str(row.get("text")), []).append(item)
                else:
                    matched.append(slab)
            legend_text = _legend_text(rows)
            for row_text, items in sorted(clear_by_row.items()):
                if datum_state == "different":
                    continue          # 基準が違う頁は、下の「基準が違う」の質問だけにする（床板だけを動かさない）
                suspicions.append(_fix_suspicion(drawing_id, page, target, floor, legend, items, row_text, datum_state,
                                                 box_by_id, boxes))
            if datum_state == "different" and clear_by_row:
                suspicions.append(_datum_suspicion(drawing_id, page, target, floor, legend, clear_by_row,
                                                   beam_default, blank_rel))
            for row_text, items in sorted(edge_by_row.items()):
                suspicions.append(_edge_suspicion(drawing_id, page, target, floor, legend, items, row_text))
            if no_value:
                suspicions.append(_no_value_suspicion(drawing_id, page, target, floor, legend, no_value))
            differing = sum(len(v) for v in clear_by_row.values())
            edges = sum(len(v) for v in edge_by_row.values())
            checks.append(dict(
                watch=KIND, label=LABEL, target=target,
                result="suspect" if differing or edges or no_value else "ok",
                detail=f"凡例 {len(rows)} 種類（{legend_text}）・{floor.get('name') or '階'}の床板 {len(slabs)} 枚: "
                       f"凡例どおり {len(matched)} 枚"
                       + (f"・凡例と違う {differing} 枚" if differing else "")
                       + (f"・柄の境目 {edges} 枚" if edges else "")
                       + (f"・凡例に値の無い柄 {len(no_value)} 枚" if no_value else "")
                       + (f"・頁の外 {len(outside)} 枚" if outside else "")
                       + f"・位置合わせの梁 {len(beams)} 本（残差 頁の {residual * 100:.2f}%）"
                       + {"same": "・梁の天端の既定と凡例の白は同じ基準", "different": "・梁の天端の既定と凡例の白が違う",
                          "unknown": "・梁の天端の基準は確かめられない"}[datum_state]))
    return suspicions, checks, answered


def _fix_suspicion(drawing_id: str, page: int, target: str, floor: dict, legend: dict, items: list[dict], row_text: str,
                   datum_state: str, box_by_id: dict[str, Box], boxes: list[Box]) -> Suspicion:
    row = items[0]["row"]
    pattern = pattern_label(row.get("pattern"))
    floor_name = floor.get("name") or "階"
    own = round(float(floor.get("elevation") or 0.0), 3)
    beams = [b for b in boxes if b.type in BEAM_TYPES]
    below, deepest = 0, 0.0
    for item in items:
        slab = box_by_id.get(str(item["member"]["id"]))
        if slab is None:
            continue
        near = [b for b in beams if _plan_near(slab, b) and abs(b.z1 - slab.z1) <= 1.5]
        if near and all(b.z1 - own > item["to"] + 0.001 for b in near):
            below += 1
            deepest = max(deepest, min(b.z1 - own for b in near) - item["to"])
    froms: dict[float, int] = {}
    for item in items:
        froms[item["from"]] = froms.get(item["from"], 0) + 1
    from_text = "・".join(f"{floor_name}の床から {_mm(value)} {count} 枚" for value, count in sorted(froms.items())[:3])
    details = [f"凡例の{pattern}（{row_text}）の床板 {len(items)} 枚（{_symbols([i['member'] for i in items])}）: 天端 "
               f"{from_text} → {row_text}"]
    if below:
        details.append(f"直すと、まわりの梁の天端より下になる床板 {below} 枚（最大 {round(deepest * 1000):,}mm 下。段差や"
                       "下がった床の形。図面どおりか確かめてください）")
    if datum_state == "unknown":
        details.append("梁の天端の基準（注記の既定）と凡例の白を比べられない（推奨は付けない）")
    plan = [{"id": str(i["member"]["id"]), "name": _norm(i["member"].get("name")), "floor_id": str(i["member"].get("floor_id")),
             "from_m": i["from"], "to_m": i["to"], "rule": row_text,
             "because": f"凡例「{legend.get('heading')}」の{pattern}（{row_text}）"}
            for i in sorted(items, key=lambda it: str(it["member"]["id"]))]
    return Suspicion(
        key=f"{KIND}:fix:{drawing_id}:{page}:{row_text}", kind=KIND,
        title=f"床板の天端が凡例と違う（{floor_name}・{row_text}・{len(items)} 枚）",
        location={"drawing_id": drawing_id, "page": page, "floor_id": str(items[0]["member"].get("floor_id"))},
        evidence=f"{target} の凡例（{_legend_text(legend.get('rows') or [])}）で{pattern}の範囲にある床板 {len(items)} 枚の天端が、"
                 f"凡例の値（{row_text}）と違う。" + " ／ ".join(details[:2]),
        low_m2=None, high_m2=None, handling="ask",
        question="凡例の値に直しますか。直すと床板の高さが変わり、要再計算になります（読取確認で確かめ直す印が付きます。"
                 "直した記録から取り消せます）",
        options=(Option("fix", f"凡例の値に直す（{row_text}・{len(items)} 枚）", resolves=False),
                 Option("as_is", "このまま（今の天端で数える）", resolves=True),
                 Option("review", "読取確認で 1 枚ずつ確かめる", resolves=False)),
        recommended="fix" if datum_state == "same" else None, details=tuple(details), convention=CONVENTION,
        fix={"count": len(plan), "members": plan},
        fingerprint=fingerprint_of([KIND, "fix", [(p["id"], p["from_m"], p["to_m"]) for p in plan]]))


def _ask(key: str, title: str, location: dict, evidence: str, details: list[str], ids: list[str], extra: list) -> Suspicion:
    return Suspicion(
        key=key, kind=KIND, title=title, location=location, evidence=evidence, low_m2=None, high_m2=None, handling="ask",
        question="図面の床板の天端（凡例の網掛け）を見て、読取確認で 1 枚ずつ直してください。図面どおりなら「このまま」を"
                 "選んでください",
        options=(Option("review", "読取確認で 1 枚ずつ直す", resolves=False),
                 Option("as_is", "このまま（図面どおり）", resolves=True)),
        recommended=None, details=tuple(details), convention=CONVENTION,
        fingerprint=fingerprint_of([KIND, key, sorted(ids), extra]))


def _datum_suspicion(drawing_id, page, target, floor, legend, clear_by_row, beam_default, blank_rel) -> Suspicion:
    floor_name = floor.get("name") or "階"
    lines = [f"凡例の{pattern_label(items[0]['row'].get('pattern'))}（{text}）と違う床板 {len(items)} 枚"
             for text, items in sorted(clear_by_row.items())]
    ids = [str(i["member"]["id"]) for items in clear_by_row.values() for i in items]
    return _ask(f"{KIND}:datum:{drawing_id}:{page}", f"梁の天端の既定と凡例の白が違う（{floor_name}・床板 {len(ids)} 枚）",
                {"drawing_id": drawing_id, "page": page},
                f"{target}: 梁の天端の既定（{floor_name}の床から {_mm(beam_default)}）と凡例の白（{_mm(blank_rel)}）が違うので、"
                "床板だけを凡例の値にしない（梁と床板を一緒に確かめる）。",
                lines + ["梁の天端は「梁の天端」の質問か読取確認で、床板の天端は読取確認で直してください"], ids,
                [beam_default, blank_rel])


def _edge_suspicion(drawing_id, page, target, floor, legend, items, row_text) -> Suspicion:
    floor_name = floor.get("name") or "階"
    ids = [str(i["member"]["id"]) for i in items]
    return _ask(f"{KIND}:edge:{drawing_id}:{page}:{row_text}",
                f"柄の境目にある床板（{floor_name}・{row_text} の見込み・{len(items)} 枚）",
                {"drawing_id": drawing_id, "page": page},
                f"{target}: 床板の中心が凡例の柄の境目にあり、凡例の値を決められない（{row_text} の見込み）。値は入れない。",
                [f"床板 {len(items)} 枚（{_symbols([i['member'] for i in items])}）"], ids,
                [(i["from"], i["to"]) for i in sorted(items, key=lambda it: str(it["member"]["id"]))])


def _no_value_suspicion(drawing_id, page, target, floor, legend, slabs) -> Suspicion:
    floor_name = floor.get("name") or "階"
    ids = [str(m["id"]) for m in slabs]
    return _ask(f"{KIND}:none:{drawing_id}:{page}", f"凡例に値の無い柄の床板（{floor_name}・{len(slabs)} 枚）",
                {"drawing_id": drawing_id, "page": page},
                f"{target}: 床板の中心の柄が凡例に無い（凡例に白の行が無い頁の網掛けの無い所など）。天端の値は入れない。",
                [f"床板 {len(slabs)} 枚（{_symbols(slabs)}）"], ids, [_top_rel(m) for m in slabs])
