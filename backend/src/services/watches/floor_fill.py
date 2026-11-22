"""床の候補の見張り（2026-11-13・1 階の床の段・条件 1）。AI を使わない（費用 0）。

床の網羅の見張りが「床が足りない」とした最も低い床の高さで、床を支える梁が基礎伏図に描かれる形（描き方の知識 13）の時、
基礎梁（天端がその高さから 1.0m 下まで）・その高さの大梁・小梁・壁・柱の芯で閉じた区画を求め、床板の無い区画に
床板の候補を作る。答えた時だけ作る（見張りの「直す」→ 部材を作る決まった道。作った部材は記録に残り、まとめて取り消せる）。

質問は高さごとに最大 3 つ:
1. 「床板の候補」（手がかりの無い区画）: 区画の芯から芯で床板を作る（ほかの階と同じ作り・壁打ちの決め 2026-11-13）。
   区画ごとに対象外を選べる（直す時に外す区画の鍵 skip を送る）
2. 「床の無い所の手がかりの近くの区画」: 階段・EV・吹抜・ピット・開口・土間・シャフトの語が区画の中か 1m の中にある
   区画。推奨を付けずに聞く（手がかりの位置は、図面の文字の記録（版 5）の floor_cues を、その頁の梁の符号の文字で
   合わせた変換で平面へ戻す。位置を取れない頁に手がかりの語がある時は、1 の推奨を外す）
3. 「基礎梁と床板の間」（見張りで作った床板の下端が、下の基礎梁の天端より上に離れる時）: 階で 1 つ。答える前と既定は
   「注記どおり（離れたまま）」。図面の文字に「増打」などがあれば「つながる」を推奨（頁と文を根拠に出す）。
   「つながる」は基礎梁の天端（注記の値）を変えず、基礎梁の上に増打ちの部材（その基礎梁と床板が重なる平面・下端は
   基礎梁の天端・天端は床板の下端）を足す。両方の効き目（床の底・梁の側面・体積）を内訳に出す
- 二重に作らない: 今ある床板（その階の床板）の外形を抜いた形で作る（残りが区画の 10% 未満なら作らない）。
  作った床板は次から「今ある床板」になる
  （入口は案件の行の鍵を取ってから見張りを読み直すので、同じ質問に 2 回答えても 1 回だけ）
- 厚さ: 伏図の注記の既定「スラブは、S15 とする」の符号と、符号表のその符号の厚さ。どちらかが無い時は、既定値を黙って
  置かずに厚さを聞く（直す時に厚さを入れる・thickness_required）
- 天端: 同じ頁に床板の天端の凡例があり、区画の柄がはっきり決まる時はその値。決まらない区画は階の床で作り、凡例の見張りが
  続けて聞く
- 作った部材には properties.watch_fill（何の答えで作ったか）を付ける。「梁と床板の上下」の見張りは、作った床板を
  3 の質問にまとめて二重に聞かない
数量の列は書き換えない。作った部材は未確認（読取確認で確かめる）。
"""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

from src.services.calculation_constants import CONTACT_REACH_M
from src.services.member_input_review import WATCH_FILL_KEY

from .core import Option, Suspicion, fingerprint_of
from .floor_coverage import FOUNDATION_BEAM_DEPTH_M, Box

KIND = "floor_fill"
LABEL = "床の候補（基礎梁で閉じた区画）"
CONVENTION = 13
RELATION_CONVENTION = 20     # 基礎梁と床板の間の増打ち（軸組図の☒の帯）
SLAB_TYPES = ("SLB", "SLA", "DOM")
LINE_TYPES = ("GIR", "BEM", "WAL")
OVERLAP_SKIP = 0.1          # 今ある床板の外形を抜いた残りが、区画のこの割合未満なら作らない（ほぼ埋まっている）
MIN_BAY_M2 = 1.0            # これ未満の区画は候補にしない（梁の間の細いすき間）
CUE_REACH_M = 1.0           # 手がかりの語が区画の外形からこの距離の中なら「手がかりの近く」
# 床板の下端と基礎梁の天端の差が、計算が「接する」とみなす届く距離（CONTACT_REACH_M・2.25mm＝読取の誤差 2mm＋面の外の
# 0.25mm）以下なら「接する」（計算が面積によらず床板の底から引く・増打ちは要らない）。それより離れていれば計算は床板の底を
# 型枠に数えるので、必ず聞く（2026-11-14 のレビュー: 20mm にしていて、2.25〜20mm 離れる床板の底を黙って型枠に数えていた）
GAP_TOLERANCE_M = CONTACT_REACH_M
MIN_UPSTAND_M = 0.05        # 増打ちの外形の幅・長さの下限（これより細い重なりは作らない）
UPSTAND_WORDS = re.compile(r"増打|増し打|打増|ふかし|フカシ|立上り|立ち上り|立上がり")
# 作った部材の印（properties の鍵）。画面からは書けない・消せない（member_input_review・member_change_rules が守る）
WATCH_FILL = WATCH_FILL_KEY
COVERAGE_KIND = "floor_coverage"


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(float(value)) else None


def _mm(value_m: float) -> str:
    mm = round(value_m * 1000)
    return f"{'+' if mm > 0 else '-' if mm < 0 else '±'}{abs(mm):,}"


def bay_key(level: float, x0: float, y0: float, x1: float, y1: float) -> str:
    """区画の鍵（同じ区画なら同じ値。10cm に丸めた外形）"""
    return f"{level:.3f}:{x0:.1f}:{y0:.1f}:{x1:.1f}:{y1:.1f}"


