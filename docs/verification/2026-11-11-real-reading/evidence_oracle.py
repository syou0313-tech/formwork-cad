#!/usr/bin/env python3
"""従来の読み方（伏図 1 枚・符号表なし）で読んだ部材の確認の扱い（計画の追記 3 の確認 C）の、独立の期待。

  python3 evidence_oracle.py expect <読取の結果 JSON>                       # 期待だけを出す
  python3 evidence_oracle.py compare <読取の結果 JSON> <確認の後の JSON>     # 製品の結果と部材ごとに突き合わせる

確認の手順は、人が読取確認で「天端が決まっていない部材に天端を入れてから、まとめて確認する」もの
（confirm_trial.py --default-level が、画面と同じ要求を送る。入れる天端は製品の既定と同じ値）。
寸法が足りない部材は、画面と同じく確認へ送らない。

読取の結果 JSON は read_trial.py の出力（members が「階の名前 → 部材の並び」）。確認の後の JSON も同じ形。
製品のコード（member_evidence_review.py・member_input_review.py）は読み込まない。製品が返した判定
（input_status）も、期待を作る時には使わない。期待は、AI の読取の記録（ai_extracted）と部材の値から、
計画の文面どおりに作る:

  1. AI が「読めなかった・決まらない」と書いた項目（寸法・高さ・符号・AI の申し送り）は、
     人が読取確認で原図と見比べて確認した時に解決する
  2. 値が入っていない・高さが決まっていない部材は、確認できない
  3. 記録の問題（候補の食い違い・入りきらなかった記録・壊れた記録）は、1 件ずつ根拠の登録が要る

読取確認の「確認」は、寸法と配置の照合の印を付け、今の天端を採用の高さとして記録する（画面と同じ要求を
confirm_trial.py が送る）。なので、確認できる部材＝「要る寸法が入っていて、天端が決まり、記録の問題が無い」部材。
部材ごとの値は顧客のデータなので、結果は件数だけを出す（部材ごとの違いは非公開の場所へ）。
"""
import collections
import json
import math
import sys
from pathlib import Path

# 記録の問題（照合の印では片付けない）
RECORD_PROBLEMS = {
    "dimensions.same_basis_conflict", "tile.input_evidence", "dimension_candidates.truncated",
    "dimension_candidates.malformed", "unresolved_fields.malformed", "unresolved_fields.truncated",
    "input_evidence.malformed",
}
# 幅・奥行・高さの 3 つが要る種類（member_input_requirements.py の表の、この図面に出る種類。仕様の写し）
SOLID_TYPES = {"COL", "GIR", "BEM", "FGB", "FND", "SLB", "WAL", "PIT"}
# 天端が決まっていない時に、人（confirm_trial.py --default-level）が既定の天端を入れられる種類
# （柱・壁は高さが要る。梁・床板・基礎は階の床の高さ）
DEFAULT_TOP_TYPES = {"COL", "WAL", "GIR", "BEM", "FGB", "SLB", "SLA", "FND"}


def positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def members_of(path):
    data = json.loads(Path(path).read_text())
    rows = data["members"]
    if isinstance(rows, dict):
        rows = [member for floor in rows.values() for member in floor]
    return {str(member["id"]): member for member in rows}


def content_key(member):
    """部材の ID が違う時（保存済みの読取を別の案件へ入れ直した時）に、同じ部材を見つける鍵。
    AI の読取の記録（ai_extracted）は人の確認で変わらない（製品が原文を変えない）。符号・種類・平面の位置を添える"""
    raw = json.dumps(member.get("ai_extracted"), sort_keys=True, ensure_ascii=False)
    return json.dumps([raw, member.get("name"), member.get("type"), member.get("pos_x"), member.get("pos_y")],
                      ensure_ascii=False)


def matched(before, after):
    """確認の前の部材と後の部材の対応（ID で。ID が 1 つも合わなければ、内容の鍵で）"""
    if set(before) & set(after):
        return {mid: after.get(mid) for mid in before}, "id"
    keys = {}
    for mid, member in after.items():
        keys.setdefault(content_key(member), []).append(member)
    assert all(len(found) == 1 for found in keys.values()), "内容の鍵が一意でない"
    out = {}
    for mid, member in before.items():
        found = keys.get(content_key(member)) or []
        out[mid] = found[0] if found else None
    return out, "content"


