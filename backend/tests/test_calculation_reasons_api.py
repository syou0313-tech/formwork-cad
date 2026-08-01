"""計算根拠 API の絞り込みと打ち切り表示（2026-08-01 段階1-4 是正）

なぜ要るか:
    計算根拠は「開口を数量に反映していない」等の注意書きが載る唯一の場所だが、
    API は member_id / calculation_type を引数に取りながら SQL へ渡しておらず
    絞り込みが一切効かず、さらに最新 100 件で黙って打ち切っていた。
    1 部材で複数行出るため、注意書きは 100 行の外へ押し出されて誰にも読まれない。
    「見えている範囲が全部ではない」を画面が言えることまで含めて固定する。
"""
from uuid import uuid4

import pytest

from src.db.models import CalculationReason, Floor, Member, Project


async def _seed(db_session, organization, user, n_per_member: int = 3):
    project_id, floor_id = uuid4(), uuid4()
    member_a, member_b = uuid4(), uuid4()
    db_session.add(Project(id=project_id, name="計算根拠 APIテスト",
                           organization_id=organization.id, created_by=user.id))
    db_session.add(Floor(id=floor_id, project_id=project_id, name="1F", elevation=0.0))
    for mid, name, mtype in ((member_a, "C1", "COL"), (member_b, "FG1", "FGB")):
        db_session.add(Member(id=mid, floor_id=floor_id, type=mtype, name=name,
                              pos_x=0.0, pos_y=0.0, pos_z=0.0,
                              width=0.6, depth=0.6, height=3.0))
    # 外部キー先を先に確定させる（同一 flush 内だと挿入順が保証されない）
    await db_session.commit()
    for mid in (member_a, member_b):
        for i in range(n_per_member):
            db_session.add(CalculationReason(
                id=uuid4(), project_id=project_id, member_id=mid,
                calculation_type="formwork" if i else "error",
                rule_applied="テスト", input_values={}, output_value=0.0,
                reasoning=f"根拠 {i}",
            ))
    await db_session.commit()
    return project_id, member_a


@pytest.mark.asyncio
async def test_calculation_reasons_filters_by_member(
    client, async_db_session, test_organization, test_user, auth_cookies
):
    """member_id を渡したらその部材の根拠だけが返る（旧実装は無視して全件返していた）"""
    project_id, member_a = await _seed(async_db_session, test_organization, test_user)

    res = await client.get(
        f"/api/projects/{project_id}/calculation-reasons?member_id={member_a}",
        cookies=auth_cookies)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["count"] == 3
    assert body["total"] == 3
    assert {r["member_id"] for r in body["reasons"]} == {str(member_a)}


@pytest.mark.asyncio
async def test_calculation_reasons_filters_by_type(
    client, async_db_session, test_organization, test_user, auth_cookies
):
    """calculation_type の絞り込みも実際に効く"""
    project_id, _ = await _seed(async_db_session, test_organization, test_user)

    body = (await client.get(
        f"/api/projects/{project_id}/calculation-reasons?calculation_type=error",
        cookies=auth_cookies)).json()
    assert body["total"] == 2  # 部材2件 × error 1行
    assert all(r["calculation_type"] == "error" for r in body["reasons"])


@pytest.mark.asyncio
async def test_calculation_reasons_declares_truncation(
    client, async_db_session, test_organization, test_user, auth_cookies
):
    """打ち切ったら黙らない: total と truncated で「全部ではない」と言う"""
    project_id, _ = await _seed(async_db_session, test_organization, test_user)

    body = (await client.get(
        f"/api/projects/{project_id}/calculation-reasons?limit=2",
        cookies=auth_cookies)).json()
    assert body["count"] == 2
    assert body["total"] == 6
    assert body["truncated"] is True

    full = (await client.get(
        f"/api/projects/{project_id}/calculation-reasons",
        cookies=auth_cookies)).json()
    assert full["count"] == 6
    assert full["truncated"] is False, "全件出ているのに打ち切り表示を出している"
