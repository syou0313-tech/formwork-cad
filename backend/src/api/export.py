"""
エクスポート API (認証・IDOR対策済み)

## 読み取り専用（2026-08-03 段階4-2）
帳票を出す経路は **DB を書き換えない**。
- 計算根拠PDF / 社内内訳書 → `QuantityReadService`（保存値を読むだけ）
- 汎用出力（csv/excel/pdf/dxf）→ `CalculationService.calculate_project_formwork` を
  `save_history=False` で呼ぶ。既定の True は出力のたびに `calculation_histories` へ
  1行 INSERT して commit する＝「出力しただけで履歴が増える」ため。

## 役割チェック
出力は閲覧専用（VIEWER）にも許す（`Permission.EXPORT_DATA` の定義どおり）。
役割が判定できないユーザー（role が未設定・未知の値）は拒否する＝fail closed。
"""
import logging
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.core.exceptions import (
    AppError,
    ForbiddenError,
    InternalError,
    NotFoundError,
    ValidationError,
)
from src.core.permissions import Permission, has_permission
from src.db.models import Project, User
from src.services.calculation_report_service import CalculationReportService
from src.services.calculation_staleness import report_rule_notes, stale_export_warning
from src.services.calculation_service import CalculationService
from src.services.export_service import ExportService
from src.services.internal_breakdown_export_service import InternalBreakdownExportService
from src.services.mlit_export_service import MLITExportService

router = APIRouter()
logger = logging.getLogger(__name__)

_RETRY_GUIDE = "時間をおいて再実行し、解決しない場合は管理者に連絡してください。"


def _stale_headers(project: Project) -> dict[str, str]:
    """「保存値が古い」を応答ヘッダに載せる（2026-08-03 段階4 是正）

    段階4-6 は要再計算の印を立てる仕組みを作ったが、**帳票側に警告が1件も
    無かった**（grep 実測で export.py / audit_report_service.py /
    internal_breakdown_export_service.py に stale の参照 0 件）。
    Excel / PDF / CSV はバイナリを流すので本文に警告を混ぜられない。
    ヘッダなら壊さずに載せられ、画面側は fetch でこれを読んで警告を出せる。
    日本語はそのままヘッダへ入れられない（latin-1 のみ）ので percent-encode する。

    ⚠ ヘッダは人の目には見えない。人に見せる警告は
      (1) 計算根拠PDFの表紙（audit_report_service が刷る）
      (2) 内訳書プレビュー JSON の stale_warning
      (3) 積算準備チェック（readiness）
      の3経路。ここは機械可読の補助であって、これだけで足りたことにしない。
    """
    warning = stale_export_warning(project)
    if not warning:
        return {}
    return {
        "X-Calculation-Stale": "true",
        "X-Calculation-Stale-Reason": quote(warning.get("reason_ja") or ""),
        "X-Calculation-Stale-Message": quote(warning.get("message_ja") or ""),
    }


def require_export_permission(current_user: User = Depends(get_current_user)) -> User:
    """出力の役割チェック（閲覧専用ロールは許可・役割不明は拒否）

    エクスポート経路には役割チェックが1つも無かった（2026-07-31 製品監査）。
    帳票は読み取り専用になったので VIEWER にも開くが、
    「役割が判定できないユーザー」は通さない。role が NULL / 未知文字列のまま
    通してしまうと、招待が中断したアカウントや壊れたレコードでも
    元請へ出す数量を持ち出せることになる。
    """
    role = getattr(current_user, "role", None)
    if not isinstance(role, str) or not any(
        has_permission(role, allowed) for allowed in Permission.EXPORT_DATA
    ):
        raise ForbiddenError("データを出力する権限がありません")
    return current_user


async def verify_project_access(
    db: AsyncSession,
    project_id: UUID,
    org_id: UUID
) -> Project:
    """プロジェクトへのアクセス権限を検証 (IDOR対策)"""
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()

    if not project:
        raise NotFoundError("プロジェクトが見つかりません")

    return project


# ============================================================
# 計算根拠レポート（全14部材型）
# ============================================================

