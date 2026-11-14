"""部材1件の控除内訳を「人が検算できる形」で返すサービス（段階3-4）

なぜ要るか:
    型枠数量は「面を全部足して、上位部材と接触している分を引く」で決まる。
    計算するのは幾何だが、**それが正しいかを確かめるのは人**である。
    人が確かめるには「何 m² 引いたか」だけでなく
    「**どの部材と接触して**引いたか（相手の符号）」が見えないといけない。

    旧実装はここで常に 0 と空配列を返していた（「安全な空データ」というコメント付き）。
    画面はそれを「控除要因なし」と表示していたので、実際には 6.4 m² 引かれている
    スラブを開いても「控除ゼロ」と読めてしまい、検算にならなかった。

この API が絶対に混ぜてはいけない2つの状態:
    (a) 控除が本当に無い      … 根拠は生成済みで、接触が1件も無い／閾値以下だった
    (b) 根拠が生成されていない … まだ計算していない（何も分かっていない）
    両方を「控除要因なし」と表示するのが旧実装の欠陥。ここでは reason_status で
    分けて返し、(b) を「未計算」として画面に出させる。
    さらに (c) 幾何B系統の対象外（A式で計上される部材種別）も別扱いにする。
    (c) を「未計算」と言うと嘘になる（その部材は別の式で計上済みだから）。

数字の出どころ:
    calculation_reasons の calculation_type='formwork_b'（幾何B＝採用値を作る側）。
    ここに書かれている input_values は
    SpatialCalculationServiceV2.compute_formwork_breakdown が組み立てた判定内訳そのもの。
    このサービスは**再計算しない**。保存済みの根拠を読むだけ。
    再計算して見せると「画面の数字」と「採用値」が食い違い得るため、
    採用値と根拠の値が違うときは黙って直さず reason_matches_adopted=False で報告する。
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .calculation_constants import (
    CONNECTION_THRESHOLD,
    HYBRID_B_TYPES,
    SMALL_OPENING_THRESHOLD,
)
from ..utils.jis_round import jis_round

logger = logging.getLogger(__name__)

# 幾何B系統の根拠の種別。A系統（'formwork'）とは別物なので取り違えない
FORMWORK_B_TYPE = "formwork_b"

# reason_status の値。画面はこの3つで表示を分ける
STATUS_COMPUTED = "computed"            # 根拠あり（控除ゼロも含む＝「本当に控除が無い」）
STATUS_NOT_CALCULATED = "not_calculated"  # B対象の部材だが根拠が無い＝未計算
STATUS_NOT_APPLICABLE = "not_applicable"  # B対象外（A式で計上される種別）

_MEMBER_SQL = text("""
    SELECT
        m.id::text              AS member_id,
        m.name                  AS member_name,
        m.type                  AS member_type,
        f.name                  AS floor_name,
        f.project_id::text      AS project_id,
        m.formwork_area         AS formwork_area,
        m.formwork_area_sfcgal  AS formwork_area_sfcgal,
        COALESCE(m.is_locked, false)   AS is_locked,
        COALESCE(m.needs_review, false) AS needs_review,
        m.review_reason         AS review_reason
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE m.id = CAST(:member_id AS uuid)
      AND COALESCE(m.is_deleted, false) = false
""")

# 同一部材に複数行あり得る（再計算の履歴）。最新1件が現行の根拠
_REASON_SQL = text("""
    SELECT input_values, output_value, rule_applied, reasoning, created_at
    FROM calculation_reasons
    WHERE member_id = CAST(:member_id AS uuid)
      AND calculation_type = :ctype
    ORDER BY created_at DESC NULLS LAST
    LIMIT 1
""")

_OPENINGS_SQL = text("""
    SELECT id::text AS id, name, type, width, height, area, is_deducted
    FROM openings
    WHERE member_id = CAST(:member_id AS uuid)
    ORDER BY created_at, id
