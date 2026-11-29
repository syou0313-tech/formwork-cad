"""確定の判断を既定にする: 記号 FS・耐圧スラブの床板は人の答えを待たずに底盤（2026-11-30・決定 27・板 T-D0）。

判断表 ER-DRW-18（FS・耐圧版は底盤）・ER-BAS-01（底盤の底面は拾わない＝基準 第4編第2章第2節 2(1)4)②）・
ER-FBM-03（基礎梁の側面のうち底盤が接する所は面積によらず引く＝同 1 通則(2)2)）。

期待値は手計算（各試験の説明文に式を書く。製品のコードを使わない）。形は 1 階・高さ 0 から:
  基礎梁 FG1  X 0〜6・Y 0〜0.5・Z 0〜1.5（幅 0.5・せい 1.5）
  床板        X 0〜6・Y 0.5〜4.5・Z 0〜0.5（厚み 0.5）。基礎梁の +Y の側面に盤の厚みの帯 6.0×0.5 で接する
"""
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.db.models import Floor, Member, Project
from src.services import question_list
from src.services.base_slab_candidates import base_slab_candidates, base_slab_default_rows
from src.services.base_slab_defaults import (
    BASE_SLAB_DEFAULT_KEY,
    apply_base_slab_defaults,
    base_slab_marker,
    is_rule_default,
    plan_defaults,
)
from src.services.calculation_constants import CalculationMode
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


# ---------------------------------------------------------------------------------------------
# 手がかり（名前の記号）と、当てる・戻すの決め（DB を読まない）
# ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,marker", [
    ("FS65A", "FS"), ("FS45", "FS"), ("FS-1", "FS"), ("FS", "FS"), ("ＦＳ１", "FS"), ("fs2", "FS"),
    ("耐圧スラブ", "耐圧"), ("耐圧版 t=600", "耐圧"), ("基礎スラブ", "基礎スラブ"), ("底盤", "底盤"),
    # 手がかりにしない: 途中の FS・FS の次が英字・普通の床板・土間（ER-DRW-18 土間と取り違えない）・名前なし
    ("OFS1", None), ("FSL1", None), ("S15", None), ("CS20", None), ("土間 FS1", None), ("FS土間", None),
    ("", None), (None, None),
])
def test_base_slab_marker(name, marker):
    assert base_slab_marker(name) == marker


def _row(name, policy=None, properties=None, type_="SLB", locked=False):
    return {"id": name, "type": type_, "name": name, "policy": policy, "properties": properties, "locked": locked}


def test_plan_defaults_only_takes_automatic_slabs_with_a_marker():
    default = {BASE_SLAB_DEFAULT_KEY: {"value": "base"}}
    plan = plan_defaults([
        _row("FS65A"),                                   # 当てる
        _row("S15"),                                     # 手がかりなし: 今までどおり確かめへ
        _row("FS45", policy="include"),                  # 人が「計上する」: 変えない
        _row("FS46", policy="exclude"),                  # 人が「計上しない」: 変えない
        _row("FS47", locked=True),                       # 手で固定: 変えない
        _row("FS48", type_="DOM"),                       # 土間の種類: 対象外
        _row("S18", policy="base", properties=default),  # 既定のまま名前が変わった: 自動へ戻す
        _row("S30", policy="base"),                      # 人が「底盤」を選んだ: 変えない
        _row("FS49", policy="base", properties=default), # 既定のまま: そのまま
    ])
    assert plan == {"apply": [("FS65A", "FS")], "revert": ["S18"]}


def test_rule_default_needs_the_saved_source():
    assert is_rule_default("base", {BASE_SLAB_DEFAULT_KEY: {"value": "base"}})
    assert not is_rule_default("base", {})
    assert not is_rule_default("include", {BASE_SLAB_DEFAULT_KEY: {"value": "base"}})


# ---------------------------------------------------------------------------------------------
# DB: 既定を当てる → 底面を数えない・接する基礎梁の側面から盤厚の帯を引く → 人の答えで戻る
# ---------------------------------------------------------------------------------------------

