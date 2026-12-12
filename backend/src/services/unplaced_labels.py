"""図面に符号があるのに部材になっていない符号（読取確認の受け皿・計画の追記 2 の確認 3-6・2026-11-11）。

読取確認は、図面の文字にある符号のうち近くに同じ符号の部材が無いものを「読み落としの候補」として出す
（reading_checks._missing_symbols）。符号表（断面リスト）のある実務の図面では、それだけでは足りなかった:

  - 候補にする符号の形が決め打ち（C・G・B・S・W など）で、実務の図面の符号（PG7・Fb210・b80・CS20）を拾わない
  - 鉄骨の符号（型枠の対象外）も「部材が無い」として出る（上の階の大梁 G1 が 17 か所。2026-11-11 実測）
  - この階に 1 つも無い符号は「別の階の参考」とみなして出さない。床板が丸ごと読めていない階で何も出ない
  - 理由が出ない。対象外にする手段が無く、同じ候補が出続ける

ここでは、符号表のある案件について、頁の文字から符号を拾い直し、部材になっていない理由を付ける。AI は使わない。

    NOT_READ         符号表にある（型枠の対象の）符号なのに、近くに同じ符号の部材が無い
    NOT_IN_SCHEDULE  符号の形をしているが、符号表に無い
    STEEL            符号表で鉄骨の部材（型枠の対象外）。既定で「対象外」として分けて出す（人は部材として足せる）

人が「対象外にする」と決めた符号は、案件の設定 dismissed_labels に理由つきで残し、候補から外す（戻せる）。
印は、図面の頁の上の位置（頁に対する割合）で持つ。部材の座標は取込のたびに動き得るが、頁の上の文字は動かない。

符号表の無い案件（伏図 1 枚を従来の読み方で読む流れ）は、候補の出し方を変えない（理由を付けるだけ）。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping
from uuid import uuid4

from src.services.drawing_text_reading import strip_brackets, symbol_word
from src.services.face_classes import symbol_key
from src.services.member_schedule_service import STEEL_TYPE, normalize_symbol

SETTING_DISMISSED = "dismissed_labels"

REASON_NOT_READ = "NOT_READ"
REASON_NOT_IN_SCHEDULE = "NOT_IN_SCHEDULE"
REASON_STEEL = "STEEL"
REASON_TEXT = {
    REASON_NOT_READ: "近くに同じ符号の部材がありません",
    REASON_NOT_IN_SCHEDULE: "符号表（断面リスト）に無い符号です",
    REASON_STEEL: "符号表では鉄骨の部材です（型枠の対象外）",
}
# 「対象外にする」の理由の候補（画面が最初に入れておく文。人が書き換えられる）
DEFAULT_DISMISS_REASON = {
    REASON_NOT_READ: "この位置には部材を作らない",
    REASON_NOT_IN_SCHEDULE: "部材の符号ではない（注記・凡例）",
    REASON_STEEL: "鉄骨の部材（型枠の対象外）",
}

# 符号だけで 1 語になっている文字の形は、取込と同じ部品（drawing_text_reading.symbol_word）で決める。2026-11-20 まで
# この場所に写しがあり、≪ ≫ 《 》 の括弧を知らなかった（取込が候補にした符号を、受け皿は符号と見なかった）
# 符号表に無い符号として出すのは、部材の符号によくある頭文字の時だけ（鉄筋の D13・厚さの t150 などの注記を出さない）
_KNOWN_PREFIX = re.compile(r"^(?:FCG|FCB|FG|FB|FS|FCS|CS|CG|CB|PG|PB|F|C|G|B|S|W|EW|KW)\d{1,3}[A-Z]{0,2}$", re.IGNORECASE)
TYPE_BY_PREFIX = {"FCG": "FGB", "FCB": "FGB", "FG": "FGB", "FB": "FGB", "FS": "SLB", "FCS": "SLB", "CS": "SLB",
                  "CG": "GIR", "CB": "BEM", "PG": "GIR", "PB": "BEM", "F": "FND", "C": "COL", "G": "GIR",
                  "B": "BEM", "S": "SLB", "W": "WAL", "EW": "WAL", "KW": "WAL"}
_PREFIX = re.compile(r"^([A-Za-z]+)")
# 型枠の対象の種類（符号表の種類のうち、部材として足せるもの）
MEMBER_TYPES = ("COL", "GIR", "BEM", "WAL", "SLB", "FGB", "FND")

NEAR_M = 2.5            # 文字と同じ符号の部材がこの距離にあれば、その部材の符号とみなす（reading_checks と同じ）
# 符号の文字と部材の間の、紙の上での許容（頁の長辺に対する割合。符号の一覧を使う読取の LABEL_NEAR_MEMBER と同じ。
# A1・1/200 の図面で紙の上の約 15mm ＝ 約 3.0m）。読取が「この符号の部材」と認めた距離の符号を、ここで
# 「部材が無い」と出さないため（実務の構造図の基礎伏図で、梁から 2.55m 離れた符号 11 か所が出た。2026-11-11）
NEAR_PAGE = 0.018
# 文字の「すぐそば」（1 本の梁に符号が 2 つ書かれている時の、2 つ目の符号）。紙の上で約 5mm
BESIDE_M = 1.0
BESIDE_PAGE = 0.006
PAGE_MATCH = 0.003      # 対象外の印と文字を同じ位置とみなす幅（頁に対する割合。A1 の長辺で約 2.5mm）
SOURCE_MATCH = 1e-10    # 原図の同じ文字位置（12桁の比率）の計算誤差だけ許す
MAX_DISMISSED = 5000
MAX_REASON = 200


class DismissalError(ValueError):
    """対象外の印の入力の誤り（利用者に見せる文）"""


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return 0.0
    return float(value)


def _rect(member: Mapping[str, Any]) -> tuple[float, float, float, float]:
    x, y = _number(member.get("pos_x")), _number(member.get("pos_y"))
    w, d = _number(member.get("width")), _number(member.get("depth"))
    return x - w / 2, x + w / 2, y - d / 2, y + d / 2


def bare_symbol(text: Any) -> str:
    """図面の文字 → 括弧を外した符号（大文字・小文字は図面どおり）。符号の形でなければ空文字"""
    return symbol_word(text) or ""     # 「B1(-100)」→ B1（描き方の知識 39）


def suggested_type(symbol: str, schedule_types: Iterable[str] | None) -> tuple[str | None, str | None]:
    """足す時の種類の候補と、その出どころ（schedule: 符号表／prefix: 符号の頭文字）。決まらなければ (None, None)"""
    kinds = sorted(kind for kind in (schedule_types or ()) if kind in MEMBER_TYPES)
    if len(kinds) == 1:
        return kinds[0], "schedule"
    prefix = _PREFIX.match(symbol or "")
    if prefix:
        kind = TYPE_BY_PREFIX.get(prefix.group(1).upper())
        if kind and (not kinds or kind in kinds):
            return kind, "prefix"
    return (kinds[0], "schedule") if kinds else (None, None)


def types_for_floor(rows: Iterable[Any], floor_scope: str | None, common_scope: str,
                    *, restrict_to_floor: bool = False) -> dict[str, set[str]]:
    """符号表の行 → {正規化した符号: この階での種類の集合}。

    読取確認（restrict_to_floor）は断面の引き当てと同じ順でその階の行、共通の行を使う。
    種類だけを参考にする従来の呼び出しでは、他階の行も最後に見る。
    同じ符号が、階によって鉄骨だったりコンクリートだったりする図面で、この階の種類で理由を決めるため。
    符号表が階を符号の頭に付けた形（2C1・3C1）で、伏図の文字が C1 の図面は、頭の数字を除いた符号でも引く
    （引き当てと同じ見方。種類を決めるだけなので、頭の数字が違う行が複数あっても、その種類を合わせて使う）。
    """
    by_scope: dict[str, dict[str, set[str]]] = {}
    for row in rows:
        symbol = normalize_symbol(str(getattr(row, "symbol", "") or ""))
        kind = getattr(row, "member_type", None)
        if symbol and isinstance(kind, str) and kind:
            scope = str(getattr(row, "floor_scope", "") or common_scope)
            by_scope.setdefault(scope, {}).setdefault(symbol, set()).add(kind)

    def in_scope(scope: str, symbol: str) -> set[str] | None:
        table = by_scope.get(scope) or {}
        if symbol in table:
            return table[symbol]
        prefixed = [types for name, types in table.items()
                    if name != symbol and re.fullmatch(r"\d+" + re.escape(symbol), name)]
        if restrict_to_floor and len(prefixed) > 1:
            return None   # 断面の引当と同じく複数候補からは選ばない
        return set().union(*prefixed) if prefixed else None

    symbols: set[str] = set()
    for table in by_scope.values():
        for name in table:
            symbols.add(name)
            base = re.sub(r"^\d+", "", name)
            if base and base != name:
                symbols.add(base)
    order = ([floor_scope] if floor_scope and floor_scope != common_scope else []) + [common_scope]
    result: dict[str, set[str]] = {}
    for symbol in symbols:
        types = next((found for found in (in_scope(scope, symbol) for scope in order) if found is not None), None)
        if types is None and restrict_to_floor:
            # 他階の鉄骨を理由にこの階の符号を対象外にしない。文字の候補には残す。
            result[symbol] = set()
            continue
        if types is None:
            elsewhere = [found for found in (in_scope(scope, symbol) for scope in by_scope if scope not in order)
                         if found is not None]
            types = set().union(*elsewhere) if elsewhere else None
        if types:
            result[symbol] = set(types)
    return result


def _selection_label(extracted: Mapping, x: float, y: float, bounds: dict | None) -> tuple[float, float] | None:
    """取込時の切り出し画像の比率を、原図の表示用の比率に戻す。部材枠は既に変換済み。"""
    observation = extracted.get("reading_observation")
    source = observation.get("source") if isinstance(observation, Mapping) else None
    source = source if isinstance(source, Mapping) else {}
    regions = extracted.get("jww_regions", source.get("jww_regions"))
    if not regions:
        return x, y
    if not bounds or source.get("mode") not in ("single", "tiled", "label") or not (0 <= x <= 1 and 0 <= y <= 1):
        return None  # 部分画像の描画条件が分からないときは全図の位置として流用しない
    from src.services.jww_preprocess_service import DEFAULT_JWW_LONG_SIDE, TILED_JWW_LONG_SIDE
    from src.services.jww_regions import enclosing_bounds, render_layout
    from src.services.reading_sources import _page_point

    try:
        view = enclosing_bounds(regions)
        side = TILED_JWW_LONG_SIDE if source["mode"] == "tiled" else DEFAULT_JWW_LONG_SIDE
        width, height, pad, scale = render_layout(view, side)
        return _page_point(bounds)(view["min_x"] + (x * width - pad) / scale,
                                   view["max_y"] - (y * height - pad) / scale)
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return None


def label_position(member: Mapping[str, Any]) -> tuple[float, float] | None:
    """その部材を作った符号の文字の記録位置。部分図では切り出し画像上の比率が残る。

    取込の検査の後は、原読取の根拠（raw_input_evidence）の中に入っている。無い部材（柱・符号の無い区画の床板・
    従来の読み方の部材・手で足した部材）は None。
    """
    return _label_record(member)[0]


def _label_record(member: Mapping[str, Any]) -> tuple[tuple[float, float] | None, bool]:
    """採用した位置と、それが原読取の控えにあるかを一緒に返す。"""
    extracted = member.get("ai_extracted")
    evidence = extracted.get("input_evidence") if isinstance(extracted, Mapping) else None
    if not isinstance(evidence, Mapping):
        return None, False
    for holder in (evidence, evidence.get("raw_input_evidence")):
        label = holder.get("label") if isinstance(holder, Mapping) else None
        if isinstance(label, Mapping):
            x, y = label.get("x"), label.get("y")
            if (isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool)
                    and not isinstance(y, bool) and math.isfinite(x) and math.isfinite(y)):
                return (float(x), float(y)), holder is not evidence
    return None, False


def schedule_labels(
    members: list[Mapping[str, Any]], words: list[Mapping[str, Any]], overlay: Mapping[str, Any] | None,
    schedule_types: Mapping[str, set[str]], grid_names: Iterable[str] = (),
    page_members: Iterable[Mapping[str, Any]] = (), *, partial: bool = False, jww_bounds: dict | None = None,
) -> list[dict[str, Any]]:
    """符号表のある案件の、部材になっていない符号（理由つき）。

    members: この階の部材（外した部材を除く）。words: 頁の文字。overlay: 部材の座標 → 頁の位置の対応。
    schedule_types: {正規化した符号: 種類の集合}。grid_names: 通り芯の名前（符号の形をしているので候補から外す）。
    page_members: この頁から読んで、ほかの階に置かれている部材（伏図の柱・壁を 1 つ下の階へ移した案件）。

    文字が「部材になっている」と決める順（2026-11-11 レビュー）:
      1. その文字から作った部材がある（部材の根拠に残っている符号の文字の位置と一致）
      2. 同じ符号の部材が、文字のすぐそば（紙の上で約 5mm）にある（1 本の梁に符号が 2 つ書かれている・
         床板の区画の中に同じ符号がもう 1 つある）
      3. 根拠に文字の位置を持たない同じ符号の部材（柱・符号の無い区画から作った床板・従来の読み方の部材・
         手で足した部材）が、紙の上で約 15mm 以内にある
    距離だけで決めると、同じ符号の小梁が 2.4m 間隔で並ぶ所で、真ん中の 1 本の読み落としが両隣に隠れた。
    """
    if not overlay or not members or not schedule_types:
        return []
    try:
        x_scale, y_scale = float(overlay["x_scale"]), float(overlay["y_scale"])
        x_offset, y_offset = float(overlay["x_offset"]), float(overlay["y_offset"])
    except (KeyError, TypeError, ValueError):
        return []
    if not x_scale or not y_scale:
        return []
    # 頁の長辺の方向は、1m あたりの頁の割合が小さい方（同じ 1m が、長い辺では小さい割合になる）
    scale = min(abs(x_scale), abs(y_scale))
    # 全体図に小さく含まれる部分図では、全体の1.8%が建物全体より広くなることがある。
    near = NEAR_M if partial else max(NEAR_M, NEAR_PAGE / scale)
    beside = BESIDE_M if partial else max(BESIDE_M, BESIDE_PAGE / scale)
    rects = [_rect(member) for member in members]
    min_x = min(r[0] for r in rects) - near
    max_x = max(r[1] for r in rects) + near
    min_y = min(r[2] for r in rects) - near
    max_y = max(r[3] for r in rects) + near
    everyone = [*members, *page_members]
    by_name = {}
    label_tolerance = SOURCE_MATCH if partial else PAGE_MATCH
    for member in everyone:
        position, raw = _label_record(member)
        from_label = position is not None
        if partial and raw and position:
            # 取込後も raw_input_evidence は元のまま。読み取った位置を全図に戻せないときも、
            # 別の文字を広い範囲の近接判定で隠さないよう、文字位置ありの部材として扱う。
            position = _selection_label(member["ai_extracted"], *position, jww_bounds)
        by_name.setdefault(normalize_symbol(str(member.get("name") or "")), []).append(
            (member, _rect(member), from_label, position))
    grids = {normalize_symbol(str(name)) for name in grid_names if name}

    candidates = []
    for word in words or []:
        box = word.get("bbox_2d")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        symbol = bare_symbol(word.get("text"))
        if not symbol:
            # 符号表にある符号は、符号の形でなくても候補にする（「TC」「階段A」など）。1 文字の符号は候補にしない
            # （鉄骨の表の「A」「C」「G」が、通り芯や断面の記号の 1 文字に当たって、1 つの階で 60 か所を超えた。
            # 2026-11-11 実測）
            symbol = strip_brackets(word.get("text"))
            if len(symbol) < 2 or normalize_symbol(symbol) not in schedule_types:
                continue
        key = normalize_symbol(symbol)
        types = schedule_types.get(key)
        if types is None and (key in grids or not _KNOWN_PREFIX.match(symbol)):
            continue  # 通り芯の記号・注記（D13・t150）
        try:
            page_x, page_y = (float(box[0]) + float(box[2])) / 2, (float(box[1]) + float(box[3])) / 2
        except (TypeError, ValueError):
            continue
        x, y = (page_x - x_offset) / x_scale, (page_y - y_offset) / y_scale
        if not (min_x <= x <= max_x and min_y <= y <= max_y):
            continue  # 断面図・凡例・表の文字
        candidates.append((symbol, key, types, box, page_x, page_y, x, y))
    # 大文字と小文字で別の符号（大梁 B1 と小梁 b1 など）が、この頁の文字に両方ある符号。その符号だけ、
    # 部材の符号と図面どおりの大文字・小文字で比べる（従来の読み方が符号を大文字で返す図面で、誤って
    # 「部材が無い」と出さないため、全部は区別しない）
    written: dict[str, set[str]] = {}
    for symbol, key, *_ in candidates:
        written.setdefault(key, set()).add(symbol_key(symbol))

    found: list[dict[str, Any]] = []
    for symbol, key, types, box, page_x, page_y, x, y in candidates:
        same = by_name.get(key, [])
        if len(written[key]) > 1:
            same = [entry for entry in same if symbol_key(entry[0].get("name")) == symbol_key(symbol)]
        placed = False
        for _, (x0, x1, y0, y1), from_label, position in same:
            if (position and abs(position[0] - page_x) <= label_tolerance
                    and abs(position[1] - page_y) <= label_tolerance):
                placed = True
                break
            distance = math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1))
            if distance <= beside or (not from_label and distance <= near):
                placed = True
                break
        if placed:
            continue
        if not types:
            reason = REASON_NOT_IN_SCHEDULE
        elif types <= {STEEL_TYPE}:
            reason = REASON_STEEL
        else:
            reason = REASON_NOT_READ
        kind, source = suggested_type(symbol, types)
        sample = same[0][0] if same else None
        found.append({
            "symbol": symbol, "type": (sample.get("type") if sample else None) or kind or "BEM",
            "type_source": "sample" if sample else source,
            "x": round(x, 3), "y": round(y, 3), "bbox_2d": list(box),
            "page_x": round(page_x, 5), "page_y": round(page_y, 5),
            "sample_member_id": str(sample["id"]) if sample else None,
            "reason": reason, "reason_text": (
                "この階または共通の断面を特定できません" if types == set() else REASON_TEXT[reason]),
            "schedule_types": sorted(types) if types else [],
        })
    found.sort(key=lambda item: (item["reason"], normalize_symbol(item["symbol"]), item["symbol"],
                                 item["page_y"], item["page_x"]))
    return found


def with_reason(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """符号表の無い案件の候補（reading_checks の結果）に、同じ形の項目を足す（候補の出し方は変えない）"""
    out = []
    for item in items:
        box = item.get("bbox_2d") or [0, 0, 0, 0]
        try:
            page_x, page_y = (float(box[0]) + float(box[2])) / 2, (float(box[1]) + float(box[3])) / 2
        except (TypeError, ValueError, IndexError):
            page_x = page_y = 0.0
        out.append({**item, "type_source": "sample" if item.get("sample_member_id") else "prefix",
                    "page_x": round(page_x, 5), "page_y": round(page_y, 5),
                    "reason": REASON_NOT_READ, "reason_text": REASON_TEXT[REASON_NOT_READ], "schedule_types": []})
    return out


# ------------------------------------------------------------------ 対象外の印（案件の設定 dismissed_labels）
def saved_dismissed(settings: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """保存済みの印（形の合わないものは読まない）"""
    raw = (settings or {}).get(SETTING_DISMISSED)
    if not isinstance(raw, list):
        return []
    out = []
    for entry in raw:
        if (isinstance(entry, dict) and isinstance(entry.get("id"), str) and isinstance(entry.get("floor_id"), str)
                and isinstance(entry.get("symbol"), str) and entry.get("scope") in ("label", "symbol")):
            out.append(entry)
    return out


def _at(px, py, item: Mapping[str, Any], tolerance: float) -> bool:
    if isinstance(px, bool) or isinstance(py, bool) or not isinstance(px, (int, float)) or not isinstance(py, (int, float)):
        return False
    return abs(float(px) - item["page_x"]) <= tolerance and abs(float(py) - item["page_y"]) <= tolerance


def _matches(entry: Mapping[str, Any], item: Mapping[str, Any], floor_id: str, drawing_id: str | None,
             page: int | None) -> bool:
    # 符号は図面どおりの大文字・小文字で比べる（印の符号も候補の符号も、頁の文字から取ったもの。B1 と b1 は別）
    if entry.get("floor_id") != floor_id or symbol_key(entry.get("symbol")) != symbol_key(item["symbol"]):
        return False
    # 別の図面・別の頁から読み直した階には、前の図面の印を当てない（位置の意味が変わる）
    if entry.get("drawing_id") != drawing_id or entry.get("page") != page:
        return False
    # 同じ原本の文字座標まで保存した新しい印では、近接した別の文字を巻き込まない。
    tolerance = SOURCE_MATCH if entry.get("source_id") else PAGE_MATCH
    if entry.get("scope") == "label":
        if entry.get("kind") and entry["kind"] != item["reason"]:
            return False
        return _at(entry.get("page_x"), entry.get("page_y"), item, tolerance)
    # 同じ符号をまとめて対象外にした印。理由の種類が変わった符号（符号表を直して鉄骨でなくなった、など）には当てない。
    # 旧形式で符号ごとに対象外にした鉄骨以外は、印を付けたときの位置にだけ当てる。
    if entry.get("kind") != item["reason"]:
        return False
    if entry.get("kind") == REASON_STEEL and not entry.get("source_id"):
        return True
    positions = entry.get("positions")
    return isinstance(positions, list) and any(
        isinstance(position, (list, tuple)) and len(position) == 2 and _at(position[0], position[1], item, tolerance)
        for position in positions)


def split_dismissed(
    items: list[dict[str, Any]], dismissed: list[Mapping[str, Any]], floor_id: str, drawing_id: str | None,
    page: int | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """候補を、まだ決めていないものと、対象外にしたもの（印の ID・理由つき）に分ける"""
    entries = [entry for entry in dismissed if entry.get("floor_id") == floor_id]
    open_items, closed = [], []
    for item in items:
        hit = next((entry for entry in entries if _matches(entry, item, floor_id, drawing_id, page)), None)
        if hit is None:
            open_items.append(item)
        else:
            closed.append({**item, "dismissed_id": hit["id"], "dismissed_scope": hit["scope"],
                           "dismissed_reason": hit.get("reason") or "", "dismissed_at": hit.get("at")})
    return open_items, closed


def candidates_digest(items: list[dict]) -> str:
    """表示後に未判断の位置が入れ替わった場合、本数が同じでもまとめて対象外にしない。"""
    # 画面の並びは除く。位置を決める対応付けや、追加前に照合する部材が変わっても読み直す。
    labels = sorted(items, key=lambda i: (i["symbol"], i["page_x"], i["page_y"], i["reason"]))
    return hashlib.sha256(json.dumps(labels, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def new_dismissal(
    *, floor_id: str, drawing_id: str | None, page: int | None, symbol: str, all_same_symbol: bool,
    page_x: float | None, page_y: float | None, reason: str, user_id: str,
    candidates: list[Mapping[str, Any]], source_id: str | None = None,
) -> dict[str, Any]:
    """対象外の印を 1 つ作る。今の候補にある符号だけを受ける（無い符号・無い位置の印は作らない）"""
    text = unicodedata.normalize("NFKC", str(reason or "")).strip()
    if not text:
        raise DismissalError("対象外にする理由を入れてください")
    if len(text) > MAX_REASON:
        raise DismissalError(f"理由は {MAX_REASON} 文字までです")
    key = symbol_key(symbol)
    same = [item for item in candidates if symbol_key(item["symbol"]) == key]
    if not key or not same:
        raise DismissalError("この符号は、部材になっていない符号の一覧にありません（画面を読み直してください）")
    entry: dict[str, Any] = {
        "id": uuid4().hex, "floor_id": floor_id, "drawing_id": drawing_id, "page": page,
        "symbol": same[0]["symbol"], "scope": "symbol" if all_same_symbol else "label",
        "reason": text, "by": user_id, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if source_id:
        entry["source_id"] = source_id
    if all_same_symbol:
        # まとめての印は、今の候補の位置と、理由の種類を残す（_matches）
        entry["kind"] = same[0]["reason"]
        entry["positions"] = [[item["page_x"], item["page_y"]] for item in same if item["reason"] == same[0]["reason"]]
    else:
        if (isinstance(page_x, bool) or isinstance(page_y, bool) or not isinstance(page_x, (int, float))
                or not isinstance(page_y, (int, float)) or not math.isfinite(page_x) or not math.isfinite(page_y)):
            raise DismissalError("符号の位置が指定されていません")
        tolerance = SOURCE_MATCH if source_id else PAGE_MATCH
        hits = [item for item in same if _at(page_x, page_y, item, tolerance)]
        if len(hits) != 1:
            raise DismissalError("この位置の符号は、部材になっていない符号の一覧にありません（画面を読み直してください）")
        hit = hits[0]
        entry["page_x"], entry["page_y"] = hit["page_x"], hit["page_y"]
        entry["kind"] = hit["reason"]
    return entry


def summary(open_items: list[Mapping[str, Any]], closed: list[Mapping[str, Any]], checked: bool = True) -> dict[str, Any]:
    """理由ごとの件数（決めていないもの）と、対象外にした件数。

    checked: 調べられたか（図面の頁の文字があり、図面と部材の対応付けが作れた時だけ真）。偽の時の 0 件は
    「部材になっていない符号が無い」ではなく「調べられなかった」（画面は 0 件と見せない）。
    """
    counts = {REASON_NOT_READ: 0, REASON_NOT_IN_SCHEDULE: 0, REASON_STEEL: 0}
    for item in open_items:
        counts[item["reason"]] = counts.get(item["reason"], 0) + 1
    return {"by_reason": counts,
            # 人が決める必要があるのは、鉄骨（既定で対象外）を除いたもの
            "needs_decision": counts[REASON_NOT_READ] + counts[REASON_NOT_IN_SCHEDULE],
            "dismissed": len(closed),
            "checked": bool(checked)}


def annotate_other_sources(candidates: list[dict], other_members: list[dict]) -> list[dict]:
    """他図の同符号を根拠に候補を消さない。追加前に近傍の既存部材を人が照合できるようにする。"""
    by_name = {}
    for member in other_members:
        by_name.setdefault(symbol_key(member.get("name")), []).append(member)
    result = []
    seen = set()
    for item in candidates:
        key = symbol_key(item["symbol"])
        # 重ね書きの同一文字から二重に部材を追加させない。
        identity = (key, item["x"], item["y"])
        if identity in seen:
            continue
        seen.add(identity)
        others = []
        for member in by_name.get(key, []):
            x0, x1, y0, y1 = _rect(member)
            x, y = item["x"], item["y"]
            if math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1)) <= NEAR_M:
                others.append(str(member["id"]))
        # 全体画像上でごく小さい部分図でも、複数の位置を同じ座標に丸めない。
        left, top, right, bottom = item["bbox_2d"]
        result.append({**item, "other_source_member_ids": sorted(others),
                       "page_x": round((left + right) / 2, 12), "page_y": round((top + bottom) / 2, 12)})
    return result
