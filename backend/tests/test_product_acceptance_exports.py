"""合成モデルの採用数量を、保存→API→生成Excel/PDF→承認後まで独立検算する。

梁: (0.3 + 2*0.6)*2 + 空いた両端 0.3*0.6*2 - 2*0.2 = 2.96㎡、床板: 2*1 = 2.00㎡。
別階の柱2本: 各4*0.125*2.5 = 1.25㎡、各0.125²*2.5 → 0.039㎥。
承認係数1.1では柱ごとに1.375→1.38㎡、柱合計2.76㎡（2.75ではない）。
製品の出力値を期待値へ転記せず、帳票バイトを実際に読み戻す。AI/実案件は使わない。
"""
from io import BytesIO
import re
import subprocess
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.services.estimation_service import EstimationService
from src.services.quantity_read_service import QuantityReadService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2


MEMBERS = {
    "QA_GIR": ("GIR", "1F", .360),
    "QA_SLAB": ("SLB", "1F", .400),
    "QA_COL_A": ("COL", "2F", .039),
    "QA_COL_B": ("COL", "2F", .039),
}
EXPECTED = {
    "draft": {"QA_GIR": 2.96, "QA_SLAB": 2.00, "QA_COL_A": 1.25, "QA_COL_B": 1.25},
    "manual_locked": {"QA_GIR": 2.96, "QA_SLAB": 2.00, "QA_COL_A": 1.24, "QA_COL_B": 1.25},
    "approved": {"QA_GIR": 3.26, "QA_SLAB": 2.20, "QA_COL_A": 1.38, "QA_COL_B": 1.38},
    "manual_approved": {"QA_GIR": 3.26, "QA_SLAB": 2.20, "QA_COL_A": 1.36, "QA_COL_B": 1.38},
}
TOTALS = {"draft": 7.46, "manual_locked": 7.45, "approved": 8.22, "manual_approved": 8.20}


@pytest.fixture
async def acceptance_project(async_db_session, test_organization, test_user):
    project = Project(id=uuid4(), name="Synthetic export acceptance",
                      organization_id=test_organization.id, created_by=test_user.id,
                      quantity_basis="design", settings={"edge_face_policy": "exclude"})
    floors = [Floor(id=uuid4(), project_id=project.id, name=name, elevation=elevation)
              for name, elevation in (("1F", 0), ("2F", 3.5))]
    async_db_session.add_all([project, *floors])
    await async_db_session.flush()
    specs = [
        ("QA_GIR", "GIR", 0, 2, .3, .6, 1, 0, .3),
        ("QA_SLAB", "SLB", 0, 2, 1, .2, 1, .65, .5),
        ("QA_COL_A", "COL", 1, .125, .125, 2.5, 0, 0, 1.25),
        ("QA_COL_B", "COL", 1, .125, .125, 2.5, 3, 0, 1.25),
    ]
    members = {}
    for name, kind, floor, width, depth, height, x, y, z in specs:
        member = Member(id=uuid4(), floor_id=floors[floor].id, name=name, type=kind,
                        width=width, depth=depth, height=height, pos_x=x, pos_y=y, pos_z=z,
                        formwork_type="NORMAL", location_type="ABOVE_GROUND")
        members[name] = member
        async_db_session.add(member)
    await async_db_session.commit()
    await SpatialCalculationServiceV2.run_optimized_pipeline(
        async_db_session, project.id, force_recalc=True)
    result = await EstimationService.calculate_project(async_db_session, project.id)
    assert {r["member_name"]: r["adopted_area"] for r in result["results"]} == EXPECTED["draft"]
    assert result["summary"]["total_formwork"] == 7.46
    assert result["summary"]["total_concrete"] == .838
    return project, members


async def _saved_state(db, project_id):
    """同値UPDATEと根拠差替えも見逃さないよう、行版と根拠ID/内容を比較する。"""
    members = (await db.execute(text("""
        SELECT m.id, m.xmin::text, m.formwork_area, m.formwork_area_sfcgal,
               m.concrete_volume, m.is_locked, m.is_locked_by_approval,
               m.pre_approval_formwork_area, m.pre_approval_formwork_area_sfcgal
        FROM members m JOIN floors f ON f.id=m.floor_id
        WHERE f.project_id=:id ORDER BY m.id
    """), {"id": project_id})).all()
    reasons = (await db.execute(text("""
        SELECT id, calculation_type, input_values, output_value, reasoning
        FROM calculation_reasons WHERE project_id=:id ORDER BY id
    """), {"id": project_id})).all()
    return [tuple(r) for r in members], [tuple(r) for r in reasons]


