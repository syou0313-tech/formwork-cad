"""打込金物の保存値を別取引で読み、実際の内訳書まで照合する。

合成案件だけを使う。要求ごとにセッションを閉じる real_client により、
未commitの変更を次の要求から見てしまう試験上の抜けを防ぐ。
積算は製品サービスを直接呼ぶため、Celeryの配送とブラウザー操作は対象外。
"""

from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook
import pytest
from sqlalchemy import select

from src.db.models import Floor, Member, Project
from src.services.estimation_service import EstimationService


@pytest.mark.asyncio
async def test_saved_hardware_reaches_breakdown_rows_and_excel(
    real_client,
    auth_cookies,
    async_db_session,
    read_back,
    test_organization,
    test_user,
):
    project_id = uuid4()
    floor_id = uuid4()
    project = Project(
        id=project_id,
        name="打込金物の保存と内訳書の照合",
        organization_id=test_organization.id,
        created_by=test_user.id,
        settings={"edge_face_policy": "exclude"},
    )
    floor = Floor(id=floor_id, project_id=project_id, name="1F", elevation=0.0)
    # 帳票は未計算の案件を拒否するため、既存の帳票API試験と同じ独立柱を計算する。
    member = Member(
        id=uuid4(),
        floor_id=floor_id,
        type="COL",
        name="C1",
        width=0.8,
        height=3.0,
        depth=0.8,
        pos_x=5.0,
        pos_y=5.0,
        pos_z=0.0,
        formwork_type="NORMAL",
        location_type="ABOVE_GROUND",
    )
    async_db_session.add_all([project, floor, member])
    await async_db_session.commit()

    real_client.cookies.update(auth_cookies)
    project_url = f"/api/projects/{project_id}"
    # 先にタラップを保存し、次にマンホールを保存しても先の数量を失わない。
    for manhole_quantity in (0, 2):
        hardware = [
            {"type": "タラップ", "quantity": 3, "unit": "箇所"},
            {"type": "マンホール", "quantity": manhole_quantity, "unit": "箇所"},
        ]
        saved = await real_client.put(
            project_url, json={"settings": {"embedded_hardware": hardware}},
        )
        assert saved.status_code == 200, saved.text

        # PUTの応答や同じセッションのキャッシュではなく、次のHTTP要求で読む。
        reloaded = await real_client.get(project_url)
        assert reloaded.status_code == 200, reloaded.text
        settings = reloaded.json()["settings"]
        assert settings["embedded_hardware"] == hardware
        assert settings["edge_face_policy"] == "exclude"
        assert reloaded.json()["calculation_stale_at"] is not None

    # APIが確定した値を、さらに独立したDB取引で確認してから製品の積算を実行。
    async with read_back() as db:
        persisted = await db.scalar(select(Project.settings).where(Project.id == project_id))
        assert persisted["embedded_hardware"] == hardware
        assert persisted["edge_face_policy"] == "exclude"
        calculated = await EstimationService.calculate_project(db, project_id)
        assert calculated["summary"]["embedded_hardware"] == hardware

    expected = {"タラップ": (3, "箇所"), "マンホール": (2, "箇所")}
    preview = await real_client.get(project_url + "/export/internal-breakdown/rows")
    assert preview.status_code == 200, preview.text
    sections = [section for section in preview.json()["sections"] if section["key"] == "hardware"]
    assert len(sections) == 1
    rows = sections[0]["rows"]
    assert len(rows) == len(expected)
    assert {row["name"]: (row["quantity"], row["unit"]) for row in rows} == expected

    exported = await real_client.get(project_url + "/export/internal-breakdown")
    assert exported.status_code == 200, exported.text
    assert exported.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    workbook = load_workbook(BytesIO(exported.content), data_only=True)
    try:
        sheet = workbook["内訳書"]
        actual = {}
        for name in expected:
            matches = [row for row in sheet.iter_rows(values_only=True) if row[1] == name]
            assert len(matches) == 1, f"{name} のExcel明細が欠落または重複"
            actual[name] = (matches[0][3], matches[0][4])
        assert actual == expected
    finally:
        workbook.close()

    async with read_back() as db:
        after_exports = await db.scalar(select(Project.settings).where(Project.id == project_id))
        assert after_exports["embedded_hardware"] == hardware
        assert after_exports["edge_face_policy"] == "exclude"


@pytest.mark.asyncio
async def test_stale_hardware_editor_cannot_overwrite_another_tab(real_client, auth_cookies):
    real_client.cookies.update(auth_cookies)
    created = await real_client.post("/api/projects", json={"name": f"金物の同時編集-{uuid4()}"})
    assert created.status_code == 200
    url = "/api/projects/" + created.json()["id"]
    first = [{"type": "タラップ", "quantity": 3, "unit": "箇所"}]
    second = [*first, {"type": "マンホール", "quantity": 2, "unit": "箇所"}]

    async def save(expected, items):
        return await real_client.put(url, json={
            "expected_embedded_hardware": expected,
            "settings": {"embedded_hardware": items},
        })

    assert (await save(None, first)).status_code == 200
    assert (await save(None, [])).status_code == 409
    assert (await save(first, second)).status_code == 200
    assert (await save(first, [])).status_code == 409
    assert (await real_client.get(url)).json()["settings"]["embedded_hardware"] == second
