import csv
import io
from io import BytesIO, StringIO
from typing import Any, Dict, List

import pandas as pd
import ezdxf
from shapely import wkt
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

class ExportService:
    @staticmethod
    def _prepare_dataframe(details: list[dict]) -> pd.DataFrame:
        df = pd.DataFrame(details)
        return df

    @staticmethod
    def export_csv(result_data: dict) -> StringIO:
        df = ExportService._prepare_dataframe(result_data['details'])
        output = StringIO()
        df.to_csv(output, index=False)
        output.seek(0)
        return output

    @staticmethod
    def export_excel(result_data: dict) -> BytesIO:
        df = ExportService._prepare_dataframe(result_data['details'])
        output = BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            summary_data = {
                "Item": ["Total Formwork Area", "Total Concrete Volume"],
                "Value": [result_data["total_formwork_area"], result_data["total_concrete_volume"]],
                "Unit": ["m2", "m3"]
            }
            pd.DataFrame(summary_data).to_excel(writer, sheet_name="Summary", index=False)
            df.to_excel(writer, sheet_name="Details", index=False)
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

        c.setFont(FONT, 16)
        c.drawString(50, height - 50, "型枠積算結果レポート")
        c.setFont(FONT, 10)
        c.drawString(50, height - 75, f"出力日: {pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')}")

        c.setFont(FONT, 12)
        c.drawString(50, height - 110, "集計")
        c.setFont(FONT, 10)
        c.drawString(70, height - 130, f"型枠面積合計: {result_data['total_formwork_area']} m²")
        c.drawString(70, height - 148, f"コンクリート体積合計: {result_data['total_concrete_volume']} m³")

        c.setFont(FONT, 12)
        c.drawString(50, height - 180, f"部材一覧 ({len(result_data['details'])} 件)")

        y = height - 205
        c.setFont(FONT, 9)
        c.drawString(50, y, "名称")
        c.drawString(160, y, "型")
        c.drawString(230, y, "階")
        c.drawString(310, y, "面積 (m²)")
        c.drawString(410, y, "体積 (m³)")
        y -= 3
        c.line(50, y, width - 50, y)
        y -= 14

        c.setFont(FONT, 9)
        for item in result_data['details']:
            if y < 50:
                c.showPage()
                c.setFont(FONT, 9)
                y = height - 50
            c.drawString(50, y, str(item.get('name', '')))
            c.drawString(160, y, str(item.get('type', '')))
            c.drawString(230, y, str(item.get('floor_name', '')))
            c.drawString(310, y, str(item.get('formwork_area', '')))
            c.drawString(410, y, str(item.get('concrete_volume', '')))
            y -= 14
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
        text = msp.add_text(f"Total Formwork Area: {total_area:.2f} m2", dxfattribs={'height': 500, 'layer': 'TEXT'})
        text.dxf.insert = (0, -2000)
        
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

                t2 = msp.add_text(f"{item.get('formwork_area', 0)}m2", dxfattribs={'height': 150, 'layer': 'TEXT'})
                t2.dxf.insert = (cx, cy - 100)
                t2.dxf.halign = 1 # Center align
                t2.dxf.align_point = (cx, cy - 100) # Required for alignment

        output = io.StringIO()
        doc.write(output)
        output.seek(0)
        return output
