"""図ごとの読みの値を、値の契約（出どころ・状態）にして部材の値に結ぶ（板 T-M0 の (2)・決定 23・2026-11-30）。

取込の道（符号の位置・断面リスト・通りの間の寸法）が部材を作り、図ごとの読み（reading/sections.py）は断面図・詳細図・
軸組図から通りごとの壁の厚さ・長さ・高さを読む。2 本の道を 1 本にする最初のまとまりとして、図ごとの読みの値を
ContractValue（出どころ＝図面・頁・頁の位置・読んだ図と通り）にし、同じ通りに立つ壁の部材の値の候補として結ぶ。

- 状態: 縮尺が確定し、図から計る細かさが足りて、線で縁を裏付けた候補は「導出」（derived）。確かめに回した物
  （縮尺が仮・細かさが足りない・線の裏付けが無い・種類が仮など）で推奨の値がある物は「既定」（default・仮の値・
  理由つき）。推奨の値の無い物（縮尺が決まらない・計れなかった）は値を作らない（黙って値を作らない）。
- 結び方: 線の部材（壁）は、進む向きと直交する通り（X 方向の壁は grid_y、Y 方向の壁は grid_x）に立つ。図ごとの読みの
  形は、その図が切る通り（grid）の上の形。名前が同じ通りの値だけを結ぶ（文字の正規化は NFKC・大文字・空白を除く）。
  図の頁の階が部材の階と同じ時だけ「階まで合う」とし、食い違いの判定はそれだけで行う（断面図の頁は階を持たないので、
  候補として並べるだけ）。
- 部材の値は書き換えない（選んだ値の種類を部材の値へ渡すのは次のまとまり）。数量は変わらない。
- 項目: 断面図・詳細図の形の横の幅は壁の厚さ（部材の、進む向きと直交する横の寸法）、軸組図の横の幅は通りに沿った長さ
  （進む向きの寸法）、縦の高さは高さ。
"""
from __future__ import annotations

from collections import defaultdict
import math
import unicodedata
from typing import Any, Iterable, Mapping

from pydantic import ValidationError

from src.services.value_contract import MAX_ITEMS, Candidate, ContractValue

SETTING_SECTIONS = "section_readings"       # reading/sections.py と同じ鍵（読みの部品を読み込まずに引く）
WALL_TYPES = ("WAL", "HRW")                 # 図ごとの読みの形（腰壁・立上り・パラペット・壁）を結ぶ部材の種類
VALUE_KEYS = {"thickness_mm": "thickness", "length_mm": "length", "height_mm": "height"}
SUGGESTED_KEYS = {"suggested_thickness_mm": "thickness", "suggested_length_mm": "length", "suggested_height_mm": "height"}
AGREE_MM = 5.0                              # 同じ値とみなす差（図から計った値の 1 画素の誤差の半分・ER-DRW-43 の 10mm の半分）
KIND_NAMES = {"low_wall": "腰壁", "upstand": "立上り", "parapet": "パラペット", "wall": "壁", "opening": "開口"}
REASON_NAMES = {
    "drawn_too_coarse": "図から計る細かさが足りない（仮）",
    "missing_line_support": "形の縁を線で裏付けられない（仮）",
    "kind_provisional": "種類が仮",
    "kind_unknown": "種類が分からない",
    "too_narrow_to_verify": "細すぎて縁を裏付けられない（仮）",
}


def grid_key(name: Any) -> str | None:
    """通りの名前の比べ方（全角・小文字・空白の違いを同じにする）"""
    if not isinstance(name, str):
        return None
    text = unicodedata.normalize("NFKC", name).upper().replace(" ", "")
    return text or None


