"""計算根拠 PDF 出力サービス（MVQ-4）

各部材の型枠面積計算ステップを日本語で記録した監査用 PDF を生成する。
公共工事の監査・元請への数量根拠提出に対応する。

数量の単一系統（2026-08-01 段階1-1）:
    表紙の合計は採用値（契約数量）、明細は積算式A（net_area）という
    **別系統の数字が同一PDFに同居**していた（基準プロジェクト実測で 3595.24 と
    3455.56・差 139.68 m²）。しかも採用値が幾何B由来の部材は、その計算根拠が
    PDF に1行も載らず「提出した数字の根拠が文書上どこにも無い」状態だった。
    本サービスは明細も採用値（adopted_area）へ統一し、出所（area_source）と
    採用値そのものの根拠を刷り込む。不採用系統の値は「参考」と明示して残す
    （検算の手がかりを失わせないため。ただし合計には一切入れない）。
"""
import io
import logging
from datetime import datetime
from uuid import UUID

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.calculation_constants import calculation_rule_notes, quantity_basis_label
from src.services.calculation_staleness import stale_export_warning
from src.services.evidence_report import attach_evidence, member_lines, summary_lines
from src.services.export_notice import (
    report_notice,
    row_is_excluded,
    row_is_provisional,
    row_review_note,
    watch_report_lines,
    work_zone_report_lines,
)
from src.services.quantity_read_service import QuantityReadService, attach_watch
from src.services.quantity_validation import valid_quantity_value
from src.utils.jis_round import jis_round

logger = logging.getLogger(__name__)

# 日本語フォント登録
pdfmetrics.registerFont(UnicodeCIDFont('HeiseiMin-W3'))
FONT_GOTHIC = 'HeiseiMin-W3'

# 採用値の出所ラベル。PDF は元請が読む文書なので、内部の識別子ではなく
# 「誰が・どの方法で決めた数量か」が一読で分かる日本語にする
AREA_SOURCE_LABELS = {
    "locked": "確定値（人が確定・ロック済）",
    "geometry_b": "幾何B（3D幾何接触×積算基準補正）",
    "estimation_a": "積算式A（公共建築数量積算基準の式）",
    "excluded": "未計算（小計対象外）",
}

# 出所が判別できない場合に使う既定値。採用値を出したのに出所欄が空、という
# 「根拠不明の数量」を文書に残さないためのフォールバック
DEFAULT_AREA_SOURCE = "estimation_a"

# 表紙合計と明細合計の一致判定の許容差。採用値の丸めが小数2桁のため、
# それより小さい差は「表示上の一致」とみなす
TOTAL_MATCH_TOLERANCE = 0.005


def _wrap(line: str, width: int = 46) -> list[str]:
    """日本語混在テキストを固定文字数で折り返す

    reportlab の drawString は折り返しをしないため、長い根拠文が
    ページ右端で切れて読めなくなる（旧実装は 80 文字で1回だけ折り返し、
    それ以上長い根拠は 2 行目以降が消えていた）。
    """
    if not line:
        return [""]
    return [line[i:i + width] for i in range(0, len(line), width)]


def _class_split_lines(summary: dict, classification_total: float) -> list[str]:
    """型枠区分別の小計を「在来型枠」と「別の行にする区分」に分けた文（面ごとの区分・2026-11-11）

    別の行にする区分を使っていない案件では空＝今までと同じ帳票。値は集計（summary）のものを使う。
    """
    separate = summary.get("separate_classes") or []
    if not separate:
        return []
    separate_total = jis_round(sum(float(item.get("formwork_area") or 0) for item in separate), 2)
    lines = [f"うち 在来型枠の合計: {jis_round(classification_total - separate_total, 2)} m²"]
    lines += [f"うち {item.get('name')}: {item.get('formwork_area')} m²" for item in separate]
    return lines


def _safety_factor_line(adopted: float, safety_factor) -> str | None:
    """「算出値 × 安全率 ＝ 提出値」の1行。安全率が無ければ None

    提出する数量と、その根拠に書いてある算出値を結ぶ唯一の算式。
    採用系統（locked / geometry_b / estimation_a）に依らず同じ文言で出す。
    """
    try:
        factor = float(safety_factor) if safety_factor is not None else 1.0
    except (TypeError, ValueError):
        return None
    if not factor or factor <= 0 or abs(factor - 1.0) <= 1e-9:
        return None
    base = jis_round(float(adopted) / factor, 2)
    return (
        f"内訳: 算出値 {base} m² × 安全率 {factor} ＝ 確定値 {jis_round(float(adopted), 2)} m²"
        "（安全率は承認時に全部材へ一律で適用）"
    )