def _segments(lines: list[Box], columns: list[Box]):
    from src.services.slab_bays import Segment

    out = []
    for b in lines:
        if b.x1 - b.x0 >= b.y1 - b.y0:
            out.append(Segment("X", b.cy, b.x0, b.x1))
        else:
            out.append(Segment("Y", b.cx, b.y0, b.y1))
    for c in columns:   # 柱は芯を通る X・Y の短い線（梁の端が柱の面で止まっても、芯の線がつながる）
        out.append(Segment("X", c.cy, c.x0, c.x1))
        out.append(Segment("Y", c.cx, c.y0, c.y1))
    return out


MIN_PIECE_M = 0.05          # 長方形に分けた時、これより細い切れ端は作らない


def _rectangles(shapes: list, along_x: bool) -> list[tuple[float, float, float, float]]:
    """長方形の集まり（軸に平行）を合わせた形を、長方形に分ける。梁の幅の向きを先に全幅でつなぎ（北半分と南半分が
    両方ある所は全幅の 1 つ）、幅の向きの形が同じ所を長さの向きにつなぐ（形が変わる所だけで分ける。床板の継ぎ目の
    位置だけでは分けない）。分けた長方形どうしは端の面でだけ接し、側面どうしは向かい合わない"""
    from shapely.geometry import Point
    from shapely.ops import unary_union

    if not shapes:
        return []
    union = unary_union(shapes)
    xs = sorted({round(v, 4) for s in shapes for v in (s.bounds[0], s.bounds[2])})
    ys = sorted({round(v, 4) for s in shapes for v in (s.bounds[1], s.bounds[3])})
    longs, crosses = (xs, ys) if along_x else (ys, xs)

    def covered(i: int, j: int) -> bool:      # i は長さの向き・j は幅の向きの区間
        cx, cy = ((longs[i] + longs[i + 1]) / 2, (crosses[j] + crosses[j + 1]) / 2) if along_x else \
            ((crosses[j] + crosses[j + 1]) / 2, (longs[i] + longs[i + 1]) / 2)
        return union.covers(Point(cx, cy))

    out: list[tuple[float, float, float, float]] = []
    open_runs: dict[tuple[float, float], float] = {}   # 幅の向きの帯 → 長さの向きの始まり
    for i in range(len(longs) - 1):
        bands, j = [], 0
        while j < len(crosses) - 1:
            if covered(i, j):
                k = j
                while k + 1 < len(crosses) - 1 and covered(i, k + 1):
                    k += 1
                bands.append((crosses[j], crosses[k + 1]))
                j = k + 1
            else:
                j += 1
        for band in [b for b in open_runs if b not in bands]:
            start = open_runs.pop(band)
            out.append((start, band[0], longs[i], band[1]) if along_x else (band[0], start, band[1], longs[i]))
        for band in bands:
            open_runs.setdefault(band, longs[i])
    for band, start in open_runs.items():
        out.append((start, band[0], longs[-1], band[1]) if along_x else (band[0], start, band[1], longs[-1]))
    return sorted(out)


def _subtract(base: tuple[float, float, float, float], cuts: list[tuple[float, float, float, float]]
              ) -> list[tuple[float, float, float, float]]:
    """長方形から長方形の集まりを抜いた残りを、重ならない長方形の並びで返す（細い切れ端は捨てる）"""
    pieces = [base]
    for cx0, cy0, cx1, cy1 in cuts:
        out = []
        for x0, y0, x1, y1 in pieces:
            if cx0 >= x1 or cx1 <= x0 or cy0 >= y1 or cy1 <= y0:
                out.append((x0, y0, x1, y1))
                continue
            ix0, iy0, ix1, iy1 = max(x0, cx0), max(y0, cy0), min(x1, cx1), min(y1, cy1)
            out += [(x0, y0, ix0, y1), (ix1, y0, x1, y1), (ix0, y0, ix1, iy0), (ix0, iy1, ix1, y1)]
        pieces = [p for p in out if p[2] - p[0] >= MIN_PIECE_M and p[3] - p[1] >= MIN_PIECE_M]
    return pieces


def _invert(coef: list[list[float]]):
    """平面 → 頁の割合の 1 次の変換の逆（頁の割合 → 平面）。解けなければ None"""
    a, b, c = coef[0]
    d, e, f = coef[1]
    det = a * e - b * d
    if abs(det) < 1e-12:
        return None
    return lambda x, y: ((e * (x - c) - b * (y - f)) / det, (-d * (x - c) + a * (y - f)) / det)