def _ratio_box(page_bbox: Any, page_size: Any) -> dict[str, Any] | None:
    """頁の点（左上が原点）の枠 → 頁に対する割合の枠。頁の大きさが無い・枠が頁の外なら None（位置は欠けにする）"""
    if not (isinstance(page_bbox, (list, tuple)) and len(page_bbox) == 4
            and isinstance(page_size, (list, tuple)) and len(page_size) == 2):
        return None
    try:
        width, height = float(page_size[0]), float(page_size[1])
        left, top, right, bottom = (float(v) for v in page_bbox)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (width, height, left, top, right, bottom)) or width <= 0 or height <= 0:
        return None
    box = {"space": "page_ratio", "left": max(0.0, left / width), "top": max(0.0, top / height),
           "right": min(1.0, right / width), "bottom": min(1.0, bottom / height)}
    return box if box["left"] < box["right"] and box["top"] < box["bottom"] else None


def _contract(item: Mapping[str, Any], field: str, value_mm: Any, entry: Mapping[str, Any],
              reason: str | None) -> ContractValue | None:
    if isinstance(value_mm, bool) or not isinstance(value_mm, (int, float)) or not math.isfinite(value_mm) or value_mm <= 0:
        return None
    evidence = item.get("evidence") if isinstance(item.get("evidence"), Mapping) else {}
    title = str(item.get("figure_title") or "").strip()
    kind = KIND_NAMES.get(str(item.get("kind")), str(item.get("kind") or ""))
    symbol = str(evidence.get("symbol") or "").strip()
    text = "・".join(part for part in (title, f"{item.get('grid')}通り" if item.get("grid") else "", kind, symbol) if part)
    source = {"drawing_id": entry.get("drawing_id"), "page": evidence.get("page") or entry.get("page"),
              "box": _ratio_box(evidence.get("page_bbox"), entry.get("page_size")), "text": text[:1024] or None}
    # 項目の名前は結ぶ時に部材の項目へ替える（厚さ・長さはどちらも長さの単位）
    payload: dict[str, Any] = {"field": "height" if field == "height" else "length", "unit": "m",
                               "value": round(float(value_mm) / 1000.0, 4), "source": source,
                               "rule": "図ごとの読み（図から計った形の寸法）"}
    if reason is None:
        payload.update(state="derived", derived_from=[{"name": "図の縮尺と形の枠", "text": text[:1024] or "図から計った"}])
    else:
        payload.update(state="default", default_name=REASON_NAMES.get(reason, reason)[:256])
    try:
        return ContractValue.model_validate(payload)
    except ValidationError:
        return None


