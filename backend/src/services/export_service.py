import csv
import io
from io import BytesIO, StringIO
from typing import Any, Dict, List

import pandas as pd
import ezdxf
from shapely import wkt
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from src.services.calculation_constants import calculation_rule_notes
from src.services.evidence_report import append_evidence_sheets
from src.services.export_notice import (
    append_watch_sheet, append_work_zone_sheet, report_notice, row_is_excluded, row_review_note, watch_report_lines,
    work_zone_report_lines,
)

def rule_notes(result_data: dict) -> list[str]:
    """帳票に印字する積算の扱い（案件の積算の設定と小口の扱い・2026-11-11）。

    出力の API が案件の設定から作って result_data に入れる（calculation_constants.calculation_rule_notes）。
    入っていない呼び出し（直接の試験など）は既定の扱いを印字する（設定の無い案件と同じ）。
    """
    notes = result_data.get("calculation_rule_notes")
    return list(notes) if notes else calculation_rule_notes(None)


class ExportService:
    @staticmethod
    def _prepare_dataframe(details: list[dict], result_data: dict) -> pd.DataFrame:
        state = report_notice(result_data)
        treatment = " ／ ".join(rule_notes(result_data))
        rows = []
        for item in details:
            row = dict(item)
            if row_is_excluded(item):
                row["formwork_area"] = None
                row["concrete_volume"] = None
            row.update({"帳票状態": state["label"], "注意": state["notice"], "積算の扱い": treatment,
                        "計算状態・理由": row_review_note(item) or "計算済み"})
            rows.append(row)
        if not rows:
            rows.append({"帳票状態": state["label"], "注意": state["notice"], "積算の扱い": treatment,
                         "計算状態・理由": "部材なし"})
        df = pd.DataFrame(rows)
        return df

    @staticmethod
    def export_csv(result_data: dict) -> StringIO:
        df = ExportService._prepare_dataframe(result_data['details'], result_data)
        output = StringIO()
        df.to_csv(output, index=False)
        output.seek(0)
        return output

    @staticmethod
    def export_excel(result_data: dict) -> BytesIO:
        df = ExportService._prepare_dataframe(result_data['details'], result_data)
        state = report_notice(result_data)
        output = BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            notes = rule_notes(result_data)
            summary_data = {
                "Item": ["Total Formwork Area" + ("（計算済み小計）" if state["is_partial"] else ""),
                         "Total Concrete Volume" + ("（計算済み小計）" if state["is_partial"] else ""), "帳票状態", "注意",
                         *["積算の扱い"] * len(notes)],
                "Value": [result_data["total_formwork_area"], result_data["total_concrete_volume"], state["label"], state["notice"],
                          *notes],
                "Unit": ["m2", "m3", "", "", *[""] * len(notes)]
            }
            pd.DataFrame(summary_data).to_excel(writer, sheet_name="Summary", index=False)
            df.to_excel(writer, sheet_name="Details", index=False)
            append_watch_sheet(writer.book, result_data)   # 確かめた項目と見落としの疑い（2026-11-12）
            append_work_zone_sheet(writer.book, result_data)   # 工区ごとの小計（板 T-K0）
            for ws in writer.book.worksheets:
                from openpyxl.styles import Alignment
                for col in ws.columns:
                    letter = col[0].column_letter
                    ws.column_dimensions[letter].width = min(70, max(18, max(len(str(c.value or "")) for c in col) * 1.6))
                    for cell in col:
                        cell.alignment = Alignment(vertical="top", wrap_text=True)
            append_evidence_sheets(writer.book, result_data)   # 値の根拠と控除の相手（2026-11-24・根拠の計画の段 2）
        output.seek(0)
        return output

    @staticmethod
    def export_pdf(result_data: dict) -> BytesIO:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))

        FONT = "HeiseiKakuGo-W5"
        buffer = BytesIO()
        c = canvas.Canvas(buffer, pagesize=A4)
        width, height = A4
        state = report_notice(result_data)

        def wrapped(value, max_width, size=9):
            lines, line = [], ""
            for char in str(value):
                if char == "\n" or (line and pdfmetrics.stringWidth(line + char, FONT, size) > max_width):
                    lines.append(line)
                    line = ""
                if char != "\n":
                    line += char
            return lines + [line]

        def page_header():
            c.setFont(FONT, 16)
            c.drawString(50, height - 45, "型枠積算結果レポート")
            c.setFont(FONT, 11)
            c.drawString(50, height - 65, state["label"])
            c.setFont(FONT, 9)
            y = height - 82
            for message in (state["notice"], *rule_notes(result_data)):
                for line in wrapped(message, width - 100):
                    c.drawString(50, y, line)
                    y -= 12
                y -= 4
            c.drawString(50, y, f"出力日: {pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')}")
            return y - 27

        def table_header(y):
            c.setFont(FONT, 9)
            for x, label in [(50, "名称"), (160, "型"), (230, "階"), (310, "面積 (m²)"), (410, "体積 (m³)")]:
                c.drawString(x, y, label)
            c.line(50, y - 3, width - 50, y - 3)
            return y - 18

        y = page_header()
        c.drawString(50, y, f"型枠面積{state['quantity_label']}: {result_data['total_formwork_area']} m²")
        c.drawString(50, y - 18, f"コンクリート体積{state['quantity_label']}: {result_data['total_concrete_volume']} m³")
        c.drawString(50, y - 43, f"部材一覧 ({len(result_data['details'])} 件)")
        y = table_header(y - 65)
        for item in result_data['details']:
            note_lines = wrapped(row_review_note(item), width - 110) if row_review_note(item) else []
            fields = [(50, wrapped(item.get('name', ''), 100)),
                      (160, wrapped(item.get('type', ''), 60)),
                      (230, wrapped(item.get('floor_name', ''), 70))]
            row_height = 14 * max(len(lines) for _, lines in fields)
            if y - row_height - len(note_lines) * 12 < 50:
                c.showPage()
                y = table_header(page_header())
            for x, lines in fields:
                for offset, line in enumerate(lines):
                    c.drawString(x, y - offset * 14, line)
            c.drawString(310, y, "未計算" if row_is_excluded(item) else str(item.get('formwork_area', '')))
            c.drawString(410, y, "未計算" if row_is_excluded(item) else str(item.get('concrete_volume', '')))
            y -= row_height
            for line in note_lines:
                if y < 50:
                    c.showPage()
                    y = table_header(page_header())
                c.drawString(60, y, line)
                y -= 12
        # 確かめた項目と見落としの疑い（2026-11-12・計画の追記 9）。別の頁にまとめる
        for watch_lines in (watch_report_lines(result_data), work_zone_report_lines(result_data)):
            if not watch_lines:
                continue
            c.showPage()
            y = page_header()
            for line in watch_lines:
                for chunk in wrapped(line, width - 100):
                    if y < 50:
                        c.showPage()
                        y = page_header()
                    c.drawString(50, y, chunk)
                    y -= 12
                y -= 4
        c.save()
        buffer.seek(0)
        return buffer

    @staticmethod
    def export_dxf(data: dict) -> io.StringIO:
        """
        積算結果をDXF (R12形式) でエクスポートする。
        Jw_cad互換性を考慮し、単位はmmとし、レイヤーと色を適切に設定する。
        """
        # R12形式は最も互換性が高い
        doc = ezdxf.new('R12')
        msp = doc.modelspace()
        
        # Define Layers with Jw_cad compatible colors
        doc.layers.new(name='WALL', dxfattribs={'color': 2})
        doc.layers.new(name='COLUMN', dxfattribs={'color': 4})
        doc.layers.new(name='BEAM', dxfattribs={'color': 3})
        doc.layers.new(name='SLAB', dxfattribs={'color': 8})
        doc.layers.new(name='TEXT', dxfattribs={'color': 7})
        
        # Summary Text at origin (0,0)
        total_area = data.get('total_formwork_area', 0)
        state = report_notice(data)
        text = msp.add_text(f"型枠面積{state['quantity_label']}: {total_area:.2f} m2", dxfattribs={'height': 500, 'layer': 'TEXT'})
        text.dxf.insert = (0, -2000)
        notices = [state["label"], state["notice"], *rule_notes(data)]
        notices += [f"{item.get('name', '')}: {row_review_note(item)}" for item in data.get('details', []) if row_review_note(item)]
        notice_y = -2700
        for notice in notices:
            # R12 は単一行 TEXT。状態を図形の有無に関係なく必ず出力する。
            for offset in range(0, len(notice), 70):
                msp.add_text(notice[offset:offset + 70], dxfattribs={'height': 250, 'layer': 'TEXT', 'insert': (0, notice_y)})
                notice_y -= 400
        
        for item in data.get('details', []):
            name = item.get('name', 'Unknown')
            m_type = item.get('type', 'Unknown').upper()
            wkt_str = item.get('geometry_wkt')
            
            # Layer Mapping
            layer_name = 'WALL'
            if 'COLUMN' in m_type or 'COL' in m_type: layer_name = 'COLUMN'
            elif 'BEAM' in m_type or 'GIR' in m_type: layer_name = 'BEAM'
            elif 'SLAB' in m_type or 'SLB' in m_type: layer_name = 'SLAB'
            
            points = []
            
            # Geometry Parsing (Meter -> Millimeter conversion)
            try:
                if wkt_str:
                    geom = wkt.loads(wkt_str)
                    if geom.geom_type == 'Polygon':
                        # Convert coords to mm (x1000)
                        points = [(p[0] * 1000, p[1] * 1000) for p in geom.exterior.coords]
                else:
                    # Fallback to dimensions if no WKT
                    w = float(item.get('width', 1.0)) * 1000
                    d = float(item.get('depth', 1.0)) * 1000
                    x = float(item.get('pos_x', 0.0)) * 1000
                    y = float(item.get('pos_y', 0.0)) * 1000
                    points = [(x, y), (x + w, y), (x + w, y + d), (x, y + d), (x, y)]
            except Exception:
                continue # Skip invalid geometry
                
            if points:
                # Draw Polyline (R12 uses add_polyline for both 2D/3D)
                msp.add_polyline2d(points, dxfattribs={'layer': layer_name})
                
                # Draw Text (Centroid)
                # Simple centroid calculation for text placement
                cx = sum(p[0] for p in points) / len(points)
                cy = sum(p[1] for p in points) / len(points)
                
                # R12 Text doesn't support multiline easily, so separate entities
                t1 = msp.add_text(name, dxfattribs={'height': 200, 'layer': 'TEXT'})
                t1.dxf.insert = (cx, cy + 100)
                t1.dxf.halign = 1 # Center align
                t1.dxf.align_point = (cx, cy + 100) # Required for alignment

                area_label = "未計算（小計対象外）" if row_is_excluded(item) else f"{item.get('formwork_area', 0)}m2"
                t2 = msp.add_text(area_label, dxfattribs={'height': 150, 'layer': 'TEXT'})
                t2.dxf.insert = (cx, cy - 100)
                t2.dxf.halign = 1 # Center align
                t2.dxf.align_point = (cx, cy - 100) # Required for alignment

        output = io.StringIO()
        doc.write(output)
        output.seek(0)
        return output