async def _get(client, project_id, path, cookies):
    response = await client.get(f"/api/projects/{project_id}/{path}", cookies=cookies)
    assert response.status_code == 200, response.text
    return response


def _pdf_text(response):
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    # Popplerは既存Docker/CI依存。生成関数をmockせず、最終PDFの文字列を読み戻す。
    result = subprocess.run(["pdftotext", "-layout", "-", "-"],
                            input=response.content, capture_output=True, check=True, timeout=20)
    # CIDフォントのunderscoreはPopplerでは結合下線として抽出される。
    return result.stdout.decode("utf-8").replace("\u0332", "_").replace("\u0336", "—")


def _number_after(label, content):
    match = re.search(re.escape(label) + r"\s*[:：]\s*([0-9.]+)", content)
    assert match, f"PDFに数量ラベルがありません: {label}\n{content}"
    return float(match.group(1))


async def _assert_outputs(client, db, project, state, cookies, snapshot_id=None):
    expected = EXPECTED[state]
    total = TOTALS[state]
    before = await _saved_state(db, project.id)
    report = (await _get(client, project.id, "calculation", cookies)).json()
    details = {row["name"]: row for row in report["details"]}
    assert set(details) == set(MEMBERS)
    assert report["total_formwork_area"] == total
    assert report["total_concrete_volume"] == .838
    for name, (kind, floor, volume) in MEMBERS.items():
        row = details[name]
        assert (row["type"], row["floor_name"], row["formwork_area"], row["concrete_volume"]) == (
            kind, floor, expected[name], volume)
        assert row["area_source"] == (
            "locked" if state.startswith("manual") and name == "QA_COL_A" else "geometry_b")

    stored = await QuantityReadService.read_project_quantities(db, project.id)
    assert {r["member_name"]: r["adopted_area"] for r in stored["results"]} == expected
    assert stored["summary"]["total_formwork"] == total
    assert stored["summary"]["total_concrete"] == .838

    excel = await _get(client, project.id, "export/excel", cookies)
    book = load_workbook(BytesIO(excel.content), data_only=True)
    summary_rows = list(book["Summary"].values)[1:]
    assert summary_rows[:2] == [
        ("Total Formwork Area", total, "m2"), ("Total Concrete Volume", .838, "m3")]
    assert summary_rows[2][0] == "帳票状態"
    assert summary_rows[2][1] == ("承認済み" if state.endswith("approved") else "未確定")
    assert summary_rows[3][0] == "注意"
    assert "未計算 0件／未確認 0件" in summary_rows[3][1]
    rows = list(book["Details"].values)
    xlsx_details = {row["name"]: row for row in (dict(zip(rows[0], r)) for r in rows[1:])}
    assert set(xlsx_details) == set(MEMBERS)
    for name, (_, floor, volume) in MEMBERS.items():
        assert xlsx_details[name]["formwork_area"] == expected[name]
        assert xlsx_details[name]["concrete_volume"] == volume
        assert xlsx_details[name]["floor_name"] == floor

    content = _pdf_text(await _get(client, project.id, "export/pdf", cookies))
    assert _number_after("型枠面積合計", content) == total
    assert _number_after("コンクリート体積合計", content) == .838
    found = {}
    for name, kind, floor, area, volume in re.findall(
        r"(QA_\w+)\s+(GIR|SLB|COL)\s+(1F|2F)\s+([0-9.]+)\s+([0-9.]+)", content
    ):
        found[name] = (kind, floor, float(area), float(volume))
    assert found == {name: (kind, floor, expected[name], volume)
                     for name, (kind, floor, volume) in MEMBERS.items()}, content

    audit = _pdf_text(await _get(client, project.id, "export/audit-report", cookies))
    assert _number_after("型枠面積合計（採用値）", audit) == total
    assert _number_after("明細（部材別採用値）の合計", audit) == total
    headers = re.findall(r"(QA_\w+)\s+\((?:GIR|SLB|COL)\)\s+[—−-]\s+([0-9.]+)\s+m", audit)
    assert {name: float(area) for name, area in headers} == expected, audit
    assert "数量の基準:" in audit and "設計図" in audit
    if snapshot_id:
        assert str(snapshot_id) in audit
        assert _number_after("安全率係数", audit) == 1.1
        assert "承認状態: 未承認" not in audit
    else:
        assert "未承認" in audit
    if state.startswith("manual"):
        assert "人が確定" in audit

    detail_book = load_workbook(BytesIO((await _get(
        client, project.id, "export/mlit/detail", cookies)).content), data_only=True)
    sheet = detail_book["符号別数量表"]
    assert "設計図" in sheet["A3"].value
    mlit_details = {r[0]: r for r in sheet.iter_rows(min_row=5, values_only=True)}
    assert set(mlit_details) == set(MEMBERS)
    for name, (_, floor, volume) in MEMBERS.items():
        assert mlit_details[name][2] == floor
        assert mlit_details[name][6:] == (expected[name], volume)

    floor_book = load_workbook(BytesIO((await _get(
        client, project.id, "export/mlit/floor", cookies)).content), data_only=True)
    floor_rows = {r[0]: r for r in floor_book["階別集計表"].iter_rows(min_row=4, values_only=True)}
    assert set(floor_rows) == {"1F", "2F"}
    assert floor_rows["1F"][2:] == (2, pytest.approx(expected["QA_GIR"] + expected["QA_SLAB"]), .760)
    assert floor_rows["2F"][2:] == (2, pytest.approx(expected["QA_COL_A"] + expected["QA_COL_B"]), .078)

    summary_book = load_workbook(BytesIO((await _get(
        client, project.id, "export/mlit/summary", cookies)).content), data_only=True)
    summary_rows = {r[0]: r for r in summary_book["数量集計表（総括）"].iter_rows(min_row=6, values_only=True)}
    assert summary_rows["柱"][1:4] == (2, pytest.approx(expected["QA_COL_A"] + expected["QA_COL_B"]), .078)
    assert summary_rows["大梁"][1:4] == (1, expected["QA_GIR"], .360)
    assert summary_rows["スラブ"][1:4] == (1, expected["QA_SLAB"], .400)
    assert summary_rows["合計"][1:4] == (4, total, .838)
    assert await _saved_state(db, project.id) == before, "出力だけで数量/行版/根拠が変更された"


