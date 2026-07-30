"""
公共建築数量積算基準 準拠 型枠面積計算エンジン

国土交通省「公共建築数量積算基準（令和5年改定）」に基づく。

基本原則:
- 型枠 = コンクリート各部分の側面＋底面の面積
- 接続部は「さきの部分」の接触面を控除
- 接続部面積が1.0m²以下の場合は控除しない（開口は0.5m²）

参照: https://www.mlit.go.jp/common/001178206.pdf
"""
import logging
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.calculation_constants import (
    CONNECTION_THRESHOLD,
    HYBRID_B_TYPES,
    SMALL_OPENING_THRESHOLD,
)
from src.services.formwork_result import FormworkResult
from src.services.opening_service import OpeningProcessingService
from src.services.special_formwork_service import SpecialFormworkService, SPECIAL_TYPES, SPECIAL_LABELS
from src.services.auxiliary_items_service import AuxiliaryItemsService
from src.utils.jis_round import jis_round

logger = logging.getLogger(__name__)


# ============================================================
# 型枠区分の日本語ラベル（S1-B 追加・社内フォーマット出力用）
# ============================================================

FORMWORK_TYPE_LABELS = {
    "NORMAL": "普通型枠",
    "EXPOSED": "打放型枠",
}

LOCATION_TYPE_LABELS = {
    "FOUNDATION": "基礎部",
    "ABOVE_GROUND": "地上部",
    "EQUIPMENT_FOUNDATION": "設備基礎",
}


def _horizontal_length(m) -> float:
    """壁系部材（WAL/FND/FGB）の水平延長（m）。

    長手の判定は _calc_wall / _calc_foundation_beam と同一契約の max(width, depth)。
    AI取込の Y 方向部材はスパンが depth に格納されるため、width 固定は壁厚を
    延長と誤認して補助項目（目地棒・止水板）が桁違いに過小になる（2026-07-28 敵対レビュー検出）。
    """
    return max(float(m.width or 0), float(m.depth or 0))


def _classification_label(formwork_type: str, location_type: str) -> str:
    """型枠区分の組み合わせから日本語ラベルを生成"""
    ft = FORMWORK_TYPE_LABELS.get(formwork_type, formwork_type)
    lt = LOCATION_TYPE_LABELS.get(location_type, location_type)
    return f"{ft} {lt}"


