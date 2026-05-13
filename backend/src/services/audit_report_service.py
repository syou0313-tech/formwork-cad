"""計算根拠 PDF 出力サービス（MVQ-4）

各部材の型枠面積計算ステップを日本語で記録した監査用 PDF を生成する。
calculation_reasons テーブルのデータを一覧化し、公共工事の監査に対応する。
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

from src.services.estimation_service import EstimationService

logger = logging.getLogger(__name__)

# 日本語フォント登録
pdfmetrics.registerFont(UnicodeCIDFont('HeiseiMin-W3'))
FONT_GOTHIC = 'HeiseiMin-W3'


class AuditReportService:
    """計算根拠 PDF 出力"""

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
        # 計算実行して最新の結果を取得
        calc_result = await EstimationService.calculate_project(db, project_id)
        results = calc_result.get("results", [])
        summary = calc_result.get("summary", {})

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
        c.drawString(margin_left, y, f"プロジェクト: {project_name or '(未指定)'}")
        y -= 8 * mm
        c.drawString(margin_left, y, f"出力日: {datetime.now().strftime('%Y年%m月%d日')}")
        y -= 8 * mm
        c.drawString(margin_left, y, f"準拠基準: {calc_result.get('standard', '公共建築数量積算基準')}")
        y -= 12 * mm

        # === サマリー ===
        c.setFont(FONT_GOTHIC, 14)
        c.drawString(margin_left, y, "集計結果")
        y -= 8 * mm

        c.setFont(FONT_GOTHIC, 10)
        c.drawString(margin_left + 5 * mm, y, f"型枠面積合計: {summary.get('total_formwork', 0)} m²")
        y -= line_height
        c.drawString(margin_left + 5 * mm, y, f"コンクリート体積合計: {summary.get('total_concrete', 0)} m³")
        y -= line_height
        c.drawString(margin_left + 5 * mm, y, f"部材数: {len(results)} 件")
        y -= 10 * mm

        # 型枠区分別
        by_classification = summary.get("by_classification", [])
        if by_classification:
            c.setFont(FONT_GOTHIC, 11)
            c.drawString(margin_left, y, "型枠区分別集計:")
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

        y -= 8 * mm

        # === 部材別計算根拠 ===
        c.setFont(FONT_GOTHIC, 14)
        if y < 50 * mm:
            y = new_page()
        c.drawString(margin_left, y, "部材別 計算根拠")
        y -= 10 * mm

        for r in results:
            # 各部材のヘッダー
            if y < 40 * mm:
                y = new_page()

            c.setFont(FONT_GOTHIC, 11)
            name = r.get("member_name", "")
            mtype = r.get("member_type", "")
            net_area = r.get("net_area", 0)
            has_error = r.get("has_error", False)

            if has_error:
                c.drawString(margin_left, y, f"[エラー] {name} ({mtype})")
            else:
                c.drawString(margin_left, y, f"{name} ({mtype}) — {net_area} m²")
            y -= 6 * mm

            # 控除情報
            c.setFont(FONT_GOTHIC, 9)
            gross = r.get("gross_area", 0)
            deduction = r.get("deduction", 0)
            if deduction > 0:
                c.drawString(margin_left + 5 * mm, y, f"控除前: {gross} m² / 控除: {deduction} m² / 有効: {net_area} m²")
                y -= line_height

            # 計算根拠の各ステップ
            reasons = r.get("reasons", [])
            for reason in reasons:
                if y < 20 * mm:
                    y = new_page()
                # 長い理由は折り返し
                text_line = f"  {reason}"
                if len(text_line) > 80:
                    c.drawString(margin_left + 5 * mm, y, text_line[:80])
                    y -= line_height
                    c.drawString(margin_left + 10 * mm, y, text_line[80:])
                else:
                    c.drawString(margin_left + 5 * mm, y, text_line)
                y -= line_height

            y -= 3 * mm  # 部材間のスペース

        # === フッター ===
        c.setFont(FONT_GOTHIC, 8)
        c.drawString(margin_left, 10 * mm, f"本報告書は公共建築数量積算基準に基づく計算根拠の記録です。 — formwork-cad v1.0")

        c.save()
        buffer.seek(0)
        return buffer.getvalue()