""")


def _as_dict(input_values: Any) -> Dict[str, Any]:
    """input_values は JSONB。ドライバによって dict か str で返る"""
    if isinstance(input_values, dict):
        return input_values
    if isinstance(input_values, str):
        try:
            return json.loads(input_values)
        except (ValueError, TypeError):
            return {}
    return {}


def _adopted_area(row) -> tuple[float, str]:
    """採用値と、その出どころ。

    規則は calculation_service.get_formwork_report / scripts/quantity_snapshot.py と
    同一（ロック優先 → B対象種別は SFCGAL → それ以外は A式）。
    ここで別の規則を書くと「画面の採用値」と「集計の採用値」が割れる。
    """
    if row.is_locked:
        return jis_round(float(row.formwork_area or 0.0), 2), "locked"
    if row.member_type in HYBRID_B_TYPES:
        if row.formwork_area_sfcgal is not None:
            return jis_round(float(row.formwork_area_sfcgal), 2), "geometry_b"
        return jis_round(float(row.formwork_area or 0.0), 2), "estimation_a"
    return jis_round(float(row.formwork_area or 0.0), 2), "estimation_a"


def _contact_rows(breakdown: Dict[str, Any], threshold: float) -> List[Dict[str, Any]]:
    """接触1件ごとの判定。控除されなかった接触も**必ず**返す。

    「引かなかった」も判定結果であり、人が確かめる対象。落とすと
    「見えていない＝無い」と読まれる（この画面が直そうとしている欠陥そのもの）。

    判定不能（SFCGAL が面積を出せなかった接触・contact_area=None）も同じ理由で返す。
    控除されずに数量が上振れしている側なので、控除された接触より確認の必要が大きい。
    """
    out: List[Dict[str, Any]] = []
    for c in breakdown.get("contacts", []) or []:
        name = c.get("other_name")
        area = c.get("contact_area")
        deducted = bool(c.get("deducted"))
        # 旧い根拠には undetermined キーが無い。面積が無い＝判定不能として扱う。ただし差し込みの相手との接触
        # （mlit_insertion_covered）は、面積が解けなくても相手の中の範囲で数えないので判定不能ではない（2026-11-14 レビュー）
        undetermined = ((bool(c.get("undetermined")) or area is None)
                        and c.get("deduction_rule") != "mlit_insertion_covered")
        if undetermined:
            judgement = "判定不能（面積を求められず控除していません＝多めの側。図面で確認）"
        elif deducted:
            rule = c.get("deduction_rule")
            judgement = (
                "先側で控除（梁床板・同幅柱梁は1㎡免除の対象外）"
                if rule in ("mlit_beam_slab_first", "mlit_equal_width_column_beam_first")
                # 壁式構造（案件の設定）の壁と床板の接続部（通則(2)2)・2026-11-11）
                else "先側で控除（壁式構造の壁と床板は1㎡免除の対象外）" if rule == "mlit_wall_slab_first"
                else "控除（壁式構造の床板は壁の内法・1㎡免除の対象外）" if rule == "mlit_wall_slab_inner"
                # 床板の底に梁・基礎の天端が接する所（梁と床板・通則(2)2)・2026-11-14）
                else "控除（梁・基礎の天端に載る床板の底・1㎡免除の対象外）" if rule == "mlit_slab_on_beam_top"
                # 差し込み（T の取り合い・v18・2026-11-14）
                else "数えない（差し込み: 相手の外形の中の面・基準の内法）" if rule == "mlit_insertion_inside"
                else "控除（差し込みの取り合い〈切り欠き〉が 1.0㎡ を超える）" if rule == "mlit_insertion_notch"
                else "端の接続部は拾わない" if rule == "mlit_edge_contact"
                else "控除")
        elif c.get("deduction_rule") == "mlit_stair_wall":
            judgement = "控除しない（階段スラブによる壁の型枠の欠除はない）"
        elif c.get("deduction_rule") == "mlit_small_connection_kept":
            judgement = f"控除しない（接触 {area} m² ≤ 閾値 {threshold} m²。床の底面に含める）"
        elif c.get("deduction_rule") == "mlit_later_part":
            judgement = "控除しない（接続面は先側部材で控除）"
        elif c.get("deduction_rule") == "mlit_insertion_notch":
            judgement = f"控除しない（差し込みの取り合い〈切り欠き〉{area} m² ≤ 閾値 {threshold} m²・面に戻した）"
        elif c.get("deduction_rule") == "mlit_insertion_covered":
            judgement = "控除しない（差し込み: 相手の外形の中の範囲に含めて数えない分に入れた）"
        else:
            judgement = f"控除しない（接触 {area} m² ≤ 閾値 {threshold} m²）"
        face_idx = c.get("face_idx")
        out.append({
            "other_id": c.get("other_id"),
            "other_name": name,
            # 名前が無いのは「相手が無名」ではなく「この根拠を作った時点では
            # 符号を記録していなかった」。区別できないと人が図面を探しに行けない
            "other_name_status": "recorded" if name else "unrecorded",
            "other_type": c.get("other_type"),
            # どの面での接触か。同じ相手と複数の面で接する組が実データで多数あり
            # （基準案件で180組）、面が分からないと「理由なく重複した行」に見える。
            # 旧い根拠には無いので None（画面は「—」を出す）
            "face_idx": face_idx,
            "face_label": (f"面{face_idx}" if face_idx is not None else None),
            "contact_area": area,
            "deducted": deducted,
            "undetermined": undetermined,
            "judgement": judgement,
        })
    return out


def _contact_consistency(contacts: List[Dict[str, Any]],
                         contact_deduction: Any,
                         breakdown: Dict[str, Any]) -> tuple[Any, bool | None, str | None]:
    """控除行の合計と『接続部控除』が一致するか（2026-08-03 段階3 是正）

    エンジンは同一面での控除合計を面の面積で頭打ちにする（min(face_ded, face_area)）。
    これが効くと **画面の控除行を人が足した値 > 接続部控除** になる。
    足して合わない表は検算道具として最悪の壊れ方をするので、
    黙って表示せず「なぜ合わないか」を出す。

    Returns: (控除行の合計, 一致しているか, 食い違いの説明)
    """
    values = [c["contact_area"] for c in contacts
              if c["deducted"] and c["contact_area"] is not None]
    if not values and contact_deduction is None:
        return (None, None, None)
    rows_sum = jis_round(sum(float(v) for v in values), 2)
    if contact_deduction is None:
        return (rows_sum, None, None)

    matches = abs(rows_sum - float(contact_deduction)) < 0.005
    if matches:
        return (rows_sum, True, None)

    clamped_faces = breakdown.get("clamped_faces") or 0
    overlap_removed = breakdown.get("overlap_removed_amount") or 0
    if overlap_removed:
        note = (
            f"控除行の合計 {rows_sum} m² のうち、同一面の重複接触 "
            f"{overlap_removed} m² は和集合として一度だけ控除しています。"
            f"接続部控除 {contact_deduction} m² が採用値です。"
        )
        if clamped_faces:
            note += f"さらに面の面積上限で {breakdown.get('clamped_amount')} m² を除いています。"
    elif clamped_faces:
        note = (
            f"控除行の合計 {rows_sum} m² と接続部控除 {contact_deduction} m² が違います。"
            f"同一面で控除が重なり、面の面積で頭打ちになった面が {clamped_faces} 面あります"
            f"（切り捨て {breakdown.get('clamped_amount')} m²）。"
            "重複して引かないための処理で、採用値は接続部控除の方です。"
        )
    else:
        note = (
            f"控除行の合計 {rows_sum} m² と接続部控除 {contact_deduction} m² が一致しません。"
            "根拠の内訳が壊れている可能性があります（再計算して確認してください）。"
        )
    return (rows_sum, False, note)


class AuditService:
    """部材の積算根拠（控除内訳）を保存済みデータから読み出して返す"""

    @staticmethod
    async def analyze_deductions(db: AsyncSession, member_id: UUID) -> Dict[str, Any]:
        """部材1件の控除内訳を返す（再計算しない・保存済みの根拠を読むだけ）

        Returns: 画面用の dict。部材が無ければ {"error": ...}（API 層が 404 にする）
        """
        row = (await db.execute(_MEMBER_SQL, {"member_id": str(member_id)})).first()
        if row is None:
            return {"error": "Member not found"}

        adopted_area, area_source = _adopted_area(row)
        warnings: List[str] = []

        reason = (await db.execute(
            _REASON_SQL, {"member_id": str(member_id), "ctype": FORMWORK_B_TYPE})).first()
        # 開口の閾値は積算モードで変わる。根拠があるならそのモードで判定する
        reason_mode = _as_dict(reason.input_values).get("mode") if reason is not None else None

        openings = await AuditService._openings(
            db, member_id, reason_mode, row.member_type)

        base: Dict[str, Any] = {
            "member_id": row.member_id,
            "member_name": row.member_name,
            "member_type": row.member_type,
            "floor_name": row.floor_name,
            "project_id": row.project_id,
            "unit": "m2",
            "adopted_area": adopted_area,
            "area_source": area_source,
            # 未計算のときに 0 を返さない。0 は「控除ゼロ」という**主張**になってしまう
            "gross_faces_area": None,
            "contact_deduction": None,
            "small_opening_addback": None,
            "slab_opening_deduction": None,
            "reason_output_area": None,
            "face_count": None,
            "contact_threshold": None,
            "mode": None,
            "undetermined_contacts": None,
            "reason_matches_adopted": None,
            "contacts": [],
            "deducted_count": 0,
            "not_deducted_count": 0,
            "undetermined_count": 0,
            # 接触は「面ごと」に数える。相手部材の本数と混同させないため両方返す
            "contact_member_count": 0,
            "contacts_sum": None,
            "contacts_sum_matches_deduction": None,
            "contacts_sum_note": None,
            "openings": openings,
            "rule_applied": None,
            "reasoning": None,
            "calculated_at": None,
        }

        if reason is None:
            if row.member_type in HYBRID_B_TYPES:
                base["reason_status"] = STATUS_NOT_CALCULATED
                base["status_label"] = "未計算"
                base["status_detail"] = (
                    "この部材の幾何B系統の計算根拠がまだ生成されていません。"
                    "控除が無いのではなく、**まだ分かっていない**状態です。"
                    "積算を実行すると根拠が生成されます。"
                )
            else:
                base["reason_status"] = STATUS_NOT_APPLICABLE
                base["status_label"] = "幾何B系統の対象外"
                base["status_detail"] = (
                    f"部材種別 {row.member_type} は幾何B系統（面接触×積算基準補正層）の"
                    "対象外で、A式で計上されています。この画面の控除内訳は出ません。"
                )
            if base["reason_status"] == STATUS_NOT_CALCULATED and area_source == "geometry_b":
                # 数量だけ残って根拠が無い状態。この値は今のところ誰も検算できない
                warnings.append(
                    f"採用値 {adopted_area} m² は幾何B系統の値として保存されていますが、"
                    "その根拠が残っていません。この数字は現状**検算できません**。"
                    "再計算して根拠を作り直してください。"
                )
            if row.needs_review:
                warnings.append(f"要確認フラグあり: {row.review_reason or '理由未記録'}")
            base["warnings"] = warnings
            return base

        bd = _as_dict(reason.input_values)
        threshold = bd.get("contact_threshold", CONNECTION_THRESHOLD)
        mode = bd.get("mode")
        contacts = _contact_rows(bd, threshold)
        reason_area = jis_round(float(reason.output_value), 2)
        contacts_sum, sum_matches, sum_note = _contact_consistency(
            contacts, bd.get("contact_deduction"), bd)

        base.update({
            "reason_status": STATUS_COMPUTED,
            "status_label": "根拠あり",
            "status_detail": None,
            "gross_faces_area": bd.get("gross_faces_area"),
            "contact_deduction": bd.get("contact_deduction"),
            "small_opening_addback": bd.get("small_opening_addback"),
            "slab_opening_deduction": bd.get("slab_opening_deduction"),
            "reason_output_area": reason_area,
            "face_count": bd.get("face_count"),
            "contact_threshold": threshold,
            "mode": mode,
            "undetermined_contacts": bd.get("undetermined_contacts", 0),
            "contacts": contacts,
            # 件数はいずれも **面接触の数**（相手部材の本数ではない）。
            # 1本の梁が同じ柱と3面で接すれば3件になる
            "deducted_count": sum(1 for c in contacts
                                  if c["deducted"] and not c["undetermined"]),
            "not_deducted_count": sum(1 for c in contacts
                                      if not c["deducted"] and not c["undetermined"]),
            "undetermined_count": sum(1 for c in contacts if c["undetermined"]),
            "contact_member_count": len({c["other_id"] for c in contacts
                                         if c["other_id"]}),
            # 控除行の合計と接続部控除の突き合わせ（足して合わない表を黙って出さない）
            "contacts_sum": contacts_sum,
            "contacts_sum_matches_deduction": sum_matches,
            "contacts_sum_note": sum_note,
            "rule_applied": reason.rule_applied,
            "reasoning": reason.reasoning,
            "calculated_at": reason.created_at.isoformat() if reason.created_at else None,
        })

        # 根拠の値と採用値の一致。ここが False のとき、下の内訳は
        # **採用値の説明になっていない**。黙って一致させない（それは数字の捏造）
        matches = abs(reason_area - adopted_area) < 0.005
        base["reason_matches_adopted"] = matches
        if not matches:
            if area_source == "locked":
                warnings.append(
                    f"採用値 {adopted_area} m² は人が確定した値（ロック）です。"
                    f"以下の内訳は幾何計算の結果 {reason_area} m² の説明で、採用値の説明ではありません。"
                )
            elif area_source == "estimation_a":
                warnings.append(
                    f"採用値 {adopted_area} m² は A式の値です。"
                    f"以下の内訳は幾何B {reason_area} m² の説明で、採用値の説明ではありません。"
                )
            else:
                warnings.append(
                    f"根拠の値 {reason_area} m² と採用値 {adopted_area} m² が一致しません。"
                    "根拠が古い可能性があります（再計算してください）。"
                )

        if sum_note:
            warnings.append(sum_note)

        if bd.get("undetermined_contacts"):
            named = [c["other_name"] for c in contacts
                     if c["undetermined"] and c["other_name"]]
            who = f"（相手: {', '.join(named[:5])}{' ほか' if len(named) > 5 else ''}）" \
                if named else ""
            warnings.append(
                f"判定不能な接触が {bd['undetermined_contacts']} 件あります"
                f"{who}（控除せずに計上＝多めの側）。図面で確認してください。"
            )
        if any(c["other_name_status"] == "unrecorded" for c in contacts):
            warnings.append(
                "相手部材の符号が記録されていない接触があります"
                "（この根拠を生成した時点では符号を保存していませんでした）。"
                "再計算すると符号が記録されます。"
            )
        if row.needs_review:
            warnings.append(f"要確認フラグあり: {row.review_reason or '理由未記録'}")

        base["warnings"] = warnings
        return base

    @staticmethod
    async def _openings(
        db: AsyncSession, member_id: UUID, mode: Optional[str],
        member_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """開口の一覧。面積と、**その部材種別で実際にどう効くか**を添える。

        ⚠ 部材種別で分岐する（2026-08-03 段階3 是正）。以前は全部材へ同じ規則
        （閾値超なら「控除対象」）を当てていたため、実エンジンと食い違っていた:
          - 壁(WAL): 開口は net_geometry から切り抜かれるので **両面ぶん効く**。
            小開口（閾値以下）は ×2.0 で戻す（spatial_calculation_service_v2）。
            つまり実効の控除は面積 × 2 で、面積 × 1 を出すと上段の
            「小開口戻し」セルと手で突き合わせたとき必ず2倍ずれる。
          - スラブ(SLB): 閾値超の開口だけ底面1面ぶん（面積 × 1）を算術控除する。
          - それ以外（SLA・GIR・COL・FGB…）: **どこでも控除されない**。
            それでも「控除対象（閾値超）」と書いていたので、数量が1m²も
            減っていないのに画面が減ったと断言していた。

        規則判定は「保存された結果」ではなく閾値の再適用なので、
        judgement_source で「規則から導いた」と明示する（結果そのものではない）。
        正典は calculation_constants.OPENING_AWARE_TYPES と
        spatial_queries.SELECT_WALL_OPENINGS / SELECT_SLAB_OPENINGS。
        """
        rows = (await db.execute(_OPENINGS_SQL, {"member_id": str(member_id)})).all()
        if not rows:
            return []
        threshold = SMALL_OPENING_THRESHOLD if (mode is None or mode == "standard") else 0.0
        out = []
        for r in rows:
            area = r.area
            area_status = "stored"
            if area is None and r.width is not None and r.height is not None:
                area = jis_round(float(r.width) * float(r.height), 3)
                area_status = "derived_from_size"
            over = area is not None and float(area) > threshold

            # 実効の控除倍率。この部材種別で開口が型枠面積に効く係数
            if member_type == "WAL":
                factor = 2.0        # 両面ぶん切り抜かれる
            elif member_type == "SLB":
                factor = 1.0        # 底面1面ぶんを算術控除
            else:
                factor = 0.0        # A式・幾何Bのどちらも開口を見ていない
            effective = (jis_round(float(area) * factor, 3)
                         if (over and area is not None and factor) else 0.0)

            if factor == 0.0:
                judgement = (
                    f"控除されない（部材種別 {member_type or '不明'} の開口は"
                    "型枠数量に反映していません）")
            elif not over:
                judgement = f"控除しない（{threshold} m² 以下）"
            elif member_type == "WAL":
                judgement = f"控除（両面ぶん −{effective} m²）"
            else:
                judgement = f"控除（底面1面ぶん −{effective} m²）"

            out.append({
                "id": r.id,
                "name": r.name,
                "type": r.type,
                "width": r.width,
                "height": r.height,
                "area": area,
                "area_status": area_status,
                "is_deducted_flag": bool(r.is_deducted),
                "over_threshold": over,
                "threshold": threshold,
                # 実際に数量へ効く量（0.0＝この部材では効かない）。
                # 画面はこちらを出す＝上段の集計セルと手で突き合わせられる
                "effective_deduction": effective,
                "deduction_factor": factor,
                "affects_quantity": factor > 0.0,
                "judgement": judgement,
                "judgement_source": "rule",
            })
        return out