async def _project(db, organization, user, settings=None):
    project = Project(id=uuid4(), name="底盤の既定", organization_id=organization.id,
                      created_by=user.id, settings=settings or {})
    floor = Floor(id=uuid4(), project_id=project.id, name="基礎", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    return project, floor


def _members(floor, slab_name, policy=None, slab_type="SLB"):
    beam = Member(id=uuid4(), floor_id=floor.id, type="FGB", name="FG1", width=6, depth=.5, height=1.5,
                  pos_x=3, pos_y=.25, pos_z=.75, is_confirmed=True)
    slab = Member(id=uuid4(), floor_id=floor.id, type=slab_type, name=slab_name, width=6, depth=4, height=.5,
                  pos_x=3, pos_y=2.5, pos_z=.25, is_confirmed=True, bottom_face_policy=policy)
    return beam, slab


async def _calculate(db, project):
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    areas, _ = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)
    return areas


async def _policy(db, member_id):
    member = (await db.execute(select(Member).where(Member.id == member_id)
                               .execution_options(populate_existing=True))).scalar_one()
    return member.bottom_face_policy, member.properties or {}


async def test_fs_slab_becomes_a_base_slab_by_default(async_db_session, test_organization, test_user):
    """FS65A（底面の扱いは自動）は既定で底盤。底盤の型枠 0（底面は拾わない・外周の厚みも拾わない）。

    基礎梁: −Y の側面 6.0×1.5 = 9.00、+Y の側面は底盤の帯を引いて 6.0×(1.5−0.5) = 6.00、
    両端の空いた面 0.5×1.5×2 = 1.50、上面・底面は拾わない → 16.50。
    """
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    beam, slab = _members(floor, "FS65A")
    db.add_all([beam, slab])
    await db.commit()

    result = await apply_base_slab_defaults(db, project.id)
    await db.commit()
    assert (result["changed"], result["defaulted"], result["reverted"]) == (True, 1, 0)
    policy, properties = await _policy(db, slab.id)
    assert policy == "base"
    source = properties[BASE_SLAB_DEFAULT_KEY]
    assert (source["state"], source["value"], source["rule"], source["marker"]) == ("derived", "base", "ER-DRW-18", "FS")
    assert source["rules"] == ["ER-DRW-18", "ER-BAS-01", "ER-FBM-03"]
    assert source["derived_from"][0]["value"] == "FS65A"

    areas = await _calculate(db, project)
    assert areas[slab.id] == pytest.approx(0.0)
    assert areas[beam.id] == pytest.approx(16.5)

    # 2 回目は何も変えない
    again = await apply_base_slab_defaults(db, project.id)
    assert again["changed"] is False

    # 確かめの 1 行に出て、底盤の候補（答えが要る問い）には出ない
    assert [row["name"] for row in await base_slab_default_rows(db, project.id)] == ["FS65A"]
    assert await base_slab_candidates(db, project.id) == []


async def test_human_answer_not_a_base_slab_brings_the_bottom_back(async_db_session, test_organization, test_user):
    """人が「計上する」（床板として数える）を選んだ FS は既定を当てない。床板の底面 6.0×4.0 = 24.00 を数える"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    beam, slab = _members(floor, "FS65A")
    db.add_all([beam, slab])
    await db.commit()
    await apply_base_slab_defaults(db, project.id)
    await db.commit()

    # 画面の一括変更と同じ: 底面の扱いを選び、既定の出どころを外す（api/members.py）
    from src.services.base_slab_defaults import without_default
    member = await db.get(Member, slab.id)
    member.bottom_face_policy = "include"
    member.properties = without_default(member.properties)
    await db.commit()

    result = await apply_base_slab_defaults(db, project.id)
    assert result["changed"] is False
    policy, properties = await _policy(db, slab.id)
    assert policy == "include" and BASE_SLAB_DEFAULT_KEY not in properties
    areas = await _calculate(db, project)
    assert areas[slab.id] == pytest.approx(24.0)
    assert await base_slab_default_rows(db, project.id) == []


async def test_bulk_update_drops_the_default_source(
    async_db_session, test_organization, test_user, client, auth_cookies,
):
    """画面の一括変更で「計上する」を選ぶと、底盤の既定の出どころが外れ、既定に戻らない（答えになる）"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    beam, slab = _members(floor, "FS65A")
    db.add_all([beam, slab])
    await db.commit()
    await apply_base_slab_defaults(db, project.id)
    await db.commit()

    slab_id, floor_id = str(slab.id), str(floor.id)
    response = await client.patch(f"/api/floors/{floor_id}/members/bulk-update", cookies=auth_cookies, json={
        "member_ids": [slab_id], "updates": {"bottom_face_policy": "include"}})
    assert response.status_code == 200, response.text
    policy, properties = await _policy(db, slab_id)
    assert policy == "include" and BASE_SLAB_DEFAULT_KEY not in properties
    assert (await apply_base_slab_defaults(db, project.id))["changed"] is False


async def test_slabs_without_a_marker_and_ground_slabs_do_not_change(async_db_session, test_organization, test_user):
    """手がかりの無い床板 S15 と土間（DOM・名前に土間）は既定を当てない。S15 は今までどおり底面 24.00 を数える"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    beam, slab = _members(floor, "S15")
    ground = Member(id=uuid4(), floor_id=floor.id, type="DOM", name="FS土間", width=2, depth=2, height=.15,
                    pos_x=20, pos_y=20, pos_z=.075, is_confirmed=True)
    named_ground = Member(id=uuid4(), floor_id=floor.id, type="SLB", name="土間 FS1", width=2, depth=2, height=.15,
                          pos_x=30, pos_y=30, pos_z=.075, is_confirmed=True)
    db.add_all([beam, slab, ground, named_ground])
    await db.commit()

    result = await apply_base_slab_defaults(db, project.id)
    assert result["changed"] is False
    for member in (slab, ground, named_ground):
        assert (await _policy(db, member.id))[0] is None
    areas = await _calculate(db, project)
    assert areas[slab.id] == pytest.approx(24.0)


async def test_approved_project_and_locked_slab_do_not_change(async_db_session, test_organization, test_user):
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, {"status": "approved"})
    _, slab = _members(floor, "FS65A")
    db.add(slab)
    await db.commit()
    assert (await apply_base_slab_defaults(db, project.id))["status"] == "approved"

    project.settings = {}
    member = await db.get(Member, slab.id)
    member.is_locked = True
    await db.commit()
    assert (await apply_base_slab_defaults(db, project.id))["changed"] is False
    assert (await _policy(db, slab.id))[0] is None


async def test_renamed_default_slab_goes_back_to_automatic(async_db_session, test_organization, test_user):
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    _, slab = _members(floor, "FS65A")
    db.add(slab)
    await db.commit()
    await apply_base_slab_defaults(db, project.id)
    await db.commit()
    member = await db.get(Member, slab.id)
    member.name = "S15"
    await db.commit()
    result = await apply_base_slab_defaults(db, project.id)
    await db.commit()
    assert (result["changed"], result["reverted"]) == (True, 1)
    policy, properties = await _policy(db, slab.id)
    assert policy is None and BASE_SLAB_DEFAULT_KEY not in properties


async def test_calculation_task_applies_the_default_before_calculating(async_db_session, test_organization, test_user):
    """再計算の処理担当の最初の段（取引を確定する）"""
    from src.tasks.calculation_tasks import apply_base_slab_defaults_before_calculation

    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    _, slab = _members(floor, "FS45")
    db.add(slab)
    await db.commit()
    result = await apply_base_slab_defaults_before_calculation(db, str(project.id))
    assert result["changed"] is True
    assert (await _policy(db, slab.id))[0] == "base"


def test_question_list_shows_the_default_as_a_default_row():
    """確かめの 1 行は「既定で進んでいる」（答えを求めない）"""
    rows = question_list._readiness_rows({"items": [
        {"key": "base_slab_defaults", "level": "info", "state": "default", "label_ja": "既定で底盤として扱う床板",
         "count": 29, "hint_ja": "記号 FS・耐圧スラブの床板 29 枚を底盤として扱い"},
        {"key": "base_slab_candidates", "level": "warning", "label_ja": "底盤の可能性がある床板", "count": 2},
    ]})
    by_key = {row["key"]: row for row in rows}
    assert by_key["base_slab_defaults"]["state"] == question_list.DEFAULT
    assert (by_key["base_slab_defaults"]["stage"], by_key["base_slab_defaults"]["member"]) == (5, "slab")
    assert by_key["base_slab_candidates"]["state"] == question_list.OPEN


def test_without_default_keeps_an_empty_dict():
    """出どころしか無かった properties は {} になる（偽の値でも元へ戻さない）。無ければ元のまま"""
    from src.services.base_slab_defaults import without_default
    assert without_default({BASE_SLAB_DEFAULT_KEY: {"value": "base"}}) == {}
    assert without_default({"a": 1, BASE_SLAB_DEFAULT_KEY: {}}) == {"a": 1}
    saved = {"a": 1}
    assert without_default(saved) is saved
    assert without_default(None) is None
