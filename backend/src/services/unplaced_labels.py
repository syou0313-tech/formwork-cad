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

import math
import re
import unicodedata
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping
from uuid import uuid4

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

# 符号だけで 1 語になっている文字（label_anchored_extraction_service.SYMBOL_PATTERN と同じ形）
_LABEL_TEXT = re.compile(r"^[\[<【(〔〈]?([A-Za-z]{1,4}\d{1,3}[A-Za-z]{0,2})[\]>】)〕〉]?$")
_BRACKETS = re.compile(r"^[\[<【(〔〈]|[\]>】)〕〉]$")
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
PAGE_MATCH = 0.003      # 対象外の印と文字を同じ位置とみなす幅（頁に対する割合。A1 の長辺で約 2.5mm）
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
    normalized = unicodedata.normalize("NFKC", str(text or "")).strip()
    match = _LABEL_TEXT.match(normalized)
    if match:
        return match.group(1)
    return ""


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


def types_for_floor(rows: Iterable[Any], floor_scope: str | None, common_scope: str) -> dict[str, set[str]]:
    """符号表の行 → {正規化した符号: この階での種類の集合}。

    断面の引き当てと同じ順で見る: その階の行 ＞ 共通の行 ＞ ほかの階の行。
    同じ符号が、階によって鉄骨だったりコンクリートだったりする図面で、この階の種類で理由を決めるため。
    """
    by_scope: dict[str, dict[str, set[str]]] = {}
    for row in rows:
        symbol = normalize_symbol(str(getattr(row, "symbol", "") or ""))
        kind = getattr(row, "member_type", None)
        if symbol and isinstance(kind, str) and kind:
            by_scope.setdefault(symbol, {}).setdefault(str(getattr(row, "floor_scope", "") or common_scope), set()).add(kind)
    result: dict[str, set[str]] = {}
    for symbol, scopes in by_scope.items():
        if floor_scope and floor_scope in scopes:
            result[symbol] = set(scopes[floor_scope])
        elif common_scope in scopes:
            result[symbol] = set(scopes[common_scope])
        else:
            result[symbol] = set().union(*scopes.values())
    return result