@router.get("/projects/{project_id}/export/calculation-report")
async def export_calculation_report(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_export_permission),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    計算根拠レポートを生成（JSON）

    全14部材型について、適用ルール・入力値・出力値・根拠テキストを返す。
    """
    await verify_project_access(db, project_id, org_id)

    try:
        report = await CalculationReportService.generate_report(db, project_id)
        return report
    except AppError:
        # 「未計算」「権限なし」等の**意味のあるエラー**を 500 に潰さない。
        # 潰すと利用者には「システムが壊れた」に見え、何をすれば直るか分からない
        raise
    except Exception:
        logger.exception("レポートの作成に失敗")
        raise InternalError(f"レポートを作成できませんでした。{_RETRY_GUIDE}")


# ============================================================
# 官公庁フォーマット出力（国交省様式）
# ============================================================

@router.get("/projects/{project_id}/export/mlit/{report_type}")
async def export_mlit_format(
    project_id: UUID,
    report_type: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_export_permission),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    国交省様式でエクスポート

    report_type:
    - summary: 数量集計表（総括）
    - detail: 符号別数量表（詳細）
    - floor: 階別集計表
    """
    project = await verify_project_access(db, project_id, org_id)

    if report_type not in ("summary", "detail", "floor"):
        raise ValidationError("無効なレポート種別。対応: summary, detail, floor")

    try:
        if report_type == "summary":
            output = await MLITExportService.export_summary(db, project_id)
            filename = f"数量集計表_総括_{project_id}.xlsx"
        elif report_type == "detail":
            output = await MLITExportService.export_detail(db, project_id)
            filename = f"符号別数量表_{project_id}.xlsx"
        else:
            output = await MLITExportService.export_by_floor(db, project_id)
            filename = f"階別集計表_{project_id}.xlsx"

        quoted = quote(filename)
        return StreamingResponse(
            iter([output]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
                     **_stale_headers(project)}
        )

    except AppError:
        raise
    except Exception:
        logger.exception("エクスポートに失敗")
        raise InternalError(f"ファイルを出力できませんでした。{_RETRY_GUIDE}")


# ============================================================
# 社内フォーマット出力（檀社長社内 Excel 内訳書・S1-F）
# ============================================================

@router.get("/projects/{project_id}/export/internal-breakdown")
async def export_internal_breakdown(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_export_permission),
    org_id: UUID = Depends(get_current_org_id),
):
    """社内 Excel 内訳書フォーマットで出力（S1-F）

    型枠区分（普通/打放 × 基礎/地上/設備基礎）の集計表を、
    檀社長社内フォーマットに準じた内訳書 Excel として返す。

    数量は**保存されている確定値**を読むだけで、出力によって DB は変わらない。
    未計算のプロジェクトは 409（積算を実行してから出力する）。
    """
    project = await verify_project_access(db, project_id, org_id)

    try:
        output = await InternalBreakdownExportService.export(
            db=db,
            project_id=project_id,
            project_name=project.name or "",
        )
        filename = f"型枠工事内訳書_{project.name or 'project'}_{project_id}.xlsx"
        quoted = quote(filename)

        return StreamingResponse(
            iter([output]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
                     **_stale_headers(project)},
        )

    except AppError:
        # ProjectNotCalculatedError（409・未計算）をそのまま返す
        raise
    except Exception:
        logger.exception("内訳書の出力に失敗")
        raise InternalError(f"内訳書を出力できませんでした。{_RETRY_GUIDE}")


@router.get("/projects/{project_id}/export/internal-breakdown/rows")
async def internal_breakdown_rows(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_export_permission),
    org_id: UUID = Depends(get_current_org_id),
):
    """内訳書と同じ行構成を JSON で返す（2026-07-30 フェーズ3-3 視覚トレーサビリティ）

    出力Excelと同一の集計（InternalBreakdownExportService）を使うため、
    画面プレビューとExcelが乖離しない。各行の member_ids で
    「内訳書の行 → 図面上のどの部材か」を画面上で辿れる。
    """
    project = await verify_project_access(db, project_id, org_id)

    try:
        rows = await InternalBreakdownExportService.rows(db=db, project_id=project_id)
        # 画面プレビューは人が見る唯一の内訳書表示なので、警告を本文に同梱する
        # （ヘッダだけでは人の目に入らない）
        if isinstance(rows, dict):
            rows["stale_warning"] = stale_export_warning(project)
        return rows
    except AppError:
        raise
    except Exception:
        logger.exception("内訳書の行の取得に失敗")
        raise InternalError(f"内訳書の行を取得できませんでした。{_RETRY_GUIDE}")


# ============================================================
# 計算根拠 PDF 出力（MVQ-4: 監査証跡）
# ============================================================

