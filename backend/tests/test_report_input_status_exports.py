"""保存→帳票の実経路で、対象外を確定ゼロにせず小計・件数・理由を残す。"""
from datetime import datetime
from io import BytesIO
import re
import subprocess
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from src.db.models import CalculationReason, Floor, Member, Project
from src.services.quantity_read_service import QuantityReadService


@pytest.fixture
async def report_inputs(async_db_session, test_organization, test_user):
    project = Project(id=uuid4(), name="Synthetic report input status",
                      organization_id=test_organization.id, created_by=test_user.id,
                      calculation_stale_at=datetime.utcnow(), calculation_stale_reason="寸法編集")
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    valid = Member(id=uuid4(), floor_id=floor.id, name="VALID", type="COL", width=1, depth=1,
                   height=3, pos_x=0, pos_y=0, pos_z=1.5,
                   formwork_area=12, formwork_area_sfcgal=12, concrete_volume=3)
    incomplete = Member(id=uuid4(), floor_id=floor.id, name="MISSING", type="FGB", width=2,
                        depth=1, height=0, pos_x=10, pos_y=0, pos_z=0,
                        formwork_area=50, formwork_area_sfcgal=999, concrete_volume=99)
    candidate = Member(id=uuid4(), floor_id=floor.id, name="CANDIDATE", type="COL", width=1,
                       depth=1, height=1, pos_x=20, pos_y=0, pos_z=.5,
                       formwork_area=4, formwork_area_sfcgal=4, concrete_volume=1,
                       is_confirmed=True, confidence_score=.99,
                       ai_extracted={"plan_read": {"name": "CANDIDATE", "type": "COL"}})
    async_db_session.add_all([project, floor, valid, incomplete, candidate])
    await async_db_session.commit()
    return project, incomplete


async def _state(db, pid):
    return (await db.execute(text("""
        SELECT m.id, m.xmin::text, m.formwork_area, m.formwork_area_sfcgal,
               m.concrete_volume FROM members m JOIN floors f ON f.id=m.floor_id
        WHERE f.project_id=:pid ORDER BY m.id
    """), {"pid": pid})).all()


def _workbook_text(book):
    return "\n".join(str(value) for sheet in book for row in sheet.values for value in row if value is not None)


def _old_b_marker_absent(content):
    """旧い B の目印（formwork_area_sfcgal=999）が帳票に出ていないこと。

    帳票には、毎回変わる 16 進の文字列も載る。そこにたまたま 999 が含まれると、数量とは無関係に失敗していた。
      - 部材の ID（UUID）: 2026-11-10 の全体試験で 1 回発生
      - 汎用の Excel の明細の「入力の指紋」（部材ごとの 64 桁）: 2026-11-11 の全体試験で 1 回発生。
        3 部材ぶんで、1 回の出力あたり数 % の確率で起きる
    ID・16 進の長い並び・時刻を除き、999 という数そのもの（前後が英数字でない）だけを探す。
    0.6999 や 1999 のような別の数の一部は目印ではない。
    """
    cleaned = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "", content)
    cleaned = re.sub(r"(?<![0-9A-Za-z])[0-9a-f]{16,}(?![0-9A-Za-z])", "", cleaned)
    cleaned = re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?", "", cleaned)
    return re.search(r"(?<![0-9A-Za-z.])999(?:\.0+)?(?![0-9A-Za-z]|\.\d)", cleaned) is None


def test_old_b_marker_check_ignores_changing_values_but_finds_the_number():
    """目印の判定そのものの確認（毎回変わる値で落ちず、999 という数は見つける）"""
    fingerprint = "3373428d4fe791b7091884115039f1e14afa8ed1da63a79990c1b2a3d4e5f6a7"
    assert _old_b_marker_absent(f"{{'input_fingerprint': '{fingerprint}'}}")
    assert _old_b_marker_absent("id 7b9b2999-b234-4dd1-814f-5a05b271ded1 run 2026-11-11T00:33:29.685999+00:00")
    assert _old_b_marker_absent("2026-11-11 00:33:29.999123 0.6999 1999 9990 a999b")
    assert not _old_b_marker_absent("formwork_area_sfcgal\n999")
    assert not _old_b_marker_absent("999.0")
    assert not _old_b_marker_absent("面積 999 m2")
    assert not _old_b_marker_absent(f"{fingerprint}\n999\n{fingerprint}")


async def _download(client, project, cookies, suffix):
    response = await client.get(f"/api/projects/{project.id}/export/{suffix}", cookies=cookies)
    assert response.status_code == 200, response.text
    return response


@pytest.mark.parametrize("after_failure", [False, True])
@pytest.mark.parametrize("locked", [False, True])
async def test_report_read_excludes_missing_or_latest_error_and_preserves_db(
    async_db_session, report_inputs, after_failure, locked,
):
    db = async_db_session
    project, incomplete = report_inputs
    # 寸法不足は手動ロックでも除外する。保存された手動数量そのものは保全する。
    incomplete.is_locked = locked and not after_failure
    await db.commit()
    if after_failure:
        # 寸法は有効でも最新の計算失敗が旧Bを採用可能にしてはならない。
        incomplete.height = 1
        incomplete.formwork_area = 0
        project.calculation_stale_at = None
        project.calculation_stale_reason = None
        db.add(CalculationReason(id=uuid4(), project_id=project.id, member_id=incomplete.id,
                                 calculation_type="error", rule_applied="calculation_error", input_values={}, output_value=0,
                                 reasoning="断面の計算が失敗しました"))
        await db.commit()
    before = await _state(db, project.id)
    report = await QuantityReadService.read_project_quantities(db, project.id)
    assert report["summary"]["total_formwork"] == 16
    assert report["summary"]["total_concrete"] == 4
    member_completion = {key: value for key, value in report["completion"].items()
                         if key != "drawing_coverage"}
    assert member_completion == dict(status="partial", calculated_count=2,
                                     excluded_count=1, unconfirmed_count=1, provisional_count=0)
    assert report["completion"]["drawing_coverage"]["status"] == "partial"
    assert any("出典" in issue for issue in report["completion"]["drawing_coverage"]["issues"])
    excluded = next(row for row in report["results"] if row["member_name"] == "MISSING")
    assert excluded["has_error"] and excluded["area_source"] == "excluded"
    assert excluded["calculation_errors"]
    assert (report["stale_warning"] is None) == after_failure
    assert await _state(db, project.id) == before
    # 不足FGBの2mを止水板等の自動延長母数へ入れない。
    assert "FGB" not in report["summary"]["by_type"]


@pytest.mark.parametrize("kind", ["summary", "detail", "floor"])
async def test_mlit_preview_labels_partial_and_excludes_old_b(
    client, async_db_session, report_inputs, auth_cookies, kind,
):
    project, _ = report_inputs
    before = await _state(async_db_session, project.id)
    response = await _download(client, project, auth_cookies, f"mlit/{kind}")
    book = load_workbook(BytesIO(response.content), data_only=True)
    content = _workbook_text(book)
    for expected in ("未確定", "計算済み小計", "未計算 1件", "未確認 1件", "再計算待ち", "MISSING", "高さ"):
        assert expected in content, content
    assert _old_b_marker_absent(content) and "計算対象外" in book.sheetnames
    sheet = book.worksheets[0]
    if kind == "summary":
        assert next(row[2] for row in sheet.values if row[0] == "計算済み小計") == 16
    elif kind == "floor":
        assert sheet["D4"].value == 16 and sheet["E4"].value == 4
    else:
        rows = {row[0]: row for row in sheet.iter_rows(min_row=5, values_only=True)}
        assert rows["MISSING"][6:8] == ("計算対象外", "未計算")
        assert rows["VALID"][6] + rows["CANDIDATE"][6] == 16
    assert await _state(async_db_session, project.id) == before


@pytest.mark.parametrize("kind", ["excel", "pdf", "internal-breakdown"])
async def test_generic_and_internal_bodies_show_partial_counts(
    client, async_db_session, report_inputs, auth_cookies, kind,
):
    project, _ = report_inputs
    before = await _state(async_db_session, project.id)
    response = await _download(client, project, auth_cookies, kind)
    if kind == "pdf":
        content = subprocess.run(["pdftotext", "-layout", "-", "-"], input=response.content,
                                 capture_output=True, check=True, timeout=20).stdout.decode()
    else:
        content = _workbook_text(load_workbook(BytesIO(response.content), data_only=True))
    for expected in ("未確定", "計算済み小計", "未計算 1件", "未確認 1件", "再計算待ち", "MISSING", "高さ"):
        assert expected in content, content
    assert _old_b_marker_absent(content)
    assert await _state(async_db_session, project.id) == before


async def test_latest_error_is_visible_in_body_even_without_stale(
    client, async_db_session, report_inputs, auth_cookies,
):
    project, incomplete = report_inputs
    incomplete.height = 1
    incomplete.formwork_area = 0
    project.calculation_stale_at = None
    async_db_session.add(CalculationReason(id=uuid4(), project_id=project.id, member_id=incomplete.id,
        calculation_type="error", rule_applied="calculation_error", input_values={}, output_value=0, reasoning="断面計算失敗"))
    await async_db_session.commit()
    for kind in ("mlit/detail", "internal-breakdown", "excel"):
        response = await _download(client, project, auth_cookies, kind)
        content = _workbook_text(load_workbook(BytesIO(response.content), data_only=True))
        assert "未計算 1件" in content and "断面計算失敗" in content
        assert "再計算待ち" not in content and _old_b_marker_absent(content)


@pytest.mark.parametrize("kind", ["mlit/summary", "mlit/detail", "mlit/floor", "internal-breakdown", "excel"])
async def test_calculated_partition_scope_is_printed_in_actual_workbook(
    client, async_db_session, report_inputs, auth_cookies, kind,
):
    project, _ = report_inputs
    await async_db_session.execute(text("UPDATE members SET properties=jsonb_build_object('quantity_validation','volume_only') WHERE floor_id IN (SELECT id FROM floors WHERE project_id=:pid) AND name='VALID'"), {"pid":project.id})
    await async_db_session.commit()
    response = await _download(client, project, auth_cookies, kind)
    book = load_workbook(BytesIO(response.content), data_only=True)
    content = _workbook_text(book)
    assert "人工分割" in content and "型枠" in content
    if kind != "excel":
        assert "数量の検証範囲" in book.sheetnames
        assert any(row[0] == "VALID" for row in book["数量の検証範囲"].values)


@pytest.mark.parametrize("kind", ["pdf", "audit-report"])
async def test_calculated_partition_scope_is_printed_in_actual_pdf(
    client, async_db_session, report_inputs, auth_cookies, kind,
):
    project, _ = report_inputs
    await async_db_session.execute(text("UPDATE members SET properties=jsonb_build_object('quantity_validation','volume_only') WHERE floor_id IN (SELECT id FROM floors WHERE project_id=:pid) AND name='VALID'"), {"pid":project.id})
    await async_db_session.commit()
    response = await _download(client, project, auth_cookies, kind)
    content = subprocess.run(["pdftotext", "-layout", "-", "-"], input=response.content,
                             capture_output=True, check=True, timeout=20).stdout.decode()
    assert "人工分割" in content and "別途検算" in content
    assert "別紙参照" not in content


@pytest.mark.parametrize("kind", ["internal-breakdown", "mlit/summary", "mlit/detail", "mlit/floor", "audit-report"])
async def test_unsaved_volume_blocks_actual_exports_without_writing(
    client, async_db_session, report_inputs, auth_cookies, kind,
):
    project, _ = report_inputs
    await async_db_session.execute(text("""
        UPDATE members SET concrete_volume=NULL
        WHERE floor_id IN (SELECT id FROM floors WHERE project_id=:pid) AND name='VALID'
    """), {"pid": project.id})
    await async_db_session.commit()
    before = await _state(async_db_session, project.id)
    response = await client.get(f"/api/projects/{project.id}/export/{kind}", cookies=auth_cookies)
    assert response.status_code == 409, response.text
    assert "PROJECT_NOT_CALCULATED" in response.text
    assert await _state(async_db_session, project.id) == before


@pytest.mark.parametrize("kind", ["excel", "pdf"])
async def test_unsaved_volume_generic_preview_is_partial_and_never_prints_zero(
    client, async_db_session, report_inputs, auth_cookies, kind,
):
    project, _ = report_inputs
    await async_db_session.execute(text("""
        UPDATE members SET concrete_volume=NULL
        WHERE floor_id IN (SELECT id FROM floors WHERE project_id=:pid) AND name='VALID'
    """), {"pid": project.id})
    await async_db_session.commit()
    before = await _state(async_db_session, project.id)
    response = await _download(client, project, auth_cookies, kind)
    if kind == "pdf":
        content = subprocess.run(["pdftotext", "-layout", "-", "-"], input=response.content,
                                 capture_output=True, check=True).stdout.decode("utf-8")
    else:
        book = load_workbook(BytesIO(response.content), data_only=True)
        content = _workbook_text(book)
        rows = list(book["Details"].values)
        headings = rows[0]
        row = next(row for row in rows[1:] if row[headings.index("name")] == "VALID")
        assert row[headings.index("formwork_area")] is None
        assert row[headings.index("concrete_volume")] is None
    for expected in ("未確定", "計算済み小計", "未計算 2件", "保存された体積がありません"):
        assert expected in content, content
    assert await _state(async_db_session, project.id) == before


@pytest.mark.parametrize("missing_volume", [False, True])
async def test_project_list_matches_safe_detail_subtotal(
    client, async_db_session, report_inputs, auth_cookies, missing_volume,
):
    from src.services.calculation_service import CalculationService
    project, _ = report_inputs
    if missing_volume:
        await async_db_session.execute(text("""
            UPDATE members SET concrete_volume=NULL
            WHERE floor_id IN (SELECT id FROM floors WHERE project_id=:pid) AND name='VALID'
        """), {"pid": project.id})
        await async_db_session.commit()
    project.calculation_stale_at = None
    project.calculation_stale_reason = None
    await async_db_session.commit()
    before = await _state(async_db_session, project.id)
    detail = await CalculationService.calculate_project_formwork(async_db_session, project.id, save_history=False)
    response = await client.get("/api/projects", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    listed = next(row for row in response.json()["projects"] if row["id"] == str(project.id))
    assert listed["calculation_status"] == "partial"
    assert listed["total_formwork_area"] == detail["total_formwork_area"]
    assert listed["total_concrete_volume"] == detail["total_concrete_volume"]
    assert listed["completion"] == detail["completion"]
    assert listed["completion"]["excluded_count"] == (2 if missing_volume else 1)
    assert await _state(async_db_session, project.id) == before