def floor_cue_points(members: list[dict], pages: list[tuple[str, int, dict]]
                     ) -> tuple[list[tuple[int, dict, Any]], list[tuple[str, float, float]], list[str]]:
    """階の伏図の頁ごとの合わせと、床の無い所の手がかりの平面の位置（床の候補・吹抜を覆う床板の見張りで同じ）。

    頁の合わせは、その頁の梁の符号の文字の位置と梁の平面の位置で求めた 1 次の変換（残差が上限以下の時だけ使う）。
    戻り値 (page_fits [(頁, 記録, 変換 or None)], cue_points [(種類, x, y)], cue_unplaced [位置を取れない頁の文])"""
    from .slab_legend import BEAM_TYPES, MAX_RESIDUAL, _label_at, fit_plan_to_page

    page_fits: list[tuple[int, dict, Any]] = []
    for drawing_id, page, entry in pages:
        beams = [b for b in members if b.get("type") in BEAM_TYPES and str(b.get("source_drawing_id")) == drawing_id
                 and b.get("source_page") == page and _label_at(b) is not None
                 and _number(b.get("pos_x")) is not None and _number(b.get("pos_y")) is not None]
        pairs = [((float(b["pos_x"]), float(b["pos_y"])), at) for b in beams if (at := _label_at(b)) is not None]
        coef, residual = fit_plan_to_page(pairs)
        usable = coef is not None and residual is not None and residual <= MAX_RESIDUAL
        page_fits.append((page, entry, coef if usable else None))
    cue_points: list[tuple[str, float, float]] = []
    cue_unplaced: list[str] = []
    for page, entry, coef in page_fits:
        marks = [mark for mark in entry.get("floor_cues") or [] if isinstance(mark, list) and len(mark) == 3]
        inverse = _invert(coef) if coef is not None else None
        if marks and inverse is None:
            cue_unplaced.append(f"{page} 頁の {len(marks)} か所")
            continue
        for key, x, y in marks:
            if inverse is not None and _number(x) is not None and _number(y) is not None:
                px, py = inverse(float(x), float(y))
                cue_points.append((str(key), px, py))
        if entry.get("floor_cues_omitted"):
            cue_unplaced.append(f"{page} 頁の上限を超えた {entry['floor_cues_omitted']} か所")
    return page_fits, cue_points, cue_unplaced


def _floor_pages(members: list[dict], records: dict[str, dict], floor_ids: set[str]) -> list[tuple[str, int, dict]]:
    """その階の伏図の頁 (図面, 頁, 記録)。頁の梁（取込が残した図面と頁）の多くがその階の頁（凡例の見張りと同じ決め方。
    頁の役割の記録が無い図面でも決まる）"""
    from collections import Counter

    counts: dict[tuple[str, int], Counter] = {}
    for m in members:
        if m.get("type") in ("GIR", "BEM", "FGB") and m.get("source_drawing_id") and isinstance(m.get("source_page"), int):
            counts.setdefault((str(m["source_drawing_id"]), int(m["source_page"])), Counter())[str(m.get("floor_id"))] += 1
    out = []
    for (drawing_id, page), counter in sorted(counts.items()):
        if counter.most_common(1)[0][0] not in floor_ids:
            continue
        entry = ((records.get(drawing_id) or {}).get("pages") or {}).get(str(page))
        if isinstance(entry, dict):
            out.append((drawing_id, page, entry))
    return out


ELEVATION_TITLE = re.compile(r"軸組|断面|矩計|架構")
LINKED_TEXT = re.compile(r"(基礎梁|地中梁|FG|FB).*(増打|増し打|打増|ふかし|フカシ|立上り)|(増打|増し打|打増|ふかし|フカシ|立上り).*(基礎梁|地中梁|スラブ下端)")


def upstand_evidence(records: dict[str, dict], drawings: list[dict]) -> tuple[list[str], list[str], list[int]]:
    """図面の文字の「増打」などの文。戻り値 (根拠になる文, 参考の文, 確かめる頁)。
    根拠になるのは、軸組図・断面の頁（高さの関係が描かれる頁）の文と、伏図の文で基礎梁と増打ちを結び付けている文だけ。
    伏図の決まり文句（「印は、増打ちを示す」）・下向きや水勾配の増打ちは参考（壁打ちの決め 2026-11-13）"""
    names = {str(d["id"]): str(d.get("filename") or "図面") for d in drawings}
    strong, weak, pages = [], [], []
    for drawing_id, record in sorted(records.items()):
        for page_key, entry in sorted((record.get("pages") or {}).items(), key=lambda kv: int(kv[0])):
            if not isinstance(entry, dict):
                continue
            elevation = bool(ELEVATION_TITLE.search(_norm(entry.get("title"))))
            for text in entry.get("upstand_notes") or []:
                line = f"{names.get(drawing_id, '図面')} の {page_key} 頁「{_norm(text)[:40]}」"
                linked = bool(LINKED_TEXT.search(_norm(text))) and not re.search(r"下部|水勾配", _norm(text))
                if elevation or linked:
                    strong.append(line)
                    if int(page_key) not in pages:
                        pages.append(int(page_key))
                else:
                    weak.append(line)
    return strong, weak, pages


def _fill_marked(members: list[dict]) -> dict[str, dict]:
    """見張りの床の候補で作った部材（properties.watch_fill の印）の番号 → 印"""
    out = {}
    for m in members:
        mark = m.get(WATCH_FILL)
        if isinstance(mark, dict):
            out[str(m["id"])] = mark
    return out


