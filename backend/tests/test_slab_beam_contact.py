"""案件の設定「土間が接する基礎梁の側面」（slab_beam_contact・2026-11-24 翔さん決定 04:1x・問 C-008）

既定は基準どおり「引く」（基礎梁がさきの部分・土間があとの部分。基礎梁の側面のうち土間が接する所は接続部）。
土間を基礎梁の後に打つ（後打ち）現場は「引かない」を選び、基礎梁の側面に型枠を残す。
土間とみなすのは、種類 DOM・底面を「計上しない」にした床板・取込が地盤の上と読んだ床板（底面の扱いが未設定）。
底盤（'base'）と普通の床板には効かない。

独立の期待値（製品のコードを使わない手計算）:
  基礎梁 FG1 幅 0.4（Y −0.2〜0.2）・せい 0.8（上端 0）・長さ 6.0（X 0〜6）。
  側面 6.0×0.8×2 = 9.60、端 0.4×0.8×2 = 0.64、底面は基準 (1)3)② で拾わない → 10.24㎡。
  土間 6.0×3.0・厚さ 0.2（上端 −0.05・Y 0.2〜3.2）が北の側面に接する: 6.0×0.2 = 1.20㎡。
  引く → 10.24 − 1.20 = 9.04㎡。引かない → 10.24㎡。
"""
from uuid import uuid4

import pytest

from src.db.models import Floor, Member, Project
from src.services.calculation_constants import (
    QUANTITY_OPTION_DEFAULTS,
    SLAB_BEAM_CONTACT_DEDUCT,
    SLAB_BEAM_CONTACT_KEEP,
    CalculationMode,
    resolve_calculation_options,
    resolve_slab_beam_contact,
)
from src.services.spatial_calculation_service_v2 import SLAB_AFTER_BEAM_RULE
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

KEEP = {"slab_beam_contact": SLAB_BEAM_CONTACT_KEEP}
BEAM_FULL = 10.24
BEAM_DEDUCTED = 9.04


@pytest.mark.parametrize("raw,expected", [
    (None, SLAB_BEAM_CONTACT_DEDUCT), ({}, SLAB_BEAM_CONTACT_DEDUCT),
    ({"slab_beam_contact": "keep"}, SLAB_BEAM_CONTACT_KEEP),
    ({"slab_beam_contact": "bogus"}, SLAB_BEAM_CONTACT_DEDUCT), ({"slab_beam_contact": True}, SLAB_BEAM_CONTACT_DEDUCT),
])
def test_resolve_defaults_to_deduct(raw, expected):
    assert resolve_slab_beam_contact(raw) == expected


def test_default_is_the_standard_and_listed_with_the_other_options():
    assert QUANTITY_OPTION_DEFAULTS["slab_beam_contact"] == SLAB_BEAM_CONTACT_DEDUCT
    assert resolve_calculation_options(KEEP)["slab_beam_contact"] == SLAB_BEAM_CONTACT_KEEP


async def _scene(db, organization, user, settings, slab_type, policy, properties):
    project = Project(id=uuid4(), name="土間と基礎梁", organization_id=organization.id,
                      created_by=user.id, settings=settings)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    beam = Member(id=uuid4(), floor_id=floor.id, name="FG1", type="FGB", width=6.0, depth=0.4, height=0.8,
                  pos_x=3.0, pos_y=0.0, pos_z=-0.4, is_confirmed=True)
    slab = Member(id=uuid4(), floor_id=floor.id, name="土間", type=slab_type, width=6.0, depth=3.0, height=0.2,
                  pos_x=3.0, pos_y=1.7, pos_z=-0.15, is_confirmed=True, bottom_face_policy=policy,
                  properties=properties)
    db.add_all([project, floor, beam, slab])
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    areas, breakdown = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)
    return beam, slab, areas, breakdown


