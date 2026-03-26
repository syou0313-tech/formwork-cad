from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.units import mm
import io
import os
from datetime import datetime

# Font Configuration
FONT_PATH = "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf"
FONT_NAME = "IPAGothic"

def register_font():
    """Register Japanese font if available."""
    try:
        if os.path.exists(FONT_PATH):
            pdfmetrics.registerFont(TTFont(FONT_NAME, FONT_PATH))
            return True
        else:
            print(f"⚠️ Font not found at {FONT_PATH}. Using default.")
            return False
    except Exception as e:
        print(f"⚠️ Font registration failed: {e}")
        return False

def generate_quotation_pdf(project_name: str, items: list) -> bytes:
    """
    Generate a PDF quotation using ReportLab.
    items: list of dict {'name', 'unit', 'quantity', 'price', 'amount'}
    """
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    
    # Font Setup
    has_font = register_font()
    font_main = FONT_NAME if has_font else "Helvetica"
    
    # --- Header ---
    c.setFont(font_main, 20)
    c.drawCentredString(width / 2, height - 20*mm, "御 見 積 書")
    
    c.setFont(font_main, 12)
    # Date (Top Right)
    date_str = datetime.now().strftime("%Y年%m月%d日")
    c.drawRightString(width - 20*mm, height - 35*mm, f"発行日: {date_str}")
    
    # Customer/Project (Top Left)
    c.drawString(20*mm, height - 50*mm, f"件名: {project_name}")
    c.drawString(20*mm, height - 60*mm, "御中")
    
    # Total Amount (Right)
    total_amount = sum(item.get('amount', 0) for item in items)
    c.setFont(font_main, 16)
    c.drawRightString(width - 20*mm, height - 60*mm, f"合計金額: ¥{total_amount:,.0f} -")
    c.line(width - 90*mm, height - 62*mm, width - 20*mm, height - 62*mm)

    # --- Table ---
    y = height - 80*mm
    row_height = 8*mm
    
    # Table Header
    c.setFont(font_main, 10)
    # Columns: Name(x=20), Unit(x=100), Qty(x=120), Price(x=150), Amount(x=180)
    cols = [20*mm, 100*mm, 120*mm, 150*mm, 180*mm]
    
    c.drawString(cols[0], y, "品名 / 規格")
    c.drawString(cols[1], y, "単位")
    c.drawRightString(cols[3], y, "数量") # Align right for nums
    c.drawRightString(cols[4], y, "単価")
    c.drawRightString(width - 20*mm, y, "金額")
    
    c.line(20*mm, y - 2*mm, width - 20*mm, y - 2*mm)
    y -= row_height

    # Table Body
    c.setFont(font_main, 10)
    
    for item in items:
        if y < 20*mm: # New Page
            c.showPage()
            c.setFont(font_main, 10)
            y = height - 20*mm
            
        c.drawString(cols[0], y, str(item.get('name', '')))
        c.drawString(cols[1], y, str(item.get('unit', '')))
        
        qty = item.get('quantity', 0)
        c.drawRightString(cols[3], y, f"{qty:,.2f}")
        
        price = item.get('price', 0)
        c.drawRightString(cols[4], y, f"{price:,.0f}")
        
        amount = item.get('amount', 0)
        c.drawRightString(width - 20*mm, y, f"{amount:,.0f}")
        
        y -= row_height

    # Save
    c.save()
    buffer.seek(0)
    return buffer.getvalue()