def floor_fill(members: list[dict], floors: list[dict], boxes: list[Box], measured: list[dict], drawings: list[dict],
               records: dict[str, dict], schedules: list[dict], thresholds: dict[str, float],
               settings: dict | None = None, coverage: list[Suspicion] | None = None
               ) -> tuple[list[Suspicion], list[dict], set[str]]:
    """床の候補の質問・確かめた項目と、見張りで作った床板の番号（「梁と床板の上下」から外す）。

    coverage: 床の網羅の見張りの疑い（「床が足りない」とした高さ）。その答えと推奨に従う（2 つの見張りを食い違わせない）:
    今の中身への答えが「床は無い・土間・別途」なら作らない（答えた後に部材が変わった古い答えは使わない。床の網羅が
    聞き直す）。推奨が「吹抜・穴」（覆われていない範囲が小さい）の高さは、「床板を足す」と答えるまで推奨を付けない
    （人が外した区画が残った時・床の網羅が推奨で進めた時もこの形。候補は隠さない＝人が見て決める）。
    渡さない時（試験）は、覆われ方が比べる下限より少ない高さを対象にし、保存された答えをそのまま使う"""
    from src.services.drawing_text_reading import datum_elevation
    from src.services.slab_bays import find_bays
    from src.services.slab_legend import NAMES, cell_codes

    from .core import SETTING_ANSWERS
    from .drawing_set import normalize_floor
    from .slab_legend import _rect_pt, region_pattern

    suspicions: list[Suspicion] = []
    checks: list[dict] = []
    t = thresholds
    saved = (settings or {}).get(SETTING_ANSWERS)
    answers = saved if isinstance(saved, dict) else {}
    floor_by_id = {str(f["id"]): f for f in floors}
    elevations = {normalize_floor(f.get("name")): float(f.get("elevation") or 0.0) for f in floors}
    marked = _fill_marked(members)
    filled_slabs = {mid for mid, mark in marked.items() if mark.get("part") == "slab"}
    box_by_id = {b.id: b for b in boxes}
    evidence = upstand_evidence(records, drawings)
    by_level = ({round(float(s.location["level_m"]), 3): s for s in coverage if s.location.get("level_m") is not None}
                if coverage is not None else None)
    lowest = next((m["level"] for m in measured if m.get("lowest_standing")), None)
    for m in measured:
        level = m["level"]
        floor_ids = set(m.get("floor_ids") or [])
        foundation = [b for b in boxes if b.type == "FGB" and b.id not in marked
                      and level - FOUNDATION_BEAM_DEPTH_M <= b.z1 <= level + t["column_end_tolerance_m"]]
        names = list(m.get("names") or [])
        target = "・".join(names) or f"高さ {level:.2f}m"
        made = [box_by_id[mid] for mid in filled_slabs if mid in box_by_id and box_by_id[mid].floor_id in floor_ids]
        if made and foundation:
            relation = _relation_suspicion(level, names, target, made, foundation, boxes, marked, evidence, floor_by_id)
            if relation is not None:
                suspicions.append(relation)
        item = by_level.get(round(level, 3)) if by_level is not None else None
        # 床の候補で作った床板がある高さは、床の網羅が「足りない」と言わなくなっても残りの候補を出す（床板の大部分を
        # 作ると網羅の印が消え、手がかりの近くの区画・人が外した区画の質問がまとめて消えていた・岐阜 2026-11-14）
        short = ((item is not None) if by_level is not None else (
            m.get("coverage") is not None and m["coverage"] < t["reference_coverage_min"])) or bool(made)
        # 上の階（最も低い床より上の階の床）: 床の網羅が「足りない」と言わなくても、その階の梁・壁・柱の芯で閉じた区画の
        # うち床板の無い区画を聞く（2026-11-22・岐阜の 2〜4 階・屋上で、梁で閉じた区画の床板が読まれていなかった。床の網羅は
        # 階の覆われ方で比べるので、ほかの階にも吹抜・階段のある建物では欠けに気づかない）。推奨は、床の網羅が「床板を足す」
        # とした階か、その質問に「床板を足す」と答えた階だけ（区画が吹抜・開口かもしれない）
        upper_level = (lowest is not None and level > lowest + t["column_end_tolerance_m"]
                       and not (m.get("lowest_standing") and foundation))
        if upper_level:
            if not floor_ids or not any(b.type in SLAB_TYPES and b.floor_id in floor_ids for b in boxes):
                continue
        elif not (m.get("lowest_standing") and m.get("area", 0) > 0 and short) or not foundation:
            continue
        saved_answer = answers.get(f"{COVERAGE_KIND}:{level:.3f}")
        answered = saved_answer if isinstance(saved_answer, dict) else {}
        # 今の中身への答えだけを使う（答えた後に部材が変わった答えは、床の網羅が聞き直すので使わない）
        fresh = bool(answered) and (item is None or answered.get("fingerprint") == item.fingerprint)
        if fresh and answered.get("answer") in ("void", "ground", "separate"):
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="skipped",
                               detail=f"床の網羅の質問に「{answered.get('answer')}」と答えてあるので、床の候補を作らない"))
            continue
        # 床の網羅の推奨が「吹抜・穴」（覆われていない範囲が小さい）の高さと、作った床板で網羅の印が消えた高さは、候補を
        # 出すが推奨を付けない（推奨を食い違わせない・人が外した区画に推奨を付け直さない）
        coverage_small = (by_level is not None and item is None and bool(made)) or (
            item is not None and item.recommended != "add" and not (fresh and answered.get("answer") == "add"))
        if upper_level:
            coverage_small = not ((item is not None and item.recommended == "add")
                                  or (fresh and answered.get("answer") == "add"))
        if not floor_ids:
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="skipped",
                               detail="この高さに階が無い（柱の端の高さ）ので、床の候補を作れない（階を足すと候補が出る）"))
            continue
        lines = ([] if upper_level else foundation) + [b for b in boxes if b.type in LINE_TYPES
                                                       and b.floor_id in floor_ids and b.id not in marked]
        # 柱は芯の線を閉じるための短い線。上の階は、その高さで立つ柱と終わる柱（屋上は立つ柱が無い）
        columns = [b for b in boxes if b.type == "COL" and (abs(b.z0 - level) <= t["column_end_tolerance_m"] or (
            upper_level and abs(b.z1 - level) <= t["column_end_tolerance_m"]))]
        bays = find_bays(_segments(lines, columns), tolerance=t["grid_tolerance_m"])
        # 今ある床板は、その階の床板だけ（基礎の階の耐圧スラブは、天端が床の高さに近くても 1 階の床ではない。
        # 岐阜の FS65 は 1FL-400 で、高さの幅 0.5m に入って 45 区画を外していた）
        existing = [b for b in boxes if b.type in SLAB_TYPES and b.floor_id in floor_ids]
        floor_id = sorted(floor_ids)[0] if floor_ids else None
        floor = floor_by_id.get(floor_id) if floor_id else None
        floor = floor or {}
        floor_name = str(floor.get("name") or (names[0] if names else "階"))
        pages = _floor_pages(members, records, floor_ids)
        # 厚さ: 伏図の注記の既定の符号と、符号表の厚さ
        symbol = next((entry["slab_default"]["symbol"] for _drawing, _page, entry in pages
                       if isinstance(entry.get("slab_default"), dict) and entry["slab_default"].get("symbol")), None)
        thickness = None
        if symbol:
            rows = [s for s in schedules if _norm(s.get("symbol")) == symbol and s.get("member_type") == "SLB"]
            rows.sort(key=lambda s: 0 if normalize_floor(s.get("floor_scope")) == normalize_floor(floor_name) else 1)
            for row in rows:
                value = next((v for v in (_number(row.get("width")), _number(row.get("height")), _number(row.get("depth")))
                              if v is not None and 0.03 <= v <= 1.5), None)
                if value is not None:
                    thickness = round(value, 3)
                    break
        # 頁の合わせ（手がかりの位置・凡例の柄）: 梁の符号の文字で求めた変換
        page_fits, cue_points, cue_unplaced = floor_cue_points(members, pages)
        # 凡例（床板の天端）: その頁に凡例と升目と変換があれば、区画の柄から値を引く
        legend_pages = []
        own = float(floor.get("elevation") or 0.0)
        for _page, entry, coef in page_fits:
            legend = entry.get("slab_legend")
            if coef is None or not isinstance(legend, dict) or legend.get("error") or not legend.get("grid"):
                continue
            relations = list((entry.get("top_notes") or {}).get("relations") or [])
            values = {}
            for row in legend.get("rows") or []:
                datum_abs = datum_elevation(str(row.get("datum")), relations, elevations, own)
                if datum_abs is not None and _number(row.get("offset_m")) is not None:
                    values[row.get("pattern")] = (str(row.get("text")), round(datum_abs + float(row["offset_m"]) - own, 4))
            legend_pages.append((coef, legend, cell_codes(legend["grid"]), values))
        candidates, skipped_overlap, skipped_small, trimmed = [], 0, 0, 0
        for bay in bays:
            area = (bay.x1 - bay.x0) * (bay.y1 - bay.y0)
            if area < MIN_BAY_M2:
                skipped_small += 1
                continue
            # 今ある床板の外形は抜いて作る（二重に作らない）。穴の輪郭でなく長方形に分ける（部材は長方形のまま・
            # 製品のコードを使わない手計算と同じ形）。区画のほとんどが今ある床板なら作らない
            parts = _subtract((bay.x0, bay.y0, bay.x1, bay.y1),
                              [(s.x0, s.y0, s.x1, s.y1) for s in existing
                               if s.x0 < bay.x1 and s.x1 > bay.x0 and s.y0 < bay.y1 and s.y1 > bay.y0])
            rest = sum((p[2] - p[0]) * (p[3] - p[1]) for p in parts)
            if rest < area - 1e-6:
                if rest < max(MIN_BAY_M2, OVERLAP_SKIP * area):
                    skipped_overlap += 1
                    continue
                trimmed += 1
            cues = sorted({key for key, px, py in cue_points
                           if bay.x0 - CUE_REACH_M <= px <= bay.x1 + CUE_REACH_M
                           and bay.y0 - CUE_REACH_M <= py <= bay.y1 + CUE_REACH_M})
            top, top_from = 0.0, None
            box = Box(id="bay", type="SLB", floor_id=str(floor_id), x0=bay.x0, x1=bay.x1, y0=bay.y0, y1=bay.y1,
                      z0=level, z1=level, policy=None, adopted=None)
            for coef, legend, grid, values in legend_pages:
                state, code, _info = region_pattern(grid, float(legend.get("cell_pt") or 6.0),
                                                    _rect_pt(coef, legend.get("size") or [0, 0], box))
                if state == "clear" and NAMES.get(code) in values:
                    top_from, top = values[NAMES[code]]
                    break
            for index, (x0, y0, x1, y1) in enumerate(parts):
                candidates.append({
                    "key": bay_key(level, bay.x0, bay.y0, bay.x1, bay.y1) + (f":{index}" if len(parts) > 1 else ""),
                    "x0": round(x0, 4), "y0": round(y0, 4), "x1": round(x1, 4), "y1": round(y1, 4),
                    "area": round((x1 - x0) * (y1 - y0), 2), "top_m": top, "top_from": top_from, "cues": cues})
        legend_text = "・".join(sorted({c["top_from"] for c in candidates if c["top_from"]}))
        thickness_text = f"符号表の {symbol} {round(thickness * 1000)}mm" if symbol and thickness else "読めない（直す時に入れる）"
        detail = (f"区画 {len(candidates)}（{sum(c['area'] for c in candidates):,.1f}㎡・芯から芯）"
                  + (f"・今ある床板でほぼ埋まる区画 {skipped_overlap}（作らない）" if skipped_overlap else "")
                  + (f"・今ある床板の外形を抜いて作る区画 {trimmed}" if trimmed else "")
                  + (f"・小さい区画 {skipped_small}" if skipped_small else "")
                  + f"・厚さ {thickness_text}"
                  + (f"・天端は凡例（{legend_text}）" if legend_text else "・天端は階の床（凡例で決まらない）")
                  + (f"・手がかりの位置を取れない（{'・'.join(cue_unplaced)}）" if cue_unplaced else ""))
        if not candidates:
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="ok", detail=detail + "・作る候補は無い"))
            continue
        plain = [c for c in candidates if not c["cues"]]
        cued = [c for c in candidates if c["cues"]]
        for group, cue in ((plain, False), (cued, True)):
            if group:
                suspicions.append(_bay_suspicion(level, floor_id, floor_name, target, group, cue, symbol, thickness,
                                                 bool(cue_unplaced), m, coverage_small, upper_level))
        checks.append(dict(watch=KIND, label=LABEL, target=target, result="suspect",
                           detail=detail + f"・手がかりの近くの区画 {len(cued)}"))
    return suspicions, checks, filled_slabs


