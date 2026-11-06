"""DXF の高さの関門。期待値は docs/formwork_calculation_explanation.md の式から手計算し、製品コードから導かない。

合成 DXF（通り芯なし・互いに離して接続控除を起こさない）:
  柱   600×400 高さ 3.2   周長 2×(0.6+0.4)=2.0 × 3.2 = 6.40㎡ ／ 0.6×0.4×3.2 = 0.768m³
  大梁 6000×300 せい 0.7  (0.3+0.7×2)×6.0 = 10.20㎡ ／ 0.3×0.7×6.0 = 1.260m³
"""
import io
from uuid import uuid4

import ezdxf
import pytest
from ezdxf import units

from src.db.models import Floor, Member, Project
from sqlalchemy import select

EXPECTED = {
    "COL": {"height": 3.2, "formwork": 6.40, "volume": 0.768, "pos_z": 1.6},
    # 底 .3×6＋側 .7×6×2＋空いた両端 .3×.7×2
    "GIR": {"height": 0.7, "formwork": 10.62, "volume": 1.260, "pos_z": 0.35},
}


def _dxf() -> bytes:
    doc = ezdxf.new("R2010", units=units.MM)
    doc.layers.add("COL")
    doc.layers.add("BEAM")
    space = doc.modelspace()
    space.add_lwpolyline([(0, 0), (600, 0), (600, 400), (0, 400)], close=True, dxfattribs={"layer": "COL"})
    space.add_lwpolyline([(50000, 50000), (56000, 50000), (56000, 50300), (50000, 50300)], close=True,
                         dxfattribs={"layer": "BEAM"})
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode("utf-8")


@pytest.fixture
async def imported(client, async_db_session, test_user, test_organization, auth_cookies):
    project = Project(id=uuid4(), name="DXF高さ", description="",
                      organization_id=test_organization.id, created_by=test_user.id)
    async_db_session.add(project)
    await async_db_session.commit()
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    async_db_session.add(floor)
    await async_db_session.commit()
    client.cookies.update(auth_cookies)
    response = await client.post(
        f"/api/projects/{project.id}/floors/{floor.id}/import/dxf",
        files={"file": ("plain.dxf", _dxf(), "application/dxf")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["count"] == 2
    assert response.json()["diagnostics"]["height_missing"] == 2
    return project.id, floor.id


async def _members(client, floor):
    response = await client.get(f"/api/floors/{floor}/members")
    assert response.status_code == 200, response.text
    body = response.json()
    rows = body["members"] if isinstance(body, dict) else body
    return {m["type"]: m for m in rows}


async def _fill_heights(client, floor, members, session):
    body = {"items": [
        {"member_id": m["id"], "changes": {"height": EXPECTED[kind]["height"]}, "expected": {"height": m["height"]}}
        for kind, m in members.items()
    ]}
    response = await client.patch(f"/api/floors/{floor}/members/batch", json=body)
    assert response.status_code == 200, response.text
    # 試験は要求の間で同じセッションを共有する。稼働では要求ごとに別のセッションになる
    session.expunge_all()


async def test_just_after_import_quantity_is_not_fixed_and_approval_stops(client, imported):
    project, floor = imported
    members = await _members(client, floor)
    for member in members.values():
        assert member["input_status"]["missing_fields"] == ["height"]
        assert member["needs_review"] is True

    calculated = await client.post(f"/api/projects/{project}/estimation/calculate")
    assert calculated.status_code == 200, calculated.text
    completion = (await client.get(f"/api/projects/{project}/calculation")).json()["completion"]
    assert completion["status"] == "partial"
    assert completion["calculated_count"] == 0
    assert completion["excluded_count"] == 2

    scope = (await client.get(f"/api/projects/{project}/calculation-scope")).json()
    assert scope["summary"]["can_approve"] is False
    assert "MISSING_REQUIRED_DIMENSIONS" in {issue["code"] for issue in scope["issues"]}


async def test_entering_height_gives_the_hand_computed_quantity(client, imported, async_db_session):
    project, floor = imported
    await _fill_heights(client, floor, await _members(client, floor), async_db_session)

    members = await _members(client, floor)
    for kind, member in members.items():
        assert member["input_status"]["missing_fields"] == []
        # 底面を階基準に置く取込の規約: 中心は高さの半分
        assert member["pos_z"] == pytest.approx(EXPECTED[kind]["pos_z"])

    calculated = await client.post(f"/api/projects/{project}/estimation/calculate")
    assert calculated.status_code == 200, calculated.text
    report = (await client.get(f"/api/projects/{project}/calculation")).json()
    assert report["completion"]["excluded_count"] == 0
    rows = {row["type"]: row for row in report["details"]}
    for kind, expected in EXPECTED.items():
        assert rows[kind]["formwork_area"] == pytest.approx(expected["formwork"], abs=1e-9), kind
        assert rows[kind]["concrete_volume"] == pytest.approx(expected["volume"], abs=1e-9), kind

    refreshed = await _members(client, floor)
    assert all(m["needs_review"] is False for m in refreshed.values())


async def test_height_back_to_empty_returns_centre_and_stops_again(client, imported, async_db_session):
    _, floor = imported
    members = await _members(client, floor)
    await _fill_heights(client, floor, members, async_db_session)
    column = (await _members(client, floor))["COL"]
    response = await client.patch(f"/api/members/{column['id']}", json={
        "changes": {"height": None}, "expected": {"height": column["height"]},
    })
    assert response.status_code == 200, response.text
    assert response.json()["pos_z"] == 0.0
    assert response.json()["input_status"]["missing_fields"] == ["height"]


async def test_a_person_setting_z_stops_the_automatic_centre(client, imported, async_db_session):
    _, floor = imported
    column = (await _members(client, floor))["COL"]
    response = await client.patch(f"/api/members/{column['id']}", json={
        "changes": {"pos_z": 2.5}, "expected": {"pos_z": column["pos_z"]},
    })
    assert response.status_code == 200, response.text
    after = response.json()
    response = await client.patch(f"/api/members/{column['id']}", json={
        "changes": {"height": 3.2}, "expected": {"height": after["height"]},
    })
    assert response.status_code == 200, response.text
    assert response.json()["pos_z"] == pytest.approx(2.5)


async def test_import_does_not_touch_other_members_height(client, imported, async_db_session):
    """手入力の部材は追従しない（印のある部材だけ）"""
    _, floor = imported
    manual = await client.post(f"/api/floors/{floor}/members", json={
        "type": "COL", "name": "手入力", "width": 0.5, "depth": 0.5, "height": 3.0,
        "pos_x": 100.0, "pos_y": 100.0, "pos_z": 7.0,
    })
    assert manual.status_code == 200, manual.text
    response = await client.patch(f"/api/members/{manual.json()['id']}", json={
        "changes": {"height": 2.0}, "expected": {"height": 3.0},
    })
    assert response.status_code == 200, response.text
    saved = (await async_db_session.execute(select(Member).where(Member.id == manual.json()["id"]))).scalar_one()
    assert saved.pos_z == pytest.approx(7.0)
