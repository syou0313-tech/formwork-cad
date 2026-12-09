"""帳票と根拠に印字する積算の扱い（2026-11-11）。

案件の積算の設定 4 つ（構造の種類・同じ種類の部材が交わる所・基礎梁と柱の取り合い・別の階の部材との重なり）を、
既定（基準どおり）か案件で選んだ値かと一緒に 1 行ずつ、小口の扱いの行とあわせて全帳票に印字する
（calculation_constants.calculation_rule_notes。汎用 CSV/Excel/PDF/DXF・国交省様式・根拠書の表紙・社内内訳書）。
"""
import csv
import io
from uuid import uuid4

import ezdxf
import pytest
from openpyxl import load_workbook

from src.db.models import Floor, Member, Project
from src.services.audit_report_service import AuditReportService
from src.services.calculation_constants import EDGE_FACE_RULE_NOTE, calculation_rule_notes
from src.services.calculation_staleness import STALE_RULE_NOTE
from src.services.estimation_service import EstimationService
from src.services.export_service import ExportService
from src.services.internal_breakdown_export_service import SUMMARY_ROW
from src.services.quantity_read_service import QuantityReadService

NON_DEFAULT = {"structure_type": "wall", "same_type_order": "ns_first",
               "foundation_beam_column": "beam_through", "cross_floor_contacts": False,
               "lowest_column_bottom": "floor", "slab_beam_contact": "keep"}


async def _project(db, organization, user, settings=None, name="積算の扱い"):
    project = Project(id=uuid4(), name=name, organization_id=organization.id,
                      created_by=user.id, settings=settings)
    db.add(project)
    await db.commit()
    return project


def test_rule_notes_state_each_option_and_whether_it_is_the_default():
    assert calculation_rule_notes(None) == [
        "構造の種類: ラーメン構造（既定・基準どおり）",
        "同じ種類の部材が交わる所: 東西方向の部材を先に計る（既定・基準どおり）",
        "基礎梁と柱の取り合い: 柱を通す（基礎梁は柱の面から面まで）（既定・基準どおり）",
        "別の階に登録した部材との重なり・接続: 判定する（既定・基準どおり）",
        "最下階の柱と基礎柱: 最下階の柱は基礎梁上面から・基礎柱も数える（既定・基準どおり）",
        "土間が接する基礎梁の側面: 引く（土間は基礎梁と同時か先に打つ・接続部）（既定・基準どおり）",
        EDGE_FACE_RULE_NOTE,
    ]
    notes = calculation_rule_notes(NON_DEFAULT)
    assert notes[0] == "構造の種類: 壁式構造（案件の設定。既定はラーメン構造）"
    assert notes[1] == "同じ種類の部材が交わる所: 南北方向の部材を先に計る（案件の設定。既定は東西方向の部材を先に計る）"
    assert notes[2] == ("基礎梁と柱の取り合い: 基礎梁を通す（柱を基礎梁で切る）"
                        "（案件の設定。既定は柱を通す（基礎梁は柱の面から面まで））")
    assert notes[3] == "別の階に登録した部材との重なり・接続: 判定しない（階ごとに独立）（案件の設定。既定は判定する）"
    assert notes[4] == ("最下階の柱と基礎柱: 柱は階の床から（基礎梁上面から延ばさない）"
                        "（案件の設定。既定は最下階の柱は基礎梁上面から・基礎柱も数える）")
    assert notes[5] == ("土間が接する基礎梁の側面: 引かない（土間は基礎梁の後に打つ・後打ち）"
                        "（案件の設定。既定は引く（土間は基礎梁と同時か先に打つ・接続部））")
    assert notes[6] == EDGE_FACE_RULE_NOTE


def test_generic_export_without_notes_prints_the_defaults():
    """直接の呼び出し（案件の設定を渡さない）は既定の扱いを印字する（設定の無い案件と同じ）"""
    data = {"details": [], "total_formwork_area": 0, "total_concrete_volume": 0,
            "completion": {"status": "complete"}}
    text_out = ExportService.export_csv(data).getvalue()
    assert "構造の種類: ラーメン構造（既定・基準どおり）" in text_out and EDGE_FACE_RULE_NOTE in text_out


@pytest.fixture
async def wall_project(async_db_session, test_organization, test_user):
    """壁式構造・別の階を判定しない案件。柱 1 本を積算して保存値を作る（帳票は保存値を読む）"""
    db = async_db_session
    project = await _project(db, test_organization, test_user,
                             {"structure_type": "wall", "cross_floor_contacts": False}, name="帳票の扱い")
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add(floor)
    db.add(Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1", width=0.8, height=3.0, depth=0.8,
                  pos_x=5.0, pos_y=5.0, pos_z=1.5, formwork_type="NORMAL", location_type="ABOVE_GROUND"))
    await db.commit()
    await EstimationService.calculate_project(db, project.id)
    await db.refresh(project)
    return project


WALL_NOTE = "構造の種類: 壁式構造（案件の設定。既定はラーメン構造）"
FLOOR_NOTE = "別の階に登録した部材との重なり・接続: 判定しない（階ごとに独立）（案件の設定。既定は判定する）"


async def test_every_report_prints_the_project_treatment(client, async_db_session, auth_cookies, wall_project, tmp_path):
    db = async_db_session
    project_id = wall_project.id
    expected = calculation_rule_notes(wall_project.settings)
    # 保存数量の読み出し（国交省様式・根拠書・内訳書の出所）
    stored = await QuantityReadService.read_project_quantities(db, project_id)
    assert stored["calculation_rule_notes"] == expected
    # 根拠書の表紙
    assert (await AuditReportService.build_report_data(db, project_id, "帳票"))["calculation_rule_notes"] == expected
    # 汎用 CSV（全行の「積算の扱い」）
    response = await client.get(f"/api/projects/{project_id}/export/csv", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert rows and all(WALL_NOTE in row["積算の扱い"] and FLOOR_NOTE in row["積算の扱い"]
                        and EDGE_FACE_RULE_NOTE in row["積算の扱い"] for row in rows)
    # 汎用 Excel（Summary に 1 行ずつ）
    response = await client.get(f"/api/projects/{project_id}/export/excel", cookies=auth_cookies)
    assert response.status_code == 200
    summary = load_workbook(io.BytesIO(response.content))["Summary"]
    printed = [row[1] for row in summary.iter_rows(values_only=True) if row[0] == "積算の扱い"]
    assert printed == expected
    # 汎用 DXF（文字。R12 は日本語を逃がして書くので ezdxf で読み戻す）と PDF
    response = await client.get(f"/api/projects/{project_id}/export/dxf", cookies=auth_cookies)
    assert response.status_code == 200
    drawing = tmp_path / "数量.dxf"
    drawing.write_bytes(response.content)
    texts = [entity.dxf.text for entity in ezdxf.readfile(drawing).modelspace().query("TEXT")]
    assert WALL_NOTE in texts and FLOOR_NOTE[:70] in texts
    response = await client.get(f"/api/projects/{project_id}/export/pdf", cookies=auth_cookies)
    assert response.status_code == 200 and response.content.startswith(b"%PDF")
    # 国交省様式（基準の行のセル）
    response = await client.get(f"/api/projects/{project_id}/export/mlit/summary", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    cell = str(load_workbook(io.BytesIO(response.content)).active["A4"].value)
    assert all(note in cell for note in expected)
    # 社内内訳書（冒頭のサマリ）
    response = await client.get(f"/api/projects/{project_id}/export/internal-breakdown", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    sheet = load_workbook(io.BytesIO(response.content))["内訳書"]
    summary_cell = str(sheet.cell(row=SUMMARY_ROW, column=1).value)
    assert all(note in summary_cell for note in expected)
    # 根拠書 PDF
    response = await client.get(f"/api/projects/{project_id}/export/audit-report", cookies=auth_cookies)
    assert response.status_code == 200 and response.content.startswith(b"%PDF")


async def test_reports_say_when_the_treatment_is_newer_than_the_quantities(
    client, async_db_session, auth_cookies, wall_project,
):
    """設定を変えて再計算していない帳票は、扱いの行（今の設定）と数量（前回の積算）が食い違い得ることを 1 行で示す"""
    db = async_db_session
    project_id = wall_project.id
    assert STALE_RULE_NOTE not in (await QuantityReadService.read_project_quantities(db, project_id))[
        "calculation_rule_notes"]
    response = await client.put(f"/api/projects/{project_id}", cookies=auth_cookies,
                                json={"settings": {"structure_type": None}})  # 壁式構造 → 既定（ラーメン構造）
    assert response.status_code == 200, response.text
    await db.refresh(wall_project)
    assert wall_project.calculation_stale_at is not None
    expected = [*calculation_rule_notes(wall_project.settings), STALE_RULE_NOTE]
    assert expected[0] == "構造の種類: ラーメン構造（既定・基準どおり）"
    assert (await QuantityReadService.read_project_quantities(db, project_id))["calculation_rule_notes"] == expected
    response = await client.get(f"/api/projects/{project_id}/export/csv", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert rows and all(STALE_RULE_NOTE in row["積算の扱い"] for row in rows)