def _locked_derivation_lines(
    adopted: float,
    safety_factor: float | None,
    b_reasons: list[str],
    a_reasons: list[str],
    net_area,
) -> list[str]:
    """確定値（ロック済み）が「どの算出値に何を掛けた値なのか」を1行で示す

    承認処理は全部材をロックするため、承認済み案件＝提出する PDF では
    全行の出所が locked になる。「人が確定した数量です」だけでは根拠にならず、
    しかも安全率が掛かると参考欄の算出値と明細の数量が可視的に食い違う。
    確定値を算出値と安全率に分解して両者を結ぶ。

    安全率が未適用（None / 1.0）なら分解する余地が無いので、
    どの系統の算出結果を確定したのかだけを示す。
    """
    lines: list[str] = []
    factor_line = _safety_factor_line(adopted, safety_factor)
    if factor_line:
        lines.append(factor_line)
    if b_reasons:
        lines.append(f"確定前の算出根拠（幾何B）: {b_reasons[0]}")
    elif a_reasons:
        lines.append(f"確定前の算出根拠（積算式A）: 有効 {net_area} m² / {a_reasons[0]}")
    else:
        lines.append(
            "確定前の算出根拠: 計算根拠レコードが未生成のため文書に出せません"
            "（幾何計算を再実行すると出力されます）"
        )
    return lines


