"""
エクスポート API (認証・IDOR対策済み)
"""
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.core.exceptions import InternalError, NotFoundError, ValidationError
from src.db.models import Project, User
from src.services.calculation_report_service import CalculationReportService
from src.services.calculation_service import CalculationService
from src.services.export_service import ExportService
from src.services.internal_breakdown_export_service import InternalBreakdownExportService
from src.services.mlit_export_service import MLITExportService

router = APIRouter()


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
    current_user: User = Depends(get_current_user),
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
    except Exception as e:
        raise InternalError(f"レポート生成エラー: {str(e)}")


# ============================================================
# 官公庁フォーマット出力（国交省様式）
# ============================================================

@router.get("/projects/{project_id}/export/mlit/{report_type}")
async def export_mlit_format(
    project_id: UUID,
    report_type: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """
    国交省様式でエクスポート

    report_type:
    - summary: 数量集計表（総括）
    - detail: 符号別数量表（詳細）
    - floor: 階別集計表
    """
    await verify_project_access(db, project_id, org_id)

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
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"}
        )

    except Exception as e:
        raise InternalError(f"エクスポートエラー: {str(e)}")


# ============================================================
# 社内フォーマット出力（檀社長社内 Excel 内訳書・S1-F）
# ============================================================

@router.get("/projects/{project_id}/export/internal-breakdown")
async def export_internal_breakdown(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """社内 Excel 内訳書フォーマットで出力（S1-F）

    型枠区分（普通/打放 × 基礎/地上/設備基礎）の集計表を、
    檀社長社内フォーマットに準じた内訳書 Excel として返す。

    初期スコープ: by_classification の 6 区分 + 合計。
    特殊型枠・補助項目・打込み金物手間は S1-C/D/E で追加予定。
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
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"},
        )

    except Exception as e:
        raise InternalError(f"内訳書出力エラー: {str(e)}")


@router.get("/projects/{project_id}/export/internal-breakdown/rows")
async def internal_breakdown_rows(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """内訳書と同じ行構成を JSON で返す（2026-07-30 フェーズ3-3 視覚トレーサビリティ）

    出力Excelと同一の集計（InternalBreakdownExportService）を使うため、
    画面プレビューとExcelが乖離しない。各行の member_ids で
    「内訳書の行 → 図面上のどの部材か」を画面上で辿れる。
    """
    await verify_project_access(db, project_id, org_id)

    try:
        return await InternalBreakdownExportService.rows(db=db, project_id=project_id)
    except Exception as e:
        raise InternalError(f"内訳書行の取得エラー: {str(e)}")


# ============================================================
# 計算根拠 PDF 出力（MVQ-4: 監査証跡）
# ============================================================

@router.get("/projects/{project_id}/export/audit-report")
async def export_audit_report(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """計算根拠PDFを出力（MVQ-4: 監査証跡）

    各部材の型枠面積計算ステップを日本語で記録した監査用PDF。
    公共建築数量積算基準に準拠した計算根拠の記録。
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
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"},
        )

    except Exception as e:
        raise InternalError(f"計算根拠PDF出力エラー: {str(e)}")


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
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """積算結果を指定されたフォーマットでエクスポートする

    Format: csv, excel, pdf, dxf
    """
    # IDOR対策
    await verify_project_access(db, project_id, org_id)

    try:
        result = await CalculationService.calculate_project_formwork(db, project_id)
    except Exception as e:
        raise InternalError(f"計算エラー: {str(e)}")

    filename_base = f"calculation_{project_id}"

    if format == 'csv':
        output = ExportService.export_csv(result)
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={filename_base}.csv"}
        )
    elif format == 'excel':
        output = ExportService.export_excel(result)
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename_base}.xlsx"}
        )
    elif format == 'pdf':
        output = ExportService.export_pdf(result)
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={filename_base}.pdf"}
        )
    elif format == 'dxf':
        output = ExportService.export_dxf(result)
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="application/dxf",
            headers={"Content-Disposition": f"attachment; filename={filename_base}.dxf"}
        )
    else:
        raise ValidationError("無効なフォーマット。対応: csv, excel, pdf, dxf")
