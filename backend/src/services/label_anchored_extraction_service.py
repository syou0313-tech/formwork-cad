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
import io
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
from src.services.drawing_text_reading import (
    beam_top_for, beam_top_is_special, bracket_glyph_words, column_mark, label_brackets,
    WORD_PUNCT, odd_symbol_form, split_top_value, strip_brackets, symbol_word,
)
from src.services.beam_end_trim import extend_short_ends, trim_dangling_ends
from src.services.pedestal_fills import pedestal_column
from src.services.member_schedule_service import STEEL_TYPE, is_small_beam_symbol, normalize_symbol
from src.services.slab_bays import Bay, Segment, find_bays_and_open_regions

logger = logging.getLogger(__name__)

# 符号だけで 1 語になっている文字（B1・b70B・【b70】・<b80>・PG1A・FS65A）。文の中の符号は 1 語にならないので入らない。
# 形は drawing_text_reading.symbol_word の 1 か所で決める（見張りの数え・受け皿と同じ部品。2026-11-20）
MAX_ODD_TEXTS = 50
# AI が挙げた「符号の書かれていない壁」を部材にする上限（費用ではなく暴走の歯止め）。超えた数は walls_answer_cut に残す
MAX_UNLABELLED_WALLS = 200
# 読取の記録に残す名前・位置の一覧の上限（件数は別に、切る前の数で残す・C0 (3)）
MAX_LISTED = 50
# 括弧が符号と別の語に分かれて入る図面がある（縦書きの符号の上下の「【」「】」、縦に並んだ符号の間の「><」）。
# 括弧の拾い方は見張りと同じ部品（drawing_text_reading.label_brackets）を使い、符号の文字に括弧をつなぐ
# （2026-11-13: 岐阜の基礎伏図の 57 か所・2 階伏図の【 】32 か所などで括弧が落ち、括弧つきの梁にも既定の天端が入った）
# 寸法の文字（8,400・100,800・6000）。通り芯の間隔に使う
DIMENSION_PATTERN = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d{3,6})$")

# 通り芯の記号の形（X1・XA13・Y2・XA3a・A1）。頭の文字 0〜3、数字 1〜3 桁、末尾の文字 0〜1
_GRID_LABEL_TEXT = re.compile(r"^[A-Za-z]{0,3}\d{1,3}[A-Za-z]?$")
_LINE_KINDS = {"GIR", "BEM", "CAN", "WAL", "FGB"}
# AI の答えの種類 → 製品の種類（符号表に無い符号にだけ使う）。片持ち梁は梁として数える
_AI_KIND_TO_TYPE = {"GIR": "GIR", "BEM": "BEM", "CAN": "BEM", "FGB": "FGB", "SLB": "SLB", "WAL": "WAL",
                    "COL": "COL", "FND": "FND"}
_TYPES_FROM_SCHEDULE = ("GIR", "BEM", "FGB", "SLB", "WAL", "COL", "FND")
# 符号が分からない柱の名前。符号表のどの符号とも重ならない文字にする
# （仮に "C" としていた時、鉄骨の部材の表にあった符号「C」に引き当たり、柱が全部「鉄骨」として落ちた。2026-11-11 実測）
UNNAMED_COLUMN = "符号未入力"
UNNAMED_SLAB = "符号未入力"
UNNAMED_WALL = "符号未入力"
# 図面に高さが書かれていない部材の、高さの基準の既定（種類 → 基準, 説明）。
# 既存の案件の部材と同じ扱い（柱・壁は床から立ち上がる）。図面の記載ではないので、既定値であることを部材に残す
_DEFAULT_LEVEL = {
    "COL": ("bottom", "柱は、階の床から立ち上がる"),
    "WAL": ("bottom", "壁は、階の床から立ち上がる"),
    "SLB": ("top", "床板の天端は、階の床の高さ"),
    "GIR": ("top", "梁の天端は、階の床の高さ"),
    "BEM": ("top", "梁の天端は、階の床の高さ"),
    "FGB": ("top", "梁の天端は、階の床の高さ"),
}


def apply_default_level(member: dict[str, Any]) -> bool:
    """高さの基準が決まっていない部材に、既定を入れる。入れたら True。

    未解決のまま（中心が床の高さ）にすると、柱・壁が床を半分突き抜けた形で積算に進み、梁が壁の中に丸ごと入って
    立体計算が止まる（2026-11-11 実測）。既定値は図面の記載ではないので、印（level.assumed）を残す（人が直せる）。
    """
    evidence = member["input_evidence"]
    rule = _DEFAULT_LEVEL.get(member.get("type"))
    if rule is None or evidence.get("level"):
        return False
    reference, text = rule
    evidence["level"] = {"reference": reference, "value_m": 0.0, "datum": "floor", "source_text": f"既定: {text}"}
    # 読取確認が「高さの基準は既定値です」と表示するための印（reading_checks.LEVEL_ASSUMED）
    evidence["unresolved_fields"].append("level.assumed")
    return True


# 区画の中にこの文字があれば、床板の無い区画（階段・吹抜け・昇降路・配管の縦穴）とみなす
_VOID_TEXT = re.compile(r"階段|吹抜|吹き抜け|^EV\d*$|エレベーター|^(?:PS|DS|EPS)\d*$|^OPEN$")
# 符号の文字と、AI が答えた部材の位置のずれの許容（頁の長辺に対する割合）。梁・壁は線からの距離、床板は範囲の外側の余白
# （A1・1/200 の図面で、紙の上で約 15mm）。これを超える答えは別の部材を指している疑いがあるので部材にしない
LABEL_NEAR_MEMBER = 0.018
# 梁の符号の文字から芯の通り芯までの距離の上限（頁の長辺に対する割合。A1・1/200 で紙の上で約 8mm、実寸 約 1.7m）。
# 両端が通りに付いた大梁・基礎梁の線が吸着の幅で通り芯に付かなかった時、文字がこの幅の中で一番近い通り芯（線にも一番近い物）を
# 芯にする（描き方の知識 34・計画 §17）。岐阜の 178 本は文字が通り芯から 1.5m 以内、基礎小梁 13/14 本は 3m 以上（区画の真ん中）
LABEL_GRID_REACH = 0.010
# 符号の文字から芯の通りを決める梁の種類（大梁・基礎梁。小梁は通り芯の間を走るのが普通）
LABEL_SNAP_TYPES = ("GIR", "FGB")
# 大梁・基礎梁の両端を符号の文字から決める時の、文字から載る通り芯までの距離の上限（実寸 m。ER-DRW-36・決定 28）。
# これより離れた符号は、どの通りの梁かを決めずに今の AI の読みと確かめへ回す
LABEL_END_REACH_M = 2.5


def _provisional_default_slab(candidates: list[dict[str, str]] | None,
                              labelled: dict[int, list[tuple[Any, Any]]]) -> tuple[dict[str, str] | None, dict[str, Any] | None]:
    """既定の床板の注記が頁に 2 通りある時（別の小さな図の注記・ER-DRW-04）に、この伏図の既定として仮に採る 1 つ（決定 22）。

    この伏図の区画の中に書かれた床板の符号と同じ系統（同じ符号か、後ろに英字だけが付いた符号。FS65 と FS65A）の
    注記が 1 つだけの時、それを仮に採る。区画の外（別の小さな図）の符号は見ない。合う注記が 0 か 2 つ以上なら採らない
    （今までどおり符号の無い床板にして人が決める）。戻り値は (採った既定, 部材と取込の記録に残す仮の印)。
    """
    if not candidates or len(candidates) < 2:
        return None, None
    symbols = {str(label.symbol).upper() for found in labelled.values() for label, _ in found if label.symbol}

    def same_family(symbol: str) -> bool:
        head = symbol.upper()
        return any(text == head or (text.startswith(head) and text[len(head):].isalpha()) for text in symbols)

    matched = [item for item in candidates if same_family(item["symbol"])]
    if len(matched) != 1:
        return None, None
    chosen = matched[0]
    return chosen, {
        "provisional": True, "symbol": chosen["symbol"], "source_text": chosen["source_text"],
        "candidates": [item["symbol"] for item in candidates],
        "reason": "注記が 2 通りあり、区画の中の床板の符号と同じ系統の注記を仮に採った（確かめ待ち）"}


# 区画が通り芯の外にあるとみなす、外側の通り芯からの入り込みの許容（m）
FIGURE_GRID_TOLERANCE_M = 0.05
# 通り芯の外の区画どうしを 1 つの図のまとまりとみなす、すき間の上限（m。梁 1 本の幅より小さい）
FIGURE_BAY_GAP_M = 0.05


def _figure_slab_regions(figure_notes: list[dict[str, Any]] | None, bays: list[Bay],
                         title_at: Any, grid_extent: tuple[float, float, float, float] | None) -> tuple[dict[int, dict[str, Any]], list[dict[str, Any]]]:
    """1 枚の伏図に載る小さな図の特記（描き方の知識 59・ER-DRW-40）を当てる区画。

    小さな図は本体の通り芯の外に描かれ、題はその図のそばに置かれる。題に一番近い区画が通り芯の外にあれば、その区画と、
    通り芯の外で接して続く区画をその図の区画にする。一番近い区画が通り芯の中なら、どの区画の図か決めない（当てない）。
    戻り値は (区画の番号 → 当てる特記, 当てられなかった特記の一覧)。title_at は題の枠（頁の割合）→ 実寸の点。
    """
    if not figure_notes or not bays or grid_extent is None:
        return {}, list(figure_notes or [])
    x_min, x_max, y_min, y_max = grid_extent
    tol = FIGURE_GRID_TOLERANCE_M

    def outside(bay: Bay) -> bool:
        return bay.x0 >= x_max - tol or bay.x1 <= x_min + tol or bay.y0 >= y_max - tol or bay.y1 <= y_min + tol

    def distance(bay: Bay, x: float, y: float) -> float:
        dx = max(bay.x0 - x, 0.0, x - bay.x1)
        dy = max(bay.y0 - y, 0.0, y - bay.y1)
        return (dx * dx + dy * dy) ** 0.5

    def touching(a: Bay, b: Bay) -> bool:
        return (a.x0 - FIGURE_BAY_GAP_M <= b.x1 and b.x0 - FIGURE_BAY_GAP_M <= a.x1
                and a.y0 - FIGURE_BAY_GAP_M <= b.y1 and b.y0 - FIGURE_BAY_GAP_M <= a.y1)

    # 区画の番号ごとの長方形（L 字の区画は同じ番号で複数）。区画の一部でも通り芯の中なら本体の区画
    by_region: dict[int, list[Bay]] = {}
    for bay in bays:
        by_region.setdefault(bay.region, []).append(bay)
    outer = {region for region, parts in by_region.items() if all(outside(bay) for bay in parts)}
    assigned: dict[int, dict[str, Any]] = {}
    unplaced: list[dict[str, Any]] = []
    for note in figure_notes:
        point = title_at(note.get("title_box"))
        if point is None:
            unplaced.append(note)
            continue
        nearest = min(bays, key=lambda bay: distance(bay, *point))
        if nearest.region not in outer:
            unplaced.append(note)
            continue
        group, queue = {nearest.region}, [nearest.region]
        while queue:
            current = queue.pop()
            for region in outer - group:
                if any(touching(a, b) for a in by_region[current] for b in by_region[region]):
                    group.add(region)
                    queue.append(region)
        for region in group:
            assigned.setdefault(region, note)     # 2 つの図が同じ区画を取り合う時は、先に書かれた図
    return assigned, unplaced


@dataclass(frozen=True)
class PlanLabel:
    """図面に書かれた部材の符号 1 つ（PDF の文字から）"""
    index: int                 # AI へ渡す番号
    text: str                  # 図面の文字そのまま（括弧つき）
    symbol: str                # 括弧を外した符号（図面どおりの大文字・小文字）
    x: float                   # 文字の中心（頁の幅に対する割合）
    y: float                   # 文字の中心（頁の高さに対する割合）
    vertical: bool             # 縦書き（90 度回した文字）
    schedule_type: str | None  # 符号表での種類。符号表に無い・種類が 1 つに決まらない時は None
    in_schedule: bool = False  # 符号表にある符号か（種類が 1 つに決まらない符号も True）


