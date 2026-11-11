#!/usr/bin/env python3
"""読取をそのまま確認済みにする（答え合わせ用・隔離環境 live_stack.py の API だけを相手にする）。

  python3 confirm_trial.py                 # 確認できる部材を、読取のまま確認済みにする
  python3 confirm_trial.py --dry-run       # 件数だけ数える（何も書かない）
  python3 confirm_trial.py --default-level # 高さの基準が決まっていない部材に、既定の高さを入れてから確認する
  python3 confirm_trial.py --set-aside     # 寸法が足りず数量を出せない部材を、削除の印で外す（復元できる）

読取確認の画面の「問題のない N 符号を確認」「注意の N 符号も確認」と同じ要求を送る
（PATCH /api/floors/{階}/members/batch。部材ごとに、読取確認の記録 input_review と、確認の指紋）。
人の訂正はしない。確認できない部材（寸法が足りない・高さの基準が決まっていない・符号が無い）は、
理由ごとに数えて残す（数量には入らない）。

製品は、未解決の項目が残る部材が 1 つでもある階の数量を、階ごと止める（原図との対応が決まるまで小計にしない）。
答え合わせで階の数量を出すための仮の扱いが 2 つあり、どちらも件数を結果に残す（付けなければ何もしない）:
  --default-level … 高さの決まりが図面から読めなかった部材に、製品の既定と同じ高さを入れる
  --set-aside     … 寸法が足りない部材（その階の断面が符号表に無い柱・厚さの無い床・高さの無い壁）を外す

答え合わせの数量は「人の訂正なしで、読取をそのまま確認済みにした場合」の値になる。製品の精度の保証ではない。
顧客の図面と結果は repo に置かない。結果は FWRR_PRIVATE_DIR（権限 700 の非公開の場所）へ書く。
"""
import argparse
import collections
import json
import math

from read_trial import Api, load_state, now, private_write

BATCH = 400   # 1 回の要求の部材の数（製品の上限は 1,000）


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def top_of(member):
    """読取確認の画面と同じ決め方（frontend/src/features/reading-review/readingReviewModel.ts の topOf）。"""
    review = ((member.get("properties") or {}).get("input_review") or {})
    reviewed = review.get("level_value_m")
    if number(reviewed):
        return float(reviewed)
    source = (member.get("ai_extracted") or {}).get("level_source")
    if source == "unresolved":
        return None
    if source is None and not member.get("pos_z"):
        return None
    height = member.get("height")
    if not number(height) or height <= 0:
        return None
    return round(float(member.get("pos_z") or 0.0) + float(height) / 2, 6)


def review_for(member, basis, top):
    """読取確認の記録（readingReviewModel.ts の confirmationReview と同じ形）。"""
    evidence = ((member.get("ai_extracted") or {}).get("input_evidence") or {})
    seen = (member.get("properties") or {}).get("input_review")
    review = {**(seen or {}), "basis": basis,
              "note": f"読取確認: {evidence.get('source_text') or '図面と照合'}",
              "dimensions_checked": True, "position_checked": True,
              "level_reference": "top", "level_value_m": top, "level_datum": "floor"}
    if evidence.get("variable_height") and not review.get("shape_note"):
        review["shape_note"] = "読取確認で採用の高さを確認"
    return review, seen


# 高さの基準が決まっていない部材へ入れる既定（種類 → 天端の高さを、階の床からの値で返す）。
# 製品の既定（label_anchored_extraction_service._DEFAULT_LEVEL）と同じ: 柱・壁は階の床から立ち上がる、
# 梁と床板の天端は階の床の高さ。答え合わせのための仮の入力で、--default-level を付けた時だけ使う
def default_top(member):
    kind, height = member.get("type"), member.get("height")
    if kind in ("COL", "WAL"):
        return float(height) if number(height) and height > 0 else None
    if kind in ("GIR", "BEM", "FGB", "SLB", "SLA", "FND"):
        return 0.0
    return None


