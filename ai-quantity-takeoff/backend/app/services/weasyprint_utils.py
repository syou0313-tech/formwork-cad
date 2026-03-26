"""
WeasyPrint PDF生成ユーティリティ
HTML/CSSを使用した日本語対応のPDF生成
"""

from weasyprint import HTML, CSS
from jinja2 import Template
from typing import List, Dict, Any
from datetime import datetime


# 日本語フォント対応CSS
JAPANESE_PDF_CSS = """
@page {
    size: A4;
    margin: 20mm;
}

body {
    font-family: 'Noto Sans CJK JP', 'IPAGothic', sans-serif;
    font-size: 10pt;
    line-height: 1.6;
    color: #333;
}

h1 {
    font-size: 18pt;
    text-align: center;
    margin-bottom: 20px;
    border-bottom: 2px solid #333;
    padding-bottom: 10px;
}

h2 {
    font-size: 14pt;
    margin-top: 20px;
    margin-bottom: 10px;
    border-left: 4px solid #4CAF50;
    padding-left: 10px;
}

table {
    width: 100%;
    border-collapse: collapse;
    margin-top: 10px;
    margin-bottom: 20px;
}

th {
    background-color: #f0f0f0;
    font-weight: bold;
    text-align: left;
    padding: 8px;
    border: 1px solid #ddd;
}

td {
    padding: 6px 8px;
    border: 1px solid #ddd;
}

tr:nth-child(even) {
    background-color: #f9f9f9;
}

.header-info {
    display: flex;
    justify-content: space-between;
    margin-bottom: 20px;
}

.total-row {
    background-color: #fff3cd !important;
    font-weight: bold;
}

.text-right {
    text-align: right;
}

.text-center {
    text-align: center;
}

.footer {
    margin-top: 30px;
    font-size: 9pt;
    color: #666;
    text-align: center;
}
"""


# 見積書HTMLテンプレート
QUOTATION_HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="ja">
<head>
    <meta charset="UTF-8">
    <title>見積書</title>
</head>
<body>
    <h1>御見積書</h1>
    
    <div class="header-info">
        <div>
            <p><strong>件名:</strong> {{ project_name }}</p>
            <p><strong>発注者:</strong> {{ customer_name }}</p>
        </div>
        <div style="text-align: right;">
            <p><strong>発行日:</strong> {{ issue_date }}</p>
            <p><strong>見積番号:</strong> {{ quotation_number }}</p>
        </div>
    </div>
    
    <h2>明細</h2>
    <table>
        <thead>
            <tr>
                <th style="width: 5%;">No.</th>
                <th style="width: 40%;">項目名</th>
                <th style="width: 10%;" class="text-right">数量</th>
                <th style="width: 10%;" class="text-center">単位</th>
                <th style="width: 15%;" class="text-right">単価</th>
                <th style="width: 20%;" class="text-right">金額</th>
            </tr>
        </thead>
        <tbody>
            {% for item in items %}
            <tr>
                <td class="text-center">{{ loop.index }}</td>
                <td>{{ item.name }}</td>
                <td class="text-right">{{ "%.2f"|format(item.quantity) }}</td>
                <td class="text-center">{{ item.unit }}</td>
                <td class="text-right">¥{{ "{:,}".format(item.unit_price|int) }}</td>
                <td class="text-right">¥{{ "{:,}".format(item.amount|int) }}</td>
            </tr>
            {% endfor %}
            <tr class="total-row">
                <td colspan="5" class="text-right"><strong>小計</strong></td>
                <td class="text-right"><strong>¥{{ "{:,}".format(subtotal|int) }}</strong></td>
            </tr>
            <tr>
                <td colspan="5" class="text-right">消費税（{{ tax_rate }}%）</td>
                <td class="text-right">¥{{ "{:,}".format(tax_amount|int) }}</td>
            </tr>
            <tr class="total-row">
                <td colspan="5" class="text-right"><strong>合計</strong></td>
                <td class="text-right"><strong>¥{{ "{:,}".format(total|int) }}</strong></td>
            </tr>
        </tbody>
    </table>
    
    <div class="footer">
        <p>この見積書は自動生成されました。</p>
    </div>