def _bay_suspicion(level: float, floor_id: str | None, floor_name: str, target: str, group: list[dict], cue: bool,
                   symbol: str | None, thickness: float | None, cue_unplaced: bool, measured: dict,
                   coverage_small: bool = False, upper: bool = False) -> Suspicion:
    from .drawing_words import FLOOR_CUE_LABELS

    area = round(sum(c["area"] for c in group), 2)
    tops: dict[str, int] = {}
    for c in group:
        text = c["top_from"] or f"{floor_name}の床（凡例で決まらない）"
        tops[text] = tops.get(text, 0) + 1
    details = [f"区画 {len(group)}（{area:,.1f}㎡・区画の芯から芯）。天端: "
               + "・".join(f"{text} {count}" for text, count in sorted(tops.items(), key=lambda kv: -kv[1])[:4])]
    details.append(f"厚さ: {symbol} {round(thickness * 1000)}mm（伏図の注記の既定と符号表）" if symbol and thickness is not None
                   else "厚さ: 読めない（伏図の注記の既定の符号か、符号表の厚さが無い）。直す時に厚さを入れる")
    if cue:
        counts: dict[str, int] = {}
        for c in group:
            for key in c["cues"]:
                counts[key] = counts.get(key, 0) + 1
        details.append("床の無い所の手がかりが区画の中か近くにある: "
                       + "・".join(f"{FLOOR_CUE_LABELS.get(k, k)} {n} 区画" for k, n in sorted(counts.items())))
    elif cue_unplaced:
        details.append("床の無い所の手がかり（階段・EV など）が頁にあるが、位置を取れない（推奨は付けない）")
    if coverage_small and upper:
        details.append("床の網羅がこの階の床を「足りない」としていない（ほかの階と覆われ方が近い）。吹抜・開口の区画かも"
                       "しれないので、足すかは区画ごとに確かめる（推奨は付けない）")
    elif coverage_small:
        details.append("床の網羅の推奨が「床板を足す」でない（覆われていない範囲が小さい・作った床板で覆われた）。"
                       "足すかは区画ごとに確かめる（推奨は付けない）")
    if not upper:
        details.append("作った床板の下端と基礎梁の天端が離れる時は、続けて「基礎梁と床板の間」を聞く")
    recommended = "fix" if (not cue and thickness is not None and not cue_unplaced and not coverage_small) else None
    plan = [{"key": c["key"], "part": "slab", "floor_id": floor_id, "type": "SLB", "name": symbol or "床板",
             "x0": c["x0"], "y0": c["y0"], "x1": c["x1"], "y1": c["y1"], "area": c["area"], "top_m": c["top_m"],

             "thickness": thickness, "cues": [FLOOR_CUE_LABELS.get(k, k) for k in c["cues"]],
             "because": f"床の候補の答え（{'手がかりの近くの区画' if cue else ('梁で閉じた区画' if upper else '基礎梁で閉じた区画')}）"}
            for c in sorted(group, key=lambda c: c["key"])]
    key = f"{KIND}:{'cue:' if cue else ''}{level:.3f}"
    title = (f"床の無い所の手がかりの近くの区画（{floor_name}・{len(group)} 区画・{area:,.0f}㎡）" if cue
             else f"{floor_name}の床板の候補（{'梁で閉じた区画・' if upper else ''}{len(group)} 区画・{area:,.0f}㎡）")
    location = {"floors": measured.get("names"), "level_m": level, "floor_id": floor_id}
    if upper:
        location["basis"] = "beams"     # 質問の一覧で「床板」の順に並べる（1 階の床は「基礎梁」の順）
    evidence = (f"{target}: {floor_name}の梁・壁・柱の芯で閉じた区画のうち、床板の無い区画（ほかの区画には床板がある）"
                if upper else
                f"{target}: 床の網羅で床板が足りない高さ。基礎梁・{floor_name}の梁・柱の芯で閉じた区画のうち、床板の無い区画")
    return Suspicion(
        key=key, kind=KIND, title=title, location=location,
        evidence=evidence + ("（手がかりの近くは床が無いかもしれない）" if cue else "") + "。",
        low_m2=None, high_m2=None, handling="ask",
        question=("区画に床板を足しますか。足す区画を選べます（外した区画は作りません）。作った床板は未確認で、読取確認で"
                  "確かめます。直した記録からまとめて取り消せます"),
        options=(Option("fix", f"床板を足す（選んだ区画・最大 {len(group)} 区画）", resolves=False),
                 Option("review", "読取確認で 1 区画ずつ足す・確かめる", resolves=False),
                 Option("as_is", "足さない（吹抜・開口などで床は無い）" if upper
                        else "足さない（床の網羅の質問で、吹抜・土間・別途を答える）", resolves=True)),
        recommended=recommended, details=tuple(details), convention=None if upper else CONVENTION,
        fix={"count": len(plan), "members": [], "create": plan, "choose": True, "thickness_required": thickness is None},
        fingerprint=fingerprint_of([KIND, key, [(p["key"], p["top_m"], p["thickness"]) for p in plan]]))