@dataclass(frozen=True)
class GridLine:
    label: str
    pixel: float     # 画像上の位置（X の線なら x、Y の線なら y。画素）
    position: float  # 実寸の位置（m。X は左端が 0、Y は下端が 0）
    measured: bool   # 図面の寸法の文字から決まったか（False は縮尺からの計算）


def symbol_fates(not_member: list[PlanLabel], unplaced: list[PlanLabel],
                 grid_named: list[PlanLabel], out_of_zone: list[PlanLabel] | None = None) -> dict[str, dict[str, int]]:
    """部材にならなかった符号の語の、行き先ごと・符号（括弧と天端の数を外した形）ごとの本数。
    out_of_zone は、人が選んだ拾う工区の外として AI に聞かなかった語（板 T-K0 の (4)・その時だけ鍵を書く）"""
    out: dict[str, dict[str, int]] = {}
    groups = [("not_member", not_member), ("unplaced", unplaced), ("grid_named", grid_named)]
    if out_of_zone:
        groups.append(("out_of_zone", out_of_zone))
    for fate, items in groups:
        counts: dict[str, int] = {}
        for label in items:
            counts[label.symbol] = counts.get(label.symbol, 0) + 1
        out[fate] = dict(sorted(counts.items()))
    return out


# 符号の頭の文字で種類を直してよい仲間。AI の答えた形（線か点か面か）が同じ仲間の中でだけ直す（ER-DRW-48）
_PREFIX_FAMILIES = ({"GIR", "BEM", "FGB"}, {"COL", "FND"})