@pytest.mark.parametrize("settings,slab_type,policy,properties,beam_area,kept", [
    # 既定（基準どおり・引く）: 底面を計上しない土間でも引く
    ({}, "SLB", "exclude", {"on_ground": True}, BEAM_DEDUCTED, False),
    # 引かない（後打ち）: 底面を計上しない床板・取込が地盤の上と読んだ床板・種類 DOM
    (KEEP, "SLB", "exclude", {"on_ground": True}, BEAM_FULL, True),
    (KEEP, "SLB", None, {"on_ground": True}, BEAM_FULL, True),
    (KEEP, "DOM", None, None, BEAM_FULL, True),
    # 引かないを選んでも、底盤（基礎）と普通の床板は今までどおり引く
    (KEEP, "SLB", "base", {"on_ground": True}, BEAM_DEDUCTED, False),
    (KEEP, "SLB", None, None, BEAM_DEDUCTED, False),
    (KEEP, "SLB", "include", {"on_ground": True}, BEAM_DEDUCTED, False),
], ids=["default", "keep-exclude", "keep-on-ground", "keep-dom", "keep-base", "keep-plain-slab", "keep-include"])
async def test_foundation_beam_side_under_slab_on_ground(
    async_db_session, test_organization, test_user, settings, slab_type, policy, properties, beam_area, kept,
):
    beam, slab, areas, breakdown = await _scene(async_db_session, test_organization, test_user,
                                                settings, slab_type, policy, properties)
    assert areas[beam.id] == pytest.approx(beam_area)
    contacts = [c for c in breakdown[str(beam.id)]["contacts"] if c["other_id"] == str(slab.id)]
    assert contacts and sum(c["contact_area"] for c in contacts) == pytest.approx(1.20)
    if kept:
        assert all(c["deduction_rule"] == SLAB_AFTER_BEAM_RULE and not c["deducted"] for c in contacts)
    else:
        assert all(c["deducted"] for c in contacts)
        assert all(c["deduction_rule"] != SLAB_AFTER_BEAM_RULE for c in contacts)


async def test_slab_itself_does_not_change(async_db_session, test_organization, test_user):
    """土間の側の数量は設定で変わらない（効くのは基礎梁の面だけ）"""
    _b1, slab1, areas1, _ = await _scene(async_db_session, test_organization, test_user,
                                         {}, "SLB", "exclude", {"on_ground": True})
    _b2, slab2, areas2, _ = await _scene(async_db_session, test_organization, test_user,
                                         KEEP, "SLB", "exclude", {"on_ground": True})
    assert areas1[slab1.id] == pytest.approx(areas2[slab2.id])


async def test_question_list_asks_when_the_project_has_both(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    """問いの一覧に「土間は基礎梁の後に打ちますか」が出て、選ぶと済みになる。設定を保存すると要再計算になる"""
    db = async_db_session
    project = Project(id=uuid4(), name="土間の問い", organization_id=test_organization.id,
                      created_by=test_user.id, settings={})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor,
                Member(id=uuid4(), floor_id=floor.id, name="FG1", type="FGB", width=6.0, depth=0.4, height=0.8,
                       pos_x=3.0, pos_y=0.0, pos_z=-0.4),
                Member(id=uuid4(), floor_id=floor.id, name="土間", type="SLB", width=6.0, depth=3.0, height=0.2,
                       pos_x=3.0, pos_y=1.7, pos_z=-0.15, bottom_face_policy="exclude",
                       properties={"on_ground": True})])
    await db.commit()

    async def row():
        response = await client.get(f"/api/projects/{project.id}/questions", cookies=auth_cookies)
        assert response.status_code == 200, response.text
        return {r["id"]: r for r in response.json()["questions"]}.get("settings:slab_beam_contact")

    first = await row()
    assert first is not None and first["state"] == "default" and "土間 1 枚・基礎梁 1 本" in first["detail"]
    saved = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                             json={"settings": {"slab_beam_contact": "keep"}})
    assert saved.status_code == 200, saved.text
    assert (await row())["state"] == "done"
    await db.refresh(project)
    assert project.settings["slab_beam_contact"] == "keep" and project.calculation_stale_at is not None
    bad = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                           json={"settings": {"slab_beam_contact": "later"}})
    assert bad.status_code == 422


async def test_question_list_is_quiet_without_slabs_on_ground(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    db = async_db_session
    project = Project(id=uuid4(), name="土間なし", organization_id=test_organization.id,
                      created_by=test_user.id, settings={})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor,
                Member(id=uuid4(), floor_id=floor.id, name="FG1", type="FGB", width=6.0, depth=0.4, height=0.8,
                       pos_x=3.0, pos_y=0.0, pos_z=-0.4),
                Member(id=uuid4(), floor_id=floor.id, name="S1", type="SLB", width=6.0, depth=3.0, height=0.2,
                       pos_x=3.0, pos_y=1.7, pos_z=-0.15)])
    await db.commit()
    response = await client.get(f"/api/projects/{project.id}/questions", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    assert "settings:slab_beam_contact" not in {r["id"] for r in response.json()["questions"]}