</body>
</html>
"""


def generate_quotation_pdf_weasyprint(
    project_name: str,
    items: List[Dict[str, Any]],
    customer_name: str = "御中",
    quotation_number: str = None,
    tax_rate: float = 10.0
) -> bytes:
    """
    WeasyPrintを使用して見積書PDFを生成
    
    Args:
        project_name: プロジェクト名
        items: 明細データのリスト
        customer_name: 発注者名
        quotation_number: 見積番号
        tax_rate: 消費税率（%）
    
    Returns:
        PDFバイトデータ
    """
    # 見積番号の生成
    if quotation_number is None:
        quotation_number = f"Q-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    
    # 小計を計算
    subtotal = sum(item.get('amount', 0) for item in items)
    
    # 消費税を計算
    tax_amount = subtotal * (tax_rate / 100)
    
    # 合計を計算
    total = subtotal + tax_amount
    
    # テンプレートデータ
    template_data = {
        'project_name': project_name,
        'customer_name': customer_name,
        'issue_date': datetime.now().strftime('%Y年%m月%d日'),
        'quotation_number': quotation_number,
        'items': items,
        'subtotal': subtotal,
        'tax_rate': int(tax_rate),
        'tax_amount': tax_amount,
        'total': total
    }
    
    # HTMLを生成
    template = Template(QUOTATION_HTML_TEMPLATE)
    html_content = template.render(**template_data)
    
    # PDFを生成
    pdf_bytes = HTML(string=html_content).write_pdf(
        stylesheets=[CSS(string=JAPANESE_PDF_CSS)]
    )
    
    return pdf_bytes


def generate_formwork_report_pdf(
    project_name: str,
    formwork_data: Dict[str, Any]
) -> bytes:
    """
    型枠数量レポートPDFを生成
    
    Args:
        project_name: プロジェクト名
        formwork_data: 型枠数量データ
    
    Returns:
        PDFバイトデータ
    """
    html_template = """
    <!DOCTYPE html>
    <html lang="ja">
    <head>
        <meta charset="UTF-8">
        <title>型枠数量レポート</title>
    </head>
    <body>
        <h1>型枠数量レポート</h1>
        
        <div class="header-info">
            <p><strong>プロジェクト:</strong> {{ project_name }}</p>
            <p><strong>作成日:</strong> {{ issue_date }}</p>
        </div>
        
        <h2>部材別数量</h2>
        <table>
            <thead>
                <tr>
                    <th>部材種別</th>
                    <th class="text-right">数量</th>
                    <th class="text-right">総体積（m³）</th>
                    <th class="text-right">正味体積（m³）</th>
                    <th class="text-right">型枠面積（m²）</th>
                </tr>
            </thead>
            <tbody>
                {% for element_type, data in elements.items() %}
                <tr>
                    <td>{{ element_type }}</td>
                    <td class="text-right">{{ data.count }}</td>
                    <td class="text-right">{{ "%.2f"|format(data.gross_volume) }}</td>
                    <td class="text-right">{{ "%.2f"|format(data.net_volume) }}</td>
                    <td class="text-right">{{ "%.2f"|format(data.formwork_area) }}</td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </body>
    </html>
    """
    
    template_data = {
        'project_name': project_name,
        'issue_date': datetime.now().strftime('%Y年%m月%d日'),
        'elements': formwork_data
    }
    
    template = Template(html_template)
    html_content = template.render(**template_data)
    
    pdf_bytes = HTML(string=html_content).write_pdf(
        stylesheets=[CSS(string=JAPANESE_PDF_CSS)]
    )
    
    return pdf_bytes