def type_by_symbol_prefix(symbol: str, ai_type: str | None) -> str | None:
    """符号表に無い符号の種類: AI の答えた種類を、符号の頭の文字の決まり（FG・FB→基礎梁、G→大梁、B→小梁、F→基礎、
    C→柱。`unplaced_labels.TYPE_BY_PREFIX`＝受け皿が種類を勧める時と同じ表）に合わせる（ER-DRW-48）。

    直すのは、AI の種類と頭の文字の種類が同じ仲間（梁の仲間・柱と基礎の仲間）の時だけ。仲間が違う（AI が床板と
    答えた FG など）・頭の文字が表に無い（FP など）時は AI の種類のまま（答えた位置の形を種類に合わせて使うため）。
    2026-11-30 第 222 回: 断面リストの無い基礎伏図で AI が FG を大梁と答え、基礎梁 24 本が地上部に数えられた。
    """
    if ai_type is None:
        return None
    from src.services.unplaced_labels import _PREFIX, TYPE_BY_PREFIX
    head = _PREFIX.match(normalize_symbol(strip_brackets(symbol or "")))
    by_prefix = TYPE_BY_PREFIX.get(head.group(1).upper()) if head else None
    if by_prefix and by_prefix != ai_type and any(ai_type in family and by_prefix in family
                                                   for family in _PREFIX_FAMILIES):
        return by_prefix
    return ai_type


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

        候補にするもの: 符号表にある符号、または符号の形をした 1 語。符号の後ろに丸括弧の数の付いた語（「B1(-100)」・
        梁の天端。描き方の知識 39）は、数を外した符号で判断し、文字には数を残す（beam_top_for が天端に使う）。
        候補にしないもの: 符号表で鉄骨の部材になっている符号（型枠の対象外。件数と符号を返す）。符号の表の符号を含むのに
        符号の形に合わない語（「2G1」「G1'」「B1A2」「W15〜W20」「G1・G2」）は、理由ごとの件数と語を odd_symbols に返す。
        """
        found: list[tuple[float, float, str, str, bool, str | None]] = []
        steel: list[str] = []
        odd_words: list[tuple[str, str]] = []
        no_box: list[str] = []
        glyphs = bracket_glyph_words(words)
        for word in words or []:
            text = unicodedata.normalize("NFKC", str(word.get("text") or "")).strip()
            box = word.get("bbox_2d")
            if not text:
                continue
            if not isinstance(box, (list, tuple)) or len(box) != 4:
                # 位置の枠の無い語は候補にできない（AI へ位置を渡せない）。符号の形の語・符号の表の符号は件数と語を残す（C0 (3)）
                bare_text = split_top_value(text.rstrip(WORD_PUNCT))[0]
                if symbol_word(bare_text) or schedule_types.get(normalize_symbol(strip_brackets(bare_text))):
                    no_box.append(text)
                continue
            text, value = split_top_value(text.rstrip(WORD_PUNCT))
            suffix = "" if value is None else f"({value})"
            symbol = symbol_word(text)
            kind = label_brackets(text, box, glyphs) if symbol else None
            if kind is not None:
                # 括弧が別の語に分かれていても、符号の文字に括弧をつなぐ（天端の注記の決まりを括弧で引く。beam_top_for）
                text = f"{kind[0]}{symbol}{kind[1]}"
            bare = symbol or strip_brackets(text)
            types = schedule_types.get(normalize_symbol(bare))
            if types is None and not symbol:
                odd = odd_symbol_form(text)
                if odd and any((schedule_types.get(normalize_symbol(s)) or set()) - {STEEL_TYPE} for s in odd[1]):
                    odd_words.append((odd[0], text))     # 符号の表の符号を含むのに形に合わない語。捨てずに記録する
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
            found.append(((y0 + y1) / 2, (x0 + x1) / 2, text + suffix, bare, vertical, schedule_type, bool(types)))
        found.sort(key=lambda item: (round(item[0], 3), item[1]))
        labels = [PlanLabel(index=i, text=text, symbol=bare, x=round(x, 5), y=round(y, 5),
                            vertical=vertical, schedule_type=schedule_type, in_schedule=in_schedule)
                  for i, (y, x, text, bare, vertical, schedule_type, in_schedule) in enumerate(found)]
        stats = {"labels": len(labels), "in_schedule": sum(1 for label in labels if label.in_schedule),
                 "steel_skipped": len(steel), "steel_symbols": sorted(set(steel))}
        top_values = sum(1 for label in labels if split_top_value(label.text)[1] is not None)
        if top_values:
            stats["top_values"] = top_values     # 符号の後ろに天端の数の付いた候補（描き方の知識 39）
        if odd_words:
            # 符号の形に合わず候補にしなかった語（理由ごとの件数・語の一覧）。件数は切り詰める前の数
            by_reason: dict[str, int] = {}
            for reason, _ in odd_words:
                by_reason[reason] = by_reason.get(reason, 0) + 1
            stats["odd_symbols"] = {"count": len(odd_words), "by_reason": by_reason,
                                    "texts": sorted({text for _, text in odd_words})[:MAX_ODD_TEXTS]}
        if no_box:
            # 位置の枠が無く候補にしなかった符号の語（件数は切り詰める前の数）
            stats["no_box_words"] = {"count": len(no_box), "texts": sorted(set(no_box))[:MAX_ODD_TEXTS]}
        return labels, stats

    @staticmethod
    def applicable(labels: list[PlanLabel], fallback: bool = False) -> bool:
        """この読み方を選ぶか。

        選ぶのは、符号表（断面リスト）にある符号が頁に多い時。断面は符号表から入れるので、符号表が無い案件
        （伏図 1 枚だけを読む・断面が伏図に書かれている小さな図面）は従来の読取のままにする
        （実測 2026-11-11: 66 部材の基礎伏図は、符号の形の文字が 124 個あるが、従来の読取で読めていた）。
        fallback: 従来の読取が出力の上限で切れた頁を読み直す時。符号表に無い符号も数える（断面は未入力で入る）。
        """
        if not settings.LABEL_READING_ENABLED:
            return False
        counted = len(labels) if fallback else sum(1 for label in labels if label.in_schedule)
        return counted >= int(settings.LABEL_READING_MIN_LABELS)

    # ------------------------------------------------------------------ 3. 通り芯の位置（寸法の文字から）
    @staticmethod
    def _refine_line_pixels(
        raw_lines: list[dict[str, Any]], words: list[dict[str, Any]], axis: str, size: tuple[int, int],
        hint_key: str | None = None,
    ) -> list[tuple[str, float]]:
        """AI が答えた通り芯の記号を手がかりに、線の位置を図面の文字（通り芯の記号の文字。正確）から決める。

        通り芯の記号は、図の端に 1 列に並んで書かれている。AI が答えた記号の文字が最も多く並ぶ列（X の線なら
        同じ高さ、Y の線なら同じ横位置）を探し、その列の文字の位置を線の位置にする。AI が答えた位置の数値には頼らない
        （実測 2026-11-11: 同じ頁でも実行ごとに数値が揺れ、1 本が文字から離れると通り芯の間隔が 1.5m 違った）。
        - その列にあるのに AI が答えなかった記号（途中の通り芯 XA3a など）は足す。足すのは、AI が答えた記号と
          同じ頭の文字を持つ記号だけ（同じ列に書かれた部材の符号や寸法を通り芯にしない）
        - 列が見つからない時（記号が文字として入っていない図面）は、AI の位置を、近くの同じ記号の文字で直すだけにする
        """
        along_length, across_length = (size[0], size[1]) if axis == "X" else (size[1], size[0])
        key = hint_key or ("px" if axis == "X" else "py")
        tokens: list[tuple[str, str, float, float]] = []   # (正規化した記号, 図面の文字, 線の向きの位置, 並びの向きの位置)
        for word in words or []:
            box = word.get("bbox_2d")
            text = unicodedata.normalize("NFKC", str(word.get("text") or "")).strip()
            if text and isinstance(box, (list, tuple)) and len(box) == 4:
                cx, cy = (float(box[0]) + float(box[2])) / 2 * size[0], (float(box[1]) + float(box[3])) / 2 * size[1]
                tokens.append((normalize_symbol(text), text, cx if axis == "X" else cy, cy if axis == "X" else cx))
        answered: dict[str, tuple[str, float]] = {}        # 正規化した記号 → (AI が書いた記号, AI が答えた位置)
        for item in raw_lines or []:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label") or "").strip()
            value = item.get(key)
            if not label or isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            if not math.isfinite(float(value)) or not 0.0 <= float(value) <= 1.0:
                continue
            answered.setdefault(normalize_symbol(label), (label, float(value) * along_length))
        if not answered:
            return []

        # 記号の文字が並ぶ列: AI が答えた記号が最も多く入る帯（並びの向きの幅は頁の 0.8%）
        band_width = across_length * 0.008
        candidates = sorted((token for token in tokens if token[0] in answered), key=lambda token: token[3])
        best: list[tuple[str, str, float, float]] = []
        low = 0
        for high in range(len(candidates)):
            while candidates[high][3] - candidates[low][3] > band_width:
                low += 1
            window = candidates[low:high + 1]
            if len({token[0] for token in window}) > len({token[0] for token in best}):
                best = window
        lines: dict[str, float] = {}
        needed = max(2, math.ceil(len(answered) * 0.6))
        if len({token[0] for token in best}) >= needed:
            band_low, band_high = best[0][3] - band_width / 2, best[-1][3] + band_width / 2
            in_band = [token for token in tokens if band_low <= token[3] <= band_high]
            for name, (label, pixel) in answered.items():
                same = [token[2] for token in in_band if token[0] == name]
                # 列に文字が無い記号は、AI の位置のまま（線はあるが記号が文字でない時）
                lines[label] = min(same, key=lambda value: abs(value - pixel)) if same else pixel
            prefixes = {re.match(r"^[^0-9]*", name).group(0) for name in answered}
            prefixes.discard("")
            for name, text, along, _ in in_band:
                head = re.match(r"^[^0-9]*", name).group(0)
                if (name not in answered and head in prefixes and _GRID_LABEL_TEXT.match(text)
                        and text not in lines):
                    lines[text] = along
        else:
            for name, (label, pixel) in answered.items():
                near = [token[2] for token in tokens if token[0] == name and abs(token[2] - pixel) <= along_length * 0.012]
                lines[label] = min(near, key=lambda value: abs(value - pixel)) if near else pixel
        return sorted(lines.items(), key=lambda kv: kv[1])

    @staticmethod
    def _names_in_a_row(raw_lines: list[dict[str, Any]], words: list[dict[str, Any]], axis: str,
                        size: tuple[int, int], key: str) -> dict[str, Any] | None:
        """AI の答えた名前が図面の記号の列に無い時、線の位置に並ぶ記号の文字から名前と位置を決める（ER-DRW-47）。

        返すのは {"lines": [(図面の名前, 位置)], "renamed": {AI の名前: 図面の名前}, "dropped": [...], "added": [...]}。
        名前で記号の列が見つかる答え（今までどおり直せる答え）と、位置で列が決まらない答えは None（何も変えない）。
        位置で決める列の条件（部材の符号の並びを通り芯にしないため）: 答えた線の 6 割以上（2 本以上）が、同じ列の
        記号の文字に 1 対 1 で当たり、当たった記号の頭の文字がそろい、番号が位置の順に増えるか減るかのどちらか。
        """
        along_length, across_length = (size[0], size[1]) if axis == "X" else (size[1], size[0])
        answered: list[tuple[str, float]] = []
        seen: set[str] = set()
        for item in raw_lines or []:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label") or "").strip()
            value = item.get(key)
            if not label or isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            if not math.isfinite(float(value)) or not 0.0 <= float(value) <= 1.0:
                continue
            if normalize_symbol(label) not in seen:
                seen.add(normalize_symbol(label))
                answered.append((label, float(value) * along_length))
        needed = max(2, math.ceil(len(answered) * 0.6))
        if len(answered) < 2:
            return None
        tokens: list[tuple[str, float, float, str, tuple[int, str]]] = []   # (文字, 線の向きの位置, 並びの向き, 頭, 番号)
        for word in words or []:
            box = word.get("bbox_2d")
            text = unicodedata.normalize("NFKC", str(word.get("text") or "")).strip()
            found = re.match(r"^([A-Za-z]{1,3})(\d{1,3})([A-Za-z]?)$", text)
            if found and isinstance(box, (list, tuple)) and len(box) == 4:
                cx, cy = (float(box[0]) + float(box[2])) / 2 * size[0], (float(box[1]) + float(box[3])) / 2 * size[1]
                tokens.append((text, cx if axis == "X" else cy, cy if axis == "X" else cx,
                               found.group(1).upper(), (int(found.group(2)), found.group(3).lower())))
        band_width = across_length * 0.008
        reach = along_length * 0.02

        def in_rows(chosen: set[str]) -> int:
            """名前で記号の列が見つかるか（_refine_line_pixels と同じ数え方）。見つかれば位置で決め直さない"""
            ordered = sorted((t for t in tokens if normalize_symbol(t[0]) in chosen), key=lambda t: t[2])
            best, low = 0, 0
            for high in range(len(ordered)):
                while ordered[high][2] - ordered[low][2] > band_width:
                    low += 1
                best = max(best, len({normalize_symbol(t[0]) for t in ordered[low:high + 1]}))
            return best

        if in_rows({normalize_symbol(label) for label, _ in answered}) >= needed:
            return None
        ordered = sorted(tokens, key=lambda t: t[2])
        best: dict[str, Any] | None = None
        low = 0
        for high in range(len(ordered)):
            while ordered[high][2] - ordered[low][2] > band_width:
                low += 1
            row = ordered[low:high + 1]
            for head in {t[3] for t in row}:
                same = [t for t in row if t[3] == head]
                pairs = sorted(((abs(t[1] - pixel), label, t) for label, pixel in answered for t in same
                                if abs(t[1] - pixel) <= reach), key=lambda pair: (pair[0], pair[1]))
                used_labels: set[str] = set()
                used_names: set[str] = set()
                matched: dict[str, tuple[str, float, float, str, tuple[int, str]]] = {}
                for _, label, token in pairs:      # 近い組から 1 対 1 に当てる
                    if label in used_labels or token[0] in used_names:
                        continue
                    used_labels.add(label)
                    used_names.add(token[0])
                    matched[label] = token
                if len(matched) < needed:
                    continue
                numbers = [t[4] for t in sorted(matched.values(), key=lambda t: t[1])]
                if not (all(a < b for a, b in zip(numbers, numbers[1:]))
                        or all(a > b for a, b in zip(numbers, numbers[1:]))):
                    continue
                # 当たった数が多い列。同じなら記号の多い列（同じ列を短く切った窓に、途中の記号を取りこぼさない）
                if best is None or (len(matched), len(same)) > (len(best["matched"]), len(best["row"])):
                    best = {"matched": matched, "row": same}
        if best is None:
            return None
        matched = best["matched"]
        lines = {token[0]: token[1] for token in matched.values()}
        added = []
        for text, along, *_ in sorted(best["row"], key=lambda t: t[1]):
            if text not in lines and _GRID_LABEL_TEXT.match(text):
                lines[text] = along
                added.append(text)
        return {"lines": sorted(lines.items(), key=lambda kv: kv[1]),
                "renamed": {label: token[0] for label, token in matched.items()},
                "dropped": [label for label, _ in answered if label not in matched],
                "added": added}

    @classmethod
    def named_from_drawing(
        cls, layout: dict[str, Any], words: list[dict[str, Any]], size: tuple[int, int],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """AI が通り芯の名前を図面と違えて答えた時、名前を図面の記号の文字に直した答えと記録を返す（ER-DRW-47）。

        縦の線（grid_x）・横の線（grid_y）ごとに _names_in_a_row で決め直し、柱の交点の答えの名前も同じ直しを通す
        （名前の順を問わない）。直した向きで図面の記号に当たらなかった線は、違う名前のまま残さず外して記録する
        （その名前の柱の交点は通り芯が無い柱として数える）。直す所が無ければ同じ答えと空の記録を返す。
        """
        record: dict[str, Any] = {}
        named = dict(layout)
        for axis, field, key in (("X", "grid_x", "px"), ("Y", "grid_y", "py")):
            found = cls._names_in_a_row(layout.get(field) or [], words, axis, size, key)
            if found is None:
                continue
            along_length = size[0] if axis == "X" else size[1]
            named[field] = [{"label": label, key: pixel / along_length} for label, pixel in found["lines"]]
            record[axis] = {key_: found[key_] for key_ in ("renamed", "dropped", "added")}
        if not record or not layout.get("columns"):
            return named, record
        maps = {axis: {normalize_symbol(k): v for k, v in record[axis]["renamed"].items()} for axis in record}

        def rename(name: Any, axis: str) -> str | None:
            """その向きで直した名前。その向きを直していなければ元の名前・直した向きで当たらない名前は None"""
            if axis not in maps:
                return str(name or "")
            return maps[axis].get(normalize_symbol(str(name or "")))

        columns = []
        for item in layout.get("columns") or []:
            if not isinstance(item, dict):
                columns.append(item)
                continue
            first, second = item.get("x"), item.get("y")
            x_name, y_name = rename(first, "X"), rename(second, "Y")
            if x_name is None or y_name is None:
                swapped_x, swapped_y = rename(second, "X"), rename(first, "Y")
                if swapped_x is not None and swapped_y is not None:
                    x_name, y_name = swapped_y, swapped_x
            fixed = {**item, "x": x_name or "", "y": y_name or ""}
            if x_name is None or y_name is None:
                fixed.update({"ai_x": first, "ai_y": second})     # 当たる線が無い交点。元の名前を残して数える
            columns.append(fixed)
        named["columns"] = columns
        return named, record

    @staticmethod
    def _collapsed(lines: list[tuple[str, float]]) -> bool:
        """別の記号の線が同じ位置（2 画素以内）に重なっているか。線の向きを取り違えて当てた時に起きる"""
        ordered = sorted(pixel for _, pixel in lines)
        return any(high - low <= 2.0 for low, high in zip(ordered, ordered[1:]))

    @classmethod
    def line_pixels(
        cls, layout: dict[str, Any], words: list[dict[str, Any]], size: tuple[int, int],
    ) -> tuple[list[tuple[str, float]], list[tuple[str, float]], bool]:
        """AI が答えた通り芯を、図に引かれた向きで (縦の線, 横の線, 入れ替えたか) にする（ER-DRW-46）。

        AI には向きで答えさせている（grid_x＝縦に引かれた線）が、記号の名前（X1 は縦の線のはず）で答えることがある。
        X の名前の線が横に引かれた図（記号が左端に縦に並ぶ）を名前どおりに当てると、別の記号の線が同じ位置に重なる。
        重なった時だけ、2 つの組を入れ替えて当て直し、重ならなければ入れ替えを使う。どちらも重なる時は今までどおり。
        """
        grid_x, grid_y = layout.get("grid_x") or [], layout.get("grid_y") or []
        x_pixels = cls._refine_line_pixels(grid_x, words, "X", size)
        y_pixels = cls._refine_line_pixels(grid_y, words, "Y", size)
        if not (cls._collapsed(x_pixels) or cls._collapsed(y_pixels)):
            return x_pixels, y_pixels, False
        swapped_x = cls._refine_line_pixels(grid_y, words, "X", size, hint_key="py")
        swapped_y = cls._refine_line_pixels(grid_x, words, "Y", size, hint_key="px")
        if (len(swapped_x) >= 2 and len(swapped_y) >= 2
                and not cls._collapsed(swapped_x) and not cls._collapsed(swapped_y)):
            return swapped_x, swapped_y, True
        return x_pixels, y_pixels, False

    @staticmethod
    def _row_from_text(words: list[dict[str, Any]], size: tuple[int, int], axis: str,
                       skip: set[str]) -> list[tuple[str, float]]:
        """図面の文字だけで、1 つの向きの通り芯の記号の列を探す（AI の答えを使わない・ER-DRW-49）。

        通り芯の記号は図の端に 1 列に並ぶ（縦の線＝X の向きなら同じ高さに左右へ、横の線なら同じ横位置に上下へ）。
        列の条件（部材の符号や寸法を通り芯にしないため）: 頭の文字（1〜3 字）がそろい、同じ名前が列に 2 度出ず、
        番号（Y1・Y1a・Y1b・Y2 の順）が位置の順に増えるか減るかのどちらか。頭の文字が部材の符号の決まり
        （`unplaced_labels.TYPE_BY_PREFIX`）にある記号と、skip（符号表の符号・もう一方の向きの記号）は使わない。
        名前の多い列を選び（同じなら記号の多い列）、2 本に満たなければ空。縮尺は呼ぶ側が寸法の文字で確かめる。
        """
        from src.services.unplaced_labels import TYPE_BY_PREFIX
        across_length = size[1] if axis == "X" else size[0]
        tokens: list[tuple[str, float, float, str, tuple[int, str]]] = []   # (文字, 線の向きの位置, 並びの向き, 頭, 番号)
        for word in words or []:
            box = word.get("bbox_2d")
            text = unicodedata.normalize("NFKC", str(word.get("text") or "")).strip()
            found = re.match(r"^([A-Za-z]{1,3})(\d{1,3})([A-Za-z]?)$", text)
            if not found or not isinstance(box, (list, tuple)) or len(box) != 4:
                continue
            head = found.group(1).upper()
            if head in TYPE_BY_PREFIX or normalize_symbol(text) in skip:
                continue
            cx, cy = (float(box[0]) + float(box[2])) / 2 * size[0], (float(box[1]) + float(box[3])) / 2 * size[1]
            tokens.append((text, cx if axis == "X" else cy, cy if axis == "X" else cx, head,
                           (int(found.group(2)), found.group(3).lower())))
        band_width = across_length * 0.008
        best: list[tuple[str, float, float, str, tuple[int, str]]] = []
        for center in sorted({t[2] for t in tokens}):
            # 帯は記号の位置の前後に取り、帯の全体で判断する（途中で切った窓で、順の乱れた列や同じ名前の 2 度目を
            # 見落とさない）
            row = [t for t in tokens if abs(t[2] - center) <= band_width]
            for head in {t[3] for t in row}:
                same = sorted((t for t in row if t[3] == head), key=lambda t: t[1])
                if len({normalize_symbol(t[0]) for t in same}) != len(same):
                    continue
                numbers = [t[4] for t in same]
                if not (all(a < b for a, b in zip(numbers, numbers[1:]))
                        or all(a > b for a, b in zip(numbers, numbers[1:]))):
                    continue
                if len(same) > len(best):
                    best = same
        if len(best) < 2:
            return []
        return [(t[0], t[1]) for t in best]

    @classmethod
    def lines_from_text(
        cls, x_pixels: list[tuple[str, float]], y_pixels: list[tuple[str, float]],
        words: list[dict[str, Any]], size: tuple[int, int], member_symbols: set[str] | None = None,
    ) -> tuple[list[tuple[str, float]], list[tuple[str, float]], dict[str, Any]]:
        """AI が通り芯を 2 本未満しか答えなかった向きを、図面の文字だけで読んだ記号の列で埋める（ER-DRW-49）。

        2026-12-01 第 224 回: イエローハットの基礎伏図で、AI が通り芯を縦 0・横 0 で答え（応答は切れておらず形も
        合っていた）、読み直しが通り芯の段で止まった。図面の文字には、記号の列（下端の Y1〜Y4、左端の X1〜X7）が
        ある。AI が 2 本以上答えた向きは今までどおり（答えを直す道は ER-DRW-45〜47）。2 つの向きで同じ記号を
        使わない。返すのは (縦の線, 横の線, 記録 {向き: 読んだ記号})。埋められなければその向きは元のまま。
        """
        skip = {normalize_symbol(symbol) for symbol in (member_symbols or set())}
        record: dict[str, Any] = {}
        lines = {"X": list(x_pixels), "Y": list(y_pixels)}
        for axis in ("X", "Y"):
            if len(lines[axis]) >= 2:
                continue
            other = "Y" if axis == "X" else "X"
            used = skip | {normalize_symbol(label) for label, _ in lines[other]}
            row = cls._row_from_text(words, size, axis, used)
            if row:
                lines[axis] = row
                record[axis] = [label for label, _ in row]
        return lines["X"], lines["Y"], record

    @staticmethod
    def grid_answer_summary(
        layout: dict[str, Any], names_from_drawing: dict[str, Any],
        x_pixels: list[tuple[str, float]], y_pixels: list[tuple[str, float]], axes_swapped: bool,
    ) -> dict[str, Any]:
        """通り芯の段で読みをやめた時に残す、AI の通り芯の答えの数（黙って捨てない・ER-DRW-48）。

        向きごとに、答えた線の数・使えた数・形の合わない答えの数（名前が無い・位置が数でない・位置が 0〜1 の外）と、
        0〜1 の外の位置の最大（画素で答えた疑いを見分ける）、答えた名前（30 まで）。当て直した後に残った線の数、
        向きの入れ替え（ER-DRW-46）、名前の直し（ER-DRW-47）も並べる。2026-11-30 第 223 回: 実際の AI の読み直しが
        E_GRID_NONE で止まり、AI の答えが記録に無く原因を確かめられなかった。
        """
        answered: dict[str, Any] = {}
        for field, key in (("grid_x", "px"), ("grid_y", "py")):
            raw = layout.get(field)
            items = raw if isinstance(raw, list) else []
            counts = {"answered": len(items), "usable": 0, "no_label": 0, "not_number": 0, "out_of_range": 0}
            largest: float | None = None
            labels: list[str] = []
            for item in items:
                if not isinstance(item, dict) or not str(item.get("label") or "").strip():
                    counts["no_label"] += 1
                    continue
                labels.append(str(item.get("label")).strip())
                value = item.get(key)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                    counts["not_number"] += 1
                elif not 0.0 <= float(value) <= 1.0:
                    counts["out_of_range"] += 1
                    largest = float(value) if largest is None else max(largest, float(value))
                else:
                    counts["usable"] += 1
            answered[field] = {**counts, "not_a_list": raw is not None and not isinstance(raw, list),
                               "largest_out_of_range": largest, "labels": labels[:30]}
        return {"answered": answered, "kept": {"X": len(x_pixels), "Y": len(y_pixels)},
                "columns_answered": len(layout.get("columns") or []) if isinstance(layout.get("columns"), list) else 0,
                "axes_swapped": axes_swapped, "names_from_drawing": names_from_drawing}

    @staticmethod
    def column_lines(item: dict[str, Any], x_by_label: dict[str, Any], y_by_label: dict[str, Any]) -> tuple[Any, Any]:
        """AI が答えた柱の交点 (x, y) の線。x に横の線・y に縦の線の名前を書いた答え（名前どおりの答え）も受ける"""
        first = normalize_symbol(str(item.get("x") or ""))
        second = normalize_symbol(str(item.get("y") or ""))
        gx, gy = x_by_label.get(first), y_by_label.get(second)
        if gx is None or gy is None:
            gx, gy = x_by_label.get(second), y_by_label.get(first)
        if gx is None or gy is None:
            return None, None
        return gx, gy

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
    def dimension_spans(
        cls, x_pixels: list[tuple[str, float]], y_pixels: list[tuple[str, float]],
        words: list[dict[str, Any]], size: tuple[int, int],
    ) -> list[tuple[str, int, float, list[float]]]:
        """隣り合う通り芯の間ごとの (軸, 番号, 画素数, 間にある寸法の文字の値)。間が 2 画素以下の組は数えない。
        grid_lines の縮尺の決め方と、壁の帯の読み（図枠の縮尺を寸法の文字で確かめる）が同じ間の数え方を使う"""
        tokens = cls._dimension_tokens(words, size)
        pairs: list[tuple[str, int, float, list[float]]] = []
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
        return pairs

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
        pairs = cls.dimension_spans(x_pixels, y_pixels, words, size)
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
    def _pixel(position: float, lines: list[GridLine], mm_per_pixel: float, axis: str) -> float:
        """実寸の位置（m）→ 画像上の位置（_world の逆）"""
        ordered = sorted(lines, key=lambda line: line.position)
        sign = 1.0 if axis == "X" else -1.0
        if position <= ordered[0].position:
            return ordered[0].pixel + sign * (position - ordered[0].position) * 1000.0 / mm_per_pixel
        if position >= ordered[-1].position:
            return ordered[-1].pixel + sign * (position - ordered[-1].position) * 1000.0 / mm_per_pixel
        for low, high in zip(ordered, ordered[1:]):
            if low.position <= position <= high.position:
                share = (position - low.position) / (high.position - low.position)
                return low.pixel + (high.pixel - low.pixel) * share
        return ordered[-1].pixel

    @staticmethod
    def _snap(pixel: float, lines: list[GridLine], tolerance: float) -> GridLine | None:
        nearest = min(lines, key=lambda line: abs(line.pixel - pixel), default=None)
        return nearest if nearest is not None and abs(nearest.pixel - pixel) <= tolerance else None

    @staticmethod
    def _snap_by_label(line_px: float, label_px: float, lines: list[GridLine], reach: float) -> GridLine | None:
        """梁の線が吸着の幅で通り芯に付かなかった時の、符号の文字からの芯の通り芯（描き方の知識 34・計画 §17）。

        梁の符号は線のすぐ脇（一番外の通りでは建物の外側）に書かれ、文字の位置は PDF の文字なので正確。AI の線は外周で
        文字よりさらに外に答えることがある（岐阜の YA7 で 2,415mm）。文字が reach 以内で一番近い通り芯が、線にも一番近い
        通り芯の時だけ返す（別の通り芯に近い＝通り芯の間を走る梁か読み違いの疑いなので、置かずに見張りに任せる）"""
        by_label = min(lines, key=lambda line: (abs(line.pixel - label_px), line.label), default=None)
        by_line = min(lines, key=lambda line: (abs(line.pixel - line_px), line.label), default=None)
        if by_label is None or by_label != by_line or abs(by_label.pixel - label_px) > reach:
            return None
        return by_label

    # ------------------------------------------------------------------ 2. AI への依頼
    @staticmethod
    def _point(value: Any) -> tuple[float, float] | None:
        if (isinstance(value, (list, tuple)) and len(value) == 2
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))
                        and -0.05 <= float(v) <= 1.05 for v in value)):
            return float(value[0]), float(value[1])
        return None

    @classmethod
    def _member_type(cls, label: PlanLabel, kind: str) -> str | None:
        """部材の種類。符号表にある符号は符号表の種類、無い符号は AI の読みを符号の頭の文字の決まりで直した種類（ER-DRW-48）"""
        if label.schedule_type in _TYPES_FROM_SCHEDULE:
            return label.schedule_type
        return type_by_symbol_prefix(label.symbol, _AI_KIND_TO_TYPE.get(kind))

    @classmethod
    def _answer_state(cls, label: PlanLabel, answer: dict[str, Any] | None, size: tuple[int, int]) -> str:
        """AI の答えを、符号の文字の位置（PDF の文字。正確）と突き合わせて分ける。

        "member"     … 部材。答えた位置が符号の文字と合う（梁・壁は線のそば、床板は範囲の中）
        "not_member" … 部材の符号ではない（通り芯・凡例・鉄骨・柱や基礎の符号）
        "unread"     … AI が読めないと答えた・位置が無い
        "mismatch"   … 答えた位置が符号の文字から離れている（別の部材を答えた疑い。部材にしない）
        """
        kind = str((answer or {}).get("t") or "").upper()
        if answer is None or kind in ("UNK", ""):
            return "unread"
        if kind in ("NOT", "STL"):
            return "not_member"
        member_type = cls._member_type(label, kind)
        if member_type is None:
            return "not_member"
        a, b = cls._point(answer.get("a")), cls._point(answer.get("b"))
        if a is None or b is None:
            return "unread"
        width_px, height_px = size
        tolerance = LABEL_NEAR_MEMBER * max(width_px, height_px)
        lx, ly = label.x * width_px, label.y * height_px
        ax, ay, bx, by = a[0] * width_px, a[1] * height_px, b[0] * width_px, b[1] * height_px
        if member_type in ("COL", "FND"):
            # 柱・基礎の符号は、その範囲のそば（外側）に書かれる。範囲からの距離で見る
            dx = max(min(ax, bx) - lx, 0.0, lx - max(ax, bx))
            dy = max(min(ay, by) - ly, 0.0, ly - max(ay, by))
            return "member" if math.hypot(dx, dy) <= tolerance else "mismatch"
        if member_type == "SLB":
            margin = tolerance / 2
            inside = (min(ax, bx) - margin <= lx <= max(ax, bx) + margin
                      and min(ay, by) - margin <= ly <= max(ay, by) + margin)
            return "member" if inside else "mismatch"
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        if length2 < 1.0:
            return "unread"
        along = ((lx - ax) * dx + (ly - ay) * dy) / length2
        distance = math.hypot(lx - (ax + along * dx), ly - (ay + along * dy))
        return "member" if -0.15 <= along <= 1.15 and distance <= tolerance else "mismatch"

    async def _read_labels(
        self, ai_service: Any, page_png: bytes, labels: list[PlanLabel], progress: Any, total: int,
        done: list[int], recheck: bool = False, stray: list[int] | None = None,
    ) -> tuple[dict[int, dict[str, Any]], dict[str, Any] | None, int]:
        """一覧を分けて AI に聞く。途中で切れた組は半分に分けてもう一度だけ聞く。失敗は頁の失敗として返す。

        stray: 渡すと、使わなかった答え（その組で聞いていない番号・同じ番号の 2 つ目・形の違う答え）の数を stray[0] に足す。
        聞いた符号は、答えが無ければ置けなかった符号になる（件数は unplaced）ので、これは AI の答えの側の件数（C0 (3)）。
        戻り値: （番号 → 答え, 失敗の内容, AI への要求の数）
        """
        answers: dict[int, dict[str, Any]] = {}
        chunks = [labels[i:i + self.labels_per_request] for i in range(0, len(labels), self.labels_per_request)]
        semaphore = asyncio.Semaphore(self.concurrency)
        failure: dict[str, Any] | None = None
        requests = [0]

        async def ask(chunk: list[PlanLabel], may_split: bool) -> None:
            nonlocal failure
            if failure is not None:
                return
            async with semaphore:
                requests[0] += 1
                payload = [{"i": label.index, "s": label.text, "x": round(label.x, 4), "y": round(label.y, 4),
                            "r": 1 if label.vertical else 0} for label in chunk]
                if recheck:
                    result = await ai_service.read_plan_labels(page_png, payload, recheck=True)
                else:
                    result = await ai_service.read_plan_labels(page_png, payload)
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
                elif stray is not None:
                    stray[0] += 1
            done[0] += len(chunk)
            if progress is not None:
                if recheck:
                    await progress.report("AI_EXTRACT", 44, f"AIが位置の合わなかった符号 {done[0]}/{total} 個を読み直しています")
                else:
                    await progress.report("AI_EXTRACT", 15 + int(28 * done[0] / max(total, 1)),
                                          f"AIが図面の符号 {done[0]}/{total} 個の位置を読んでいます")

        await asyncio.gather(*(ask(chunk, True) for chunk in chunks))
        return answers, failure, requests[0]

    # ------------------------------------------------------------------ 床板（梁で囲まれた区画）
    @staticmethod
    def _bay_box(bay: Bay, to_pixel: tuple[Any, Any], size: tuple[int, int]) -> list[float]:
        """区画の、図面の上の枠（頁に対する割合。左上・右下）"""
        pixel_x, pixel_y = to_pixel
        left, right = sorted((pixel_x(bay.x0) / size[0], pixel_x(bay.x1) / size[0]))
        top, bottom = sorted((pixel_y(bay.y0) / size[1], pixel_y(bay.y1) / size[1]))
        return [min(1.0, max(0.0, left)), min(1.0, max(0.0, top)), min(1.0, max(0.0, right)), min(1.0, max(0.0, bottom))]

    @staticmethod
    def _unlabelled_walls(
        walls: list[Any], members: list[dict[str, Any]], plan_notes: dict[str, Any] | None,
        place_line: Any, point: Any,
    ) -> dict[str, Any]:
        """AI が挙げた「符号の書かれていない壁」を部材にする（members に足す）。件数の内訳を返す。

        符号の文字が無いので、文字の位置での点検ができない。確度を下げ、AI が図から読んだ壁であることを根拠に残す。
        既に入っている壁・梁と同じ線に重なる答えは足さない（同じ壁の二重の読取）。
        """
        default = (plan_notes or {}).get("default_wall") or None
        added, skipped = 0, 0
        existing = [member["_segment"] for member in members if member.get("type") == "WAL" and "_segment" in member]
        for item in walls[:MAX_UNLABELLED_WALLS]:
            a, b = (point(item.get("a")), point(item.get("b"))) if isinstance(item, dict) else (None, None)
            if a is None or b is None:
                skipped += 1
                continue
            base = {
                "type": "WAL", "name": default["symbol"] if default else UNNAMED_WALL,
                "width": None, "depth": None, "height": None, "confidence": 0.4,
                "input_evidence": {"source_text": default["source_text"] if default else None,
                                   "unresolved_fields": [] if default else ["name"], "placement": {},
                                   # 符号の書かれていない壁。AI が図の線から読んだ（文字の位置での点検はできない）
                                   "wall": {"source": "ai_unlabelled"}},
            }
            if not place_line(base, a, b):
                skipped += 1
                continue
            segment = base["_segment"]
            if any(other.direction == segment.direction and abs(other.across - segment.across) <= 0.3
                   and min(other.end, segment.end) - max(other.start, segment.start)
                   > 0.5 * min(other.end - other.start, segment.end - segment.start) for other in existing):
                skipped += 1
                continue
            existing.append(segment)
            # 壁は床板の区画を仕切らない（壁の下・上に梁が無い所で区画を切らない）
            base.pop("_segment")
            members.append(base)
            added += 1
        # 上限を超えて使わなかった壁の答えの数（切る前の数との差・C0 (3)。黙って捨てない）
        return {"walls_without_symbol": added, "walls_answer_skipped": skipped,
                "walls_answered": len(walls), "walls_answer_cut": max(0, len(walls) - MAX_UNLABELLED_WALLS),
                "default_wall_symbol": default["symbol"] if default else None}

    @staticmethod
    def _slabs_from_bays(
        bays: list[Bay], bay_boxes: list[list[float]], bay_kinds: dict[int, str] | None,
        slab_labels: list[tuple[PlanLabel, dict[str, Any] | None]],
        members: list[dict[str, Any]], unplaced: list[PlanLabel], words: list[dict[str, Any]],
        plan_notes: dict[str, Any] | None, to_world: tuple[Any, Any], size: tuple[int, int],
        grid_extent: tuple[float, float, float, float] | None = None,
    ) -> dict[str, Any]:
        """梁で閉じられた区画を床板にする。members と unplaced を書き換え、件数の内訳を返す。

        - 区画の中に床板の符号の文字があれば、その符号の床板（形は区画の形。AI が答えた範囲は使わない）
        - 符号の文字が無い区画は、注記の既定の符号（「スラブは、S15とする」）。注記が無ければ符号は未入力
        - 1 枚に載る小さな図（題つきの特記の組）の区画は、その図の特記の符号（ER-DRW-40）。grid_extent は通り芯の
          外側の位置（x の最小・最大、y の最小・最大。m）で、無ければ小さな図の区画を決めない
        - 階段・吹抜けなどの文字がある区画は床板にしない（件数と文字を返す）
        - 1 つの区画に違う符号が 2 つ以上ある時（間の梁が読めていない）は、区画から作らず、AI が答えた範囲のままにする
        - 区画の外に書かれた床板の符号（片持ちの床板など）は、AI が答えた範囲のまま
        """
        world_x, world_y = to_world
        width_px, height_px = size
        info: dict[str, Any] = {"bays": 0, "slabs_from_bays": 0, "slabs_default_symbol": 0, "slabs_without_symbol": 0,
                                "slab_area_from_bays": 0.0, "bay_voids": 0, "bay_void_texts": [],
                                "bay_voids_by_ai": 0, "bay_void_area_by_ai": 0.0, "bay_ai_unknown": 0,
                                "bay_symbol_conflicts": 0, "default_slab_symbol": None,
                                # 黙って捨てない（2026-11-12）: 床板にしなかった区画の面積も返す
                                "bay_void_area": 0.0, "bay_conflict_area": 0.0}
        if not bays:
            return info
        regions: dict[int, list[tuple[int, Bay]]] = {}
        for index, bay in enumerate(bays):
            regions.setdefault(bay.region, []).append((index, bay))
        info["bays"] = len(regions)

        def region_at(x: float, y: float) -> int | None:
            return next((bay.region for bay in bays if bay.contains(x, y)), None)

        # 念のため: 区画の番号と枠は同じ並び（bays[i] の枠が bay_boxes[i]）
        assert len(bay_boxes) == len(bays)

        labelled: dict[int, list[tuple[PlanLabel, dict[str, Any] | None]]] = {}
        for label, member in slab_labels:
            region = region_at(world_x(label.x * width_px), world_y(label.y * height_px))
            if region is not None:
                labelled.setdefault(region, []).append((label, member))
        void_texts: dict[int, set[str]] = {}
        for word in words or []:
            text = unicodedata.normalize("NFKC", str(word.get("text") or "")).strip().upper()
            box = word.get("bbox_2d")
            if not _VOID_TEXT.search(text) or not isinstance(box, (list, tuple)) or len(box) != 4:
                continue
            region = region_at(world_x((float(box[0]) + float(box[2])) / 2 * width_px),
                               world_y((float(box[1]) + float(box[3])) / 2 * height_px))
            if region is not None:
                void_texts.setdefault(region, set()).add(text)

        default = (plan_notes or {}).get("default_slab") or None
        provisional = None
        candidates = (plan_notes or {}).get("default_slab_candidates")
        if default is None:
            default, provisional = _provisional_default_slab(candidates, labelled)
        # 小さな図の特記は、その図の区画にだけ当てる（描き方の知識 59・ER-DRW-40）
        figure_notes = [note for note in (plan_notes or {}).get("figure_slab_notes") or [] if note.get("symbol")]

        def title_at(box: Any) -> tuple[float, float] | None:
            if not isinstance(box, (list, tuple)) or len(box) != 4:
                return None
            return (world_x((float(box[0]) + float(box[2])) / 2 * width_px),
                    world_y((float(box[1]) + float(box[3])) / 2 * height_px))

        figure_regions, figure_unplaced = _figure_slab_regions(figure_notes, bays, title_at, grid_extent)
        if figure_notes:
            info["figure_slab_notes"] = [
                {"title": note.get("title"), "symbol": note["symbol"],
                 "regions": sum(1 for chosen in figure_regions.values() if chosen is note)} for note in figure_notes]
            info["figure_slab_unplaced"] = [note.get("title") for note in figure_unplaced]
            info["slabs_figure_symbol"] = 0
            if not figure_unplaced and candidates:
                # 小さな図の特記をその図に当てきれた時は、残る 1 つが本体の特記（読んだ既定・仮ではない）
                figure_symbols = {note["symbol"] for note in figure_notes}
                rest = [item for item in candidates if item["symbol"] not in figure_symbols]
                if len(rest) == 1:
                    default, provisional = rest[0], None
        info["default_slab_symbol"] = default["symbol"] if default else None
        if provisional is not None:
            info["default_slab_provisional"] = provisional
        for region, parts in sorted(regions.items()):
            found = labelled.get(region, [])
            symbols = {label.symbol for label, _ in found}
            if len(symbols) > 1:
                info["bay_symbol_conflicts"] += 1
                info["bay_conflict_area"] += sum(bay.area for _, bay in parts)
                continue
            if region in void_texts and not found:
                info["bay_voids"] += 1
                info["bay_void_area"] += sum(bay.area for _, bay in parts)
                info["bay_void_texts"].extend(sorted(void_texts[region]))
                continue
            # 符号の文字から名前が決まった区画: AI が答えた範囲の床板と「置けなかった符号」を、区画の床板で置き換える
            for label, member in found:
                if member is not None:
                    members[:] = [item for item in members if item is not member]     # 同じ中身の別の部材を消さない
                unplaced[:] = [item for item in unplaced if item is not label]
            if found:
                label = found[0][0]
                name, source, unresolved, confidence = label.symbol, label.text, [], 0.6
                extra = {"label": {"text": label.text, "x": label.x, "y": label.y}}
            elif region in figure_regions:
                note = figure_regions[region]
                name, source, unresolved, confidence = note["symbol"], note["source_text"], [], 0.4
                # どの区画が小さな図かは題の位置から推した（決定 22 の仮）。題・組の特記・理由を部材に残す
                extra = {"default_slab": {
                    "provisional": True, "symbol": note["symbol"], "source_text": note["source_text"],
                    "figure_title": note.get("title"), "figure_notes": list(note.get("lines") or [])[:6],
                    "reason": "1 枚の伏図に載る小さな図の特記を、題に一番近い通り芯の外の区画に当てた（確かめ待ち）"}}
            elif default:
                name, source, unresolved, confidence = default["symbol"], default["source_text"], [], 0.5
                extra = {}
                if provisional is not None:
                    # 仮に採った既定（決定 22）: 出どころ・理由・候補を部材に残し、確からしさを下げる
                    confidence, extra = 0.4, {"default_slab": provisional}
            else:
                name, source, unresolved, confidence = UNNAMED_SLAB, None, ["name"], 0.4
                extra = {}
            before = info["slabs_from_bays"]
            for index, bay in parts:
                kind = (bay_kinds or {}).get(index)
                if not found and kind in ("VOID", "STR", "OPN"):
                    # 符号の文字が無い区画で、AI が「床が無い」と答えた所は床板にしない（件数と面積を返す）
                    info["bay_voids_by_ai"] += 1
                    info["bay_void_area_by_ai"] += bay.area
                    continue
                if not found and bay_kinds is not None and kind not in ("SLB",):
                    info["bay_ai_unknown"] += 1      # AI が判断できなかった区画（床板として入れる。件数を示す）
                members.append({
                    "type": "SLB", "name": name, "width": round(bay.width, 3), "depth": round(bay.depth, 3),
                    "height": None, "confidence": confidence,
                    "_x": (bay.x0 + bay.x1) / 2, "_y": (bay.y0 + bay.y1) / 2,
                    "bbox_2d": list(bay_boxes[index]),
                    "input_evidence": {"source_text": source, "unresolved_fields": list(unresolved), "placement": {},
                                       # 形の出所: 四方の梁で閉じられた区画（AI が答えた範囲ではない）
                                       "bay": {"source": "beams", "region": region}, **extra},
                })
                info["slabs_from_bays"] += 1
                info["slab_area_from_bays"] += bay.area
            if not found:
                added = info["slabs_from_bays"] - before
                if region in figure_regions:
                    info["slabs_figure_symbol"] += added
                info["slabs_default_symbol" if default or region in figure_regions else "slabs_without_symbol"] += added
        info["slab_area_from_bays"] = round(info["slab_area_from_bays"], 2)
        info["bay_void_area_by_ai"] = round(info["bay_void_area_by_ai"], 2)
        info["bay_void_area"] = round(info["bay_void_area"], 2)
        info["bay_conflict_area"] = round(info["bay_conflict_area"], 2)
        info["bay_void_texts"] = sorted(set(info["bay_void_texts"]))[:20]
        return info

    # ------------------------------------------------------------------ 本体
    async def extract(
        self, page_png: bytes, image_size: tuple[int, int], words: list[dict[str, Any]],
        labels: list[PlanLabel], label_stats: dict[str, Any], ai_service: Any, project_id: UUID,
        progress: Any | None = None, column_marks: dict[str, str] | None = None,
        steel_symbols: set[str] | None = None, plan_notes: dict[str, Any] | None = None,
        floor_name: str | None = None, work_zone: Any | None = None,
    ) -> dict[str, Any]:
        """1 頁を読み、従来の読取と同じ形で返す（DB には触らない）

        work_zone: 人が拾う工区を 1 つ選んだ時の工区の決めごと（work_zones.ZoneSpec・load_read_spec）。境の向こう側の
          次の通り芯より先の符号は AI に聞かず、その先の通り芯の交点の柱も部材にしない（件数は記録に残す・ER-SRC-28）。

        column_marks: 柱の符号の図から取り出した「通り芯の交点 → 柱の符号」。あれば柱の名前に使う。
        steel_symbols: 符号表で鉄骨の部材になっている符号（正規化済み）。その符号の柱は型枠の対象外として部材にしない。
        plan_notes / floor_name: 伏図の注記の決まり（drawing_text_reading.plan_notes）と、取り込む階の名前。
          梁の天端の高さが注記に数値で書かれていれば、初期値として入れる（根拠の注記を残す。人が直せる）。
        """
        logger.info("符号の一覧を使う読取: project=%s 符号=%d", project_id, len(labels))
        if len(labels) > int(settings.LABEL_READING_MAX_LABELS):
            # 費用の歯止め: 符号が極端に多い頁は、AI へ送る前に止める（何枚もの図を 1 頁にまとめた図面など）
            return _failure("E_LABEL_READING_TOO_MANY", user_message(
                "E_LABEL_READING_TOO_MANY", count=len(labels), limit=int(settings.LABEL_READING_MAX_LABELS)))
        if progress is not None:
            await progress.report("AI_EXTRACT", 12, "AIが通り芯と柱の位置を読んでいます")
        # 通り芯を先に読む: 通り芯の記号（X1・YA3 など）は符号の形をしているので、一覧から外してから聞く
        layout = await ai_service.read_plan_layout(page_png)
        if not layout.get("success"):
            return _failure(layout.get("error_code") or "E_AI_PARSE", layout.get("error"))
        width_px, height_px = image_size
        # AI が通り芯の名前を図面と違えた時は、図面の記号の文字の名前に直す（柱の交点の答えも。ER-DRW-47）
        answered_layout = layout
        layout, names_from_drawing = self.named_from_drawing(layout, words, image_size)
        x_pixels, y_pixels, axes_swapped = self.line_pixels(layout, words, image_size)
        grid_from_text: dict[str, Any] = {}
        if len(x_pixels) < 2 or len(y_pixels) < 2:
            # AI が 2 本未満しか答えなかった向きは、図面の文字の記号の列で埋める（ER-DRW-49）
            x_pixels, y_pixels, grid_from_text = self.lines_from_text(
                x_pixels, y_pixels, words, image_size,
                {label.symbol for label in labels if label.schedule_type is not None})
        if len(x_pixels) < 2 or len(y_pixels) < 2:
            # AI の通り芯の答えの数を残す（取込の警告 W_LABEL_REREAD_FALLBACK の detail に載る・ER-DRW-48）
            return _failure("E_GRID_NONE", grid_answer={**self.grid_answer_summary(
                answered_layout, names_from_drawing, x_pixels, y_pixels, axes_swapped),
                "from_text": grid_from_text})
        # 通り芯の実寸（縮尺）は、符号の位置を聞く前に決める。決められない頁で、符号の読取の費用をかけない
        grid = self.grid_lines(x_pixels, y_pixels, words, image_size)
        if grid is None:
            return _failure("E_LABEL_READING_SCALE", grid_answer={**self.grid_answer_summary(
                answered_layout, names_from_drawing, x_pixels, y_pixels, axes_swapped),
                "from_text": grid_from_text})
        x_lines, y_lines, grid_info = grid
        grid_info["axes_swapped"] = axes_swapped     # AI が名前どおりに答えた組を、図の向きで当て直したか
        if grid_from_text:
            grid_info["grid_from_text"] = grid_from_text   # AI が答えず、図面の文字の記号の列で読んだ向き
        if names_from_drawing:
            grid_info["names_from_drawing"] = names_from_drawing   # 図面の記号の名前に直した線・外した線・足した線
        mm_per_pixel = grid_info["mm_per_pixel"]
        grid_names = {normalize_symbol(label) for label, _ in x_pixels + y_pixels}
        all_labels = labels
        # 符号表にある符号は、通り芯と同じ文字でも残す（どちらかは AI が見分ける）
        labels = [label for label in all_labels
                  if label.schedule_type is not None or normalize_symbol(label.symbol) not in grid_names]
        # 拾う工区の外（境の向こうの次の通り芯より先）の符号は聞かない（板 T-K0 の (4)・ER-SRC-28）
        from src.services.work_zones import read_window
        zone_lines = x_lines if getattr(work_zone, "axis", None) == "X" else y_lines
        window, window_note = read_window(work_zone, [(line.label, line.pixel) for line in zone_lines])

        def zone_pixel(x_px: float, y_px: float) -> float:
            return x_px if window is not None and window.axis == "X" else y_px

        out_of_zone: list[PlanLabel] = []
        if window is not None:
            kept = []
            for label in labels:
                (kept if window.keeps(zone_pixel(label.x * width_px, label.y * height_px)) else out_of_zone).append(label)
            labels = kept
        asked = {label.index for label in labels}
        skipped_indexes = {label.index for label in out_of_zone}
        done = [0]
        stray = [0]
        if progress is not None:
            # 符号の位置の読取は 1 組に数分かかる。待ちの間に「通り芯を読んでいます」のままにしない
            await progress.report("AI_EXTRACT", 15, f"AIが図面の符号 0/{len(labels)} 個の位置を読んでいます")
        answers, failure, label_requests = await self._read_labels(
            ai_service, page_png, labels, progress, len(labels), done, stray=stray)
        if failure is not None:
            return _failure(failure.get("error_code") or "E_AI_PARSE", failure.get("error"))
        # 点検: 答えた位置が、符号の文字の位置（PDF の文字。正確）と合うか。合わない符号と読めなかった符号だけ、
        # もう一度だけ聞く（一覧が短いと 1 つずつを確かめやすい）。読み直しても合わない符号は部材にしない
        suspects = [label for label in labels
                    if self._answer_state(label, answers.get(label.index), image_size) in ("unread", "mismatch")]
        recheck_fixed = 0
        if suspects:
            again, recheck_failure, recheck_requests = await self._read_labels(
                ai_service, page_png, suspects, progress, len(suspects), [0], recheck=True, stray=stray)
            label_requests += recheck_requests
            if recheck_failure is None:
                for label in suspects:
                    if self._answer_state(label, again.get(label.index), image_size) in ("member", "not_member"):
                        answers[label.index] = again[label.index]
                        recheck_fixed += 1
            else:
                # 読み直しの失敗で頁を失敗にしない（最初の答えは残っている。合わない符号は部材にせず件数に出す）
                logger.warning("符号の読み直しに失敗: %s", recheck_failure.get("error_code"))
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
        steel_columns: list[str] = []
        steel_symbols = steel_symbols or set()
        # 鉄骨の柱の交点に塗りの四角（寸法の書き込みが無い RC の台）があれば、図から計った大きさの台として足す（ER-DRW-39）
        pedestals_added: list[str] = []
        page_image: list[Any] = []

        def add_pedestal(gx: GridLine, gy: GridLine, mark: str) -> bool:
            if not page_image:
                try:
                    from PIL import Image
                    page_image.append(Image.open(io.BytesIO(page_png)).convert("L"))
                except Exception:      # 画像を開けない頁は台を計らない（今までどおり鉄骨の柱として外すだけ）
                    page_image.append(None)
            if page_image[0] is None:
                return False
            column = pedestal_column(page_image[0], image_size, gx, gy, mark, mm_per_pixel)
            if column is None:
                return False
            columns.append(column)
            pedestals_added.append(column["grid_location"])
            return True

        # AI が答えた柱のうち、通り芯の名前がこの頁の通り芯に無く柱にしなかった物（C0 (3)。黙って捨てない）
        columns_off_grid: list[str] = []
        columns_out_of_zone: list[str] = []
        for item in layout.get("columns") or []:
            if not isinstance(item, dict):
                columns_off_grid.append("?")
                continue
            gx, gy = self.column_lines(item, x_by_label, y_by_label)
            if gx is None or gy is None:
                columns_off_grid.append(
                    f"{item.get('ai_x', item.get('x')) or '?'}-{item.get('ai_y', item.get('y')) or '?'}")
                continue
            if (gx.label, gy.label) in seen_columns:
                continue        # 同じ交点の 2 つ目の答え（柱は 1 本）
            seen_columns.add((gx.label, gy.label))
            if window is not None and not window.keeps(zone_pixel(gx.pixel, gy.pixel)):
                columns_out_of_zone.append(f"{gx.label}-{gy.label}")     # 拾う工区の外の交点（件数を残す）
                continue
            half = 0.006
            mark = column_mark(column_marks, gx.label, gy.label)
            if mark and normalize_symbol(mark) in steel_symbols:
                # 柱の符号の図で鉄骨の柱になっている交点。型枠の対象外（件数と符号を返す）。下に RC の台があれば台を足す
                steel_columns.append(mark)
                add_pedestal(gx, gy, mark)
                continue
            columns.append({
                "type": "COL", "name": mark or UNNAMED_COLUMN, "width": None, "depth": None, "height": None,
                "grid_x": gx.label, "grid_y": gy.label, "grid_location": f"{gx.label}-{gy.label}",
                "_x": gx.position, "_y": gy.position, "confidence": 0.5,
                "bbox_2d": [max(0.0, gx.pixel / width_px - half), max(0.0, gy.pixel / height_px - half),
                            min(1.0, gx.pixel / width_px + half), min(1.0, gy.pixel / height_px + half)],
                "input_evidence": {"source_text": f"{mark}（柱の符号の図）" if mark else None,
                                   "unresolved_fields": [] if mark else ["name"],
                                   "placement": {"grid_x": gx.label, "grid_y": gy.label}},
            })
        # 伏図に柱の符号が書かれている図面（小さな建物に多い）: その符号を、そばの柱の名前にする。
        # 通り芯の交点に柱が読まれていなければ、符号の位置に柱を足す
        unknown_symbols: set[str] = set()
        # 符号表に無い符号で、AI の種類を符号の頭の文字の決まりで直した物（ER-DRW-48）。符号 → "AI の種類→直した種類"
        types_from_prefix: dict[str, str] = {}

        def note_prefix_type(label: PlanLabel, kind: str, member_type: str | None) -> None:
            ai_type = _AI_KIND_TO_TYPE.get(kind)
            if label.schedule_type not in _TYPES_FROM_SCHEDULE and member_type != ai_type:
                types_from_prefix[label.symbol] = f"{ai_type}→{member_type}"

        column_labels: set[int] = set()
        column_name_conflicts: list[str] = []
        for label in labels:
            answer = answers.get(label.index)
            if self._answer_state(label, answer, image_size) != "member":
                continue
            column_kind = str(answer.get("t") or "").upper()
            if self._member_type(label, column_kind) != "COL":
                continue
            note_prefix_type(label, column_kind, "COL")
            a, b = self._point(answer.get("a")), self._point(answer.get("b"))
            cx, cy = (a[0] + b[0]) / 2 * width_px, (a[1] + b[1]) / 2 * height_px
            gx, gy = self._snap(cx, x_lines, tolerance * 2), self._snap(cy, y_lines, tolerance * 2)
            column_labels.add(label.index)
            if label.schedule_type is None:
                unknown_symbols.add(label.symbol)
            evidence_label = {"text": label.text, "x": label.x, "y": label.y}
            existing = next((c for c in columns if gx is not None and gy is not None
                             and (c.get("grid_x"), c.get("grid_y")) == (gx.label, gy.label)), None)
            if existing is not None:
                if "name" in existing["input_evidence"]["unresolved_fields"]:
                    existing["name"] = label.symbol
                    existing["input_evidence"].update({"source_text": label.text, "unresolved_fields": [],
                                                       "label": evidence_label})
                elif normalize_symbol(existing["name"]) != normalize_symbol(label.symbol):
                    # 柱の符号の図と、伏図の符号が違う。伏図に書かれた符号を使い、食い違いを件数に出す
                    column_name_conflicts.append(f"{existing['grid_location']}（{existing['name']}→{label.symbol}）")
                    existing["name"] = label.symbol
                    existing["input_evidence"].update({"source_text": label.text, "label": evidence_label})
                continue
            column = {
                "type": "COL", "name": label.symbol, "width": None, "depth": None, "height": None,
                "_x": gx.position if gx else world_x(cx), "_y": gy.position if gy else world_y(cy),
                "confidence": 0.5,
                "bbox_2d": [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])],
                "input_evidence": {"source_text": label.text, "unresolved_fields": [], "placement": {},
                                   "label": evidence_label},
            }
            if gx is not None and gy is not None:
                column.update({"grid_x": gx.label, "grid_y": gy.label, "grid_location": f"{gx.label}-{gy.label}"})
                column["input_evidence"]["placement"] = {"grid_x": gx.label, "grid_y": gy.label}
                seen_columns.add((gx.label, gy.label))
            else:
                column["grid_location"] = label.text
            columns.append(column)
        # 柱の符号の図にはあるのに、この伏図の読取では柱にならなかった交点（この階に無い柱か、読み落とし）。
        # 伏図の通り芯にある交点だけを数える（符号の図の方が広い時に、関係の無い交点を数えない）
        columns_only_in_key: list[str] = []
        for key in sorted(column_marks or {}):
            key_x, _, key_y = key.partition("/")
            gx, gy = x_by_label.get(normalize_symbol(key_x)), y_by_label.get(normalize_symbol(key_y))
            if gx is None or gy is None or (gx.label, gy.label) in seen_columns:
                continue
            if window is not None and not window.keeps(zone_pixel(gx.pixel, gy.pixel)):
                continue        # 拾う工区の外の交点（読まなかった。columns_skipped に数えた交点と同じ所）
            mark = column_marks[key]
            if normalize_symbol(mark) in steel_symbols:
                # 鉄骨の柱は AI に柱として答えさせていない（読み落としではない）。型枠の対象外として数える。下に RC の台が
                # あれば台を足す（台のある交点は、梁の両端を決める支えの交点に入れる）
                steel_columns.append(mark)
                if add_pedestal(gx, gy, mark):
                    seen_columns.add((gx.label, gy.label))
            else:
                columns_only_in_key.append(f"{gx.label}-{gy.label}")
        columns_off_grid = sorted(set(columns_off_grid))     # 同じ交点の名前の 2 つ目の答えは数えない
        if not columns:
            return _failure("E_LABEL_READING_NO_COLUMNS")
        unnamed_columns = [c["grid_location"] for c in columns if "name" in c["input_evidence"]["unresolved_fields"]]
        anchor = min(columns, key=lambda c: (round(c["_y"], 3), -c["_x"]))
        anchor["is_anchor"] = True
        anchor_x, anchor_y = anchor["_x"], anchor["_y"]

        pad = 0.004
        label_reach = LABEL_GRID_REACH * max(width_px, height_px)
        beams_on_grid_by_label = 0
        # 大梁・基礎梁の両端を符号の文字・通り芯・支え（柱）から決める（ER-DRW-36・決定 28）。決めた本数と、
        # 決めずに今の AI の読みに回した本数（旗の種類ごと）
        beam_ends_decided = 0
        beam_ends_changed = 0
        beam_end_flags: dict[str, int] = {}
        supports = set(seen_columns)    # 柱の答えがある交点（鉄骨の柱・工区の外の柱も支え）

        def label_span(label: PlanLabel) -> tuple[str, GridLine, GridLine, GridLine] | str:
            """符号の文字から、梁の向き・載る通り芯・両端の支えの通り芯を返す。決まらない時は旗の種類（文字）を返す。

            向きは文字の向き（縦書き＝Y 方向）。載る通り芯は、文字に一番近い向きの合う通り芯（LABEL_END_REACH_M 以内）。
            両端は、その通りの上で文字をはさむ隣どうしの、柱のある交点（柱の無い交点は越える）"""
            direction = "Y" if label.vertical else "X"
            if direction == "X":
                runs, alongs, run_px, along_px, to_world = y_lines, x_lines, label.y * height_px, label.x * width_px, world_y
            else:
                runs, alongs, run_px, along_px, to_world = x_lines, y_lines, label.x * width_px, label.y * height_px, world_x
            run = min(runs, key=lambda line: (abs(line.pixel - run_px), line.label), default=None)
            if run is None or abs(to_world(run_px) - run.position) > LABEL_END_REACH_M:
                return "label_far_from_grid"

            def held(line: GridLine) -> bool:
                return ((line.label, run.label) if direction == "X" else (run.label, line.label)) in supports

            lower = [line for line in alongs if line.pixel < along_px and held(line)]
            upper = [line for line in alongs if line.pixel > along_px and held(line)]
            if not lower or not upper:
                return "no_support_side"
            return (direction, run, max(lower, key=lambda line: line.pixel), min(upper, key=lambda line: line.pixel))

        # 同じ区間に大梁・基礎梁の符号が 2 つある時は、どちらの梁かを決めない（両方に旗）
        span_labels: dict[tuple[str, str, str, str], int] = {}
        label_spans: dict[int, tuple[str, GridLine, GridLine, GridLine] | str] = {}
        for label in labels:
            if label.index in column_labels or is_small_beam_symbol(label.symbol):
                continue
            answer = answers.get(label.index)
            if self._answer_state(label, answer, image_size) != "member":
                continue
            if self._member_type(label, str(answer.get("t") or "").upper()) not in LABEL_SNAP_TYPES:
                continue
            span = label_span(label)
            label_spans[label.index] = span
            if not isinstance(span, str):
                key = (span[0], span[1].label, span[2].label, span[3].label)
                span_labels[key] = span_labels.get(key, 0) + 1

        def ends_by_label(label: PlanLabel, direction: str, on_line: GridLine | None, line_px: float,
                          across_lines: list[GridLine], first: GridLine | None,
                          last: GridLine | None) -> tuple[GridLine, GridLine, GridLine] | str:
            """符号から決めた通りと両端。AI の読みと食い違う・決まらない時は旗の種類を返す（今の AI の読みのまま置く）"""
            span = label_spans.get(label.index, "label_far_from_grid")
            if isinstance(span, str):
                return span
            label_direction, run, low, high = span
            if label_direction != direction:
                return "direction_disagrees"
            if span_labels.get((label_direction, run.label, low.label, high.label), 0) > 1:
                return "two_labels_in_span"
            nearest_to_line = min(across_lines, key=lambda line: (abs(line.pixel - line_px), line.label), default=None)
            if (on_line or nearest_to_line) is None or (on_line or nearest_to_line).label != run.label:
                return "line_disagrees"
            # AI の端が通り芯に付いていて、それが支えと違う（柱の読み落とし・受ける梁の疑い）時は決めない
            if (first is not None and first.label != low.label) or (last is not None and last.label != high.label):
                return "ends_disagree"
            return run, low, high

        def place_line(base: dict[str, Any], a: tuple[float, float], b: tuple[float, float],
                       label: PlanLabel | None = None) -> bool:
            """梁・壁の両端（画像上の位置）から、通り芯上の位置・長さ・図面の上の枠を base に入れる。短すぎれば False。

            label を渡すと（両端が通りに付いた大梁・基礎梁）、線が吸着の幅で通り芯に付かない時に符号の文字から芯の通りを決める"""
            nonlocal beams_on_grid_by_label, beam_ends_decided, beam_ends_changed
            ax, ay, bx, by = a[0] * width_px, a[1] * height_px, b[0] * width_px, b[1] * height_px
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
                return False
            on_line = self._snap(across, across_lines, tolerance)
            first, last = self._snap(start, along_lines, tolerance), self._snap(end, along_lines, tolerance)
            if label is not None:
                decided = ends_by_label(label, direction, on_line, across, across_lines, first, last)
                if isinstance(decided, str):
                    beam_end_flags[decided] = beam_end_flags.get(decided, 0) + 1
                    base["input_evidence"]["end_check"] = decided
                else:
                    run, low, high = decided
                    beam_ends_decided += 1
                    if first is None or last is None:
                        # AI の端の位置は区間の手がかりだけにし、両端は支えの通り芯にする（AI の読んだ端は残す）
                        beam_ends_changed += 1
                        base["input_evidence"]["ends_from_label"] = {
                            "grid": run.label, "from": low.label, "to": high.label,
                            "read_ends_m": [round(to_world_along(start), 3), round(to_world_along(end), 3)]}
                    if on_line is None:
                        beams_on_grid_by_label += 1
                        base["input_evidence"]["grid_from_label"] = {
                            "grid": run.label, "read_offset_m": round(to_world_across(across) - run.position, 3)}
                    on_line, first, last = run, low, high
            if (on_line is None and label is not None and first is not None and last is not None
                    and first.label != last.label):
                label_px = label.y * height_px if direction == "X" else label.x * width_px
                on_line = self._snap_by_label(across, label_px, across_lines, label_reach)
                if on_line is not None:
                    beams_on_grid_by_label += 1
                    # AI が読んだ線の位置は捨てずに残す（通り芯からの離れ・実寸 m。黙って捨てない）
                    base["input_evidence"]["grid_from_label"] = {
                        "grid": on_line.label, "read_offset_m": round(to_world_across(across) - on_line.position, 3)}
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
                low_w, high_w = sorted((first.position, last.position))
                along_world = (first.position + last.position) / 2
            else:
                low_w, high_w = sorted((to_world_along(start), to_world_along(end)))
                base["length_m"] = round(high_w - low_w, 2)
                along_world = (low_w + high_w) / 2
                base["confidence"] = min(base["confidence"], 0.5)
                # 通り芯に付かなかった端（実寸の低い側・高い側。Y は画像の上が実寸の高い側）。支えを越えた端を止めるのに使う
                # （ER-DRW-37）。両端が同じ通り芯に付いた時は、どちらも付いていないとみなす
                same = first is not None and last is not None
                free = (first is None or same, last is None or same)
                base["_free_ends"] = free if to_world_along(start) <= to_world_along(end) else free[::-1]
            # 梁・壁の芯の線分（実寸）。床板の区画を求めるのに使う
            base["_segment"] = Segment(direction, across_world, low_w, high_w)
            if direction == "X":
                base["_x"], base["_y"] = along_world, across_world
                base["bbox_2d"] = [min(a[0], b[0]), max(0.0, across / height_px - pad),
                                   max(a[0], b[0]), min(1.0, across / height_px + pad)]
            else:
                base["_x"], base["_y"] = across_world, along_world
                base["bbox_2d"] = [max(0.0, across / width_px - pad), min(a[1], b[1]),
                                   min(1.0, across / width_px + pad), max(a[1], b[1])]
            return True

        # --- 符号つきの部材 ---
        members: list[dict[str, Any]] = []
        not_member: list[str] = []
        not_member_labels: list[PlanLabel] = []
        unplaced: list[PlanLabel] = []
        mismatch_indexes: set[int] = set()
        beam_tops_from_notes = 0
        beam_tops_special = 0
        # 床板の符号（AI の答えが使えなかったものも含む）。梁で囲まれた区画の名前に使う
        slab_labels: list[tuple[PlanLabel, dict[str, Any] | None]] = []
        for label in labels:
            if label.index in column_labels:
                continue        # 柱の符号（上で柱の名前にした）
            answer = answers.get(label.index)
            state = self._answer_state(label, answer, image_size)
            if state == "not_member":
                # 通り芯・凡例・鉄骨・部材の種類でない文字
                not_member.append(label.text)
                not_member_labels.append(label)
                continue
            if state != "member":
                if state == "mismatch":
                    mismatch_indexes.add(label.index)
                unplaced.append(label)
                if label.schedule_type == "SLB":
                    slab_labels.append((label, None))
                continue
            kind = str(answer.get("t") or "").upper()
            member_type = self._member_type(label, kind)
            note_prefix_type(label, kind, member_type)
            if label.schedule_type is None:
                unknown_symbols.add(label.symbol)
            a, b = self._point(answer.get("a")), self._point(answer.get("b"))
            ax, ay, bx, by = a[0] * width_px, a[1] * height_px, b[0] * width_px, b[1] * height_px
            base = {
                "type": member_type, "name": label.symbol, "width": None, "depth": None, "height": None,
                "confidence": 0.6,
                "input_evidence": {"source_text": label.text, "unresolved_fields": [],
                                   "placement": {},
                                   # 符号の文字の位置（頁に対する割合）。部材の位置がこの文字と合うことを点検済み
                                   "label": {"text": label.text, "x": label.x, "y": label.y}},
            }
            if member_type == "FND":
                # 独立基礎: 範囲の中心を通り芯の交点へ寄せる（寄らなければ図面上の位置のまま）。寸法は符号表から
                cx, cy = (ax + bx) / 2, (ay + by) / 2
                gx, gy = self._snap(cx, x_lines, tolerance * 2), self._snap(cy, y_lines, tolerance * 2)
                base.update({
                    "_x": gx.position if gx else world_x(cx), "_y": gy.position if gy else world_y(cy),
                    "bbox_2d": [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])],
                })
                if gx is not None and gy is not None:
                    base.update({"grid_x": gx.label, "grid_y": gy.label, "grid_location": f"{gx.label}-{gy.label}"})
                    base["input_evidence"]["placement"] = {"grid_x": gx.label, "grid_y": gy.label}
                else:
                    base["confidence"] = 0.5
                members.append(base)
                continue
            if member_type == "SLB":
                left, right = sorted((world_x(ax), world_x(bx)))
                low, high = sorted((world_y(ay), world_y(by)))
                if right - left < 0.05 or high - low < 0.05:
                    unplaced.append(label)
                    slab_labels.append((label, None))
                    continue
                base.update({
                    "width": round(right - left, 3), "depth": round(high - low, 3),
                    "_x": (left + right) / 2, "_y": (low + high) / 2,
                    "bbox_2d": [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])],
                })
                members.append(base)
                slab_labels.append((label, base))
                continue
            snap_label = (label if member_type in LABEL_SNAP_TYPES and not is_small_beam_symbol(label.symbol)
                          else None)
            base["_kind"] = kind
            if not place_line(base, a, b, snap_label):
                unplaced.append(label)
                continue
            if member_type in ("GIR", "BEM", "FGB"):
                # 梁の天端: 注記に数値で書かれている時だけ入れる（「水勾配による」などは入れない＝未解決のまま）
                top = beam_top_for(plan_notes, label.text, floor_name)
                if top is not None:
                    base["input_evidence"]["level"] = {
                        "reference": "top", "value_m": top["value_m"], "datum": "floor",
                        "source_text": top["source_text"]}
                    beam_tops_from_notes += 1
                elif beam_top_is_special(plan_notes, label.text, floor_name):
                    # 括弧つき・数つきの符号（天端がほかと違う印）で、数値の決まりが無い。既定を入れず、人が決める
                    # （読取確認が reading_checks.LEVEL_SPECIAL として表示する）
                    base["input_evidence"]["unresolved_fields"].append("level.special")
                    beam_tops_special += 1
            members.append(base)

        # 通り芯に付かなかった梁の端が何にも載らず支えを越えていれば、最後に横切った支えで止める（ER-DRW-37）
        beam_ends_trimmed = trim_dangling_ends(members, columns)
        # 支えに届かない端は、同じ通り芯の間の次の支えまで延ばす（ER-DRW-38）
        beam_ends_extended = extend_short_ends(
            members, columns, {"X": [line.position for line in x_lines], "Y": [line.position for line in y_lines]})

        # --- 床板: 梁で囲まれた区画から作る（符号の無い区画は注記の既定の符号） ---
        # 区画を仕切るのは梁だけ（壁は床板の下にあり、梁の無い所では床板を切らない）
        segments = [member["_segment"] for member in members if "_segment" in member and member["type"] != "WAL"]
        # 閉じた区画と、閉じない区画（床板の候補にしない所）の数と面積。黙って捨てない（2026-11-12・計画の追記 9）
        bays, open_regions = find_bays_and_open_regions(segments)
        to_pixel = (lambda value: self._pixel(value, x_lines, mm_per_pixel, "X"),
                    lambda value: self._pixel(value, y_lines, mm_per_pixel, "Y"))
        bay_boxes = [self._bay_box(bay, to_pixel, image_size) for bay in bays]
        # 区画ごとの床の有無と、符号の書かれていない壁を、AI に 1 回で聞く（短い答え）。
        # 聞けなかった時は、区画をすべて床板として入れ、確かめていないことを警告に出す（頁は失敗にしない）
        bay_kinds: dict[int, str] | None = None
        wall_info: dict[str, Any] = {"walls_without_symbol": 0, "default_wall_symbol": None, "region_requests": 0}
        if settings.LABEL_READING_REGION_CHECK and hasattr(ai_service, "read_plan_regions"):
            if progress is not None:
                await progress.report("AI_EXTRACT", 45, "AIが床の無い区画（吹抜け・階段）と、符号の無い壁を確かめています")
            regions_answer = await ai_service.read_plan_regions(page_png, [
                {"i": index, "x0": round(box[0], 3), "y0": round(box[1], 3), "x1": round(box[2], 3), "y1": round(box[3], 3)}
                for index, box in enumerate(bay_boxes)])
            wall_info["region_requests"] = 1
            if regions_answer.get("success"):
                bay_kinds = {item["i"]: str(item.get("k") or "").upper()
                             for item in regions_answer.get("bays") or []
                             if isinstance(item, dict) and isinstance(item.get("i"), int)}
                wall_info.update(self._unlabelled_walls(
                    regions_answer.get("walls") or [], members, plan_notes, place_line, self._point))
            else:
                logger.warning("区画の床の有無・符号の無い壁の読取に失敗: %s", regions_answer.get("error_code"))
        wall_info["region_check"] = ("done" if bay_kinds is not None
                                     else "failed" if wall_info["region_requests"] else "off")
        for member in members:
            member.pop("_segment", None)
            member.pop("_free_ends", None)
            member.pop("_kind", None)
        slab_info = self._slabs_from_bays(
            bays, bay_boxes, bay_kinds, slab_labels, members, unplaced, words, plan_notes,
            to_world=(world_x, world_y), size=image_size,
            grid_extent=(min(line.position for line in x_lines), max(line.position for line in x_lines),
                         min(line.position for line in y_lines), max(line.position for line in y_lines)))
        slab_info.update(bay_open_regions=open_regions["regions"], bay_open_area=open_regions["area_m2"],
                         bay_grid_too_small=open_regions["grid_too_small"])
        mismatched = sum(1 for label in unplaced if label.index in mismatch_indexes)

        # --- 高さの基準: 図面から決まらなかった部材に既定を入れる（括弧つきで決まりの無い梁は除く） ---
        default_levels = 0
        for member in columns + members:
            if "level.special" not in member["input_evidence"]["unresolved_fields"] and apply_default_level(member):
                default_levels += 1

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
            "labels": len(labels), "grid_labels_dropped": len(all_labels) - len(labels) - len(out_of_zone),
            "answered": len(answers), "members": len(members), "columns": len(columns),
            "columns_without_symbol": len(unnamed_columns), "columns_without_symbol_at": unnamed_columns[:50],
            "column_key_used": bool(column_marks),
            "steel_columns": len(steel_columns), "steel_column_symbols": sorted(set(steel_columns)),
            # 鉄骨の柱の下に塗りの四角があり、図から計った大きさの RC の台として足した交点（ER-DRW-39・寸法は仮）
            "pedestals_added": {"count": len(pedestals_added), "at": pedestals_added[:MAX_LISTED]},
            "columns_only_in_key": len(columns_only_in_key), "columns_only_in_key_at": columns_only_in_key[:50],
            "columns_named_by_label": len(column_labels),
            "column_name_conflicts": column_name_conflicts[:MAX_LISTED],
            "column_name_conflict_count": len(column_name_conflicts),
            # AI が答えた柱のうち、通り芯の名前がこの頁に無く柱にしなかった数と、その名前（C0 (3)）
            "column_answers_off_grid": len(columns_off_grid),
            "column_answers_off_grid_at": columns_off_grid[:MAX_LISTED],
            # 使わなかった AI の答え（聞いていない番号・同じ番号の 2 つ目・形の違う答え。C0 (3)）
            "answers_outside_request": stray[0],
            "not_member": len(not_member), "unplaced": len(unplaced),
            "unplaced_symbols": sorted({label.text for label in unplaced})[:MAX_LISTED],
            "unplaced_symbol_count": len({label.text for label in unplaced}),
            # 置けなかった符号の文字の位置（頁に対する割合）。人が図面のどこを見ればよいかを示す
            "unplaced_labels": [{"symbol": label.text, "x": label.x, "y": label.y} for label in unplaced[:200]],
            "position_mismatch": mismatched, "rechecked": len(suspects), "recheck_fixed": recheck_fixed,
            "beam_tops_from_notes": beam_tops_from_notes, "beam_tops_special": beam_tops_special,
            # 線が吸着の幅で通り芯に付かず、符号の文字から芯の通りを決めた大梁・基礎梁の本数（計画 §17）
            "beams_on_grid_by_label": beams_on_grid_by_label,
            # 両端を符号の文字・通り芯・柱から決めた大梁・基礎梁（ER-DRW-36）。changed は AI の端が通り芯に付かず、
            # 支えの通り芯にした本数。flags は決めずに今の AI の読みのまま置いた本数（旗の種類ごと）
            "beam_ends_by_label": {"decided": beam_ends_decided, "changed": beam_ends_changed,
                                   "flags": dict(sorted(beam_end_flags.items()))},
            # 通り芯に付かなかった端が何にも載らず、最後に横切った支えの芯で止めた梁の端（ER-DRW-37・読んだ端を残す）
            "beam_ends_trimmed": {"count": len(beam_ends_trimmed), "ends": beam_ends_trimmed[:100]},
            # 支えに届かず越えた支えも無い端を、同じ通り芯の間の次の支えの芯まで延ばした梁の端（ER-DRW-38・読んだ端を残す）
            "beam_ends_extended": {"count": len(beam_ends_extended), "ends": beam_ends_extended[:100]},
            "default_levels": default_levels,
            # 符号表にある符号なのに、AI が部材でないと答えたもの（凡例・別の小さな図の文字か、読み違い）
            "not_member_in_schedule": [{"symbol": label.text, "x": label.x, "y": label.y}
                                       for label in not_member_labels if label.in_schedule][:100],
            "not_member_in_schedule_count": sum(1 for label in not_member_labels if label.in_schedule),
            # 符号ごとの行き先の本数（切り詰めない・2026-11-20 C0 (2)）。見張りが頁の符号の語の本数と、部材＋理由つきの記録の
            # 本数を突き合わせる（1 本でも部材があれば済みとしない）。AI が部材でないと答えた（凡例・表・別の図の文字）・
            # 置けなかった（読めない・位置の食い違い）・通り芯と同じ綴りで AI に聞かなかった符号
            "symbol_fates": symbol_fates(not_member_labels, unplaced,
                                         [label for label in all_labels
                                          if label.index not in asked and label.index not in skipped_indexes],
                                         out_of_zone),
            **slab_info, **wall_info,
            "symbols_not_in_schedule": sorted(unknown_symbols)[:100],
            "symbols_not_in_schedule_count": len(unknown_symbols),
            "types_from_symbol_prefix": dict(sorted(types_from_prefix.items())[:100]),
            "types_from_symbol_prefix_count": len(types_from_prefix),
            "requests": 1 + label_requests + wall_info["region_requests"],
            **grid_info,
        }
        if work_zone is not None:
            # 拾う工区で読む範囲を絞った頁（絞らなかった時はその理由）。取込の記録と見張りが読む（黙って捨てない）
            reading["work_zone_read"] = {
                **(window.to_json() if window is not None else {"zone": work_zone.selected,
                                                                "boundary": work_zone.grid}),
                "narrowed": window is not None, "note": window_note,
                "labels_skipped": len(out_of_zone),
                "symbols_skipped": sorted({label.text for label in out_of_zone})[:MAX_LISTED],
                "columns_skipped": len(columns_out_of_zone), "columns_skipped_at": columns_out_of_zone[:MAX_LISTED]}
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