@router.get("/projects/{project_id}/export/audit-report")
async def export_audit_report(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_export_permission),
    org_id: UUID = Depends(get_current_org_id),
):
    """計算根拠PDFを出力（MVQ-4: 監査証跡）

    各部材の型枠面積計算ステップを日本語で記録した監査用PDF。
    公共建築数量積算基準に準拠した計算根拠の記録。

    数量は**保存されている確定値**を読むだけで、出力によって DB は変わらない。
    未計算のプロジェクトは 409（積算を実行してから出力する）。
    """
    from src.services.audit_report_service import AuditReportService

    project = await verify_project_access(db, project_id, org_id)

    try:
        output = await AuditReportService.export(
            db=db,
            project_id=project_id,
            project_name=project.name or "",
        )
        filename = f"計算根拠報告書_{project.name or 'project'}_{project_id}.pdf"
        quoted = quote(filename)

        return StreamingResponse(
            iter([output]),
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
                     **_stale_headers(project)},
        )

    except AppError:
        # ProjectNotCalculatedError（409・未計算）をそのまま返す
        raise
    except Exception:
        logger.exception("計算根拠PDFの出力に失敗")
        raise InternalError(f"計算根拠PDFを出力できませんでした。{_RETRY_GUIDE}")


# ============================================================
# 汎用フォーマット出力（catch-all・必ず他の具体ルートの後に置く）
#   ※ /export/{format} は 1 セグメントを丸ごと吸う。
#     /export/calculation-report / /export/internal-breakdown など
#     具体名のサブルートを先に定義しないと 400 で吸収される。
# ============================================================

@router.get("/projects/{project_id}/export/{format}")
async def export_calculation(
    project_id: UUID,
    format: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_export_permission),
    org_id: UUID = Depends(get_current_org_id),
):
    """積算結果を指定されたフォーマットでエクスポートする

    Format: csv, excel, pdf, dxf
    """
    # IDOR対策
    project = await verify_project_access(db, project_id, org_id)
    stale_headers = _stale_headers(project)

    try:
        # save_history=False: 出力は読み取り専用。既定の True は
        # calculation_histories へ INSERT して commit するため、
        # 「帳票を出しただけで履歴が増える」＝出力が状態を変える経路になっていた
        result = await CalculationService.calculate_project_formwork(
            db, project_id, save_history=False,
        )
        result["stale_warning"] = stale_export_warning(project)
        result["report_status"] = "approved" if (project.settings or {}).get("status") == "approved" else "draft"
        # 帳票に印字する積算の扱い（案件の積算の設定と小口の扱い・2026-11-11）と、見落としの疑いの見積条件の文
        from src.services.export_notice import with_watch_conditions
        from src.services.watches.service import run_watches
        result["watch"] = await run_watches(db, project)
        result["calculation_rule_notes"] = with_watch_conditions(report_rule_notes(project), result["watch"],
                                                                 approved=result["report_status"] == "approved")
        if format in ("excel", "pdf"):   # 工区ごとの小計の別紙・別頁（工区の決めごとがある案件だけ・板 T-K0）
            from src.services.work_zones import attach_report
            await attach_report(db, project_id, result)
        if format == "excel":   # 値の根拠と控除の相手の別紙（2026-11-24・根拠の計画の段 2）
            from src.services.evidence_report import attach_evidence
            await attach_evidence(db, project_id, result, contacts=True)
    except AppError:
        raise
    except Exception:
        logger.exception("帳票用の計算に失敗")
        raise InternalError(f"帳票用の計算ができませんでした。{_RETRY_GUIDE}")

    filename_base = f"calculation_{project_id}"

    if format == 'csv':
        output = ExportService.export_csv(result)
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={filename_base}.csv",
                     **stale_headers}
        )
    elif format == 'excel':
        # 根拠の別紙は部材が多いと数秒かかる。書き出しの間、ほかの要求を止めない（2026-11-24）
        output = await run_in_threadpool(ExportService.export_excel, result)
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename_base}.xlsx",
                     **stale_headers}
        )
    elif format == 'pdf':
        output = ExportService.export_pdf(result)
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={filename_base}.pdf",
                     **stale_headers}
        )
    elif format == 'dxf':
        output = ExportService.export_dxf(result)
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="application/dxf",
            headers={"Content-Disposition": f"attachment; filename={filename_base}.dxf",
                     **stale_headers}
        )
    else:
        raise ValidationError("無効なフォーマット。対応: csv, excel, pdf, dxf")