class EstimationService:
    """公共建築数量積算基準に準拠した型枠面積計算"""

    @staticmethod
    async def calculate_project(db: AsyncSession, project_id: UUID) -> dict:
        """
        プロジェクト全体の型枠面積を積算基準に基づいて計算

        Returns:
            dict: {
                "results": [FormworkResult, ...],
                "summary": { by_type, by_floor, total },
                "mode": "estimation_standard"
            }
        """
        # 全部材を取得（階・部材種別でソート）
        sql = text("""
            SELECT m.id, m.name, m.type, m.width, m.height, m.depth,
                   m.pos_x, m.pos_y, m.pos_z,
                   f.name as floor_name, f.elevation,
                   m.floor_id,
                   m.formwork_type, m.location_type,
                   m.is_locked, m.formwork_area, m.formwork_area_sfcgal,
                   m.concrete_volume
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND COALESCE(m.is_deleted, false) = false
            ORDER BY f.elevation, m.type, m.name
        """)
        result = await db.execute(sql, {"pid": project_id})
        members = result.fetchall()

        # 開口部を取得
        opening_sql = text("""
            SELECT o.member_id, o.width, o.height, o.name, o.type
            FROM openings o
            JOIN members m ON o.member_id = m.id
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
        """)
        opening_result = await db.execute(opening_sql, {"pid": project_id})
        openings_by_member = {}
        for o in opening_result.fetchall():
            mid = str(o.member_id)
            if mid not in openings_by_member:
                openings_by_member[mid] = []
            openings_by_member[mid].append(o)

        # 同一階の部材マップ（接続部計算用）
        floor_members = {}
        for m in members:
            fid = str(m.floor_id)
            if fid not in floor_members:
                floor_members[fid] = []
            floor_members[fid].append(m)

        # 部材別計算
        results = []
        for m in members:
            mid = str(m.id)
            fid = str(m.floor_id)
            w, h, d = m.width or 0, m.height or 0, m.depth or 0

            # S1-3: 寸法バリデーション
            dim_errors = []
            if m.type in ('COL','GIR','BEM','WAL','FND','FGB','PAR','RWL','HRW') and w == 0:
                dim_errors.append("幅(width)が未入力")
            if m.type in ('COL','WAL','FND','FGB','PAR','STR','RWL','PIT','HRW') and h == 0:
                dim_errors.append("高さ(height)が未入力")
            if m.type in ('COL','GIR','BEM','SLB','PIT','DOM','EVE') and d == 0:
                dim_errors.append("奥行(depth)が未入力")
            if dim_errors:
                guidance = "、".join(dim_errors) + "。部材一覧表で寸法を入力してください"
                r = FormworkResult(
                    member_id=str(m.id), member_name=m.name, member_type=m.type,
                    gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                    reasons=[f"計算スキップ: {guidance}"], has_error=True,
                )
                # 型枠区分を反映
                ft = getattr(m, "formwork_type", None)
                lt = getattr(m, "location_type", None)
                r.formwork_type = (ft.value if hasattr(ft, "value") else (ft or "NORMAL"))
                r.location_type = (lt.value if hasattr(lt, "value") else (lt or "ABOVE_GROUND"))
                results.append(r)
                continue

            openings = openings_by_member.get(mid, [])
            adjacent = floor_members.get(fid, [])

            if m.type == 'COL':
                r = EstimationService._calc_column(m, w, h, d, adjacent)
            elif m.type in ('GIR', 'BEM'):
                r = EstimationService._calc_beam(m, w, h, d, adjacent)
            elif m.type == 'WAL':
                r = EstimationService._calc_wall(m, w, h, d, openings)
            elif m.type == 'SLB':
                r = EstimationService._calc_slab(m, w, h, d, openings)
            elif m.type in ('FND',):
                r = EstimationService._calc_foundation(m, w, h, d)
            elif m.type in ('FGB',):
                r = EstimationService._calc_foundation_beam(m, w, h, d)
            elif m.type == 'PAR':
                r = EstimationService._calc_parapet(m, w, h, d)
            elif m.type == 'STR':
                r = EstimationService._calc_stairs(m, w, h, d)
            # S2: 追加5部材型
            elif m.type == 'RWL':
                r = EstimationService._calc_retaining_wall(m, w, h, d)
            elif m.type == 'PIT':
                r = EstimationService._calc_pit(m, w, h, d)
            elif m.type == 'DOM':
                r = EstimationService._calc_doma(m, w, h, d)
            elif m.type == 'EVE':
                r = EstimationService._calc_eave(m, w, h, d)
            elif m.type == 'HRW':
                r = EstimationService._calc_handrail_wall(m, w, h, d)
            # S1-C: 特殊型枠
            elif m.type == 'MIZ':
                r = SpecialFormworkService._calc_miz(m, w, h, d)
            elif m.type == 'KMB':
                r = SpecialFormworkService._calc_kmb(m, w, h, d)
            elif m.type == 'JTK':
                r = SpecialFormworkService._calc_jtk(m, w, h, d)
            elif m.type == 'YDS':
                r = SpecialFormworkService._calc_yds(m, w, h, d)
            elif m.type == 'LAS':
                r = SpecialFormworkService._calc_las(m, w, h, d)
            elif m.type == 'UCH':
                r = SpecialFormworkService._calc_uch(m, w, h, d)
            elif m.type == 'SUC':
                r = SpecialFormworkService._calc_suc(m, w, h, d)
            else:
                r = EstimationService._calc_generic(m, w, h, d)

            # 型枠区分を結果に反映（S1-B 追加）
            # SA Enum / 文字列 / None の 3 ケースに対応（None 時は DB default の文字列）
            ft = getattr(m, "formwork_type", None)
            lt = getattr(m, "location_type", None)
            r.formwork_type = (ft.value if hasattr(ft, "value") else (ft or "NORMAL"))
            r.location_type = (lt.value if hasattr(lt, "value") else (lt or "ABOVE_GROUND"))

            results.append(r)

        # 計算根拠の冪等化: 同一プロジェクトの A系統（積算式・calculation_type='formwork'）のみ削除。
        # B系統（幾何・'formwork_b'）の根拠は SpatialCalculationServiceV2 側が自系統で管理するため消さない
        await db.execute(
            text("""
                DELETE FROM calculation_reasons
                WHERE project_id = :pid
                  AND calculation_type IN ('formwork', 'error')
            """),
            {"pid": project_id},
        )

        # 計算根拠の input_values 生成用に部材行マップを作成
        member_by_id = {str(m.id): m for m in members}

        # DB更新: estimation_area カラム + needs_review + 計算根拠ログ
        for r in results:
            if r.has_error:
                # S1-3: エラー部材 → needs_review=TRUE + review_reason
                error_reason = "; ".join(r.reasons)
                await db.execute(text("""
                    UPDATE members SET
                        formwork_area = 0,
                        concrete_volume = 0,
                        effective_area = 0,
                        needs_review = TRUE,
                        review_reason = :reason
                    WHERE id = :mid
                      AND COALESCE(is_locked, false) = false
                """), {
                    "reason": error_reason[:500],
                    "mid": r.member_id,
                })
            else:
                # S2-8: effective_area = net_area（開口控除後の値）
                await db.execute(text("""
                    UPDATE members SET
                        formwork_area = :fw,
                        concrete_volume = :cv,
                        effective_area = :ea,
                        needs_review = FALSE,
                        review_reason = NULL
                    WHERE id = :mid
                      AND COALESCE(is_locked, false) = false
                """), {
                    "fw": jis_round(r.net_area, 2),
                    "cv": jis_round(r.concrete_volume, 3),
                    "ea": jis_round(r.net_area, 2),
                    "mid": r.member_id,
                })

            # 計算根拠ログ（公共工事監査用・reason ごとに 1 行）
            member = member_by_id.get(r.member_id)
            if member is None:
                continue
            input_values = {
                "width": float(member.width or 0),
                "depth": float(member.depth or 0),
                "height": float(member.height or 0),
                "gross_area": jis_round(r.gross_area, 2),
                "deduction": jis_round(r.deduction, 2),
                "net_area": jis_round(r.net_area, 2),
            }
            for reason_text in r.reasons:
                await OpeningProcessingService.log_calculation_reason(
                    db=db,
                    project_id=project_id,
                    member_id=member.id,
                    calculation_type="error" if r.has_error else "formwork",
                    rule_applied=f"{r.member_type}型枠計算",
                    input_values=input_values,
                    output_value=jis_round(r.net_area, 2),
                    reasoning=reason_text[:500],  # CalculationReason.reasoning VARCHAR(500)
                )

        await db.commit()

        # 採用値（契約数量のSSoT）を部材ごとに一度だけ確定し、明細行とサマリの両方で同一値を使う。
        # 採用規則は読込ハイブリッド（calculation_service.py の CASE）と完全一致:
        #   ロック部材        = DB保存済みの人間確定値（D1・P1ガードで再計算から保護）
        #   HYBRID_B_TYPES   = formwork_area_sfcgal（幾何×積算基準補正層・第2段）
        #   それ以外          = 積算式の新計算値（特殊型枠7種・形状特異型）
        # ロック中でも formwork_area 未設定（計算前ロックの異常系）は数量欠損を避けて
        # 新計算値へフォールバックする。
        # 丸めは「部材単位で jis_round(2) → 単純和」に統一（行合計と総合計の不一致防止）
        adopted_by_member: dict = {}
        for r in results:
            _m = member_by_id.get(r.member_id)
            _locked = bool(getattr(_m, "is_locked", False)) if _m is not None else False
            _sfcgal = getattr(_m, "formwork_area_sfcgal", None) if _m is not None else None
            if _locked and _m is not None and _m.formwork_area is not None:
                _fw, _cv, _src = float(_m.formwork_area), float(_m.concrete_volume or 0), "locked"
            elif r.member_type in HYBRID_B_TYPES and _sfcgal is not None:
                _fw, _cv, _src = float(_sfcgal), r.concrete_volume, "geometry_b"
            else:
                _fw, _cv, _src = r.net_area, r.concrete_volume, "estimation_a"
            adopted_by_member[r.member_id] = (jis_round(_fw, 2), jis_round(_cv, 3), _src)

        # サマリー
        by_type = {}
        by_floor = {}
        # 型枠区分別集計（S1-B 追加）: key=(formwork_type, location_type)
        by_classification: dict[tuple[str, str], dict] = {}
        # 3-3 視覚トレーサビリティ: 内訳書の各行がどの部材の積み上げかを保持する。
        # 数量は既存ロジックのまま（追加のみ）で、行→部材の逆引きを可能にする
        member_ids_by_classification: dict[tuple[str, str], list] = {}
        member_ids_by_type: dict[str, list] = {}
        total_fw = 0
        total_cv = 0

        for r in results:
            fw_sum, cv_sum, _ = adopted_by_member[r.member_id]

            # By type
            t = r.member_type
            if t not in by_type:
                by_type[t] = {"count": 0, "formwork": 0, "concrete": 0}
            by_type[t]["count"] += 1
            by_type[t]["formwork"] += fw_sum
            by_type[t]["concrete"] += cv_sum
            member_ids_by_type.setdefault(t, []).append(str(r.member_id))

            # By classification (S1-B)
            # 特殊型枠7種は内訳書の「特殊型枠」セクションで別掲するため、
            # コア区分(by_classification)から除外する（旧実装は両方に計上され
            # 内訳書の総合計が特殊型枠分だけ過大になる二重計上だった）
            if r.member_type not in SPECIAL_TYPES:
                ck = (r.formwork_type, r.location_type)
                if ck not in by_classification:
                    by_classification[ck] = {"count": 0, "formwork_area": 0.0, "concrete_volume": 0.0}
                by_classification[ck]["count"] += 1
                by_classification[ck]["formwork_area"] += fw_sum
                by_classification[ck]["concrete_volume"] += cv_sum
                member_ids_by_classification.setdefault(ck, []).append(str(r.member_id))

            total_fw += fw_sum
            total_cv += cv_sum

        # by_classification を list 形式に変換（順序保証・フロント描画しやすい）
        by_classification_list = [
            {
                "formwork_type": ft,
                "location_type": lt,
                "label": _classification_label(ft, lt),
                "count": v["count"],
                "formwork_area": jis_round(v["formwork_area"], 2),
                "concrete_volume": jis_round(v["concrete_volume"], 3),
                "member_ids": member_ids_by_classification.get((ft, lt), []),
            }
            for (ft, lt), v in sorted(by_classification.items())
        ]

        # S1-C: 特殊型枠の集計
        special_formwork = [
            {
                "type": t,
                "label": SPECIAL_LABELS[t],
                "count": by_type[t]["count"],
                "formwork_area": jis_round(by_type[t]["formwork"], 2),
                "member_ids": member_ids_by_type.get(t, []),
            }
            for t in SPECIAL_TYPES if t in by_type
        ]

        # S1-D: 補助項目の算出
        # 目地棒・止水板の母数=壁/基礎壁の水平延長（m）。
        # 長手の判定は _calc_wall / _calc_foundation_beam と同じ契約 max(width, depth)
        # （Y方向部材はスパンが depth に入るため width 固定だと壁厚を延長と誤認し桁違いに過小）
        wall_length = sum(
            _horizontal_length(m) for m in member_by_id.values()
            if m.type == "WAL" and not getattr(m, "is_deleted", False)
        )
        foundation_length = sum(
            _horizontal_length(m) for m in member_by_id.values()
            if m.type in ("FND", "FGB") and not getattr(m, "is_deleted", False)
        )
        summary_for_aux = {
            "total_formwork": jis_round(total_fw, 2),
            "by_type": by_type,
            "wall_length": jis_round(wall_length, 2),
            "foundation_length": jis_round(foundation_length, 2),
        }
        auxiliary_items = [
            {
                "name": item.name,
                "quantity": jis_round(item.quantity, 2),
                "unit": item.unit,
                "basis": item.basis,
            }
            for item in AuxiliaryItemsService.calculate(summary_for_aux)
        ]

        # S1-E: 打込み金物手間（Project.settings から読み取り）
        project_result = await db.execute(
            text("SELECT settings FROM projects WHERE id = :pid"),
            {"pid": project_id},
        )
        project_row = project_result.fetchone()
        embedded_hardware = []
        if project_row and project_row.settings:
            embedded_hardware = project_row.settings.get("embedded_hardware", [])

        return {
            "results": [
                {
                    "member_id": r.member_id,
                    "member_name": r.member_name,
                    "member_type": r.member_type,
                    "formwork_type": r.formwork_type,       # S1-B 追加
                    "location_type": r.location_type,       # S1-B 追加
                    "gross_area": jis_round(r.gross_area, 2),
                    "deduction": jis_round(r.deduction, 2),
                    "net_area": jis_round(r.net_area, 2),
                    # 採用値（契約数量）と出所。明細行の合計が総合計と常に一致する唯一のカラム
                    "adopted_area": adopted_by_member[r.member_id][0],
                    "area_source": adopted_by_member[r.member_id][2],
                    "concrete_volume": jis_round(r.concrete_volume, 3),
                    "reasons": r.reasons,
                    "has_error": r.has_error,
                }
                for r in results
            ],
            "summary": {
                "by_type": {k: {kk: jis_round(vv, 2) for kk, vv in v.items()} for k, v in by_type.items()},
                "by_classification": by_classification_list,  # S1-B 追加
                "special_formwork": special_formwork,          # S1-C 追加
                "auxiliary_items": auxiliary_items,             # S1-D 追加
                "embedded_hardware": embedded_hardware,        # S1-E 追加
                "total_formwork": jis_round(total_fw, 2),
                "total_concrete": jis_round(total_cv, 3),
            },
            "mode": "estimation_standard",
            "standard": "公共建築数量積算基準（令和5年改定）",
        }

    # ================================================================
    # 部材別計算
    # ================================================================

    @staticmethod
    def _calc_column(m, w, h, d, adjacent) -> FormworkResult:
        """
        柱: 周長 × 高さ

        - 高さ = 梁下まで（seed データでは既に梁下高さ）
        - 梁取付部: 実際に柱へ到達している梁のみ接続部として評価し、
          1接続部あたり 1.0m² 以下なら控除しない（公共建築数量積算基準）
        - 旧実装の OR 判定（X範囲 or Y範囲の片方が重なれば接触扱い）は
          遠隔の梁まで控除し得たため、両軸の AABB 重なり判定へ是正。
          梁が柱を貫通する場合は接続部2面として面ごとに閾値判定する
        """
        try:
            perimeter = 2 * (w + d)
            gross = perimeter * h
            concrete_vol = w * d * h

            # 梁取付部の控除判定
            deduction = 0.0
            reasons = [f"柱型枠 = 周長({w:.3f}+{d:.3f})×2 × 高さ{h:.3f} = {jis_round(gross, 2)} m²"]

            TOL = 0.001  # 1mm: 「接して」配置された部材の数値誤差を吸収
            col_x0, col_x1 = m.pos_x - w / 2, m.pos_x + w / 2
            col_y0, col_y1 = m.pos_y - d / 2, m.pos_y + d / 2

            for adj in adjacent:
                if adj.type not in ('GIR', 'BEM'):
                    continue
                bw, bh, bd = adj.width or 0, adj.height or 0, adj.depth or 0
                beam_x0, beam_x1 = adj.pos_x - bw / 2, adj.pos_x + bw / 2
                beam_y0, beam_y1 = adj.pos_y - bd / 2, adj.pos_y + bd / 2

                # 両軸とも重なり（または接触）して初めて「柱に到達した梁」
                overlap_x = min(beam_x1, col_x1) - max(beam_x0, col_x0)
                overlap_y = min(beam_y1, col_y1) - max(beam_y0, col_y0)
                if overlap_x < -TOL or overlap_y < -TOL:
                    continue

                # 梁の長手方向（平面寸法の大きい方）から接触する柱面を決める
                if bw >= bd:
                    # X方向に架かる梁 → 柱の東西面に接触（面幅は柱奥行 d が上限）
                    contact_w = min(bd, d)
                    run0, run1, col_run0, col_run1 = beam_x0, beam_x1, col_x0, col_x1
                else:
                    # Y方向に架かる梁 → 柱の南北面に接触（面幅は柱幅 w が上限）
                    contact_w = min(bw, w)
                    run0, run1, col_run0, col_run1 = beam_y0, beam_y1, col_y0, col_y1

                # 梁が柱の両側へ抜ける（通し梁）なら接続部は2面
                faces = 2 if (run0 < col_run0 - TOL and run1 > col_run1 + TOL) else 1
                contact_area = contact_w * bh  # 1面（1接続部）あたり

                if contact_area > CONNECTION_THRESHOLD:
                    deduction += contact_area * faces
                    reasons.append(
                        f"梁({adj.name})接続 {faces}面 × {jis_round(contact_area, 2)} m²/面"
                        f" > {CONNECTION_THRESHOLD}m² → 控除 {jis_round(contact_area * faces, 2)} m²"
                    )
                else:
                    reasons.append(
                        f"梁({adj.name})接続 {faces}面 × {jis_round(contact_area, 2)} m²/面"
                        f" ≤ {CONNECTION_THRESHOLD}m² → 控除なし"
                    )

            net = max(gross - deduction, 0.0)
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='COL',
                gross_area=gross, deduction=deduction, net_area=net,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='COL',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_beam(m, w, h, d, adjacent) -> FormworkResult:
        """
        梁: (底面幅 + 両側面高さ×2) × スパン

        - スパン = 梁の長手方向長さ
        - 底面 = 梁幅 × スパン
        - 側面 = 梁せい × スパン × 2
        - スラブ接続部: スラブが実際に取り付く側面のみ、スラブ厚 × 接触長さを控除
          （1接続部あたり 1.0m² 以下は控除しない）
        - 旧実装は階内の最初のスラブを接触判定なしで両側面控除して break しており、
          端部梁（片側スラブ）の過大控除・離れたスラブの誤控除があったため是正
        """
        try:
            # 梁の長手方向を判定（width > depth なら X方向）
            if w > d:
                span = w
                beam_width = d  # 梁幅
            else:
                span = d
                beam_width = w  # 梁幅

            bottom = beam_width * span
            sides = h * span * 2
            gross = bottom + sides
            concrete_vol = beam_width * h * span

            deduction = 0.0
            reasons = [
                f"梁型枠 = 底面({beam_width:.3f}×{span:.3f}) + 側面({h:.3f}×{span:.3f}×2)",
                f"  = {jis_round(bottom, 2)} + {jis_round(sides, 2)} = {jis_round(gross, 2)} m²",
            ]

            TOL = 0.001  # 1mm: 「接して」配置された部材の数値誤差を吸収
            bx0, bx1 = m.pos_x - w / 2, m.pos_x + w / 2
            by0, by1 = m.pos_y - d / 2, m.pos_y + d / 2
            if w > d:
                # X方向の梁: 長手=X・直交=Y
                run0, run1, cross0, cross1 = bx0, bx1, by0, by1
            else:
                run0, run1, cross0, cross1 = by0, by1, bx0, bx1

            # スラブ接続部（スラブが取り付く側面のみ、スラブ厚 × 接触長さを控除）
            for adj in adjacent:
                if adj.type != 'SLB' or adj.id == m.id:
                    continue
                sw, sd = adj.width or 0, adj.depth or 0
                sx0, sx1 = adj.pos_x - sw / 2, adj.pos_x + sw / 2
                sy0, sy1 = adj.pos_y - sd / 2, adj.pos_y + sd / 2
                if w > d:
                    s_run0, s_run1, s_cross0, s_cross1 = sx0, sx1, sy0, sy1
                else:
                    s_run0, s_run1, s_cross0, s_cross1 = sy0, sy1, sx0, sx1

                # 長手方向の重なり = 接触長さ（なければ取り付いていない）
                contact_len = min(run1, s_run1) - max(run0, s_run0)
                if contact_len <= TOL:
                    continue
                # 直交方向にも接触（または重なり）していること
                if min(cross1, s_cross1) - max(cross0, s_cross0) < -TOL:
                    continue

                slab_t = adj.height or 0.15
                # スラブが梁のどちら側へ広がっているか（端部梁は片側のみ）
                for side_label, covered in (
                    ("+", s_cross1 > cross1 + TOL),
                    ("-", s_cross0 < cross0 - TOL),
                ):
                    if not covered:
                        continue
                    contact_area = slab_t * contact_len
                    if contact_area > CONNECTION_THRESHOLD:
                        deduction += contact_area
                        reasons.append(
                            f"スラブ({adj.name})接続({side_label}側) {slab_t:.3f}×{contact_len:.3f}"
                            f"={jis_round(contact_area, 2)} m² > {CONNECTION_THRESHOLD}m² → 控除"
                        )
                    else:
                        reasons.append(
                            f"スラブ({adj.name})接続({side_label}側) {jis_round(contact_area, 2)} m²"
                            f" ≤ {CONNECTION_THRESHOLD}m² → 控除なし"
                        )

            net = max(gross - deduction, 0.0)
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type=m.type,
                gross_area=gross, deduction=deduction, net_area=net,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type=m.type,
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_wall(m, w, h, d, openings) -> FormworkResult:
        """
        壁: 両面 × 面積

        - 面積 = 壁長さ × 壁高さ × 2（両面）
        - 開口: 0.5m² 以下は控除しない
        """
        try:
            # 壁の長手方向を判定
            if w > d:
                wall_length = w
                wall_thickness = d
            else:
                wall_length = d
                wall_thickness = w

            one_side = wall_length * h
            gross = one_side * 2  # 両面
            concrete_vol = wall_length * h * wall_thickness

            deduction = 0
            reasons = [f"壁型枠 = 長さ{wall_length:.3f} × 高さ{h:.3f} × 2面 = {jis_round(gross, 2)} m²"]

            for o in openings:
                o_area = o.width * o.height
                if o_area > SMALL_OPENING_THRESHOLD:
                    deduction += o_area * 2  # 両面から控除
                    reasons.append(f"開口({o.name}) {o.width}×{o.height}={jis_round(o_area, 2)} m² > {SMALL_OPENING_THRESHOLD}m² → 両面控除 {jis_round(o_area * 2, 2)} m²")
                else:
                    reasons.append(f"開口({o.name}) {o.width}×{o.height}={jis_round(o_area, 2)} m² ≤ {SMALL_OPENING_THRESHOLD}m² → 控除なし")

            net = gross - deduction
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='WAL',
                gross_area=gross, deduction=deduction, net_area=net,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='WAL',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_slab(m, w, h, d, openings) -> FormworkResult:
        """
        スラブ: 底面のみ

        - 面積 = 梁内法で囲まれた面積（≒ 幅 × 奥行）
        - 側面の型枠は計上しない（梁の一部として扱う）
        - 開口（階段穴等）: 1箇所あたり 0.5m² 以下は控除しない。
          開口の width × height を平面寸法として扱い、底面1面分のみ控除する
        """
        try:
            area = w * d
            concrete_vol = w * d * h

            deduction = 0.0
            reasons = [f"スラブ型枠 = 底面のみ = {w:.3f} × {d:.3f} = {jis_round(area, 2)} m²"]

            for o in openings:
                o_area = (o.width or 0) * (o.height or 0)
                if o_area > SMALL_OPENING_THRESHOLD:
                    deduction += o_area
                    reasons.append(
                        f"開口({o.name}) {o.width}×{o.height}={jis_round(o_area, 2)} m²"
                        f" > {SMALL_OPENING_THRESHOLD}m² → 底面控除"
                    )
                else:
                    reasons.append(
                        f"開口({o.name}) {o.width}×{o.height}={jis_round(o_area, 2)} m²"
                        f" ≤ {SMALL_OPENING_THRESHOLD}m² → 控除なし"
                    )

            net = max(area - deduction, 0.0)
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='SLB',
                gross_area=area, deduction=deduction, net_area=net,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='SLB',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_foundation(m, w, h, d) -> FormworkResult:
        """基礎: 側面のみ（周長×高さ）"""
        try:
            perimeter = 2 * (w + d)
            gross = perimeter * h
            concrete_vol = w * d * h
            reasons = [f"基礎型枠 = 周長({w:.3f}+{d:.3f})×2 × 高さ{h:.3f} = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='FND',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='FND',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_foundation_beam(m, w, h, d) -> FormworkResult:
        """地中梁: 底面 + 両側面"""
        try:
            if w > d:
                span, beam_w = w, d
            else:
                span, beam_w = d, w
            bottom = beam_w * span
            sides = h * span * 2
            gross = bottom + sides
            concrete_vol = beam_w * h * span
            reasons = [f"地中梁型枠 = 底面({beam_w:.3f}×{span:.3f}) + 側面({h:.3f}×{span:.3f}×2) = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='FGB',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='FGB',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_parapet(m, w, h, d) -> FormworkResult:
        """パラペット: 両面（外面+内面）"""
        try:
            if w > d:
                length, thickness = w, d
            else:
                length, thickness = d, w
            gross = length * h * 2
            concrete_vol = length * h * thickness
            reasons = [f"パラペット型枠 = 長さ{length:.3f} × 高さ{h:.3f} × 2面 = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='PAR',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='PAR',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_stairs(m, w, h, d) -> FormworkResult:
        """階段: 底面（傾斜面）+ 段型枠"""
        try:
            import math
            slope_length = math.sqrt(d ** 2 + h ** 2)
            gross = w * slope_length
            concrete_vol = w * d * h / 2
            reasons = [f"階段型枠 = 幅{w:.3f} × 斜長{slope_length:.3f} = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='STR',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='STR',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_retaining_wall(m, w, h, d) -> FormworkResult:
        """擁壁(RWL): 片面（外面のみ）× 面積

        擁壁は片面が土に接するため、型枠は外面（見え面）のみ。
        - 面積 = 長さ × 高さ（片面）
        """
        try:
            if w > d:
                length, thickness = w, d
            else:
                length, thickness = d, w
            gross = length * h  # 片面のみ
            concrete_vol = length * h * thickness
            reasons = [f"擁壁型枠 = 長さ{length:.3f} × 高さ{h:.3f} × 1面 = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='RWL',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='RWL',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_pit(m, w, h, d) -> FormworkResult:
        """ピット(PIT): 内面（側面4面 + 底面）

        ピットは掘り込み構造。型枠は内面全面。
        - 側面 = (幅×2 + 奥行×2) × 深さ
        - 底面 = 幅 × 奥行
        """
        try:
            sides = (w * 2 + d * 2) * h
            bottom = w * d
            gross = sides + bottom
            concrete_vol = w * d * h
            reasons = [f"ピット型枠 = 側面({w:.3f}×2+{d:.3f}×2)×{h:.3f} + 底面{w:.3f}×{d:.3f} = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='PIT',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='PIT',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_eave(m, w, h, d) -> FormworkResult:
        """庇(EVE): 底面のみ

        庇は張り出し構造。型枠は底面のみ（上面は仕上げ）。
        - 面積 = 幅(出) × 奥行(長さ)
        """
        try:
            area = w * d
            concrete_vol = w * d * (h if h > 0 else 0.15)
            reasons = [f"庇型枠 = 底面のみ = {w:.3f} × {d:.3f} = {jis_round(area, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='EVE',
                gross_area=area, deduction=0, net_area=area,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='EVE',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_doma(m, w, h, d) -> FormworkResult:
        """土間(DOM): 側面のみ（端部立上り）

        土間コンクリートは底面に型枠不要（捨てコン上に直打ち）。
        型枠は端部の立上り部分のみ。
        - 面積 = 周長 × 厚さ(高さ)
        """
        try:
            perimeter = 2 * (w + d)
            gross = perimeter * h
            concrete_vol = w * d * h
            reasons = [f"土間型枠 = 周長({w:.3f}+{d:.3f})×2 × 厚さ{h:.3f} = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='DOM',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='DOM',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_handrail_wall(m, w, h, d) -> FormworkResult:
        """手摺壁(HRW): 両面

        手摺壁はパラペットと同じ構造（両面型枠）。
        - 面積 = 長さ × 高さ × 2面
        """
        try:
            if w > d:
                length, thickness = w, d
            else:
                length, thickness = d, w
            gross = length * h * 2
            concrete_vol = length * h * thickness
            reasons = [f"手摺壁型枠 = 長さ{length:.3f} × 高さ{h:.3f} × 2面 = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='HRW',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='HRW',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_generic(m, w, h, d) -> FormworkResult:
        """その他: 周長 × 高さ"""
        try:
            perimeter = 2 * (w + d)
            gross = perimeter * h
            concrete_vol = w * d * h
            reasons = [f"汎用型枠 = 周長({w:.3f}+{d:.3f})×2 × 高さ{h:.3f} = {jis_round(gross, 2)} m²"]
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type=m.type,
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol, reasons=reasons,
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type=m.type,
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )
