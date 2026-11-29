"""帳票に載せる値の根拠（読むだけ・2026-11-24・docs/plans/2026-11-24-evidence-and-materials.md の段 2）。

部材の値の出どころ（value_sources）と控除の相手（calculation_reasons）を、内訳書・汎用の Excel の別紙と、根拠書 PDF の
行にする。数量は出力側が読んだ採用値をそのまま使い、ここでは計算も書き換えもしない。未計算の部材の面積は空欄にし、
0 や保存された古い値に置き換えない。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
from typing import Any, Mapping
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.audit_service import contact_consistency, contact_rows
from src.services.calculation_constants import CONNECTION_THRESHOLD
from src.services.export_notice import row_is_excluded, row_is_provisional
from src.services.value_sources import DIMENSIONS, FIELD_LABELS, GROUPS, load_rows, summarize

logger = logging.getLogger(__name__)

JST = timezone(timedelta(hours=9))
GROUP_LABELS = dict(GROUPS)
NOTE = ("部材は 4 つの値（縦・横・高さ・天端の高さ）のうち一番弱い組に入れています。"
        "根拠が正しいかではなく、資料・記載・人の答えまで辿れるかを示します。")
ADOPTION_LABELS = {"geometry_b": "採用した数量の根拠", "locked": "参考（採用は人の確定値）",
                   "estimation_a": "参考（採用は積算式A）", "excluded": "参考（未計算・小計対象外）"}
# 積算式 A の部材の、取り合いの判定の文（相手ごとの記録は文の中だけにある）
_FORMULA_WORDS = ("取り合い", "控除")


# --- 読み出し ---------------------------------------------------------------

def is_excluded(row: Mapping[str, Any]) -> bool:
    """帳票で小計の対象外にする行（根拠書 PDF と同じ決まり）"""
    # 原図との対応が未解決の部材も、仮の値で小計に入れた行（calculation_status "provisional"）は外さない（2026-11-29 板 T-X0）
    return (row_is_excluded(dict(row)) or row.get("area_source") == "excluded"
            or (bool((row.get("input_status") or {}).get("quantity_blocking")) and not row_is_provisional(dict(row))))


def report_areas(report: Mapping[str, Any]) -> dict[str, float | None]:
    """帳票が載せる採用の面積（部材の id → ㎡。未計算は None）。results は確定値の読み出し、details は汎用の出力の形"""
    areas: dict[str, float | None] = {}
    for row in report.get("results") or report.get("details") or []:
        area = row.get("adopted_area") if "adopted_area" in row else row.get("formwork_area")
        areas[str(row.get("member_id") or row.get("id"))] = None if is_excluded(row) else area
    return areas


def with_areas(rows: list[dict[str, Any]], areas: Mapping[str, float | None]) -> list[dict[str, Any]]:
    """出どころの行の面積を、帳票の採用値に置き換える（帳票に無い部材は未計算と同じ）"""
    return [dict(row, area_m2=areas.get(str(row["id"]))) for row in rows]


async def attach_evidence(db: AsyncSession, project_id: UUID, report: dict, *, contacts: bool = False) -> dict:
    """帳票を作る時だけ、値の根拠を足す。読めなくても帳票は出し、読めなかったことを帳票に刷る"""
    if db is None:
        # 数量の読み出しを差し替えて DB 無しで帳票の部品を確かめる試験。本番の帳票には必ず DB がある
        return report
    try:
        async with db.begin_nested():     # 失敗しても、帳票のほかの読み出しを巻き込まない
            settings = (await db.execute(text("SELECT settings FROM projects WHERE id = :pid"), {"pid": project_id})).scalar()
            if isinstance(settings, str):
                settings = json.loads(settings)
            rows = with_areas(await load_rows(db, project_id, settings), report_areas(report))
            found: dict[str, Any] = {"rows": rows, "summary": summarize(rows)}
            if contacts:
                found["contacts"] = await load_contacts(db, project_id, report)
    except Exception as exc:  # noqa: BLE001 — 根拠が読めなくても帳票は出す。読めなかったことは帳票に刷る
        logger.exception("帳票に値の根拠を足せませんでした: project=%s", project_id)
        found = {"error": type(exc).__name__}
    report["evidence"] = found
    return report


_CONTACTS_SQL = text("""
    SELECT DISTINCT ON (r.member_id) r.member_id::text AS member_id, r.output_value,
           jsonb_build_object('contacts', r.input_values::jsonb -> 'contacts',
                              'contact_threshold', r.input_values::jsonb -> 'contact_threshold',
                              'gross_faces_area', r.input_values::jsonb -> 'gross_faces_area',
                              'contact_deduction', r.input_values::jsonb -> 'contact_deduction',
                              'clamped_faces', r.input_values::jsonb -> 'clamped_faces',
                              'clamped_amount', r.input_values::jsonb -> 'clamped_amount',
                              'overlap_removed_amount', r.input_values::jsonb -> 'overlap_removed_amount') AS inputs
    FROM calculation_reasons r
    WHERE r.project_id = :pid AND r.member_id IS NOT NULL AND r.calculation_type = 'formwork_b'
    ORDER BY r.member_id, r.created_at DESC, r.id DESC
""")
_FORMULA_SQL = text("""
    SELECT member_id::text AS member_id, reasoning FROM calculation_reasons
    WHERE project_id = :pid AND member_id IS NOT NULL AND calculation_type = 'formwork'
    ORDER BY created_at, id
""")


async def load_contacts(db: AsyncSession, project_id: UUID, report: Mapping[str, Any]) -> list[dict[str, Any]]:
    """控除の相手の行（部材の順は帳票と同じ）。引かなかった接触も判定できなかった接触も載せる"""
    saved = {}
    for row in (await db.execute(_CONTACTS_SQL, {"pid": project_id})).mappings():
        inputs = json.loads(row["inputs"]) if isinstance(row["inputs"], str) else dict(row["inputs"] or {})
        saved[row["member_id"]] = (inputs, row["output_value"])
    formulas: dict[str, list[str]] = {}
    for row in (await db.execute(_FORMULA_SQL, {"pid": project_id})).mappings():
        reason = str(row["reasoning"] or "")
        if any(word in reason for word in _FORMULA_WORDS):
            formulas.setdefault(row["member_id"], []).append(reason)
    out: list[dict[str, Any]] = []
    for item in report.get("results") or report.get("details") or []:
        mid = str(item.get("member_id") or item.get("id"))
        source = "excluded" if is_excluded(item) else str(item.get("area_source") or "estimation_a")
        head = {"floor_name": item.get("floor_name"), "type": item.get("member_type") or item.get("type"),
                "name": item.get("member_name") or item.get("name"), "member_id": mid}
        if source == "estimation_a":
            # 採用は積算式 A。幾何 B の接触の記録が残っていても、この数量の根拠ではないので先に式の文を出す
            for reason in formulas.get(mid, []):
                out.append({**head, "adoption": "採用した数量の根拠（積算式A・相手は判定の文の中）", "face_label": None,
                            "other_name": None, "other_type": None, "contact_area": None, "judgement": reason,
                            "deduction_total": None, "note": None})
        if mid not in saved:
            continue
        inputs, output = saved[mid]
        contacts = contact_rows(inputs, inputs.get("contact_threshold") or CONNECTION_THRESHOLD)
        _total, _matches, note = contact_consistency(contacts, inputs.get("contact_deduction"), inputs)
        for index, contact in enumerate(contacts):
            first = index == 0
            out.append({**head, "adoption": ADOPTION_LABELS.get(source, source), "face_label": contact["face_label"],
                        "other_name": contact["other_name"], "other_type": contact["other_type"],
                        "contact_area": contact["contact_area"], "judgement": contact["judgement"],
                        "deduction_total": inputs.get("contact_deduction") if first else None,
                        "note": note if first else None})
    return out


# --- 言葉にする --------------------------------------------------------------

def moment(value: Any) -> str:
    """日時の文字（日本時間・分まで）。時刻帯の無い保存値は世界標準時"""
    if not value:
        return ""
    try:
        found = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if found.tzinfo is None:
        found = found.replace(tzinfo=timezone.utc)
    return found.astimezone(JST).strftime("%Y-%m-%d %H:%M")


def person(item: Mapping[str, Any] | None) -> str:
    if not item or not item.get("user_id"):
        return ""
    return str(item.get("user_name") or "名前の引けない利用者")


def place(bbox: Any) -> str:
    """頁の中の位置（左・上・右・下を頁の幅と高さの % で）。形の違う記録はそのまま出す"""
    if not bbox:
        return ""
    try:
        numbers = [float(item) for item in bbox]
    except (TypeError, ValueError):
        return str(bbox)
    if len(numbers) != 4 or not all(0 <= item <= 1 for item in numbers):
        return "・".join(f"{item:g}" for item in numbers)
    return "左{:.1f}・上{:.1f}・右{:.1f}・下{:.1f}%".format(*(item * 100 for item in numbers))


def value_text(field: str, value: Any) -> str:
    if value is None:
        return "値なし"
    return f"{value:.3f}m" if field in DIMENSIONS else f"階の床から{value:+.3f}m"


def summary_lines(evidence: Mapping[str, Any] | None) -> list[str]:
    """値の根拠のまとめ（根拠書 PDF の表紙）。結果が無ければ空、読めなければその事実"""
    if not evidence:
        return []
    if evidence.get("error"):
        return [f"値の根拠を読み出せませんでした（{evidence['error']}）"]
    found = evidence["summary"]
    lines = [f"{group['label']}: {group['members']}部材 {group['area_m2']:.2f} m²（{group['percent']}%）"
             for group in found["groups"]]
    if found["without_quantity"]:
        lines.append(f"うち数量の無い（未計算の）部材: {found['without_quantity']}部材（面積に入れていません）")
    return lines + [NOTE]


def member_lines(row: Mapping[str, Any]) -> list[str]:
    """根拠書 PDF の、部材 1 つの値の出どころの行（同じ出どころの値は 1 行にまとめる）"""
    merged: dict[tuple, tuple[Mapping[str, Any], list[str]]] = {}
    for field, item in row["sources"].items():
        key = tuple(item.get(name) for name in ("kind", "drawing_name", "page", "text", "rule", "user_id", "at", "note"))
        merged.setdefault(key, (item, []))[1].append(f"{FIELD_LABELS[field]} {value_text(field, item['value_m'])}")
    weak = "（資料・記載・人の答えまで辿れない値があります）" if row["group"] == "weak" else ""
    lines = [f"値の根拠: {GROUP_LABELS[row['group']]}{weak}"]
    for item, values in merged.values():
        source = " ".join(part for part in (item.get("drawing_name"), f"{item['page']}頁" if item.get("page") is not None else "")
                          if part)
        parts = [f"［{GROUP_LABELS[item['group']]}］{item['kind_label']}", item.get("rule"),
                 f"「{item['text']}」" if item.get("text") else "", source,
                 " ".join(part for part in (person(item), moment(item.get("at"))) if part),
                 f"備考: {item['note']}" if item.get("note") else ""]
        lines.append(f"{'・'.join(values)} ← " + "／".join(_one_line(part) for part in parts if part))
    confirmed = row.get("confirmed")
    if confirmed:
        lines.append("入力の確認: " + (" ".join(part for part in (person(confirmed), moment(confirmed.get("at"))) if part)
                                       or "人と日時の記録なし"))
    return lines


def _one_line(value: Any) -> str:
    return " ".join(str(value).split())


# --- Excel -------------------------------------------------------------------

LIST_HEADER = ["階", "種類", "符号", "部材の面積（㎡・最初の行だけ）", "部材の組", "値", "値の大きさ（m）", "値の組", "出どころ", "資料", "頁",
               "頁の中の位置", "記載（文字）", "決まり", "人", "日時（日本時間）", "備考", "入力を確認した人", "確認の日時（日本時間）", "部材ID"]
LIST_WIDTH = [10, 8, 14, 12, 10, 12, 12, 10, 26, 26, 6, 26, 34, 28, 16, 18, 34, 16, 18, 38]
WEAK_HEADER = ["階", "種類", "符号", "面積（㎡）", "弱い値と出どころ", "入力を確認した人", "確認の日時（日本時間）", "部材ID"]
CONTACT_HEADER = ["階", "種類", "符号", "採用との関係", "面", "相手の符号", "相手の種類", "接触の面積（㎡）", "判定",
                  "接続部の控除の計（㎡・最初の行だけ）", "控除の行の合計と違う時の理由", "部材ID"]


def _clean(value: Any) -> Any:
    """Excel に書ける値（図面の文字には制御文字が混じることがある）"""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    return ILLEGAL_CHARACTERS_RE.sub("", value) if isinstance(value, str) else value


def _append(sheet, values: list[Any]) -> None:
    sheet.append([_clean(value) for value in values])
    for column, value in enumerate(values, 1):
        if isinstance(value, str) and value.startswith("="):     # 図面の文字を式として動かさない
            sheet.cell(row=sheet.max_row, column=column).data_type = "s"


def _finish(sheet, widths: list[int], header_row: int, filtered: bool) -> None:
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    for cell in sheet[header_row]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.freeze_panes = f"A{header_row + 1}"
    sheet.print_title_rows = f"{header_row}:{header_row}"
    if filtered and sheet.max_row > header_row:
        sheet.auto_filter.ref = f"A{header_row}:{get_column_letter(len(widths))}{sheet.max_row}"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0


def _area_cell(row: Mapping[str, Any]) -> Any:
    return "未計算" if row["area_m2"] is None else row["area_m2"]


def _metres(value: Any) -> Any:
    """0.1mm まで（足し引きの端数 -0.08000000000000002 を表に出さない）"""
    return None if value is None else round(value, 4)


def list_rows(rows: list[Mapping[str, Any]], groups: tuple[str, ...] | None = None) -> list[list[Any]]:
    """「根拠の一覧」の行（部材 × 値）。groups を渡すと、その組の値だけ（組の順）。面積は部材の最初の行だけ"""
    out, seen = [], set()
    for wanted in [None] if groups is None else groups:
        for row in rows:
            for field, item in row["sources"].items():
                if wanted is not None and item["group"] != wanted:
                    continue
                out.append([row["floor_name"], row["type"], row["name"], None if row["id"] in seen else _area_cell(row),
                            GROUP_LABELS[row["group"]], FIELD_LABELS[field], _metres(item["value_m"]), GROUP_LABELS[item["group"]],
                            item["kind_label"], item.get("drawing_name"), item.get("page"), place(item.get("bbox")),
                            item.get("text"), item.get("rule"), person(item), moment(item.get("at")), item.get("note"),
                            person(row.get("confirmed")), moment((row.get("confirmed") or {}).get("at")), row["id"]])
                seen.add(row["id"])
    return out


def append_evidence_sheets(workbook, data: Mapping[str, Any]) -> None:
    """根拠の別紙。値の根拠が無ければ足さない（読めなかった時は、その事実だけの別紙を足す）"""
    evidence = data.get("evidence")
    if not evidence:
        return
    sheet = workbook.create_sheet("根拠の弱い数量")
    if evidence.get("error"):
        _append(sheet, [f"値の根拠を読み出せませんでした（{evidence['error']}）。ほかの別紙と数量はこの帳票のとおりです。"])
        return
    rows, found = evidence["rows"], evidence["summary"]
    _append(sheet, ["根拠の組", "部材の数", "面積（㎡）", "面積の割合（%）"])
    for group in found["groups"]:
        _append(sheet, [group["label"], group["members"], group["area_m2"], group["percent"]])
    _append(sheet, ["合計", found["members"], found["area_m2"], None])
    if found["without_quantity"]:
        _append(sheet, ["うち数量の無い（未計算の）部材", found["without_quantity"], "未計算", None])
    _append(sheet, [NOTE])
    _append(sheet, [])
    _append(sheet, WEAK_HEADER)
    header_row = sheet.max_row
    by_id = {row["id"]: row for row in rows}
    for weak in found["weak"]["rows"]:
        confirmed = by_id[weak["id"]].get("confirmed")
        _append(sheet, [weak["floor_name"], weak["type"], weak["name"], _area_cell(weak),
                        "／".join(f"{field['label']}: {field['kind_label']}" for field in weak["fields"]),
                        person(confirmed), moment((confirmed or {}).get("at")), weak["id"]])
    _finish(sheet, [28, 12, 16, 16, 70, 18, 20, 38], header_row, filtered=True)
    from openpyxl.styles import Alignment
    for cells in sheet.iter_rows(min_row=header_row + 1):      # 弱い値の言葉は長い。途中で切らずに折り返す
        for cell in cells:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    for title, groups in (("人の答えと既定の値", ("answer", "default")), ("根拠の一覧", None)):
        sheet = workbook.create_sheet(title)
        _append(sheet, LIST_HEADER)
        for values in list_rows(rows, groups):
            _append(sheet, values)
        _finish(sheet, LIST_WIDTH, 1, filtered=True)

    if "contacts" in evidence:
        sheet = workbook.create_sheet("控除の相手")
        _append(sheet, CONTACT_HEADER)
        for item in evidence["contacts"]:
            _append(sheet, [item["floor_name"], item["type"], item["name"], item["adoption"], item["face_label"],
                            item["other_name"], item["other_type"], item["contact_area"], item["judgement"],
                            item["deduction_total"], item["note"], item["member_id"]])
        _finish(sheet, [10, 8, 14, 24, 8, 14, 10, 12, 60, 16, 50, 38], 1, filtered=True)

