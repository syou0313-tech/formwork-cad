"""帳票共通の状態表示。数量・価格は再計算せず、渡された状態だけを説明する。"""


def row_is_excluded(row: dict) -> bool:
    return row.get("calculation_status") == "excluded" or bool(row.get("has_error"))


def row_review_note(row: dict) -> str:
    parts = []
    if row_is_excluded(row):
        parts.append("未計算（小計対象外）")
    fields = row.get("missing_fields") or []
    if fields:
        labels = {"width": "幅", "depth": "奥行", "height": "高さ・厚さ",
                  "step_count": "段数", "riser": "蹴上", "tread": "踏面"}
        parts.append("不足: " + "、".join(labels.get(str(v), str(v)) for v in fields))
    parts.extend(str(v) for v in row.get("calculation_errors", []) if v)
    status = row.get("input_status") or {}
    if status.get("confirmation_required") and not status.get("is_confirmed"):
        parts.append("入力未確認")
    parts.extend(str(note) for note in row.get("quantity_notes", []) if note)
    return "／".join(parts)


def report_notice(data: dict) -> dict:
    completion = data.get("completion") or {}
    excluded = int(completion.get("excluded_count") or 0)
    unconfirmed = int(completion.get("unconfirmed_count") or 0)
    partial = completion.get("status") == "partial" or excluded > 0
    stale = data.get("stale_warning") is not None
    draft = data.get("report_status") != "approved" or partial or unconfirmed > 0 or stale
    label = "未確定" if draft else "承認済み"
    if partial:
        label += "／計算済み小計"
    notice = f"未計算 {excluded}件／未確認 {unconfirmed}件"
    review_count = sum(bool(row.get("quantity_notes"))
                       for row in data.get("results", data.get("details", [])))
    if review_count:
        notice += f"／型枠の検証範囲注記 {review_count}件（部材別の注記を確認）"
    coverage = completion.get("drawing_coverage") or {}
    if coverage:
        notice += (f"／図面照合: 未確認 {coverage.get('pending_page_count', 0)}頁"
                   f"・処理失敗 {coverage.get('failed_page_count', 0)}頁"
                   f"・対象外確認 {coverage.get('excluded_page_count', 0)}頁")
        notice += "".join("／" + str(reason) for reason in coverage.get("issues", []))
    if stale:
        notice += "／再計算待ち（表示数量は変更前の保存値です）"
    return {
        "label": label,
        "notice": notice,
        "quantity_label": "計算済み小計" if partial else "合計",
        "is_partial": partial,
        "is_draft": draft,
    }


def append_quantity_review_sheet(workbook, data: dict) -> None:
    """Keep model limits visible even for members with calculated quantities."""
    rows = [row for row in data.get("results", []) if row.get("quantity_notes")]
    if not rows:
        return
    from openpyxl.styles import Alignment, Font
    sheet = workbook.create_sheet("数量の検証範囲")
    sheet.append(["符号", "種別", "階", "対象数量", "検証範囲・採用時の確認事項"])
    for row in rows:
        sheet.append([row.get("member_name", row.get("name", "")),
                      row.get("member_type", row.get("type", "")), row.get("floor_name", ""),
                      "型枠面積", "／".join(row["quantity_notes"])])
    for letter, width in {"A": 25, "B": 14, "C": 14, "D": 17, "E": 75}.items():
        sheet.column_dimensions[letter].width = width
    for cells in sheet.iter_rows():
        for cell in cells:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row in range(2, len(rows) + 2):
        sheet.row_dimensions[row].height = 64
    sheet.freeze_panes = "A2"
    sheet.print_title_rows = "1:1"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