def evidence_parts(member):
    """AI の読取の記録のうち、未解決の項目と寸法の候補を持つ所（場所の名前, 中身）"""
    ai = member.get("ai_extracted") if isinstance(member.get("ai_extracted"), dict) else {}
    parts = [("input_evidence", ai.get("input_evidence"))]
    alternatives = ai.get("input_evidence_alternatives")
    if isinstance(alternatives, list):
        parts += [(f"input_evidence_alternatives[{index}]", item) for index, item in enumerate(alternatives)]
    elif alternatives is not None:
        parts.append(("input_evidence_alternatives", "broken"))
    for name in ("plan_read", "schedule_evidence"):
        source = ai.get(name)
        if isinstance(source, dict):
            parts.append((f"{name}.input_evidence", source.get("input_evidence")))
            if "unresolved_fields" in source or "dimension_candidates" in source:
                parts.append((name, source))
    return parts


def raw_items(member):
    """（場所, 項目）の集まり。記録が壊れている所は、記録の問題として数える"""
    items = set()
    for place, raw in evidence_parts(member):
        if raw is None:
            continue
        if not isinstance(raw, dict):
            items.add((place, "input_evidence.malformed"))
            continue
        candidates = raw.get("dimension_candidates", [])
        if not isinstance(candidates, list):
            items.add((place, "dimension_candidates.malformed"))
            candidates = []
        by_basis = collections.defaultdict(set)
        for candidate in candidates:
            if not isinstance(candidate, dict):
                items.add((place, "dimension_candidates.malformed"))
                continue
            basis = candidate.get("basis", "unknown")
            if basis not in ("design", "shop", "unknown"):
                items.add((place, "dimension_candidates.malformed"))
                basis = "unknown"
            for key in ("width", "depth", "height", "top_m"):
                value = candidate.get(key)
                if value is not None and (not number(value) or (key != "top_m" and value <= 0)):
                    items.add((place, "dimension_candidates.malformed"))
            by_basis[basis].add(json.dumps([candidate.get(key) for key in ("width", "depth", "height", "top_m")]))
        if "unknown" in by_basis:
            items.add((place, "dimensions.basis"))
        if any(len(variants) > 1 for variants in by_basis.values()):
            items.add((place, "dimensions.same_basis_conflict"))
        unresolved = raw.get("unresolved_fields", [])
        if not isinstance(unresolved, list):
            items.add((place, "unresolved_fields.malformed"))
            unresolved = []
        if len(unresolved) > 32:
            items.add((place, "unresolved_fields.truncated"))
        for entry in unresolved:
            if not isinstance(entry, str) or not entry.strip():
                items.add((place, "unresolved_fields.malformed"))
            else:
                items.add((place, entry.strip()))
    return items


def kind_of(code):
    if code in RECORD_PROBLEMS:
        return "record_problem"
    if code.startswith("level.") or code == "variable_height":
        return "level_or_shape"
    if code in ("width", "depth", "height", "dimensions.basis"):
        return "dimension"
    if code == "name":
        return "name"
    return "ai_note"


def top_decided(member):
    """天端（採用の高さ）が決まっているか。人が記録した高さがあればそれ。無ければ、AI が高さの基準を
    読めている（未解決と書いていない）ことと、高さが入っていること。読取確認の画面は、決まっていない部材を確認へ送らない"""
    review = ((member.get("properties") or {}).get("input_review") or {})
    if number(review.get("level_value_m")):
        return True
    source = (member.get("ai_extracted") or {}).get("level_source") if isinstance(member.get("ai_extracted"), dict) else None
    if source == "unresolved" or (source is None and not member.get("pos_z")):
        return False
    return positive(member.get("height"))