@pytest.mark.parametrize("state", ["draft", "manual_locked", "approved", "manual_approved"])
async def test_saved_adopted_quantities_match_actual_exports(
    client, async_db_session, acceptance_project, auth_cookies, state,
):
    project, members = acceptance_project
    if state.startswith("manual"):
        # 合成の人手確定値。A=1.235 とB=1.25を区別し、Bを誤採用すると必ず落ちる。
        await async_db_session.execute(text("""
            UPDATE members SET formwork_area=1.235, is_locked=true WHERE id=:id
        """), {"id": members["QA_COL_A"].id})
        await async_db_session.commit()
        # APIとfixtureが同じsessionを共有するため、SQL更新後のORM参照も同期する。
        await async_db_session.refresh(members["QA_COL_A"])

    snapshot_id = None
    if state.endswith("approved"):
        # 合成の大梁（両端に何も無い 2m の梁）は、見張りの段 3 の「つながり」が聞く（両端が乗っていない梁）。
        # この試験は帳票の数量の照らし合わせなので、承認の前に「図面のとおり」と答えて片付ける（数量は変わらない）
        watch = (await client.get(f"/api/projects/{project.id}/watch", cookies=auth_cookies)).json()
        answers = [{"key": row["key"], "answer": next(o["value"] for o in row["options"] if o["resolves"]),
                    "reason": "合成の試験の部材（図面のとおり）", "fingerprint": row["fingerprint"]}
                   for row in watch["suspicions"] if not row["resolved"]]
        if answers:
            answered = await client.put(f"/api/projects/{project.id}/watch/answers", json={"answers": answers},
                                        cookies=auth_cookies)
            assert answered.status_code == 200 and answered.json()["totals"]["unresolved"] == 0, answered.text
        approval = await client.post(f"/api/projects/{project.id}/approve",
                                     json={"safety_factor": 1.1, "comment": "Synthetic acceptance"},
                                     cookies=auth_cookies)
        assert approval.status_code == 200, approval.text
        assert approval.json()["locked_member_count"] == 4
        snapshot_id = (await async_db_session.execute(text("""
            SELECT id FROM snapshots WHERE project_id=:id AND name LIKE '提出版%'
        """), {"id": project.id})).scalar_one()

    # 承認は生値へ係数を1回だけ適用する。読取/出力の丸めを保存時に持ち込まない。
    saved = (await async_db_session.execute(text("""
        SELECT m.name, m.formwork_area, m.formwork_area_sfcgal, m.is_locked,
               m.is_locked_by_approval, m.pre_approval_formwork_area,
               m.pre_approval_formwork_area_sfcgal
        FROM members m JOIN floors f ON f.id=m.floor_id WHERE f.project_id=:id
    """), {"id": project.id})).mappings().all()
    approved = state.endswith("approved")
    factor = 1.1 if approved else 1
    for row in saved:
        manual = state.startswith("manual") and row["name"] == "QA_COL_A"
        raw_a = 1.235 if manual else EXPECTED["draft"][row["name"]]
        raw_b = EXPECTED["draft"][row["name"]]
        assert row["formwork_area"] == pytest.approx(raw_a * factor)
        assert row["formwork_area_sfcgal"] == pytest.approx(raw_b * factor)
        assert row["is_locked"] == manual
        assert bool(row["is_locked_by_approval"]) == approved
        if approved:
            assert row["pre_approval_formwork_area"] == raw_a
            assert row["pre_approval_formwork_area_sfcgal"] == raw_b

    await _assert_outputs(client, async_db_session, project, state, auth_cookies, snapshot_id)

    if state != "draft":
        before = await _saved_state(async_db_session, project.id)
        edit = await client.put(f"/api/members/{members['QA_COL_A'].id}", cookies=auth_cookies,
                                json={"type": "COL", "name": "QA_COL_A", "width": .125,
                                      "depth": .125, "height": 5, "is_locked": True})
        assert edit.status_code == (409 if state.endswith("approved") else 403), edit.text
        if state.endswith("approved"):
            again = await client.post(f"/api/projects/{project.id}/approve",
                                      json={"safety_factor": 1.1}, cookies=auth_cookies)
            assert again.status_code == 400, again.text
        assert await _saved_state(async_db_session, project.id) == before