def schedule_labels(
    members: list[Mapping[str, Any]], words: list[Mapping[str, Any]], overlay: Mapping[str, Any] | None,
    schedule_types: Mapping[str, set[str]], grid_names: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """符号表のある案件の、部材になっていない符号（理由つき）。

    members: この階の部材（外した部材を除く）。words: 頁の文字。overlay: 部材の座標 → 頁の位置の対応。
    schedule_types: {正規化した符号: 種類の集合}。grid_names: 通り芯の名前（符号の形をしているので候補から外す）。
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
    near = max(NEAR_M, NEAR_PAGE / min(abs(x_scale), abs(y_scale)))
    rects = [_rect(member) for member in members]
    min_x = min(r[0] for r in rects) - near
    max_x = max(r[1] for r in rects) + near
    min_y = min(r[2] for r in rects) - near
    max_y = max(r[3] for r in rects) + near
    by_name: dict[str, list[tuple[Mapping[str, Any], tuple[float, float, float, float]]]] = {}
    for member, rect in zip(members, rects):
        by_name.setdefault(normalize_symbol(str(member.get("name") or "")), []).append((member, rect))
    grids = {normalize_symbol(str(name)) for name in grid_names if name}

    found: list[dict[str, Any]] = []
    for word in words or []:
        box = word.get("bbox_2d")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        symbol = bare_symbol(word.get("text"))
        if not symbol:
            # 符号表にある符号は、符号の形でなくても候補にする（「TC」「階段A」など）。1 文字の符号は候補にしない
            # （鉄骨の表の「A」「C」「G」が、通り芯や断面の記号の 1 文字に当たって、1 つの階で 60 か所を超えた。
            # 2026-11-11 実測）
            text = unicodedata.normalize("NFKC", str(word.get("text") or "")).strip()
            symbol = _BRACKETS.sub("", _BRACKETS.sub("", text))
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
        same = by_name.get(key, [])
        if any(math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1)) <= near for _, (x0, x1, y0, y1) in same):
            continue
        if types is None:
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
            "reason": reason, "reason_text": REASON_TEXT[reason],
            "schedule_types": sorted(types) if types else [],
        })
    found.sort(key=lambda item: (item["reason"], normalize_symbol(item["symbol"]), item["page_y"], item["page_x"]))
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


def _matches(entry: Mapping[str, Any], item: Mapping[str, Any], floor_id: str, drawing_id: str | None,
             page: int | None) -> bool:
    if entry.get("floor_id") != floor_id or normalize_symbol(entry.get("symbol") or "") != normalize_symbol(item["symbol"]):
        return False
    # 別の図面・別の頁から読み直した階には、前の図面の印を当てない（位置の意味が変わる）
    if entry.get("drawing_id") != drawing_id or entry.get("page") != page:
        return False
    if entry.get("scope") == "symbol":
        return True
    px, py = entry.get("page_x"), entry.get("page_y")
    if isinstance(px, bool) or isinstance(py, bool) or not isinstance(px, (int, float)) or not isinstance(py, (int, float)):
        return False
    return abs(float(px) - item["page_x"]) <= PAGE_MATCH and abs(float(py) - item["page_y"]) <= PAGE_MATCH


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


def new_dismissal(
    *, floor_id: str, drawing_id: str | None, page: int | None, symbol: str, all_same_symbol: bool,
    page_x: float | None, page_y: float | None, reason: str, user_id: str,
    candidates: list[Mapping[str, Any]],
) -> dict[str, Any]:
    """対象外の印を 1 つ作る。今の候補にある符号だけを受ける（無い符号・無い位置の印は作らない）"""
    text = unicodedata.normalize("NFKC", str(reason or "")).strip()
    if not text:
        raise DismissalError("対象外にする理由を入れてください")
    if len(text) > MAX_REASON:
        raise DismissalError(f"理由は {MAX_REASON} 文字までです")
    key = normalize_symbol(str(symbol or ""))
    same = [item for item in candidates if normalize_symbol(item["symbol"]) == key]
    if not key or not same:
        raise DismissalError("この符号は、部材になっていない符号の一覧にありません（画面を読み直してください）")
    entry: dict[str, Any] = {
        "id": uuid4().hex, "floor_id": floor_id, "drawing_id": drawing_id, "page": page,
        "symbol": same[0]["symbol"], "scope": "symbol" if all_same_symbol else "label",
        "reason": text, "by": user_id, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if not all_same_symbol:
        if (isinstance(page_x, bool) or isinstance(page_y, bool) or not isinstance(page_x, (int, float))
                or not isinstance(page_y, (int, float)) or not math.isfinite(page_x) or not math.isfinite(page_y)):
            raise DismissalError("符号の位置が指定されていません")
        hit = next((item for item in same if abs(item["page_x"] - float(page_x)) <= PAGE_MATCH
                    and abs(item["page_y"] - float(page_y)) <= PAGE_MATCH), None)
        if hit is None:
            raise DismissalError("この位置の符号は、部材になっていない符号の一覧にありません（画面を読み直してください）")
        entry["page_x"], entry["page_y"] = hit["page_x"], hit["page_y"]
    return entry


def summary(open_items: list[Mapping[str, Any]], closed: list[Mapping[str, Any]]) -> dict[str, Any]:
    """理由ごとの件数（決めていないもの）と、対象外にした件数"""
    counts = {REASON_NOT_READ: 0, REASON_NOT_IN_SCHEDULE: 0, REASON_STEEL: 0}
    for item in open_items:
        counts[item["reason"]] = counts.get(item["reason"], 0) + 1
    return {"by_reason": counts,
            # 人が決める必要があるのは、鉄骨（既定で対象外）を除いたもの
            "needs_decision": counts[REASON_NOT_READ] + counts[REASON_NOT_IN_SCHEDULE],
            "dismissed": len(closed)}
