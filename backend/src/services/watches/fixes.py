"""見張りの「直す」と「取り消す」（2026-11-13・括弧つきの梁）。

見張りは数量の列を書き換えない。直すのは人の答え（画面の「直す」）で、部材の更新の決まった道
（api/members.py の _save_member_patches: 期待値の照合・操作の記録・要再計算の印・立体の作り直し）を通す。
直した記録は案件の設定の保護するキー watch_fixes に残し、そこから取り消せる（取り消しも同じ道を通る。
直した後に部材が変わっていたら、何も変えずに断る）。取り消しは採用の高さと中心の高さを直す前の値に戻す。
直した部材・取り消した部材は、読取確認で確かめ直す（確認の印は戻さない。製品の決まり: 値を元に戻しただけでは、
古い確認の証明を戻さない＝member_evidence_review.invalidate_evidence_resolutions と同じ考え）。

せいを直す「直す」（2026-11-24・梁のせいの和の書き方）: 計画の項目に change="height" があれば、input_review の根拠の
文に加えて部材のせい（height）を直す。記録に before_height・after_height を残し、取り消しでせいも戻す。

部材を作る「直す」（2026-11-13・1 階の床の段・床の候補）: 記録の created に、作った部材の番号と作った時の値
（取り消しで消す前に、人が変えていないかを比べる）を残す。取り消しは作った部材を消す（人が変えた部材があれば断る）。

直した値の印（2026-11-24 第 107 回）: 寸法を直す「直す」（せい・縦横・柱の高さ）は、input_review の watch_fixed_values に
{項目: 直した値} を残す。取込で付いた「採用の値が AI の読みと合わない」の印（field_readings.<項目>.declared_value_mismatch）は、
今の値がこの値と合えば、人の照合の印で解ける（member_evidence_review）。取り消しは input_review を直す前に戻すので、印も消える。

ここには記録の形と、直す前後の値の作り方だけを置く（純関数）。DB と取引は api/watch.py が持つ。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
import uuid

SETTING_FIXES = "watch_fixes"
FIXED_VALUES = "watch_fixed_values"
MAX_FIXES = 100            # 残す記録の数の上限（超えたら、取り消し済みの古い物から外す。取り消していない物は外さない）
MAX_NOTE = 1000


def saved_fixes(settings: dict | None) -> list[dict[str, Any]]:
    raw = (settings or {}).get(SETTING_FIXES)
    return [entry for entry in raw if isinstance(entry, dict) and entry.get("id")] if isinstance(raw, list) else []


def with_fixed_values(review: dict[str, Any], **values: float) -> dict[str, Any]:
    """input_review に、見張りの「直す」で入れた寸法（m）を残す（前に直した項目は残し、同じ項目は上書き）"""
    kept = review.get(FIXED_VALUES)
    kept = dict(kept) if isinstance(kept, dict) else {}
    return {**review, FIXED_VALUES: {**kept, **{key: float(value) for key, value in values.items()}}}


def fixed_review(review: dict | None, item: dict[str, Any], when: str) -> dict[str, Any]:
    """直した後の input_review。天端を注記の値（床板は質問の答えの値）にし、根拠の文に根拠と「見張りで直した」を足す
    （照合の印はそのまま。入力の指紋が変わるので、確認の印は保存の処理が外す＝読取確認で確かめ直す）"""
    before = dict(review or {})
    note = str(before.get("note") or "").strip()
    because = str(item.get("because") or "").strip() or f"注記「{item.get('rule')}」"
    addition = f"天端は{because}による（{when[:10]} 見張りで直した）"
    after = {**before, "level_datum": "floor", "level_reference": "top", "level_value_m": float(item["to_m"]),
             "note": (f"{note} ／ {addition}" if note else addition)[:MAX_NOTE]}
    return after


def fixed_height_review(review: dict | None, item: dict[str, Any], when: str) -> dict[str, Any]:
    """せいを直した後の input_review（梁のせいの和の書き方・2026-11-24）。根拠の文に「せいは◯◯による」を足すだけで、
    高さの基準は変えない（入力の指紋が変わるので、確認の印は保存の処理が外す）"""
    before = dict(review or {})
    note = str(before.get("note") or "").strip()
    addition = f"せい {float(item['to_m']) * 1000:.0f}mm は{item.get('because') or '見張りの答え'}による（{when[:10]} 見張りで直した）"
    return with_fixed_values({**before, "note": (f"{note} ／ {addition}" if note else addition)[:MAX_NOTE]},
                             height=item["to_m"])


def fixed_size_review(review: dict | None, item: dict[str, Any], when: str) -> dict[str, Any]:
    """幅と奥行を直した後の input_review（独立基礎の縦横と伏図の寸法線・2026-11-24）。根拠の文に「縦横は◯◯による」を
    足すだけで、高さの基準は変えない（入力の指紋が変わるので、確認の印は保存の処理が外す）"""
    before = dict(review or {})
    note = str(before.get("note") or "").strip()
    addition = (f"縦横 {float(item['to_w_m']) * 1000:.0f}×{float(item['to_d_m']) * 1000:.0f}mm は"
                f"{item.get('because') or '見張りの答え'}による（{when[:10]} 見張りで直した）")
    return with_fixed_values({**before, "note": (f"{note} ／ {addition}" if note else addition)[:MAX_NOTE]},
                             width=item["to_w_m"], depth=item["to_d_m"])


def height_change(member: Any, review_after: dict[str, Any], to_m: float) -> tuple[dict[str, Any], dict[str, Any]]:
    """せいを to_m にする部材の変更と、変更前に期待する値。天端は動かさない: 採用の高さ（天端・下端・中心）の記録が
    あれば保存の処理が中心を換算し直す。記録が無い部材は、中心をせいの差の半分だけ下げる（下へ延ばす）"""
    from src.services.member_input_review import review_center_z

    height = float(member.height or 0.0)
    changes: dict[str, Any] = {"height": to_m}
    expected: dict[str, Any] = {"height": member.height}
    if review_center_z(review_after, to_m) is None:
        drop = (to_m - height) / 2.0
        changes.update({"pos_z": round(float(member.pos_z or 0.0) - drop, 6),
                        "offset_z": round(float(member.offset_z or 0.0) - drop, 6)})
        expected.update({"pos_z": member.pos_z, "offset_z": member.offset_z})
    return changes, expected


def new_record(row: dict[str, Any], entries: list[dict[str, Any]], user_id: Any, now: datetime | None = None,
               created: list[dict[str, Any]] | None = None, record_id: str | None = None) -> dict[str, Any]:
    """直した記録 1 件。entries は [{"id", "name", "before", "after", "from_m", "to_m"}]。
    created は作った部材 [{"id", "name", "floor_id", "part", "key", "snapshot"}]（部材を作る「直す」だけ）"""
    at = (now or datetime.now(timezone.utc)).isoformat()
    record = {"id": record_id or str(uuid.uuid4()), "key": row["key"], "kind": row.get("kind"), "title": row.get("title"),
              "details": list(row.get("details") or [])[:20], "at": at, "by": str(user_id), "members": entries,
              "undone_at": None, "undone_by": None}
    if created:
        record["created"] = created
    return record


def with_record(settings: dict | None, record: dict[str, Any]) -> list[dict[str, Any]]:
    """記録を足した後の一覧（上限を超えたら、取り消し済みの古い物から外す）"""
    records = saved_fixes(settings) + [record]
    while len(records) > MAX_FIXES:
        index = next((i for i, entry in enumerate(records) if entry.get("undone_at")), None)
        if index is None:
            break        # 取り消していない記録は外さない（取り消せなくなるので）
        records.pop(index)
    return records


def with_undone(settings: dict | None, fix_id: str, user_id: Any, now: datetime | None = None) -> list[dict[str, Any]]:
    at = (now or datetime.now(timezone.utc)).isoformat()
    return [{**entry, "undone_at": at, "undone_by": str(user_id)} if entry.get("id") == fix_id else entry
            for entry in saved_fixes(settings)]


def summaries(settings: dict | None) -> list[dict[str, Any]]:
    """画面に出す、直した記録の一覧（新しい順・部材の前後の値は出さない）"""
    return [{"id": entry["id"], "key": entry.get("key"), "title": entry.get("title"), "details": entry.get("details") or [],
             "at": entry.get("at"), "count": len(entry.get("members") or []) + len(entry.get("created") or []),
             "created": len(entry.get("created") or []), "undone_at": entry.get("undone_at")}
            for entry in reversed(saved_fixes(settings))]