class AuditReportService:
    """計算根拠 PDF 出力"""

    @staticmethod
    async def build_report_data(
        db: AsyncSession,
        project_id: UUID,
        project_name: str = "",
    ) -> dict:
        """PDF に刷る内容を構造化データとして組み立てる

        PDF はバイナリで検証できないため、描画（export）と内容の決定（本メソッド）を
        分ける。テストと突合はこの戻り値に対して行う。

        Returns:
            dict: cover_total / detail_total / members / approval / summary
        """
        # 保存されている確定値を**読むだけ**（2026-08-03 段階4-2）。
        # 旧実装は EstimationService.calculate_project を呼んでおり、
        # PDF を出すたびに calculation_reasons が消えて作り直され、members も
        # 書き換わっていた（＝提出した数量の証跡が出力のたびに変わる）。
        # 未計算なら QuantityReadService が 409 を上げる（黙って計算しない）。
        calc_result = await attach_watch(db, project_id, await QuantityReadService.read_project_quantities(db, project_id))
        calc_result = await attach_evidence(db, project_id, calc_result)
        evidence = calc_result.get("evidence") or {}
        evidence_lines = {row["id"]: member_lines(row) for row in evidence.get("rows") or []}
        results = calc_result.get("results", []) or []
        summary = calc_result.get("summary", {}) or {}

        # B系統（幾何）の計算根拠。採用値が geometry_b の部材は、この行が
        # 「提出した数量そのものの根拠」になる（A系統の根拠では説明にならない）
        geometry_reasons: dict[str, list[str]] = {}
        try:
            rows = await db.execute(text("""
                SELECT member_id::text AS member_id, reasoning, rule_applied
                FROM calculation_reasons
                WHERE project_id = CAST(:pid AS uuid)
                  AND calculation_type = 'formwork_b'
                  AND member_id IS NOT NULL
                ORDER BY created_at
            """), {"pid": str(project_id)})
            for row in rows:
                if row.reasoning:
                    geometry_reasons.setdefault(row.member_id, []).append(row.reasoning)
        except Exception as e:  # 根拠の読み出し失敗で PDF 自体を落とさない
            logger.warning(f"B系統計算根拠の読み出しに失敗: {e}")

        approval = await AuditReportService._fetch_approval(db, project_id)
        # 承認時に全部材へ一律で掛かる係数。確定値と算出値を結ぶ算式に使う
        safety_factor = approval.get("safety_factor")

        # 「要再計算」の印（2026-08-03 段階4 是正）。
        # 段階4-6 は印を立てる仕組みを作ったが、**帳票側に警告が1つも無かった**
        # （grep 実測で export.py / audit_report_service.py /
        #  internal_breakdown_export_service.py に stale の参照 0 件）。
        # 画面のバッジは経路によって出たり出なかったりするので、
        # 提出物そのものに書く。文書と一緒に相手へ渡るのが一番確実な警告になる。
        stale_row = (await db.execute(text("""
            SELECT calculation_stale_at, calculation_stale_reason
            FROM projects WHERE id = CAST(:pid AS uuid)
        """), {"pid": str(project_id)})).first()
        stale_warning = stale_export_warning(stale_row) if stale_row else None

        members: list[dict] = []
        detail_total = 0.0
        source_counts: dict[str, dict] = {}

        for r in results:
            member_id = str(r.get("member_id", ""))
            # 読取サービスの 0 は除外行を集計しないための内部値であり、
            # 確定したゼロ数量ではない。旧参考値へのフォールバックもしない。
            # 原図との対応が未解決の部材も、仮の値で小計に入れた行は外さない（集計と同じ判定・2026-11-29 板 T-X0）
            provisional = row_is_provisional(r)
            excluded = (row_is_excluded(r) or r.get("area_source") == "excluded"
                        or (bool((r.get("input_status") or {}).get("quantity_blocking")) and not provisional))
            adopted = r.get("adopted_area")
            source = r.get("area_source")
            if excluded:
                adopted = None
                source = "excluded"
            else:
                # 旧形式の正常行だけは、従来どおり積算式Aとして扱う。
                if adopted is None:
                    adopted = r.get("net_area", 0) or 0
                    source = source or DEFAULT_AREA_SOURCE
                if source not in AREA_SOURCE_LABELS:
                    source = DEFAULT_AREA_SOURCE
                adopted = jis_round(float(adopted), 2)
            net_area = r.get("net_area", 0)
            gross = r.get("gross_area", 0)
            deduction = r.get("deduction", 0)
            has_error = excluded
            a_reasons = list(r.get("reasons", []) or [])
            b_reasons = list(geometry_reasons.get(member_id, []))

            # 採用値の根拠（basis）と、採用しなかった系統の参考情報（reference）を分ける。
            # 混ぜると「明細に出ている数字はどの行の結果なのか」が再び曖昧になる
            basis: list[str] = []
            reference: list[str] = []

            if excluded:
                basis.append(row_review_note({**r, "calculation_status": "excluded"}))
                if not r.get("calculation_errors"):
                    basis.extend(a_reasons)
            elif source == "geometry_b":
                if b_reasons:
                    basis.extend(b_reasons)
                else:
                    # 根拠レコードが無い＝幾何計算が未再実行。数量は出せるが根拠は
                    # 出せないという事実をそのまま書く（もっともらしい説明を作らない）
                    basis.append(
                        f"幾何B採用値 {adopted} m²（3D幾何接触×積算基準補正層）。"
                        "計算根拠レコードが未生成のため、詳細は幾何計算の再実行で出力されます"
                    )
                if a_reasons:
                    reference.append(f"参考（積算式A・不採用）: 有効 {net_area} m²")
                    reference.extend(a_reasons)
            elif source == "locked":
                # 承認処理は「全部材を is_locked=true」にするため、承認済み案件では
                # 全行がこの分岐に入る＝提出する PDF の根拠が
                # 「人が確定した数量だから」というトートロジーだけになっていた。
                # しかも安全率を掛けると参考行の数値（12.0）と明細（13.2）が
                # 食い違い、両者を結ぶ算式が文書のどこにも無かった。
                # 確定値がどの算出値から来たかを basis 側に明記して数字を繋ぐ
                basis.append(
                    f"確定値 {adopted} m²: 人が確定しロックした数量（再計算で上書きされない）"
                )
                basis.extend(_locked_derivation_lines(
                    adopted, safety_factor, b_reasons, a_reasons, net_area))
                for line in b_reasons:
                    reference.append(f"参考（幾何B）: {line}")
                if a_reasons:
                    reference.append(f"参考（積算式A）: 有効 {net_area} m²")
                    reference.extend(a_reasons)
            else:  # estimation_a
                if deduction:
                    basis.append(f"控除前: {gross} m² / 控除: {deduction} m² / 有効: {net_area} m²")
                basis.extend(a_reasons)
                if not basis:
                    basis.append(f"積算式A採用値 {adopted} m²（計算根拠の記録なし）")
                for line in b_reasons:
                    reference.append(f"参考（幾何B・不採用）: {line}")

            # 安全率が掛かっている案件は、**採用系統に関係なく**
            # 「算出値 × 安全率 ＝ 提出値」の1行を必ず出す（2026-08-03 段階4-3）。
            #
            # なぜここに要るか: 旧実装の承認は全部材を is_locked にしていたため、承認済み案件は
            # 必ず locked 分岐に入り、その中でだけ安全率の分解が書かれていた。承認ロックを
            # is_locked_by_approval へ分離した結果、承認済みでも採用系統は geometry_b /
            # estimation_a のままになる。この行が無いと、明細の数量（13.57）と
            # 根拠に書かれた算出値（12.34）が食い違ったまま、両者を結ぶ算式が
            # 文書のどこにも無い状態が復活する（本タスクが潰した欠陥の再発）。
            if not excluded and source != "locked":
                _factor_line = _safety_factor_line(adopted, safety_factor)
                if _factor_line:
                    basis.insert(0, _factor_line)
            # 仮の値は、採用の系統によらず根拠の先頭に「仮・確定ではない」と理由を出す（形の計算 B の採用でも同じ）
            if provisional and not excluded:
                basis.insert(0, row_review_note(r))

            if not excluded:
                basis.extend(f"数量の検証範囲: {note}" for note in r.get("quantity_notes", []) if note)

            members.append({
                "member_id": member_id,
                "floor_name": r.get("floor_name"),
                # 開口・重複控除と工区按分後の値。参考式の途中の体積で補わない。
                "adopted_volume": (float(r["concrete_volume"]) if not excluded
                                   and valid_quantity_value(r.get("concrete_volume")) else None),
                "member_name": r.get("member_name", ""),
                "member_type": r.get("member_type", ""),
                "adopted_area": adopted,
                "area_source": source,
                "area_source_label": AREA_SOURCE_LABELS[source],
                "has_error": has_error,
                "calculation_status": "excluded" if excluded else r.get("calculation_status", "calculated"),
                "gross_area": gross,
                "deduction": deduction,
                "net_area": net_area,
                "basis_lines": basis,
                # 部材の値の出どころ（2026-11-24・根拠の計画の段 2）。数量とは別の欄で、数量を変えない
                "evidence_lines": evidence_lines.get(member_id, []),
                "reference_lines": reference,
            })

            agg = source_counts.setdefault(source, {"count": 0, "area": 0.0})
            agg["count"] += 1
            if adopted is not None:
                detail_total += adopted
                agg["area"] += adopted

        completion = dict(calc_result.get("completion") or {})
        excluded_count = source_counts.get("excluded", {}).get("count", 0)
        if excluded_count:
            completion["excluded_count"] = max(excluded_count, completion.get("excluded_count") or 0)
            completion["status"] = "partial"
        provisional_count = sum(member["calculation_status"] == "provisional" for member in members)
        if provisional_count:
            completion["provisional_count"] = max(provisional_count, completion.get("provisional_count") or 0)
            completion["status"] = "partial"
        notice = report_notice({
            **calc_result,
            "completion": completion,
            "report_status": calc_result.get("report_status", approval["status"]),
            "stale_warning": stale_warning or calc_result.get("stale_warning"),
        })

        detail_total = jis_round(detail_total, 2)
        cover_total = summary.get("total_formwork", 0) or 0

        # 型枠区分別集計は特殊型枠7種（溝型枠・基礎梁側型枠 等）を除いた集計で、表紙合計は
        # 特殊型枠も含む。区分別だけを刷ると「表紙と合わない集計ブロック」が
        # 同じPDFに残り、その差分がどの表にも現れない。特殊型枠を並べて刷り、
        # 両者の和が表紙合計に一致することを文書上で示せるようにする
        by_classification = summary.get("by_classification", []) or []
        special_formwork = summary.get("special_formwork", []) or []
        classification_total = jis_round(
            sum(float(i.get("formwork_area", 0) or 0) for i in by_classification), 2)
        special_total = jis_round(
            sum(float(i.get("formwork_area", 0) or 0) for i in special_formwork), 2)
        classification_sum = jis_round(classification_total + special_total, 2)
        # 区分別・特殊型枠は行ごとに小数2桁へ丸めてから合算するため、行数分だけ
        # 丸め誤差が積み上がる。許容差を固定値にすると行数が増えた案件で
        # 「実際は合っているのに要確認」と刷ってしまうので、行数から機械的に出す
        classification_tolerance = TOTAL_MATCH_TOLERANCE * (
            len(by_classification) + len(special_formwork) + 1)

        # 拾いの基準（2026-08-10 P0）。この根拠書がどちらの図面から拾った数字かを表紙に刷る
        _basis = (await db.execute(
            text("SELECT quantity_basis FROM projects WHERE id = :pid"),
            {"pid": str(project_id)})).scalar()

        return {
            "project_id": str(project_id),
            "project_name": project_name,
            "quantity_basis_label": quantity_basis_label(_basis),
            "generated_at": datetime.now(),
            "standard": calc_result.get("standard", "公共建築数量積算基準"),
            # 表紙に刷る積算の扱い（案件の積算の設定と小口の扱い・2026-11-11）
            "calculation_rule_notes": list(calc_result.get("calculation_rule_notes")
                                           or calculation_rule_notes(None)),
            "summary": summary,
            "completion": completion,
            "report_notice": notice,
            # 見張りの結果（確かめた項目と見落としの疑い・2026-11-12）
            "watch": calc_result.get("watch"),
            # 拾う範囲と工区ごとの小計（工区の決めごとがある案件だけ・板 T-K0）
            "work_zone": calc_result.get("work_zone"),
            "work_zone_report": calc_result.get("work_zone_report"),
            # 値の根拠のまとめ（組ごとの部材の数と㎡・2026-11-24）
            "evidence_summary": summary_lines(evidence),
            "members": members,
            "cover_total": cover_total,
            "detail_total": detail_total,
            "totals_match": abs(detail_total - float(cover_total)) < TOTAL_MATCH_TOLERANCE,
            "by_source": [
                {
                    "area_source": src,
                    "label": AREA_SOURCE_LABELS[src],
                    "count": v["count"],
                    "area": None if src == "excluded" else jis_round(v["area"], 2),
                }
                for src, v in sorted(source_counts.items())
            ],
            "by_classification": by_classification,
            "special_formwork": special_formwork,
            "classification_total": classification_total,
            # 「別の行にする」区分（デッキ・断熱兼用型枠など）を使っている案件だけ、小計の内訳の文を持つ
            "class_split_lines": _class_split_lines(summary, classification_total),
            "special_total": special_total,
            "classification_sum": classification_sum,
            "classification_matches_cover":
                abs(classification_sum - float(cover_total)) <= classification_tolerance,
            "approval": approval,
            # 保存値が現在の入力より古い可能性（None＝古くない）。
            # 表紙に刷る＋呼び出し側（api/export.py）が応答ヘッダに載せる
            "stale_warning": stale_warning,
        }

    @staticmethod
    async def _fetch_approval(db: AsyncSession, project_id: UUID) -> dict:
        """承認情報（承認者・承認日時・参照スナップショット）を読む

        承認済み案件のPDFは「誰がいつ確定した数量か」「その時点の状態がどこに
        凍結されているか」まで含めて初めて証跡になる。未承認なら status=draft を返し、
        承認者欄を空欄で刷る（未承認を承認済みに見せない）。
        """
        approval = {
            "status": "draft",
            "approved_by_id": None,
            "approved_by_email": None,
            "approved_at": None,
            "safety_factor": None,
            "snapshot_id": None,
            "snapshot_name": None,
        }
        try:
            row = (await db.execute(text("""
                SELECT p.settings AS settings,
                       (SELECT u.email FROM users u
                        WHERE u.id::text = p.settings->>'approved_by') AS approver_email
                FROM projects p
                WHERE p.id = CAST(:pid AS uuid)
            """), {"pid": str(project_id)})).first()
        except Exception as e:
            logger.warning(f"承認情報の読み出しに失敗: {e}")
            return approval

        # settings が NULL でも「status を読んで draft と決めた」経路を必ず通す。
        # 以前は NULL のとき早期 return しており、承認状態を決める行が
        # 実運用の案件（settings は非 NULL が普通）でしか実行されなかった。
        # テストが通るのは NULL 側だけ＝「未承認を承認済みに見せない」保証が
        # 本番経路を一度も踏んでいない状態だったので、分岐を1本にまとめる
        settings = (row.settings if row else None) or {}
        if not isinstance(settings, dict):
            logger.warning(
                f"projects.settings が dict ではない"
                f"（{type(settings).__name__}）: {project_id}")
            settings = {}
        approval["status"] = settings.get("status") or "draft"
        approval["approved_by_id"] = settings.get("approved_by")
        approval["approved_by_email"] = row.approver_email
        approval["approved_at"] = settings.get("approved_at")
        approval["safety_factor"] = settings.get("safety_factor")

        if approval["status"] != "approved":
            return approval

        # 承認時に作られる提出版スナップショット（projects.py の承認処理が作る名前）。
        # 名前で絞り、自動保存スナップショットを提出証跡と取り違えない
        try:
            snap = (await db.execute(text("""
                SELECT id::text AS id, name
                FROM snapshots
                WHERE project_id = CAST(:pid AS uuid)
                  AND name LIKE '提出版%'
                ORDER BY created_at DESC
                LIMIT 1
            """), {"pid": str(project_id)})).first()
            if snap:
                approval["snapshot_id"] = snap.id
                approval["snapshot_name"] = snap.name
        except Exception as e:
            logger.warning(f"提出版スナップショットの読み出しに失敗: {e}")

        return approval

    @staticmethod
    async def export(
        db: AsyncSession,
        project_id: UUID,
        project_name: str = "",
    ) -> bytes:
        """計算根拠PDFを生成

        Args:
            db: AsyncSession
            project_id: プロジェクトID
            project_name: プロジェクト名

        Returns:
            bytes: PDFバイナリ
        """
        data = await AuditReportService.build_report_data(db, project_id, project_name)
        summary = data["summary"]
        notice = data["report_notice"]

        buffer = io.BytesIO()
        c = canvas.Canvas(buffer, pagesize=A4)
        width, height = A4
        margin_left = 20 * mm
        margin_top = 25 * mm
        line_height = 5 * mm

        def new_page():
            c.showPage()
            return height - margin_top

        # === 表紙 ===
        y = height - margin_top
        c.setFont(FONT_GOTHIC, 18)
        c.drawString(margin_left, y, "型枠工事 計算根拠報告書")
        y -= 15 * mm

        c.setFont(FONT_GOTHIC, 12)
        c.drawString(margin_left, y, f"プロジェクト: {data['project_name'] or '(未指定)'}")
        y -= 8 * mm
        c.drawString(margin_left, y, f"出力日: {data['generated_at'].strftime('%Y年%m月%d日')}")
        y -= 8 * mm
        c.drawString(margin_left, y, f"準拠基準: {data['standard']}")
        y -= 8 * mm
        # どちらの図面から拾った数字か（組へ出すのは設計図ベース＝出し先の取り違え防止）
        c.drawString(margin_left, y, f"数量の基準: {data['quantity_basis_label']}")
        y -= 8 * mm
        # 積算の扱い（案件で選んだ設定か既定か・小口の扱い）。どの扱いで出した数量かを提出物に残す
        c.drawString(margin_left, y, "積算の扱い:")
        y -= 6 * mm
        c.setFont(FONT_GOTHIC, 9)
        for note in data["calculation_rule_notes"]:
            for line in _wrap(note, 52):
                c.drawString(margin_left + 5 * mm, y, line)
                y -= line_height
        y -= 7 * mm

        # === 承認情報 ===
        approval = data["approval"]
        c.setFont(FONT_GOTHIC, 11)
        if approval["status"] == "approved":
            c.drawString(margin_left, y, "承認情報")
            y -= 6 * mm
            c.setFont(FONT_GOTHIC, 9)
            approver = approval["approved_by_email"] or approval["approved_by_id"] or "(不明)"
            c.drawString(margin_left + 5 * mm, y, f"承認者: {approver}")
            y -= line_height
            c.drawString(margin_left + 5 * mm, y, f"承認日時: {approval['approved_at'] or '(不明)'}")
            y -= line_height
            if approval["safety_factor"] is not None:
                c.drawString(margin_left + 5 * mm, y, f"安全率係数: {approval['safety_factor']}")
                y -= line_height
            snap = approval["snapshot_id"] or "(提出版スナップショットなし)"
            c.drawString(margin_left + 5 * mm, y, f"参照スナップショットID: {snap}")
            y -= line_height
        else:
            c.setFont(FONT_GOTHIC, 9)
            c.drawString(margin_left, y, "承認状態: 未承認（draft）— 本書の数量は確定値ではありません")
            y -= line_height
        y -= 6 * mm

        # === 要再計算の警告（2026-08-03 段階4 是正） ===
        # 印が立っているのに帳票が無警告だと、古い数量がそのまま元請へ渡る。
        # 提出物の表紙に書く＝文書と一緒に相手側へも伝わる
        stale = data.get("stale_warning")
        if stale:
            c.setFont(FONT_GOTHIC, 11)
            c.drawString(margin_left, y, "⚠ 要再計算")
            y -= 6 * mm
            c.setFont(FONT_GOTHIC, 9)
            for line in _wrap(stale.get("message_ja", ""), 52):
                c.drawString(margin_left + 5 * mm, y, line)
                y -= line_height
            reason = stale.get("reason_ja")
            if reason:
                c.drawString(margin_left + 5 * mm, y, f"変更内容: {reason}")
                y -= line_height
            y -= 6 * mm

        # 不足・未確認・図面照合の状態を数量と一緒に渡す。
        c.setFont(FONT_GOTHIC, 10)
        for line in _wrap(f"帳票状態: {notice['label']}／{notice['notice']}", 48):
            if y < 25 * mm:
                y = new_page()
                c.setFont(FONT_GOTHIC, 10)
            c.drawString(margin_left, y, line)
            y -= line_height
        y -= 6 * mm
        if y < 65 * mm:
            y = new_page()

        # === サマリー ===
        c.setFont(FONT_GOTHIC, 14)
        c.drawString(margin_left, y, "集計結果")
        y -= 8 * mm

        c.setFont(FONT_GOTHIC, 10)
        c.drawString(margin_left + 5 * mm, y, f"型枠面積{notice['quantity_label']}（採用値）: {data['cover_total']} m²")
        y -= line_height
        c.drawString(margin_left + 5 * mm, y, f"コンクリート体積{notice['quantity_label']}: {summary.get('total_concrete', 0)} m³")
        y -= line_height
        c.drawString(margin_left + 5 * mm, y, f"部材数: {len(data['members'])} 件")
        y -= line_height
        c.setFont(FONT_GOTHIC, 9)
        c.drawString(
            margin_left + 5 * mm, y,
            f"明細（部材別採用値）の{notice['quantity_label']}: {data['detail_total']} m²"
            + ("（表紙合計と一致）" if data["totals_match"] else "【要確認】表紙合計と不一致"),
        )
        y -= 8 * mm

        # 採用値の出所別内訳（どの数量が人手確定でどれが自動算出かを明示）
        if data["by_source"]:
            c.setFont(FONT_GOTHIC, 11)
            c.drawString(margin_left, y, "採用値の出所別内訳:")
            y -= 6 * mm
            c.setFont(FONT_GOTHIC, 9)
            for item in data["by_source"]:
                c.drawString(
                    margin_left + 10 * mm, y,
                    (f"{item['label']}: {item['count']}件（数量未確定）"
                     if item["area"] is None else
                     f"{item['label']}: {item['area']} m² ({item['count']}件)"),
                )
                y -= line_height
                if y < 30 * mm:
                    y = new_page()
                    c.setFont(FONT_GOTHIC, 9)  # 改ページでフォント指定が戻るため再設定
            y -= 4 * mm

        # 値の根拠（組ごとの部材の数と㎡・2026-11-24）。数量の内訳でなく、値を資料まで辿れるかの内訳
        if data.get("evidence_summary"):
            if y < 45 * mm:
                y = new_page()
            c.setFont(FONT_GOTHIC, 11)
            c.drawString(margin_left, y, "値の根拠（部材の値を資料・記載・人の答えまで辿れるか）:")
            y -= 6 * mm
            c.setFont(FONT_GOTHIC, 9)
            for line in data["evidence_summary"]:
                for chunk in _wrap(line, 44):
                    if y < 20 * mm:
                        y = new_page()
                        c.setFont(FONT_GOTHIC, 9)
                    c.drawString(margin_left + 10 * mm, y, chunk)
                    y -= line_height
            y -= 4 * mm
            if y < 30 * mm:
                y = new_page()

        # 型枠区分別。特殊型枠7種は by_classification から除外されているため、
        # ここだけを刷ると表紙合計と合わない集計ブロックが同じPDFに残る。
        # 特殊型枠を続けて刷り、最後に両者の和と表紙合計の一致を明記する
        by_classification = data["by_classification"]
        if by_classification:
            c.setFont(FONT_GOTHIC, 11)
            c.drawString(margin_left, y, "型枠区分別集計（特殊型枠を除く）:")
            y -= 6 * mm
            c.setFont(FONT_GOTHIC, 9)
            for item in by_classification:
                label = item.get("label", "")
                area = item.get("formwork_area", 0)
                count = item.get("count", 0)
                c.drawString(margin_left + 10 * mm, y, f"{label}: {area} m² ({count}件)")
                y -= line_height
                if y < 30 * mm:
                    y = new_page()
                    c.setFont(FONT_GOTHIC, 9)  # 改ページでフォント指定が戻るため再設定
            c.drawString(margin_left + 10 * mm, y, f"小計: {data['classification_total']} m²")
            y -= line_height
            if y < 30 * mm:
                y = new_page()
            # 型枠の区分のうち「別の行にする」区分を使っている案件だけ、小計の内訳を刷る（面ごとの区分・2026-11-11）
            for line in data.get("class_split_lines") or []:
                c.drawString(margin_left + 14 * mm, y, line)
                y -= line_height
                if y < 30 * mm:
                    y = new_page()
                    c.setFont(FONT_GOTHIC, 9)

        # 特殊型枠（区分別集計に含まれない分）。0件でも「0 件」と刷る＝
        # 「この案件に特殊型枠は無い」ことを文書上で確定させる
        c.setFont(FONT_GOTHIC, 11)
        c.drawString(margin_left, y, "特殊型枠（区分別集計に含まれない分）:")
        y -= 6 * mm
        c.setFont(FONT_GOTHIC, 9)
        if data["special_formwork"]:
            for item in data["special_formwork"]:
                label = item.get("label", "") or item.get("type", "")
                area = item.get("formwork_area", 0)
                count = item.get("count", 0)
                c.drawString(margin_left + 10 * mm, y, f"{label}: {area} m² ({count}件)")
                y -= line_height
                if y < 30 * mm:
                    y = new_page()
                    c.setFont(FONT_GOTHIC, 9)
            c.drawString(margin_left + 10 * mm, y, f"小計: {data['special_total']} m²")
        else:
            c.drawString(margin_left + 10 * mm, y,
                         ("計算済み対象内: " if notice["is_partial"] else "")
                         + "該当なし（0 件・0 m²）")
        y -= line_height
        if y < 30 * mm:
            y = new_page()
            c.setFont(FONT_GOTHIC, 9)

        # 突合行。ここで合わなければ集計ブロックのどこかが表紙と別系統を見ている。
        # 不一致の文言は長くなるので折り返す（切れて読めないと突合の意味が無い）
        c.setFont(FONT_GOTHIC, 9)
        reconcile = (
            f"区分別 {data['classification_total']} ＋ 特殊型枠 {data['special_total']}"
            f" ＝ {data['classification_sum']} m²"
            + ("（表紙合計と一致）" if data["classification_matches_cover"]
               else f"【要確認】表紙合計 {data['cover_total']} m² と不一致")
        )
        for chunk in _wrap(reconcile):
            if y < 20 * mm:
                y = new_page()
                c.setFont(FONT_GOTHIC, 9)
            c.drawString(margin_left + 5 * mm, y, chunk)
            y -= line_height

        y -= 8 * mm

        # === 部材別計算根拠 ===
        # 改ページでフォント指定が戻るため、改ページ判定を先に済ませてから設定する
        if y < 50 * mm:
            y = new_page()
        c.setFont(FONT_GOTHIC, 14)
        c.drawString(margin_left, y,
                     "部材別 計算根拠（未計算は小計対象外）" if notice["is_partial"]
                     else "部材別 計算根拠（数量＝採用値）")
        y -= 10 * mm

        for m in data["members"]:
            # 各部材のヘッダー
            if y < 40 * mm:
                y = new_page()

            c.setFont(FONT_GOTHIC, 11)
            quantity = ("未計算（小計対象外）" if m["adopted_area"] is None
                        else f"{m['adopted_area']} m²")
            head = f"{m['member_name']} ({m['member_type']}) — {quantity}"
            if m["has_error"]:
                head = f"[エラー] {head}"
            c.drawString(margin_left, y, head)
            y -= 6 * mm

            c.setFont(FONT_GOTHIC, 9)
            c.drawString(margin_left + 5 * mm, y, f"出所: {m['area_source_label']}")
            y -= line_height

            # 同じ階に同じ符号が何本あっても、CSV・Excel の明細と一対一で照合できる。
            floor = " ".join(str(m["floor_name"] or "").split()) or "記録なし"
            volume = m["adopted_volume"]
            if m["calculation_status"] == "excluded":
                value = "未計算（小計対象外）"
            elif volume is None:
                value = "記録なし"
            else:
                value = f"{volume:.3f} m³" + ("（仮）" if m["calculation_status"] == "provisional" else "")
            identity = f"部材ID: {m['member_id'] or '記録なし'}　採用体積: {value}"
            line = f"階: {floor}　{identity}"
            # 長い階名は別行にし、識別子の途中で改行しない。
            lines = ([line] if pdfmetrics.stringWidth(line, FONT_GOTHIC, 9) <= width - 2 * margin_left - 5 * mm
                     else [*_wrap(f"階: {floor}"), identity])
            for chunk in lines:
                if y < 20 * mm:
                    y = new_page()
                    c.setFont(FONT_GOTHIC, 9)
                c.drawString(margin_left + 5 * mm, y, chunk)
                y -= line_height

            for line in m["basis_lines"]:
                for chunk in _wrap(f"  {line}"):
                    if y < 20 * mm:
                        y = new_page()
                        c.setFont(FONT_GOTHIC, 9)
                    c.drawString(margin_left + 5 * mm, y, chunk)
                    y -= line_height

            for line in m["evidence_lines"]:
                for chunk in _wrap(f"  {line}"):
                    if y < 20 * mm:
                        y = new_page()
                        c.setFont(FONT_GOTHIC, 9)
                    c.drawString(margin_left + 5 * mm, y, chunk)
                    y -= line_height

            for line in m["reference_lines"]:
                for chunk in _wrap(f"  {line}"):
                    if y < 20 * mm:
                        y = new_page()
                        c.setFont(FONT_GOTHIC, 9)
                    c.drawString(margin_left + 10 * mm, y, chunk)
                    y -= line_height

            y -= 3 * mm  # 部材間のスペース

        # === 見張り（確かめた項目と見落としの疑い・2026-11-12・計画の追記 9）と工区ごとの小計（板 T-K0） ===
        for watch_lines in (watch_report_lines(data), work_zone_report_lines(data)):
            if not watch_lines:
                continue
            y = new_page()
            c.setFont(FONT_GOTHIC, 11)
            c.drawString(margin_left, y, watch_lines[0])
            y -= 8 * mm
            c.setFont(FONT_GOTHIC, 9)
            for line in watch_lines[1:]:
                for chunk in _wrap(line, 52):
                    if y < 20 * mm:
                        y = new_page()
                        c.setFont(FONT_GOTHIC, 9)
                    c.drawString(margin_left, y, chunk)
                    y -= line_height
                y -= 2 * mm

        # === フッター ===
        c.setFont(FONT_GOTHIC, 8)
        footer = (
            "本報告書は未確定の計算済み小計です。未計算の数量は含みません。"
            if notice["is_partial"] else
            "本報告書の数量は未確定です。「参考」表記の値は集計に含みません。"
            if notice["is_draft"] else
            "本報告書の数量は採用値（契約数量）です。「参考」表記の値は集計に含みません。"
        )
        c.drawString(margin_left, 10 * mm, footer + " — formwork-cad v1.0")

        c.save()
        buffer.seek(0)
        return buffer.getvalue()