def expectation(member):
    kind = str(member.get("type") or "").upper()
    items = raw_items(member)
    kinds = collections.Counter(kind_of(code) for _, code in items)
    covered = kind in SOLID_TYPES
    has_dimensions = all(positive(member.get(key)) for key in ("width", "depth", "height"))
    has_top = top_decided(member)
    top_after = has_top or (kind in DEFAULT_TOP_TYPES and (kind not in ("COL", "WAL") or positive(member.get("height"))))
    named = isinstance(member.get("name"), str) and bool(member["name"].strip())
    confirmable = covered and has_dimensions and top_after and named and kinds["record_problem"] == 0
    return {"covered": covered, "items": len(items), "kinds": dict(kinds), "has_dimensions": has_dimensions,
            "has_top": has_top, "top_entered_by_person": top_after and not has_top, "confirmable": confirmable,
            # 確認の前（照合の印も高さの記録も無い）は、項目が 1 つでもあれば数量を止める
            "blocking_before": len(items) > 0,
            # 確認の後に残る「1 件ずつ根拠の登録が要る項目」の数
            "registration_items_after": kinds["record_problem"],
            # 今までの扱いで登録が要った項目の数（高さの基準と形の項目は、専用の入力欄で解決していた。
            # ただし「中心の高さ」は、今までは登録が要る方だった）
            "registration_items_before": sum(count for name, count in kinds.items() if name != "level_or_shape")
                                         + sum(1 for _, code in items if code == "level.center")}


def summarize(expected):
    out = collections.Counter()
    kinds = collections.Counter()
    for item in expected.values():
        out["members"] += 1
        out["not_covered_types"] += not item["covered"]
        out["confirmable_by_reading_review"] += item["confirmable"]
        out["missing_dimensions"] += not item["has_dimensions"]
        out["no_top_level"] += not item["has_top"]
        out["top_entered_by_person"] += item["top_entered_by_person"]
        out["blocking_before"] += item["blocking_before"]
        out["with_record_problems"] += item["registration_items_after"] > 0
        out["registration_items_before"] += item["registration_items_before"]
        out["registration_items_after"] += item["registration_items_after"]
        kinds.update(item["kinds"])
    return {**out, "items_by_kind": dict(kinds)}


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "expect":
        expected = {mid: expectation(member) for mid, member in members_of(sys.argv[2]).items()}
        print(json.dumps(summarize(expected), ensure_ascii=False, indent=1))
        return
    if len(sys.argv) == 4 and sys.argv[1] == "compare":
        before, after = members_of(sys.argv[2]), members_of(sys.argv[3])
        expected = {mid: expectation(member) for mid, member in before.items()}
        pairs, matched_by = matched(before, after)
        result = collections.Counter()
        differences = []
        for mid, want in expected.items():
            got = pairs.get(mid)
            if got is None:
                result["missing_after"] += 1
                differences.append({"member": mid, "problem": "確認の後の結果に無い"})
                continue
            status = got.get("input_status") or {}
            review = status.get("evidence_review") or {}
            confirmed = bool(status.get("is_confirmed"))
            pending = review.get("pending_count")
            registration = sum(1 for issue in review.get("issues") or []
                               if issue.get("resolution_kind") != "typed_input" and not issue.get("resolved"))
            ok = confirmed == want["confirmable"] and registration == want["registration_items_after"]
            if want["confirmable"]:
                ok = ok and pending == 0 and status.get("quantity_blocking") is False
            result["members"] += 1
            result["confirmed"] += confirmed
            result["expected_confirmable"] += want["confirmable"]
            result["matched"] += ok
            if not ok:
                differences.append({"member": mid, "type": got.get("type"), "expected": want,
                                    "got": {"confirmed": confirmed, "pending": pending, "registration": registration,
                                            "blocking": status.get("quantity_blocking"),
                                            "issues": status.get("issues")}})
        summary = {**summarize(expected), "matched_by": matched_by, "after_members": len(after),
                   **{f"compare_{key}": value for key, value in result.items()},
                   "mismatches": len(differences), "passed": not differences and result["members"] == len(expected)}
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        private = Path(sys.argv[3]).with_name("evidence-oracle-differences.json")
        private.write_text(json.dumps(differences, ensure_ascii=False, indent=1))
        private.chmod(0o600)
        sys.exit(0 if summary["passed"] else 1)
    sys.exit(__doc__)


if __name__ == "__main__":
    main()