def classify(member, default_level):
    """確認できるか。できない時は理由。"""
    if member.get("is_deleted"):
        return "deleted", None
    if member.get("is_locked"):
        return "locked", None
    status = member.get("input_status") or {}
    if status.get("is_confirmed"):
        return "already_confirmed", None
    if status.get("missing_fields"):
        return "missing_dimensions", None
    if not status.get("input_fingerprint"):
        return "no_fingerprint", None
    top = top_of(member)
    if top is None and default_level:
        top = default_top(member)
        if top is not None:
            return "confirm_with_default_level", top
    if top is None:
        return "level_undecided", None
    return "confirm", top


def send(api, floor_id, items, failures):
    """まとめて送る。断られたら半分に割って、通らない部材を特定する（全部か無かの要求なので）。"""
    if not items:
        return 0
    code, payload = api.request("PATCH", f"/api/floors/{floor_id}/members/batch", {"items": items}, timeout=1800)
    if code in (200, 201):
        return len(items)
    if len(items) == 1:
        failures.append({"member_id": items[0]["member_id"], "status": code, "detail": str(payload)[:400]})
        return 0
    half = len(items) // 2
    return send(api, floor_id, items[:half], failures) + send(api, floor_id, items[half:], failures)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--default-level", action="store_true")
    parser.add_argument("--set-aside", action="store_true")
    args = parser.parse_args()
    api, state = Api(), load_state()
    project = api.must("GET", f"/api/projects/{state['project_id']}")
    basis = project.get("quantity_basis") or "design"
    report = {"started_at_utc": now(), "dry_run": args.dry_run, "default_level": args.default_level,
              "set_aside": args.set_aside, "floors": {}}
    names = {}
    for floor in sorted(project.get("floors") or [], key=lambda f: f.get("elevation") or 0):
        counts = collections.Counter()
        items, reasons = [], collections.defaultdict(list)
        aside = []
        for member in floor.get("members") or []:
            verdict, top = classify(member, args.default_level)
            counts[verdict] += 1
            names[member["id"]] = f"{floor['name']} {member.get('type')} {member.get('name')}"
            if verdict not in ("confirm", "confirm_with_default_level"):
                if verdict in ("missing_dimensions", "level_undecided", "no_fingerprint"):
                    reasons[verdict].append(f"{member.get('type')} {member.get('name')}")
                if verdict == "missing_dimensions" and args.set_aside:
                    aside.append(member)
                continue
            review, seen = review_for(member, basis, top)
            items.append({
                "member_id": member["id"],
                "changes": {"properties": {"input_review": review}},
                "expected": {"properties": {"input_review": seen}},
                "confirm_input": True,
                "expected_input_fingerprint": (member.get("input_status") or {}).get("input_fingerprint"),
            })
        failures, confirmed, set_aside = [], 0, 0
        if not args.dry_run:
            for start in range(0, len(items), BATCH):
                confirmed += send(api, floor["id"], items[start:start + BATCH], failures)
            for start in range(0, len(aside), BATCH):
                chunk = aside[start:start + BATCH]
                done = api.must("PATCH", f"/api/floors/{floor['id']}/members/bulk-update",
                                {"member_ids": [m["id"] for m in chunk], "updates": {"is_deleted": True}})
                set_aside += int(done.get("updated_count") or 0)
        report["floors"][floor["name"]] = {
            "members": sum(counts.values()), "by_verdict": dict(counts), "requested": len(items),
            "confirmed": confirmed, "failed": len(failures),
            "set_aside": set_aside,
            "set_aside_by_type": dict(collections.Counter(m.get("type") for m in aside)) if args.set_aside else {},
            "failure_samples": [{"member": names.get(f["member_id"]), "status": f["status"], "detail": f["detail"]}
                                for f in failures[:8]],
            "not_confirmable": {key: dict(collections.Counter(values).most_common(12))
                                for key, values in reasons.items()},
        }
    report["finished_at_utc"] = now()
    path = private_write("confirm-" + now().replace(":", "")[11:17] + ".json", report)
    summary = {name: {"部材": f["members"], "確認を依頼": f["requested"], "確認済みにした": f["confirmed"],
                      "断られた": f["failed"], "外した": f["set_aside"], "内訳": f["by_verdict"]}
               for name, f in report["floors"].items()}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print(json.dumps({"saved_to": str(path)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