def _relation_suspicion(level: float, names: list[str], target: str, made: list[Box], foundation: list[Box],
                        boxes: list[Box], marked: dict[str, dict], evidence: tuple[list[str], list[str], list[int]],
                        floor_by_id: dict[str, dict]) -> Suspicion | None:
    """見張りで作った床板の下端と、下の基礎梁の天端の間（階で 1 つ）。「つながる」は増打ちの部材を足す"""
    from shapely.geometry import box as rect
    from shapely.ops import unary_union

    upstands = [b for b in boxes if marked.get(b.id, {}).get("part") == "upstand"]
    pieces = []
    gaps: set[float] = set()                    # 増打ちを作る基礎梁と床板の組の、天端から下端までの高さ
    for beam in foundation:
        beam_shape = rect(beam.x0, beam.y0, beam.x1, beam.y1)
        tops: list[tuple[Any, float]] = []      # (基礎梁の上の重なり, 天端＝その床板の下端)
        for slab in made:
            gap = round(slab.z0 - beam.z1, 3)
            if gap <= GAP_TOLERANCE_M:
                continue
            shape = beam_shape.intersection(rect(slab.x0, slab.y0, slab.x1, slab.y1))
            if shape.is_empty or shape.area <= 0:
                continue
            tops.append((shape, round(slab.z0, 4)))
        # 高さの層に分けて全幅でまとめる（2026-11-14・反省の台帳 15）: 床板ごとに分けると、1 本の基礎梁の上に北半分と
        # 南半分が並び、中で接する側面（実物は 1 つのコンクリート）を型枠に数えていた。下の層から、その高さ以上の床板の
        # 重なりを合わせた形を長方形に分ける（両側の下端が同じ所は全幅の 1 本・違う所は低い方まで全幅＋高い方の側だけ
        # 残りの高さ。長さの向きは高さが変わる所だけで分ける）。
        # 下端が計算の「接する」の幅の中で並ぶ床板は 1 つの高さにまとめ、高い方へそろえる（2026-11-14 のレビュー: 5mm
        # 以下の層を飛ばして高さだけ進め、下の層の天端と床板の下端の間に、計算が接すると見ない すき間を残していた。
        # 高い方へそろえると、低い方の床板に増打ちがその差だけ食い込む＝今の決まりで、重なる範囲は床板の底から常に除き、
        # 床板は先の基礎梁に切られる）。まとめた後の層は、どれも計算の「接する」の幅より厚い
        levels: list[list[float]] = []          # [まとめた中で低い下端, 高い下端]
        for top in sorted({top for _shape, top in tops}):
            if levels and top - levels[-1][1] <= GAP_TOLERANCE_M:
                levels[-1][1] = top
            else:
                levels.append([top, top])
        low, made_here = beam.z1, False
        for first, top_z in levels:
            footprint = [shape for shape, top in tops if top >= first - 1e-9]
            for x0, y0, x1, y1 in _rectangles(footprint, along_x=(beam.x1 - beam.x0) >= (beam.y1 - beam.y0)):
                if x1 - x0 < MIN_UPSTAND_M or y1 - y0 < MIN_UPSTAND_M:
                    continue
                if any(abs(u.x0 - x0) < 0.01 and abs(u.y0 - y0) < 0.01 and abs(u.x1 - x1) < 0.01 and abs(u.y1 - y1) < 0.01
                       and abs(u.z0 - low) < 0.005 and abs(u.z1 - top_z) < 0.005 for u in upstands):
                    continue   # 増打ちはもう作ってある（同じ外形と高さ）
                pieces.append({"beam": beam, "x0": x0, "y0": y0, "x1": x1, "y1": y1, "z0": low, "z1": top_z})
                made_here = True
            low = top_z
        if made_here:
            gaps |= {round(top - beam.z1, 3) for _shape, top in tops}
    if not pieces:
        return None
    # 質問に出す量は、重なる層と交差する基礎梁の重なりを 1 回で数える（2026-11-14 のレビュー: 長方形を足していて、
    # 層の重なる平面・交差の四角を二重に数え、上の層の厚さを「離れる高さ」と出していた）。側面は高さの区間ごとの
    # 外周 × 高さ（床板・柱に接する所も含む上限）
    shapes = [rect(p["x0"], p["y0"], p["x1"], p["y1"]) for p in pieces]
    under = unary_union(shapes).area
    cuts = sorted({p["z0"] for p in pieces} | {p["z1"] for p in pieces})
    sides = volume = 0.0
    for z_low, z_high in zip(cuts, cuts[1:]):
        layer = unary_union([s for s, p in zip(shapes, pieces) if p["z0"] <= z_low + 1e-9 and p["z1"] >= z_high - 1e-9])
        if not layer.is_empty:
            sides += layer.length * (z_high - z_low)
            volume += layer.area * (z_high - z_low)
    gap_list = sorted(gaps)
    floor_name = "・".join(names) or "階"
    gap_text = f"{gap_list[0]:.2f}m" if len(gap_list) == 1 else f"{gap_list[0]:.2f}〜{gap_list[-1]:.2f}m"
    details = [f"見張りで作った床板の下端と、下の基礎梁の天端が {gap_text} 離れる（基礎梁 {len({p['beam'].id for p in pieces})} 本・"
               f"重なる平面 {under:,.1f}㎡）",
               f"注記どおり（離れたまま）: 床板の底に、基礎梁の上の分 約 {under:,.0f}㎡ が入る",
               f"つながる（増打ち）: 床板の底が 約 {under:,.0f}㎡ 減り、増打ちの側面が 多くて 約 {sides:,.0f}㎡（外周 × 高さ。"
               f"床板・柱に接する所も含む）増える。コンクリート 約 {volume:,.1f}m³ 増える。区分（床の底と梁の側面）が変わる"]
    strong, weak, check_pages = evidence
    if strong:
        details.append("根拠になる図面の文字（軸組図・断面の頁か、基礎梁と増打ちを結び付ける文）: " + "／".join(strong[:3])
                       + (f" ほか {len(strong) - 3} 件" if len(strong) > 3 else ""))
    else:
        details.append("軸組図・断面の頁に「増打」「ふかし」「立上り」などの文字が無い（注記どおりが推奨）")
    if weak:
        details.append("参考（伏図の決まり文句・下向きや水勾配の増打ち。根拠にしない）: " + "／".join(weak[:2])
                       + (f" ほか {len(weak) - 2} 件" if len(weak) > 2 else ""))
    details.append("「つながる」は、増打ちの幅は基礎梁と同じ・高さは床板の下端まで、の前提で足す（幅が違う・一部の通りだけの時は"
                   "読取確認で直す）")
    plan = []
    for p in sorted(pieces, key=lambda p: (p["beam"].id, p["z1"], p["x0"], p["y0"])):
        beam = p["beam"]
        floor = floor_by_id.get(beam.floor_id) or {}
        plan.append({"key": f"{beam.id}:{p['x0']:.2f}:{p['y0']:.2f}:{p['z1']:.3f}", "part": "upstand", "floor_id": beam.floor_id,
                     "type": "FGB", "name": "増打ち", "of": beam.id,
                     "x0": round(p["x0"], 4), "y0": round(p["y0"], 4), "x1": round(p["x1"], 4), "y1": round(p["y1"], 4),
                     "bottom_m": round(p["z0"] - float(floor.get("elevation") or 0.0), 4),
                     "top_m": round(p["z1"] - float(floor.get("elevation") or 0.0), 4),
                     "because": "基礎梁と床板の間の答え「つながる（増打ち）」"})
    key = f"{KIND}:relation:{level:.3f}"
    return Suspicion(
        key=key, kind=KIND, title=f"基礎梁と床板の間（{floor_name}・{gap_text}・基礎梁 {len({p['beam'].id for p in pieces})} 本）",
        location={"floors": names, "level_m": level},
        evidence=f"{target}: 見張りで作った床板が、下の基礎梁の天端より上に離れている。図面で、間が増打ち（コンクリート）で"
                 "つながるか、離れたまま（基礎梁の上の床板の底も型枠）かを確かめてください。"
                 + (f"確かめる頁: {'・'.join(str(p) for p in check_pages[:6])} 頁（軸組図・断面）。" if check_pages
                    else "確かめる頁: 軸組図か断面の頁（文字の手がかりは無い）。"),
        low_m2=None, high_m2=None, handling="ask",
        # 数えすぎの恐れの側（2026-11-14・決め 2）: 答えるまでは注記どおり（離れたまま）で、基礎梁の上の床板の底 under㎡ を
        # 型枠に数える。「つながる」が正しければ、その底は型枠でなくなり、増打ちの側面（多くて sides㎡・接する所を含む上限）が
        # 増える。なので多く数えている恐れは under − sides 〜 under（下限は 0 で止める）。コンクリートは volume m³ 足りない恐れ
        over_low_m2=max(0.0, under - sides), over_high_m2=under, over_note="基礎梁の上の床板の底",
        concrete_under_m3=volume,
        question=("基礎梁と床板の間をどう扱いますか。「つながる」は基礎梁の天端（注記の値）を変えずに、基礎梁の上に増打ちの部材を"
                  "足します（まとめて取り消せます）。答えるまでは注記どおり（離れたまま）で数えます"),
        options=(Option("fix", f"つながる（基礎梁の上に増打ちを足す・{len(plan)} 本）", resolves=True),
                 Option("as_is", "注記どおり（離れたまま）", resolves=True)),
        recommended="fix" if strong else "as_is", details=tuple(details), convention=RELATION_CONVENTION,
        fix={"count": len(plan), "members": [], "create": plan},
        fingerprint=fingerprint_of([KIND, key, [(p["key"], p["bottom_m"], p["top_m"]) for p in plan]]))
