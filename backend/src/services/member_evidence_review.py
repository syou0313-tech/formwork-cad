"""Item-specific drawing evidence, separate from immutable AI observations.

The pure functions never read a database. Source hydration is explicit so quantity
readers cannot accidentally trust an attestation without checking its drawing.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

RESOLUTIONS_KEY = "input_evidence_resolutions"
REVISION_KEY = "input_evidence_revision"
_TYPED_LEVEL = {"level.reference", "level.datum", "level.value_m", "level.floor_conversion"}
# 高さの基準が、図面の記載でなく既定値・決まりの無い値のままの部材（符号の一覧を使う伏図の読取が付ける印）。
#   level.assumed … 既定値（柱・壁は階の床から立ち上がる、梁と床板の天端は階の床の高さ）を入れた
#   level.special … 図面に特別な高さの印があるが、数値の決まりが無い
# 人が読取確認で採用の高さを記録し、保存済みの中心と一致した時に解決する（上の高さの項目と同じ扱い）。
# 2026-11-11: それまでは 1 件ずつ根拠の登録が要る項目に数えられ、既定値の入った数百の部材をまとめて確認できず、
# その階の数量が 1 つも出なかった（実測）。
_ASSUMED_LEVEL = {"level.assumed", "level.special"}
# 符号が読めなかった部材に入れる仮の名前（label_anchored_extraction_service の UNNAMED_*）。
# 人が符号を入れれば解決する（従来の読み方の部材は、2026-11-12 から下の「確認 C」の扱い: 人が原図と照合した印も要る）
PLACEHOLDER_NAMES = {"", "符号未入力"}
# 高さが決まらなかった部材に取込が付ける「中心の高さ」の項目（import_pipeline_service）。
# 符号の一覧を使う伏図の読取で読んだ部材では、上の高さの項目と同じく、人が読取確認で高さを入れて
# 保存済みの中心と一致した時に解決する。2026-11-11: 高さの決まりが読めなかった梁（level.special）に
# 高さを入れても、この項目だけが「1 件ずつ根拠の登録が要る項目」に残り、まとめての確認が通らなかった（実測 12 本）。
# 2026-11-12 から、従来の読み方の部材も同じ扱い（下の「確認 C」。伏図 1 枚の 69 部材すべてに付いていた）
_CENTER_LEVEL = "level.center"
# 符号の一覧を使う伏図の読取（reading_observation.source.mode == "label"）で読んだ部材の寸法の項目。
# この読み方では、寸法は伏図に書かれていない（読み落としではない）。断面は符号表、長さは通り芯と梁の区画、
# 柱・壁の高さは階の高さから入る。値が入っていて、人が読取確認で寸法を確かめた時（dimensions_checked）に解決する。
# 2026-11-11: それまでは全部材の幅・奥行・高さが「1 件ずつ根拠の登録が要る項目」になり、読取確認の
# 「まとめて確認」が通らず、数量が 1 つも出なかった（実務の構造図 2,275 部材で実測）。
# 従来の読み方（伏図から寸法を読む）で AI が読めなかった寸法は、2026-11-12 から下の「確認 C」の扱い。
_DERIVED_DIMENSIONS = {"width", "depth", "height", "dimensions.basis"}
# 2026-11-12（計画の追記 3 の確認 C・選択肢 1。翔さん承認）: 従来の読み方（伏図 1 枚・符号表なし）で読んだ部材の扱い。
# AI が「読めなかった・決まらない」と書いた項目（寸法・中心の高さ・符号と、「150+600の意味」「-900の基準」のような
# AI の申し送り）は、人が原図と見比べて確認した時に解決する:
#   寸法の項目          … 寸法と部材種別を原図と照合した印（dimensions_checked）があり、その寸法が入っている
#   中心の高さ          … 採用の高さを記録し、保存済みの中心と一致する（上の高さの項目と同じ）
#   符号                … 符号が入っていて、下の 2 つの印がある（AI が仮に入れた符号のまま通さない）
#   AI の申し送り        … 寸法の照合の印と、配置・偏心・高さ基準の照合の印（position_checked）の両方がある
# 印は、読取確認の「確認」（AI の原文を根拠に、誰がいつ確認したかを残す）か、プロパティ欄の照合のチェックで付く。
# それまでは 1 件ずつ根拠の登録が要り、伏図 1 枚（69 部材）で 469 件の登録が済むまで、その階の数量が 1 つも出なかった（実測）。
# 値が入っていない・高さが決まっていない部材は、今までどおり確認できない（入力の不足・高さの基準の確認が別に止める）。
# 次の項目は、今までどおり 1 件ずつ根拠の登録が要る（読めなかった項目ではなく、記録が食い違っている・壊れている・
# 入りきっていないことを言う項目。照合の印 1 つで片付けない）
# 専用の入力欄（高さの基準と標高・形状の補足）で解決する項目。照合の印では解決しない
_OWN_INPUT_CODES = _TYPED_LEVEL | _ASSUMED_LEVEL | {_CENTER_LEVEL, "variable_height"}
_RECORD_PROBLEMS = {
    "dimensions.same_basis_conflict", "tile.input_evidence", "dimension_candidates.truncated",
    "dimension_candidates.malformed", "unresolved_fields.malformed", "unresolved_fields.truncated",
    "input_evidence.malformed", "field_readings.malformed", "field_readings.truncated",
}
# 読取確認の行で、候補を見せて「今の値で確かめた」を押すと 1 件ずつ根拠として登録できる項目（2026-11-24 W1-e）。
# まとめての確認では片付かないのは今までどおり。ほかの記録の問題は、部材のプロパティ欄で根拠を書いて登録する
SETTLED_IN_REVIEW = {"dimensions.same_basis_conflict"}
# 値ごとの読取の記録（field_readings.<項目>.<印>）のうち、記録の問題にあたる印。同じ区分で値が食い違う・採用した値が
# 読取のどれとも合わない・入りきらなかった（field_reading_evidence.py）。ほかの印（原文・範囲・軸・値が読めなかった・
# 候補が複数ある＝ambiguous）は、読めなかった・決まらない項目として照合の印で解決する（2026-11-12 のレビューで足した）
_FIELD_READING_PROBLEMS = {"conflict", "declared_value_mismatch", "truncated"}
# 2026-11-24 第 107 回（反省の台帳 47）: 「採用の値が AI の読みと合わない」（declared_value_mismatch）は取込の時の記録に
# 残るので、人が値を読みどおりに直した後も記録の問題のまま残り、部材ごとに根拠を登録するまで階の積算が止まった
# （イエローハットで 12 部材・約 121 手）。今の値が、その項目の AI の読み（同じ記録の field_readings）のどれか、または
# 見張りの「直す」で入れた値（input_review の watch_fixed_values・watches/fixes.py）と合う時は、食い違いはもう無いので、
# 人が原図と照合した印（dimensions_checked）で解決する。どれとも合わない・読みの記録が無い時は、今までどおり 1 件ずつ。
_MISMATCH = re.compile(r"field_readings\.(width|depth|height)\.declared_value_mismatch")
_FIXED_VALUES = "watch_fixed_values"


def is_record_problem(code: str) -> bool:
    """1 件ずつ根拠の登録が要る「記録の問題」か。タイル間の食い違い（tile.<項目>。分割読取が、タイルで値が割れた項目に
    付ける。「候補の選択は食い違いの解決ではない」tiled_extraction_service）も含む"""
    if code in _RECORD_PROBLEMS or code.startswith("tile."):
        return True
    return code.startswith("field_readings.") and code.rsplit(".", 1)[-1] in _FIELD_READING_PROBLEMS


def _value(member, key, default=None):
    return member.get(key, default) if hasattr(member, "get") else getattr(member, key, default)


def _dict(raw):
    return raw if isinstance(raw, dict) else {}


def _json(raw):
    return json.dumps(raw, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))


def _positive(raw):
    return (
        isinstance(raw, (int, float))
        and not isinstance(raw, bool)
        and math.isfinite(raw)
        and raw > 0
    )


# 部材の置き場所は確かで、候補の値だけが割れている項目（2026-11-29 板 T-X0・判断表 ER-GEN-17）。同じ位置・符号で寸法の
# 違う読みが重なった（取込の重複の判定）・同じ採用区分に別の寸法候補がある・値ごとの読取で大きさが割れた。
# これだけが未解決の部材は、同じ階の全部でなく、候補の大きさまで広げた箱に接する部材だけを待たせる（quantity_validation）
VALUE_CONFLICT_CODES = frozenset((
    "member.duplicate_conflict", "dimensions.same_basis_conflict",
    *(f"field_readings.{field}.conflict" for field in ("width", "depth", "height", "length_m"))))
# 高さ（中心の高さ）だけが割れている項目。平面は確かなので、平面で重なる・接する部材を待たせる（天端が不明の部材と同じ）
LEVEL_CONFLICT_CODES = frozenset(("field_readings.pos_z.conflict",))
_SPREAD_FIELDS = ("width", "depth", "height", "length_m")


def _candidate_sources(member) -> list[dict]:
    """候補の値の出どころ（conflict_spread_m と candidate_scenarios で同じ）: 読取の根拠・別の読み・平面の読み・符号表の根拠"""
    ai = _dict(_value(member, "ai_extracted"))
    sources = [ai.get("input_evidence")]
    alternatives = ai.get("input_evidence_alternatives")
    if isinstance(alternatives, list):
        sources.extend(alternatives)
    # figure_reading: 図ごとの読みの壁の厚さが取込の値と違う時の読み（板 T-M0 の (3)・reading/figure_values.py）
    for name in ("plan_read", "schedule_evidence", "figure_reading"):
        source = _dict(ai.get(name))
        sources.extend((source.get("input_evidence"), source))
    return [raw for raw in sources if isinstance(raw, dict)]


def conflict_spread_m(member) -> float | None:
    """候補の大きさの広がり（m）。寸法候補と値ごとの読取の大きさのうち、今の値を含めた最大と最小の差の、項目ごとの最大。
    候補が 1 つも読めなければ None（広がりが分からないので、呼び出し元は同じ階の全部を待たせる）"""
    from src.services.field_reading_evidence import normalize_field_readings

    values = {field: [] for field in _SPREAD_FIELDS}
    for raw in _candidate_sources(member):
        for candidate in raw.get("dimension_candidates") or []:
            if isinstance(candidate, dict):
                for field in ("width", "depth", "height"):
                    if _positive(candidate.get(field)):
                        values[field].append(float(candidate[field]))
        readings, _issues = normalize_field_readings(raw.get("field_readings"))
        for reading in readings:
            if reading["field"] in values and _positive(reading["canonical_value"]):
                values[reading["field"]].append(float(reading["canonical_value"]))
    if not any(values.values()):
        return None
    spread = 0.0
    for field, found in values.items():
        if not found:
            continue
        current = _value(member, field)
        if _positive(current):
            found = [*found, float(current)]
        spread = max(spread, max(found) - min(found))
    return spread


LENGTH_NOT_IN_RANGE = "長さの候補は幅に入れていない（長さは部材の平面の寸法に素直に入らないため）"
_BEAM_TYPES = ("GIR", "BEM", "FGB")


def candidate_scenarios(member) -> tuple[list[dict], list[str]]:
    """値だけが割れている部材の候補の場合（2026-11-29 第 171 回・判断表 ER-GEN-17 の候補の幅）。

    出どころは conflict_spread_m と同じ。寸法候補（dimension_candidates）の 1 組が 1 つの場合、値ごとの読取
    （field_readings）の幅・奥行・高さの値はその項目だけを差し替えた 1 つの場合。返すのは差し替える項目の辞書
    （{"width"|"depth"|"height": m}）の一覧と、幅に入れなかった物の注記。今の値と同じ場合・重複は除く。
    梁（大梁・小梁・基礎梁）の寸法候補は、幅が断面の幅（平面の短い方）、高さ（無ければ奥行）が断面のせい
    （取込の指示の決まり・_candidates_text と同じ読み方）。長さ（length_m）は部材の平面の寸法に素直に入らないので
    幅に入れず、注記に書く"""
    from src.services.field_reading_evidence import normalize_field_readings

    kind = str(getattr(_value(member, "type"), "value", _value(member, "type")))
    current = {field: float(_value(member, field)) if _positive(_value(member, field)) else None
               for field in ("width", "depth", "height")}
    found: list[dict] = []
    notes: list[str] = []
    for raw in _candidate_sources(member):
        for candidate in raw.get("dimension_candidates") or []:
            if not isinstance(candidate, dict):
                continue
            change = {}
            if kind in _BEAM_TYPES:
                section = "width" if (current["width"] or 0) <= (current["depth"] or 0) else "depth"
                if _positive(candidate.get("width")):
                    change[section] = float(candidate["width"])
                rise = candidate.get("height") if _positive(candidate.get("height")) else candidate.get("depth")
                if _positive(rise):
                    change["height"] = float(rise)
            else:
                change = {field: float(candidate[field]) for field in ("width", "depth", "height")
                          if _positive(candidate.get(field))}
            found.append(change)
        readings, _issues = normalize_field_readings(raw.get("field_readings"))
        for reading in readings:
            if not _positive(reading["canonical_value"]):
                continue
            if reading["field"] in current:
                found.append({reading["field"]: float(reading["canonical_value"])})
            elif reading["field"] == "length_m" and LENGTH_NOT_IN_RANGE not in notes:
                notes.append(LENGTH_NOT_IN_RANGE)
    scenarios, seen = [], set()
    for change in found:
        key = tuple(sorted((field, round(value, 9)) for field, value in change.items()))
        same = all(current[field] is not None and math.isclose(value, current[field], rel_tol=0, abs_tol=1e-9)
                   for field, value in change.items())
        if not change or same or key in seen:
            continue
        seen.add(key)
        scenarios.append(dict(change))
    return scenarios, notes


def _candidates_text(variants, kind: str) -> str:
    """寸法の候補の組（_json([幅, 奥行, 高さ, 天端])）を、読取確認の欄の名前で画面に出す文にする。
    梁の候補の奥行は断面のせい（取込の指示の決まり）なので、長さと取り違えない名前にする"""
    beam = kind in ("GIR", "BEM", "FGB")
    shown = []
    for variant in sorted(variants):
        width, depth, height, top = json.loads(variant)
        if beam:    # 梁の候補は、奥行と高さの両方にせいを書く。片方だけ・違う値の時は両方を見せる
            pairs = [("幅", width), ("せい", height if depth is None else depth),
                     ("高さ", None if depth in (None, height) else height), ("天端", top)]
        else:
            pairs = [("幅", width), ("長さ", depth), ("高さ", height), ("天端", top)]
        parts = [f"{label} {value:g}" for label, value in pairs
                 if isinstance(value, (int, float)) and not isinstance(value, bool)]
        shown.append("・".join(parts) or "数値なし")
    return " ／ ".join(shown)


def evidence_issues(member) -> list[dict]:
    """Stable IDs include the original issue and its origin, never the adopted values."""
    ai = _dict(_value(member, "ai_extracted"))
    review = _dict(_dict(_value(member, "properties")).get("input_review"))
    kind = str(getattr(_value(member, "type"), "value", _value(member, "type")))
    issues = {}
    all_candidates = {}
    candidate_paths = {}

    def add(path, code, original=None, *, resolved=False, typed=False, message=None):
        identity = _json([path, code, original])
        issue_id = "evidence_" + hashlib.sha256(identity.encode()).hexdigest()[:24]
        labels = {
            "name": "符号が入っていません。図面で確かめて入力してください",
            "level.assumed": "高さの基準が既定値のままです。読取確認で高さを確かめてください",
            "level.special": "高さの決まりが図面から読めていません。読取確認で高さを入れてください",
            "level.reference": "高さの基準（天端・下端・中心）の読取根拠",
            "level.datum": "標高の起点の読取根拠",
            "level.value_m": "標高の値の読取根拠",
            "level.center": "中心の高さの読取根拠",
            "level.floor_conversion": "絶対標高から階基準への換算の根拠",
            "width": "幅の読取根拠",
            "depth": "奥行・平面のもう一辺の読取根拠",
            "height": "高さの読取根拠",
            "dimensions.same_basis_conflict": "同じ採用区分に異なる寸法候補があります",
            "dimensions.basis": "寸法候補の採用区分と対象寸法の対応",
            "unresolved_fields.malformed": "未解決項目の記録形式が不正です",
            "unresolved_fields.truncated": "未解決項目の一部が表示範囲を超えています",
            "input_evidence.malformed": "原読取根拠の記録形式が不正です",
            "dimension_candidates.malformed": "寸法候補の記録形式が不正です",
        }
        text = message or labels.get(code, str(code))
        if message is None and typed and not label_reading and code not in _OWN_INPUT_CODES:
            # 従来の読み方の部材で、人が原図と照合した印で解決する項目（確認 C）。何をすれば解決するかを添える
            if code == "name":
                text = "AI が符号を読めていません。図面で確かめて、違えば直してください"
            elif code not in labels:
                text = f"AI の申し送り: {code}"
            text += "（原図と照合して確認すると解決します）"
        text = text[:500]
        issues[issue_id] = {
            "id": issue_id,
            "code": code,
            "message": text,
            "resolved": resolved,
            "state": "resolved" if resolved else "pending",
            "resolution_kind": "typed_input" if typed else "drawing_evidence",
        }

    label_reading = _dict(_dict(ai.get("reading_observation")).get("source")).get("mode") == "label"

    def checked_by_person(code):
        """従来の読み方の部材: 人が原図と照合した印で解決する項目か・解決したか（確認 C）"""
        if is_record_problem(code):
            return False, False
        if code in _DERIVED_DIMENSIONS:
            from src.services.member_input_requirements import required_dimension_fields

            kind = str(getattr(_value(member, "type"), "value", _value(member, "type")))
            required = set(required_dimension_fields(kind, _dict(_value(member, "properties"))))
            keys = ("width", "depth", "height") if code == "dimensions.basis" else (code,)
            checked = review.get("dimensions_checked") is True and (
                code != "dimensions.basis" or review.get("basis") in ("design", "shop", "custom"))
            # その種類の部材に要らない寸法は、入っていなくてよい（要る寸法の不足は、入力の不足が別に止める）
            return True, checked and all(_positive(_value(member, key)) for key in keys if key in required)
        both_checked = review.get("dimensions_checked") is True and review.get("position_checked") is True
        if code == "name":
            # 従来の読み方では、AI が読めなかった符号に仮の符号を入れていることがある。符号が入っているだけでは通さず、
            # 人が原図と照合した印を求める（符号の一覧を使う読取は、読めなかった時に決まった仮の名前を入れるので別）
            name = _value(member, "name")
            return True, both_checked and isinstance(name, str) and name.strip() not in PLACEHOLDER_NAMES
        # AI の申し送り（寸法の読み方・基準・位置・軸の向き・存在の確認など）
        return True, both_checked

    def typed_resolution(code, candidates):
        if label_reading and code in _DERIVED_DIMENSIONS:
            keys = ("width", "depth", "height") if code == "dimensions.basis" else (code,)
            checked = review.get("dimensions_checked") is True and (
                code != "dimensions.basis" or review.get("basis") in ("design", "shop"))
            return True, checked and all(_positive(_value(member, key)) for key in keys)
        if label_reading and code == "name":
            name = _value(member, "name")
            return True, isinstance(name, str) and name.strip() not in PLACEHOLDER_NAMES
        if code in _TYPED_LEVEL or code in _ASSUMED_LEVEL or code == _CENTER_LEVEL:
            from src.services.member_input_review import review_center_z

            center = review_center_z(review, _value(member, "height"))
            z = _value(member, "pos_z")
            return True, center is not None and isinstance(z, (int, float)) and not isinstance(
                z, bool
            ) and math.isfinite(z) and abs(float(z) - center) <= 1e-9
        if code == "variable_height":
            return True, isinstance(review.get("shape_note"), str) and bool(
                review["shape_note"].strip()
            )
        if code == "dimensions.basis":
            # 符号の一覧を使う読取の部材は、上で返している。ここへ来るのは従来の読み方の部材。
            # 候補が設計寸法と施工寸法に 1 つずつ分かれていて、選んだ区分の候補と採用の寸法が一致する時は、
            # 照合の印が無くても解決（選んだことが根拠）。それ以外は、下の「人が原図と照合した印」で決める
            grouped = {}
            known = True
            for candidate in candidates:
                if not isinstance(candidate, dict) or candidate.get("basis") not in (
                    "design",
                    "shop",
                ):
                    known = False
                    break
                grouped.setdefault(candidate["basis"], set()).add(
                    _json([candidate.get(k) for k in ("width", "depth", "height", "top_m")])
                )
            basis = review.get("basis")
            if (
                known
                and grouped
                and all(len(values) == 1 for values in grouped.values())
                and isinstance(basis, str)
                and basis in grouped
            ):
                selected = next(c for c in candidates if c["basis"] == basis)
                matches = all(
                    selected.get(k) is None
                    or (
                        _positive(selected[k])
                        and _positive(_value(member, k))
                        and abs(float(_value(member, k)) - float(selected[k])) <= 1e-9
                    )
                    for k in ("width", "depth", "height")
                )
                if matches:
                    return True, True
        if not label_reading:
            return checked_by_person(code)
        return False, False

    def mismatch_settled(code, raw):
        """declared_value_mismatch の印で、今の値が読みか見張りの答えと合う時は (解決したか, 文)。合わなければ None"""
        found = _MISMATCH.fullmatch(code)
        current = _value(member, found.group(1)) if found else None
        if not _positive(current):
            return None
        field = found.group(1)
        from src.services.field_reading_evidence import normalize_field_readings

        readings, _ = normalize_field_readings(raw.get("field_readings"))
        read = [r["canonical_value"] for r in readings if r["field"] == field and _positive(r["canonical_value"])]
        fixed = _dict(review.get(_FIXED_VALUES)).get(field)
        if not any(math.isclose(float(current), float(v), rel_tol=0, abs_tol=1e-9)
                   for v in read + ([fixed] if _positive(fixed) else [])):
            return None
        label = {"width": "幅", "depth": "奥行", "height": "高さ"}[field]
        return review.get("dimensions_checked") is True, (
            f"AI が書いた{label}は自分の読みと合っていませんでした。今の{label} {float(current):g}m は読みか見張りの答えと"
            "合うので、原図と照合して確認すると解決します")

    def inspect(raw, path):
        if raw is None:
            return
        if not isinstance(raw, dict):
            add(path, "input_evidence.malformed", raw)
            return
        candidates = raw.get("dimension_candidates", [])
        if not isinstance(candidates, list):
            add(path, "dimension_candidates.malformed", candidates)
            candidates = []
        groups = {}
        for candidate in candidates:
            if not isinstance(candidate, dict):
                add(path, "dimension_candidates.malformed", candidate)
                continue
            basis = candidate.get("basis", "unknown")
            if basis not in ("design", "shop", "unknown"):
                add(path, "dimension_candidates.malformed", candidate)
                basis = "unknown"
            if any(
                candidate.get(k) is not None
                and (
                    isinstance(candidate[k], bool)
                    or not isinstance(candidate[k], (int, float))
                    or not math.isfinite(candidate[k])
                    or (k != "top_m" and candidate[k] <= 0)
                )
                for k in ("width", "depth", "height", "top_m")
            ):
                add(path, "dimension_candidates.malformed", candidate)
            signature = _json([candidate.get(k) for k in ("width", "depth", "height", "top_m")])
            groups.setdefault(basis, set()).add(signature)
            all_candidates.setdefault(basis, set()).add(signature)
            candidate_paths.setdefault(basis, set()).add(path)
        if "unknown" in groups:
            # 採用区分の分からない寸法候補は、AI が未解決に挙げていなくても項目にする。
            # 従来の読み方の部材では、人が原図と照合した印と採用区分の選択で解決する（確認 C）
            typed, resolved = (False, False) if label_reading else typed_resolution("dimensions.basis", candidates)
            add(path, "dimensions.basis", "dimensions.basis", resolved=resolved, typed=typed)
        for basis, variants in groups.items():
            if len(variants) > 1:
                add(path, "dimensions.same_basis_conflict", [basis, sorted(variants)],
                    message=f"同じ採用区分に異なる寸法候補があります（{_candidates_text(variants, kind)}）")
        unresolved = raw.get("unresolved_fields", [])
        if not isinstance(unresolved, list):
            add(path, "unresolved_fields.malformed", unresolved)
            unresolved = [unresolved] if isinstance(unresolved, str) else []
        if len(unresolved) > 32:
            add(path, "unresolved_fields.truncated", unresolved)
        for entry in unresolved:
            if not isinstance(entry, str) or not entry.strip():
                add(path, "unresolved_fields.malformed", entry)
                continue
            code = entry.strip()
            if code == "dimensions.same_basis_conflict" and any(
                len(values) > 1 for values in groups.values()
            ):
                continue  # The structured candidate conflict already identifies this item.
            settled = mismatch_settled(code, raw)
            if settled is not None:
                add(path, code, entry, resolved=settled[0], typed=True, message=settled[1])
                continue
            typed, resolved = typed_resolution(code, candidates)
            add(path, code, entry, resolved=resolved, typed=typed)

    inspect(ai.get("input_evidence"), "input_evidence")
    alternatives = ai.get("input_evidence_alternatives")
    if alternatives is not None:
        if not isinstance(alternatives, list):
            add("input_evidence_alternatives", "input_evidence.malformed", alternatives)
        else:
            for index, alternative in enumerate(alternatives):
                inspect(alternative, f"input_evidence_alternatives[{index}]")
    for name in ("plan_read", "schedule_evidence", "figure_reading"):
        source = ai.get(name)
        if isinstance(source, dict):
            inspect(source.get("input_evidence"), f"{name}.input_evidence")
            if "unresolved_fields" in source or "dimension_candidates" in source:
                inspect(source, name)
    for basis, variants in all_candidates.items():
        if len(variants) > 1 and len(candidate_paths[basis]) > 1:
            add("all_references", "dimensions.same_basis_conflict", [basis, sorted(variants)],
                message=f"同じ採用区分に異なる寸法候補があります（{_candidates_text(variants, kind)}）")
    return list(issues.values())


def source_context(member) -> dict | None:
    context = _value(member, "_evidence_source_context")
    if not isinstance(context, dict) or context.get("valid") is not True:
        return None
    if str(context.get("drawing_id")) != str(_value(member, "source_drawing_id")):
        return None
    page = _value(member, "source_page")
    count = context.get("page_count")
    if type(page) is not int or type(count) is not int or not 1 <= page <= count:
        return None
    if not re.fullmatch(r"[0-9a-fA-F]{64}", str(context.get("content_sha256") or "")):
        return None
    return context


def build_evidence_review(member, context_fingerprint: str) -> dict:
    records = _dict(_dict(_value(member, "properties")).get(RESOLUTIONS_KEY))
    issues = evidence_issues(member)
    source = source_context(member)
    for issue in issues:
        if issue["resolution_kind"] == "typed_input":
            continue
        record = _dict(records.get(issue["id"]))
        valid = bool(
            source
            and record.get("version") == 1
            and not record.get("invalidated_at")
            and record.get("issue_id") == issue["id"]
            and record.get("context_fingerprint") == context_fingerprint
            and record.get("source_context") == source
            and str(record.get("source_drawing_id")) == str(_value(member, "source_drawing_id"))
            and record.get("source_page") == _value(member, "source_page")
            and isinstance(record.get("note"), str)
            and record["note"].strip()
            and record.get("user_id")
            and record.get("registered_at")
        )
        issue["resolved"] = valid
        issue["state"] = "resolved" if valid else ("stale" if record else "pending")
        if record:
            issue["resolution"] = {
                key: record.get(key)
                for key in ("note", "source_drawing_id", "source_page", "user_id", "registered_at")
            }
    pending = sum(not issue["resolved"] for issue in issues)
    return {
        "context_fingerprint": context_fingerprint,
        "issues": issues,
        "pending_count": pending,
        "quantity_blocking": pending > 0,
    }


def register_evidence_resolutions(
    member, requests: list[dict], expected_fingerprint: str, user_id
) -> None:
    """Called only after API authorization, saved-context checks and source hydration."""
    from fastapi import HTTPException

    from src.services.member_input_review import input_fingerprint

    fingerprint = input_fingerprint(member)
    if expected_fingerprint != fingerprint:
        raise HTTPException(
            status_code=409,
            detail="保存済みの入力・出典が変わりました。読み直して原図を再確認してください",
        )
    source = source_context(member)
    if source is None:
        raise HTTPException(
            status_code=422,
            detail="有効な原図・頁と内容の検証情報が必要です。原図の登録状態を確認してください",
        )
    known = {issue["id"]: issue for issue in evidence_issues(member)}
    records = deepcopy(_dict(_dict(_value(member, "properties")).get(RESOLUTIONS_KEY)))
    seen = set()
    for request in requests:
        issue_id = request.get("issue_id")
        issue = known.get(issue_id)
        if issue is None or issue_id in seen or issue["resolution_kind"] != "drawing_evidence":
            raise HTTPException(
                status_code=422,
                detail="根拠を登録する未解決項目が不明・重複、または専用入力で確認する項目です",
            )
        seen.add(issue_id)
        note = request.get("note")
        if not isinstance(note, str) or not note.strip() or len(note) > 4000:
            raise HTTPException(
                status_code=422, detail="項目別の原図確認根拠を1〜4000文字で記入してください"
            )
        if (
            str(request.get("source_drawing_id")) != str(_value(member, "source_drawing_id"))
            or type(request.get("source_page")) is not int
            or request["source_page"] != _value(member, "source_page")
        ):
            raise HTTPException(
                status_code=422,
                detail="保存済みの部材と同じ原図・頁を確認してください。変更する場合は先に保存してください",
            )
        records[issue_id] = {
            "version": 1,
            "issue_id": issue_id,
            "context_fingerprint": fingerprint,
            "source_drawing_id": str(_value(member, "source_drawing_id")),
            "source_page": _value(member, "source_page"),
            "source_context": deepcopy(source),
            "note": note.strip(),
            "user_id": str(user_id),
            "registered_at": datetime.now(timezone.utc).isoformat(),
        }
    properties = {**_dict(_value(member, "properties")), RESOLUTIONS_KEY: records}
    if isinstance(member, dict):
        member["properties"] = properties
    else:
        member.properties = properties


def invalidate_evidence_resolutions(member, *, bump_revision=False) -> None:
    """An edit cannot restore old proof merely by later reverting its value."""
    properties = _dict(_value(member, "properties"))
    records = _dict(properties.get(RESOLUTIONS_KEY))
    if not records and not bump_revision:
        return
    properties = dict(properties)
    if bump_revision:
        properties[REVISION_KEY] = uuid4().hex
    stamp = datetime.now(timezone.utc).isoformat()
    invalidated = {
        key: {**record, "invalidated_at": record.get("invalidated_at") or stamp}
        if isinstance(record, dict)
        else record
        for key, record in records.items()
    }
    if isinstance(member, dict):
        member["properties"] = {**properties, RESOLUTIONS_KEY: invalidated}
    else:
        member.properties = {**properties, RESOLUTIONS_KEY: invalidated}


def reviewer_checks_sent(properties) -> bool:
    """要求の properties が、照合の印（dimensions_checked・position_checked）を明示しているか（人が印を見て送ったか）"""
    review = properties.get("input_review") if isinstance(properties, dict) else None
    return isinstance(review, dict) and ("dimensions_checked" in review or "position_checked" in review)


def clear_reviewer_checks(member) -> bool:
    """従来の読み方の部材（AI の読取で、符号の一覧を使う読取でないもの）の照合の印（寸法・配置）を外す。外したら True。

    2026-11-12（計画の追記 3 の確認 C）: 従来の読み方の部材では、AI が読めなかった項目を照合の印で解決する。印は、人が
    原図と見比べた時の値についての印なので、値が人の照合なしに変わったら外す（もう一度照合して確認するまで数量を止める）。
    呼ぶ所: 人の手を経ない変更（invalidate_source_input＝取り消し・復元・階の複製・通り芯の移動・AI の補助機能）と、
    印を送らずに値を変えた保存（画面の「元に戻す」・表の値の修正・一括更新。members.py の _finish_input_edit）。
    符号の一覧を使う読取の部材は、今までどおり外さない（確認 2 の扱いを変えない。レビューの指摘 4）
    """
    ai = _dict(_value(member, "ai_extracted"))
    if not ai or _dict(_dict(ai.get("reading_observation")).get("source")).get("mode") == "label":
        return False
    properties = _dict(_value(member, "properties"))
    review = properties.get("input_review")
    if not (isinstance(review, dict) and (review.get("dimensions_checked") or review.get("position_checked"))):
        return False
    # 照合の印で解決する項目（寸法・符号・AI の申し送り）がある部材だけ。項目が無い・1 件ずつ登録する項目だけの部材は、
    # 印が項目を解決しないので、今までどおり外さない（値を直した後の確認の手順を変えない）
    if not any(issue["resolution_kind"] == "typed_input" and issue["code"] not in _OWN_INPUT_CODES
               for issue in evidence_issues(member)):
        return False
    cleared = {**properties, "input_review": {**review, "dimensions_checked": False, "position_checked": False}}
    if isinstance(member, dict):
        member["properties"] = cleared
    else:
        member.properties = cleared
    return True


def invalidate_source_input(member) -> bool:
    """Indirect edits/restores never revive drawing proof; ordinary manual rows stay untouched."""
    properties = _dict(_value(member, "properties"))
    if not (
        _value(member, "ai_extracted")
        or _value(member, "source_drawing_id")
        or properties.get(RESOLUTIONS_KEY)
        or properties.get(REVISION_KEY)
    ):
        return False
    invalidate_evidence_resolutions(member, bump_revision=True)
    clear_reviewer_checks(member)
    if isinstance(member, dict):
        member["is_confirmed"] = False
    else:
        member.is_confirmed = False
    return True


def reject_evidence_property_write(incoming, saved=None) -> None:
    from fastapi import HTTPException

    incoming, saved = _dict(incoming), _dict(saved)
    if any(
        key in incoming and incoming[key] != saved.get(key)
        for key in (RESOLUTIONS_KEY, REVISION_KEY)
    ):
        raise HTTPException(
            status_code=422,
            detail="項目別根拠の確認記録は直接変更できません。根拠登録操作を使用してください",
        )


async def attach_evidence_source_contexts(
    db, members, project_id, *, include_unresolved=False
) -> None:
    """Hydrate dicts or ORM members in one read; source-free/manual members need no query.

    Readers may leave include_unresolved false: records without hydrated sources
    are never accepted. The member API uses true to issue a saved-context token.
    """
    wanted = []
    for member in members:
        properties = _dict(_value(member, "properties"))
        if properties.get(RESOLUTIONS_KEY) or (
            include_unresolved
            and any(
                issue["resolution_kind"] == "drawing_evidence" for issue in evidence_issues(member)
            )
        ):
            wanted.append(member)
    if not wanted:
        return
    from sqlalchemy import select

    from src.db.models import Drawing

    ids = {
        _value(member, "source_drawing_id")
        for member in wanted
        if _value(member, "source_drawing_id")
    }
    drawings = (
        list(
            (
                await db.execute(
                    select(Drawing).where(Drawing.project_id == project_id, Drawing.id.in_(ids))
                )
            )
            .scalars()
            .all()
        )
        if ids
        else []
    )
    by_id = {str(drawing.id): drawing for drawing in drawings}
    for member in wanted:
        drawing = by_id.get(str(_value(member, "source_drawing_id")))
        context = {"valid": False}
        if drawing is not None:
            context = {
                "valid": True,
                "drawing_id": str(drawing.id),
                "project_id": str(drawing.project_id),
                "page_count": drawing.page_count,
                "content_sha256": drawing.content_sha256,
                "content_validation_version": drawing.content_validation_version,
            }
        if isinstance(member, dict):
            member["_evidence_source_context"] = context
        else:
            member._evidence_source_context = context
