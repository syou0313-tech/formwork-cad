"""
官公庁フォーマット出力サービス

国土交通省指定様式に準拠したExcel帳票を生成

出力対象:
- 数量集計表（総括）
- 符号別数量表（詳細）
- 部位別集計表

翔理論準拠:
- JIS Z 8401 準拠の数値丸め
- 公共建築数量積算基準に完全準拠
"""
import io
import logging
from datetime import datetime
from typing import Any, Dict, List
from uuid import UUID

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.calculation_constants import HYBRID_B_TYPES, quantity_basis_label
from src.services.spatial_calculation_service_v2 import jis_round

logger = logging.getLogger(__name__)


async def _basis_line(db: AsyncSession, project_id: UUID) -> str:
    """帳票ヘッダに刷る「数量の基準」行（2026-08-10 P0）。

    組（元請）へ出す数字は設計図（構造寸法）ベース・職人へは施工図ベースという
    業務構造（檀社長 2026-08-10）を帳票側に明示し、出し先の取り違えを防ぐ
    """
    basis = (await db.execute(
        text("SELECT quantity_basis FROM projects WHERE id = :pid"),
        {"pid": project_id})).scalar()
    return f"数量の基準: {quantity_basis_label(basis)}"

# 採用値（契約数量）の CASE。正典は calculation_service.py の読込ハイブリッド
# （ロック=人間確定値 / HYBRID_B_TYPES=幾何B・NULLならA式へフォールバック / それ以外=A式）。
# 旧実装は formwork_area_sfcgal の直読で採用値規則を通っておらず、
# ①ロック部材の人間確定値が反映されない ②B値を持たない部材（特殊型枠など）が
# 0 で出力される、の2点で他帳票（内訳書・画面）と食い違っていた（2026-08-10 是正）
ADOPTED_AREA_SQL = """
    CASE
        WHEN COALESCE(m.is_locked, false) THEN COALESCE(m.formwork_area, 0.0)
        WHEN m.type IN :b_types THEN COALESCE(m.formwork_area_sfcgal, m.formwork_area, 0.0)
        ELSE COALESCE(m.formwork_area, 0.0)
    END
"""


# スタイル定義
HEADER_FONT = Font(name="游ゴシック", bold=True, size=11)
HEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
BORDER = Border(
    left=Side(style="thin"),
    right=Side(style="thin"),
    top=Side(style="thin"),
    bottom=Side(style="thin"),
)
CENTER_ALIGN = Alignment(horizontal="center", vertical="center")
RIGHT_ALIGN = Alignment(horizontal="right", vertical="center")