async def test_mlit_rounds_each_persisted_volume_before_summing(
    client, async_db_session, acceptance_project, auth_cookies,
):
    """高精度の既存保存値でも、明細0.040×2と集計0.080を一致させる。"""
    project, _ = acceptance_project
    await async_db_session.execute(text("""
        UPDATE members SET concrete_volume=0.0395
        WHERE name IN ('QA_COL_A', 'QA_COL_B')
    """))
    await async_db_session.commit()
    before = await _saved_state(async_db_session, project.id)
    report = (await _get(client, project.id, "calculation", auth_cookies)).json()
    assert report["total_concrete_volume"] == .840
    books = {}
    for kind in ("detail", "floor", "summary"):
        response = await _get(client, project.id, f"export/mlit/{kind}", auth_cookies)
        books[kind] = load_workbook(BytesIO(response.content), data_only=True)
    details = {r[0]: r for r in books["detail"]["符号別数量表"].iter_rows(min_row=5, values_only=True)}
    assert details["QA_COL_A"][7] == .040
    assert details["QA_COL_B"][7] == .040
    floors = {r[0]: r for r in books["floor"]["階別集計表"].iter_rows(min_row=4, values_only=True)}
    assert floors["2F"][4] == .080
    summary = {r[0]: r for r in books["summary"]["数量集計表（総括）"].iter_rows(min_row=6, values_only=True)}
    assert summary["柱"][3] == .080
    assert summary["合計"][3] == .840
    assert await _saved_state(async_db_session, project.id) == before


async def test_mlit_preserves_empty_floors_and_excludes_deleted_members(
    client, async_db_session, acceptance_project, auth_cookies,
):
    project, members = acceptance_project
    async_db_session.add(Floor(id=uuid4(), project_id=project.id, name="3F", elevation=7))
    async_db_session.add(Member(
        id=uuid4(), floor_id=members["QA_COL_A"].floor_id, name="QA_DELETED", type="COL",
        width=1, depth=1, height=1, pos_x=10, pos_y=10, pos_z=.5,
        is_deleted=True, formwork_area=999, formwork_area_sfcgal=999, concrete_volume=999,
    ))
    await async_db_session.commit()
    before = await _saved_state(async_db_session, project.id)
    floor_book = load_workbook(BytesIO((await _get(
        client, project.id, "export/mlit/floor", auth_cookies)).content), data_only=True)
    floors = {r[0]: r for r in floor_book["階別集計表"].iter_rows(min_row=4, values_only=True)}
    assert set(floors) == {"1F", "2F", "3F"}
    assert floors["3F"][1:] == (7, 0, 0, 0)
    assert floors["2F"][2:] == (2, 2.50, .078)
    detail_book = load_workbook(BytesIO((await _get(
        client, project.id, "export/mlit/detail", auth_cookies)).content), data_only=True)
    assert {r[0] for r in detail_book["符号別数量表"].iter_rows(min_row=5, values_only=True)} == set(MEMBERS)
    summary_book = load_workbook(BytesIO((await _get(
        client, project.id, "export/mlit/summary", auth_cookies)).content), data_only=True)
    summary = {r[0]: r for r in summary_book["数量集計表（総括）"].iter_rows(min_row=6, values_only=True)}
    assert summary["合計"][1:4] == (4, 7.46, .838)
    assert await _saved_state(async_db_session, project.id) == before
