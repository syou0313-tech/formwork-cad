"""見張り「梁のせいの和の書き方」の答え「直す」で、梁のせいを和に直す（決定 16 の ②・2026-11-24・描き方の知識 50）。

わざと作った小さな図（顧客の図面は使わない）: 1 階に基礎梁 3 本（伏図の頁 1 から作った部材）。符号の文字は
「FG12 -50(-200) 150+600」（せいを和で書き、AI が後ろの数 600 で読んだ）・「FG1 -80(-200) 150+600」（天端と括弧の高さの差が
上の数と違う）と、和で読めている「FG2 -50(-200) 150+600」（せい 750）。守りたいこと:
- 「直す」で、せいが和になる（-80 の梁は下端を括弧の高さ −200 から 600 下にそろえた 720）。天端は動かない
  （採用の高さの記録がある梁は保存の処理が換算し直し、無い梁は中心をせいの差の半分だけ下げる）。
  確認の印が外れ（読取確認で確かめ直す）、要再計算になる。疑いは消え、和で読めていた梁は変わらない
  （型枠の面積は、読取確認の後の計算でせいに比例して増える。ここでは測らない＝確認の無い部材は計算しない）
- 取り消すと、せい・中心の高さ・根拠の文が戻り、疑いが戻る。直した後に人がせいを変えた梁は取り消せない
- 古い画面（指紋が違う）からは直せない
"""
from uuid import uuid4

from sqlalchemy import select

from src.db.models import Drawing, Floor, Member, Project
from src.services.watches.beam_depth_sums import KIND
from src.services.watches.fixes import SETTING_FIXES


def _beam(floor_id, drawing_id, name, text, *, height, pos_z, review=None, x=0.0):
    return Member(id=uuid4(), floor_id=floor_id, name=name, type="FGB", width=0.4, depth=8.0, height=height,
                  pos_x=x, pos_y=4.0, pos_z=pos_z, offset_z=pos_z, source_drawing_id=drawing_id, source_page=1,
                  is_confirmed=review is not None,
                  ai_extracted={"input_evidence": {"source_text": text,
                                                   "dimension_candidates": [{"source_text": text.split(" ", 1)[1]}]}},
                  properties={"input_review": review} if review is not None else {})


async def _project(db, organization, user):
    project = Project(id=uuid4(), name="せいの和", organization_id=organization.id, created_by=user.id)
    first = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="基礎伏図.pdf", mime="application/pdf", size_bytes=1,
                      page_count=1, path="/nonexistent", content_sha256="abc",
                      page_roles=[{"page": 1, "role": "FLOOR_PLAN", "title": "基礎伏図"}])
    db.add(project)
    await db.commit()
    db.add_all([first, drawing])
    await db.commit()
    reviewed = {"basis": "design", "note": "読取確認: FG1", "level_datum": "floor", "level_value_m": -0.08,
                "level_reference": "top", "dimensions_checked": True, "position_checked": True}
    beams = {
        # 天端 −0.05・せい 0.6（採用の高さの記録なし。中心 −0.35）
        "FG12": _beam(first.id, drawing.id, "FG12", "FG12 -50(-200) 150+600 400", height=0.6, pos_z=-0.35, x=0.0),
        # 天端 −0.08（採用の高さの記録あり）・せい 0.6
        "FG1": _beam(first.id, drawing.id, "FG1", "FG1 -80(-200) 150+600 400", height=0.6, pos_z=-0.38,
                     review=reviewed, x=6.0),
        # 和で読めている（聞かない・直さない）
        "FG2": _beam(first.id, drawing.id, "FG2", "FG2 -50(-200) 150+600 400", height=0.75, pos_z=-0.425, x=12.0),
    }
    db.add_all(beams.values())
    await db.commit()
    return project, {name: m.id for name, m in beams.items()}


def _url(project, tail=""):
    return f"/api/projects/{project.id}/watch{tail}"


def _row(data):
    found = [row for row in data["suspicions"] if row["kind"] == KIND]
    return found[0] if found else None


async def _member(db, member_id):
    return (await db.execute(select(Member).where(Member.id == member_id)
                             .execution_options(populate_existing=True))).scalar_one()


async def test_fix_makes_the_depth_the_sum_keeps_the_top_and_undo(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project, ids = await _project(async_db_session, test_organization, test_user)
    response = await client.get(_url(project), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    row = _row(response.json())
    assert row is not None and row["recommended"] == "fix" and row["fix"]["count"] == 2
    assert {item["name"]: item["to_m"] for item in row["fix"]["members"]} == {"FG12": 0.75, "FG1": 0.72}

    # 古い画面（指紋が違う）からは直せない
    stale = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                              json={"key": row["key"], "fingerprint": "old"})
    assert stale.status_code == 409

    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["fixed"]["count"] == 2 and _row(data) is None

    summed = await _member(async_db_session, ids["FG12"])
    assert summed.height == 0.75 and abs(summed.pos_z - (-0.425)) < 1e-9      # 天端 −0.05 のまま下へ延ばした
    assert "せい 750mm は符号のせいの和「150+600」" in summed.properties["input_review"]["note"]
    assert summed.is_confirmed is False
    lowered = await _member(async_db_session, ids["FG1"])
    assert lowered.height == 0.72 and abs(lowered.pos_z - (-0.44)) < 1e-9     # 天端 −0.08・下端 −0.80
    assert lowered.properties["input_review"]["level_value_m"] == -0.08 and lowered.is_confirmed is False
    untouched = await _member(async_db_session, ids["FG2"])
    assert untouched.height == 0.75 and abs(untouched.pos_z - (-0.425)) < 1e-9
    await async_db_session.refresh(project)
    assert project.calculation_stale_at is not None
    (record,) = project.settings[SETTING_FIXES]
    assert {entry["name"]: (entry["before_height"], entry["after_height"]) for entry in record["members"]} == {
        "FG12": (0.6, 0.75), "FG1": (0.6, 0.72)}

    # 取り消すと、せい・中心の高さ・根拠の文が戻り、疑いが戻る
    response = await client.post(_url(project, f"/fixes/{record['id']}/undo"), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    assert _row(response.json()) is not None
    back = await _member(async_db_session, ids["FG12"])
    assert back.height == 0.6 and abs(back.pos_z - (-0.35)) < 1e-9 and not back.properties.get("input_review")
    back = await _member(async_db_session, ids["FG1"])
    assert back.height == 0.6 and abs(back.pos_z - (-0.38)) < 1e-9
    assert back.properties["input_review"]["note"] == "読取確認: FG1"


async def test_a_beam_changed_after_the_fix_cannot_be_undone(client, async_db_session, test_organization, test_user,
                                                             auth_cookies):
    project, ids = await _project(async_db_session, test_organization, test_user)
    row = _row((await client.get(_url(project), cookies=auth_cookies)).json())
    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    member = await _member(async_db_session, ids["FG12"])
    member.height = 0.8
    await async_db_session.commit()
    await async_db_session.refresh(project)
    (record,) = project.settings[SETTING_FIXES]
    response = await client.post(_url(project, f"/fixes/{record['id']}/undo"), cookies=auth_cookies)
    assert response.status_code == 409
    assert (await _member(async_db_session, ids["FG12"])).height == 0.8
    assert (await _member(async_db_session, ids["FG1"])).height == 0.72        # 全部か無か