class MLITExportService:
    """
    国土交通省様式出力サービス

    公共建築数量積算基準 準拠
    """

    @staticmethod
    async def export_summary(
        db: AsyncSession,
        project_id: UUID,
    ) -> bytes:
        """
        数量集計表（総括）をExcelで出力

        Args:
            db: データベースセッション
            project_id: プロジェクトID

        Returns:
            bytes: Excelファイルのバイナリ
        """
        wb = Workbook()
        ws = wb.active
        ws.title = "数量集計表（総括）"

        # プロジェクト情報取得
        project_sql = text("SELECT name FROM projects WHERE id = :id")
        project_result = await db.execute(project_sql, {"id": project_id})
        project = project_result.fetchone()
        project_name = project.name if project else "不明"

        # ヘッダー
        ws.merge_cells("A1:G1")
        ws["A1"] = f"数量集計表（総括）"
        ws["A1"].font = Font(name="游ゴシック", bold=True, size=14)
        ws["A1"].alignment = CENTER_ALIGN

        ws["A2"] = f"工事名称: {project_name}"
        ws["A3"] = f"作成日: {datetime.now().strftime('%Y年%m月%d日')}"
        ws["A4"] = await _basis_line(db, project_id)

        # 集計データ取得
        summary_sql = text(f"""
            SELECT
                m.type,
                COUNT(m.id) as count,
                SUM({ADOPTED_AREA_SQL}) as total_formwork,
                SUM(COALESCE(m.concrete_volume, 0)) as total_concrete
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :project_id
              AND COALESCE(m.is_deleted, false) = false
            GROUP BY m.type
            ORDER BY
                CASE m.type
                    WHEN 'COL' THEN 1
                    WHEN 'GIR' THEN 2
                    WHEN 'BEM' THEN 3
                    WHEN 'WAL' THEN 4
                    WHEN 'SLB' THEN 5
                    ELSE 99
                END
        """).bindparams(bindparam("b_types", expanding=True))
        result = await db.execute(summary_sql, {
            "project_id": project_id, "b_types": sorted(HYBRID_B_TYPES)})
        rows = result.fetchall()

        # テーブルヘッダー
        headers = ["部材種別", "部材数", "型枠面積(m²)", "コンクリート体積(m³)"]
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=5, column=col, value=header)
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL
            cell.border = BORDER
            cell.alignment = CENTER_ALIGN

        # データ行
        type_names = {
            "COL": "柱",
            "GIR": "大梁",
            "BEM": "小梁",
            "WAL": "壁",
            "SLB": "スラブ",
        }

        total_count = 0
        total_formwork = 0.0
        total_concrete = 0.0

        for row_idx, row in enumerate(rows, 6):
            type_name = type_names.get(row.type, row.type)
            ws.cell(row=row_idx, column=1, value=type_name).border = BORDER
            ws.cell(row=row_idx, column=2, value=row.count).border = BORDER
            ws.cell(row=row_idx, column=3, value=jis_round(row.total_formwork, 2)).border = BORDER
            ws.cell(row=row_idx, column=4, value=jis_round(row.total_concrete, 3)).border = BORDER

            total_count += row.count
            total_formwork += row.total_formwork
            total_concrete += row.total_concrete

        # 合計行
        total_row = 6 + len(rows)
        ws.cell(row=total_row, column=1, value="合計").font = HEADER_FONT
        ws.cell(row=total_row, column=1).border = BORDER
        ws.cell(row=total_row, column=2, value=total_count).border = BORDER
        ws.cell(row=total_row, column=3, value=jis_round(total_formwork, 2)).border = BORDER
        ws.cell(row=total_row, column=4, value=jis_round(total_concrete, 3)).border = BORDER

        # 列幅調整
        ws.column_dimensions["A"].width = 15
        ws.column_dimensions["B"].width = 12
        ws.column_dimensions["C"].width = 18
        ws.column_dimensions["D"].width = 22

        # バイナリ出力
        output = io.BytesIO()
        wb.save(output)
        return output.getvalue()

    @staticmethod
    async def export_detail(
        db: AsyncSession,
        project_id: UUID,
    ) -> bytes:
        """
        符号別数量表（詳細）をExcelで出力

        Args:
            db: データベースセッション
            project_id: プロジェクトID

        Returns:
            bytes: Excelファイルのバイナリ
        """
        wb = Workbook()
        ws = wb.active
        ws.title = "符号別数量表"

        # ヘッダー
        ws.merge_cells("A1:H1")
        ws["A1"] = "符号別数量表（詳細）"
        ws["A1"].font = Font(name="游ゴシック", bold=True, size=14)
        ws["A1"].alignment = CENTER_ALIGN

        ws["A2"] = f"作成日: {datetime.now().strftime('%Y年%m月%d日')}"
        ws["A3"] = await _basis_line(db, project_id)

        # データ取得
        detail_sql = text(f"""
            SELECT
                m.name,
                m.type,
                f.name as floor_name,
                COALESCE(m.width, 0) as width,
                COALESCE(m.depth, 0) as depth,
                COALESCE(m.height, 0) as height,
                {ADOPTED_AREA_SQL} as formwork,
                COALESCE(m.concrete_volume, 0) as concrete
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :project_id
              AND COALESCE(m.is_deleted, false) = false
            ORDER BY f.elevation, m.type, m.name
        """).bindparams(bindparam("b_types", expanding=True))
        result = await db.execute(detail_sql, {
            "project_id": project_id, "b_types": sorted(HYBRID_B_TYPES)})
        rows = result.fetchall()

        # テーブルヘッダー
        headers = ["符号", "種別", "階", "幅(m)", "奥行(m)", "高さ(m)", "型枠(m²)", "Con(m³)"]
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=4, column=col, value=header)
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL
            cell.border = BORDER
            cell.alignment = CENTER_ALIGN

        # データ行
        for row_idx, row in enumerate(rows, 5):
            ws.cell(row=row_idx, column=1, value=row.name).border = BORDER
            ws.cell(row=row_idx, column=2, value=row.type).border = BORDER
            ws.cell(row=row_idx, column=3, value=row.floor_name).border = BORDER
            ws.cell(row=row_idx, column=4, value=jis_round(row.width, 3)).border = BORDER
            ws.cell(row=row_idx, column=5, value=jis_round(row.depth, 3)).border = BORDER
            ws.cell(row=row_idx, column=6, value=jis_round(row.height, 3)).border = BORDER
            ws.cell(row=row_idx, column=7, value=jis_round(row.formwork, 2)).border = BORDER
            ws.cell(row=row_idx, column=8, value=jis_round(row.concrete, 3)).border = BORDER

        # 列幅調整
        for col in range(1, 9):
            ws.column_dimensions[get_column_letter(col)].width = 12

        # バイナリ出力
        output = io.BytesIO()
        wb.save(output)
        return output.getvalue()

    @staticmethod
    async def export_by_floor(
        db: AsyncSession,
        project_id: UUID,
    ) -> bytes:
        """
        階別集計表をExcelで出力

        Args:
            db: データベースセッション
            project_id: プロジェクトID

        Returns:
            bytes: Excelファイルのバイナリ
        """
        wb = Workbook()
        ws = wb.active
        ws.title = "階別集計表"

        # ヘッダー
        ws["A1"] = "階別集計表"
        ws["A2"] = await _basis_line(db, project_id)
        ws["A1"].font = Font(name="游ゴシック", bold=True, size=14)

        # データ取得
        floor_sql = text(f"""
            SELECT
                f.name as floor_name,
                f.elevation,
                COUNT(m.id) as member_count,
                -- LEFT JOIN で部材ゼロの階は m.* が全て NULL → CASE は ELSE 経由で 0.0
                SUM({ADOPTED_AREA_SQL}) as total_formwork,
                SUM(COALESCE(m.concrete_volume, 0)) as total_concrete
            FROM floors f
            LEFT JOIN members m ON m.floor_id = f.id
                AND COALESCE(m.is_deleted, false) = false
            WHERE f.project_id = :project_id
            GROUP BY f.id, f.name, f.elevation
            ORDER BY f.elevation DESC
        """).bindparams(bindparam("b_types", expanding=True))
        result = await db.execute(floor_sql, {
            "project_id": project_id, "b_types": sorted(HYBRID_B_TYPES)})
        rows = result.fetchall()

        # テーブルヘッダー
        headers = ["階", "GL(m)", "部材数", "型枠面積(m²)", "Con体積(m³)"]
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=3, column=col, value=header)
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL
            cell.border = BORDER

        # データ行
        for row_idx, row in enumerate(rows, 4):
            ws.cell(row=row_idx, column=1, value=row.floor_name).border = BORDER
            ws.cell(row=row_idx, column=2, value=jis_round(row.elevation, 2)).border = BORDER
            ws.cell(row=row_idx, column=3, value=row.member_count).border = BORDER
            ws.cell(row=row_idx, column=4, value=jis_round(row.total_formwork, 2)).border = BORDER
            ws.cell(row=row_idx, column=5, value=jis_round(row.total_concrete, 3)).border = BORDER

        # 列幅調整
        for col in range(1, 6):
            ws.column_dimensions[get_column_letter(col)].width = 15

        output = io.BytesIO()
        wb.save(output)
        return output.getvalue()