def figure_values(settings: Mapping[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    """案件の設定の図ごとの読み → 通りの名前ごとの値の一覧（{field, contract, kind, floor_id, reason}）"""
    found: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in (settings or {}).get(SETTING_SECTIONS) or []:
        if not isinstance(entry, Mapping):
            continue
        rows = [(item, VALUE_KEYS, None) for item in entry.get("candidates") or [] if isinstance(item, Mapping)]
        rows += [(item, SUGGESTED_KEYS, str(item.get("reason") or "unknown")) for item in entry.get("questions") or []
                 if isinstance(item, Mapping)]
        for item, keys, reason in rows:
            key = grid_key(item.get("grid"))
            if key is None or item.get("kind") == "opening":     # 開口は壁の寸法でない（控除は別の段）
                continue
            for name, field in keys.items():
                contract = _contract(item, field, item.get(name), entry, reason)
                if contract is not None:
                    found[key].append({"field": field, "contract": contract, "kind": item.get("kind"),
                                       "floor_id": entry.get("floor_id"), "reason": reason})
    return dict(found)


def member_fields(member: Mapping[str, Any]) -> dict[str, str] | None:
    """壁の部材の値の項目 → 図の値の項目（厚さ・長さ・高さ）。向きが分からない部材は None（結ばない）"""
    direction = str(member.get("direction") or (_placement(member).get("direction")) or "")
    if direction == "X":
        return {"width": "length", "depth": "thickness", "height": "height"}
    if direction == "Y":
        return {"depth": "length", "width": "thickness", "height": "height"}
    return None


def _placement(member: Mapping[str, Any]) -> Mapping[str, Any]:
    ai = member.get("ai") if isinstance(member.get("ai"), Mapping) else {}
    evidence = ai.get("input_evidence") if isinstance(ai.get("input_evidence"), Mapping) else {}
    placement = evidence.get("placement")
    return placement if isinstance(placement, Mapping) else {}


def line_grid(member: Mapping[str, Any]) -> str | None:
    """線の部材が立つ通り（X 方向の部材は grid_y・Y 方向は grid_x）"""
    placement = _placement(member)
    direction = str(member.get("direction") or placement.get("direction") or "")
    key = {"X": "grid_y", "Y": "grid_x"}.get(direction)
    return grid_key(placement.get(key) or member.get(key)) if key else None


def link(member: Mapping[str, Any], field: str, value_m: float | None,
         index: Mapping[str, Iterable[Mapping[str, Any]]]) -> dict[str, Any] | None:
    """部材の値 1 つに結ぶ図ごとの読みの候補。結ぶ物が無ければ None。

    返す形: {"values": [契約の形＋agrees・floor_matched・reason], "disagrees": 階まで合う導出の値が部材の値と違うか}
    """
    if str(member.get("type")) not in WALL_TYPES:
        return None
    fields = member_fields(member)
    grid = line_grid(member)
    if fields is None or grid is None or field not in fields:
        return None
    wanted = fields[field]
    values: list[dict[str, Any]] = []
    disagrees = False
    for row in index.get(grid) or []:
        if row["field"] != wanted:
            continue
        contract: ContractValue = row["contract"].model_copy(update={"field": field})   # 部材の項目の名前で返す
        floor_matched = bool(row.get("floor_id")) and str(row.get("floor_id")) == str(member.get("floor_id"))
        agrees = (None if value_m is None
                  else abs(float(contract.value) - float(value_m)) * 1000.0 <= AGREE_MM)
        if floor_matched and agrees is False and contract.state == "derived":
            disagrees = True
        values.append({**contract.model_dump(mode="json", exclude_none=True, exclude_defaults=True),
                       "state": contract.state, "agrees": agrees, "floor_matched": floor_matched,
                       "reason": row.get("reason"), "figure_kind": row.get("kind")})
    if not values:
        return None
    return {"values": values, "disagrees": disagrees}


# --- 選んだ値の種類を部材の値へ渡す（板 T-M0 の (2) の残りと (3)・2026-12-01 第 218 回・判断表 ER-DRW-44） ---
# 渡すのは壁の厚さだけ。高さと長さは渡さない（同じ通りに腰壁と全高の壁、別の区間の壁が並ぶので、通りの名前だけでは
# どの壁の値か決まらず、偽の食い違いになる）。厚さも、階まで合う（頁の階＝部材の階）導出の値で、図の形の種類が
# 部材の種類と同じ物（壁の形 → 壁 WAL）だけを使う。
# - 取込の道の値が無い（不明）か既定（仮）で、人が直していない時: 図の値がそろっていれば、その値を部材の値にする
#   （状態は導出・出どころは図面の頁と位置）。図の値どうしが割れていれば渡さない（候補に並べるだけ）。
# - 取込の道の値がある時: 図の値が違えば食い違い（値の割れ）として確かめに回す（黙ってどちらかを選ばない）。
#   部材の ai_extracted の FIGURE_EVIDENCE_KEY に、図の値を読みとして置き、未解決の項目 field_readings.<項目>.conflict を
#   付ける。T-X0 の保留（値だけの割れ・候補の幅）と読みの確かめ（evidence_review）が、ほかの割れと同じに扱う。
FILL_VALUES = ("thickness",)                # 部材の値へ渡す値の種類
FILL_KINDS = {"wall": ("WAL",)}             # 図の形の種類 → 値を渡す部材の種類
FIGURE_EVIDENCE_KEY = "figure_reading"      # 部材の ai_extracted の鍵（図の読みとの食い違いの読み）
FILL_RULE = "図ごとの読みの壁の厚さ（階まで合う図・導出・ER-DRW-44）"


def _usable(row: Mapping[str, Any], member: Mapping[str, Any], wanted: str) -> bool:
    return (row["field"] == wanted and row["contract"].state == "derived"
            and bool(row.get("floor_id")) and str(row.get("floor_id")) == str(member.get("floor_id"))
            and str(member.get("type")) in FILL_KINDS.get(str(row.get("kind")), ()))


def _positive(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return None
    return float(value)


def plan_fill(member: Mapping[str, Any], index: Mapping[str, Iterable[Mapping[str, Any]]],
              stored: Mapping[str, ContractValue | None]) -> dict[str, Any]:
    """部材 1 つに図の値をどう渡すか（DB を読まない）。

    member: type・direction・ai（placement）・floor_id・width・depth・locked。stored: 項目 → 取込の時の値の契約（無ければ None）。
    返す形: {"fill": {項目: 契約（JSON の形）}, "conflicts": {項目: [{"value": m, "text": 出どころの文}]}}
    """
    plan: dict[str, Any] = {"fill": {}, "conflicts": {}}
    if member.get("locked") or str(member.get("type")) not in WALL_TYPES:
        return plan
    fields = member_fields(member)
    grid = line_grid(member)
    if fields is None or grid is None:
        return plan
    for field, wanted in fields.items():
        if wanted not in FILL_VALUES:
            continue
        rows = [row for row in index.get(grid) or [] if _usable(row, member, wanted)]
        if not rows:
            continue
        values = [float(row["contract"].value) for row in rows]
        split = (max(values) - min(values)) * 1000.0 > AGREE_MM
        current = _positive(member.get(field))
        contract = stored.get(field)
        same_as_import = contract is not None and (
            (current is None and contract.value is None)
            or (current is not None and _positive(contract.value) is not None
                and abs(float(contract.value) - current) * 1000.0 <= 0.5))
        replaceable = current is None or (same_as_import and contract.state in ("default", "unknown"))
        if replaceable and not split:
            chosen = rows[0]["contract"]
            previous = ([Candidate(value=current, source=contract.source if contract else None,
                                   note=f"取込の道の値（{'既定' if contract and contract.state == 'default' else '不明'}）")]
                        if current is not None else [])
            filled = chosen.model_copy(update={"field": field, "rule": FILL_RULE,
                                               "candidates": [*previous, *chosen.candidates][:MAX_ITEMS]})
            plan["fill"][field] = filled.model_dump(mode="json", exclude_defaults=True)
            continue
        if current is None:
            continue    # 値の無い部材で図の値が割れている時は渡さない（値の出どころの候補に並ぶ）
        differing = [{"value": float(row["contract"].value), "text": (row["contract"].source.text if row["contract"].source else None)}
                     for row in rows if abs(float(row["contract"].value) - current) * 1000.0 > AGREE_MM]
        if differing:
            plan["conflicts"][field] = differing
    return plan


def conflict_evidence(conflicts: Mapping[str, list[Mapping[str, Any]]]) -> dict[str, Any] | None:
    """食い違いを、部材の ai_extracted に置く読みの形（field_readings と未解決の項目）にする。無ければ None"""
    readings, unresolved = [], []
    for field, items in conflicts.items():
        axis = "local_width" if field == "width" else "local_depth"
        for item in items[:8]:
            readings.append({"field": field, "numeric_value": round(item["value"] * 1000.0, 1), "unit": "mm",
                             "axis": axis, "basis": "design", "source_scope": "referenced_view",
                             "source_text": (item.get("text") or "図ごとの読み")[:1024]})
        unresolved.append(f"field_readings.{field}.conflict")
    if not unresolved:
        return None
    return {"input_evidence": {"field_readings": readings, "unresolved_fields": unresolved}, "rule": FILL_RULE}
