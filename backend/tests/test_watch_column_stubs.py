"""見張り「高さの無い柱の下の基礎柱」（2026-11-24・決定 16・反省の台帳 46・描き方の知識 51）。

わざと作った小さな図（顧客の図面は使わない）: 1 階（高さ 0）に、
- 柱 C1 750×750・高さ 0（鉄骨の柱の下の基礎柱の台を、取込が高さ 0 で読んだ形）。下に独立基礎 F1 1.6×1.6（天端 −0.45）、
  X の向きに基礎梁 FG1（天端 −0.05・せい 0.75）、Y の向きに基礎梁 FG2（天端 −0.08・せい 0.75）が接する。
- 柱 C2: 基礎梁に接するが、下に独立基礎が無い（聞かない・本数を出す）。
- 柱 C3: 基礎梁にも接しない（聞かない）。
- 柱 C4: 高さ 3.0 の柱（聞かない）。設備基礎・増打ちは基礎にも基礎梁にもしない。
守りたいこと:
- C1 だけを階ごとの 1 つの問いにし、量は基礎柱の周長 3.0m × 高さ 0.40m（基礎梁の一番高い上面 −0.05 から独立基礎の上面
  −0.45 まで）＝1.20㎡。推奨は「直す」。
- 「直す」で、C1 の天端が −0.05（採用の高さの記録）・高さ 0.40・中心 −0.25 になる。確認の印が外れ、要再計算になり、疑いが消える。
- 取り消すと、高さ 0・中心・根拠の文が戻り、疑いが戻る。古い画面（指紋が違う）からは直せない。
"""
from uuid import uuid4

from sqlalchemy import select

from src.db.models import Floor, Member, Project
from src.services.watches.column_stubs import KIND, column_stubs
from src.services.watches.fixes import SETTING_FIXES
from src.services.watches.floor_coverage import boxes_from


def _rows(floor_id="f1"):
    def m(name, type_, w, d, h, x, y, z, **extra):
        return {"id": name, "floor_id": floor_id, "type": type_, "name": name, "width": w, "depth": d, "height": h,
                "pos_x": x, "pos_y": y, "pos_z": z, **extra}
    return [
        m("C1", "COL", 0.75, 0.75, 0.0, 0.0, 0.0, 0.0),
        m("F1", "FND", 1.6, 1.6, 0.45, 0.0, 0.0, -0.675),
        m("FG1", "FGB", 8.0, 0.4, 0.75, 4.375, 0.0, -0.425),
        m("FG2", "FGB", 0.4, 8.0, 0.75, 0.0, 4.375, -0.455),
        m("C2", "COL", 0.75, 0.75, 0.0, 20.0, 0.0, 0.0),
        m("FG3", "FGB", 8.0, 0.4, 0.75, 24.375, 0.0, -0.425),
        m("C3", "COL", 0.75, 0.75, 0.0, 40.0, 0.0, 0.0),
        m("C4", "COL", 0.75, 0.75, 3.0, 0.0, 0.0, 1.5),
        # C2 の下の設備基礎（基礎柱の下端にしない）・C3 の脇の増打ち（基礎梁にしない）
        m("EQ", "FND", 1.6, 1.6, 0.45, 20.0, 0.0, -0.675, location_type="EQUIPMENT_FOUNDATION"),
        m("UP", "FGB", 8.0, 0.4, 0.75, 44.375, 0.0, -0.425, watch_fill={"part": "upstand"}),
    ]


FLOORS = [{"id": "f1", "name": "1F", "elevation": 0.0}]


def test_asks_only_the_zero_height_column_between_a_beam_and_a_footing():
    members = _rows()
    found, checks = column_stubs(members, FLOORS, boxes_from(members, FLOORS))
    (row,) = found
    assert row.kind == KIND and row.recommended == "fix" and row.convention == 51
    assert row.high_m2 == 1.2 and row.low_m2 == 0.0
    (item,) = row.fix["members"]
    assert item["name"] == "C1" and item["change"] == "column_base" and item["to_location"] == "FOUNDATION"
    assert item["to_m"] == -0.05 and item["to_height_m"] == 0.4 and item["from_height_m"] == 0.0
    assert any("下に独立基礎が重ならない柱 1 本" in text for text in row.details)
    assert any("基礎梁に接しない柱 1 本" in text for text in row.details)
    assert checks[0]["result"] == "suspect"


def test_nothing_to_ask_without_zero_height_columns():
    members = [m for m in _rows() if m["name"] not in ("C1", "C2", "C3")]
    found, checks = column_stubs(members, FLOORS, boxes_from(members, FLOORS))
    assert found == [] and checks[0]["result"] == "ok"


def test_a_locked_column_is_not_fixed():
    members = [{**m, "is_locked": True} if m["name"] == "C1" else m for m in _rows()]
    found, checks = column_stubs(members, FLOORS, boxes_from(members, FLOORS))
    assert found == [] and "数量を固定した柱 1 本" in checks[0]["detail"]


def _member(floor_id, name, type_, w, d, h, x, y, z, **extra):
    return Member(id=uuid4(), floor_id=floor_id, name=name, type=type_, width=w, depth=d, height=h,
                  pos_x=x, pos_y=y, pos_z=z, offset_z=z, **extra)


async def _project(db, organization, user):
    project = Project(id=uuid4(), name="基礎柱", organization_id=organization.id, created_by=user.id)
    first = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add(project)
    await db.commit()
    db.add(first)
    await db.commit()
    column = _member(first.id, "C1", "COL", 0.75, 0.75, 0.0, 0.0, 0.0, 0.0, properties={})
    db.add_all([column,
                _member(first.id, "F1", "FND", 1.6, 1.6, 0.45, 0.0, 0.0, -0.675),
                _member(first.id, "FG1", "FGB", 8.0, 0.4, 0.75, 4.375, 0.0, -0.425),
                _member(first.id, "FG2", "FGB", 0.4, 8.0, 0.75, 0.0, 4.375, -0.455)])
    await db.commit()
    return project, column.id


def _url(project, tail=""):
    return f"/api/projects/{project.id}/watch{tail}"


def _row(data):
    found = [row for row in data["suspicions"] if row["kind"] == KIND]
    return found[0] if found else None


async def _read(db, member_id):
    return (await db.execute(select(Member).where(Member.id == member_id)
                             .execution_options(populate_existing=True))).scalar_one()


async def test_fix_makes_the_column_the_foundation_column_and_undo(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project, column_id = await _project(async_db_session, test_organization, test_user)
    response = await client.get(_url(project), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    row = _row(response.json())
    assert row is not None and row["recommended"] == "fix" and row["fix"]["count"] == 1

    stale = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                              json={"key": row["key"], "fingerprint": "old"})
    assert stale.status_code == 409

    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["fixed"]["count"] == 1 and _row(data) is None

    column = await _read(async_db_session, column_id)
    assert column.height == 0.4 and abs(column.pos_z - (-0.25)) < 1e-9       # 天端 −0.05・下端 −0.45
    review = column.properties["input_review"]
    assert review["level_value_m"] == -0.05 and review["level_reference"] == "top"
    assert "接する基礎梁の上面" in review["note"] and column.is_confirmed is False
    await async_db_session.refresh(project)
    assert project.calculation_stale_at is not None
    (record,) = project.settings[SETTING_FIXES]
    assert [(entry["before_height"], entry["after_height"]) for entry in record["members"]] == [(0.0, 0.4)]
    # 帳票の行は既定で基礎部（2026-11-24 翔さん決定 04:1x・問 C-009 の 2）。直す前の区分を記録に残す
    assert getattr(column.location_type, "value", column.location_type) == "FOUNDATION"
    assert [(entry["before_location"], entry["after_location"]) for entry in record["members"]] == [
        ("ABOVE_GROUND", "FOUNDATION")]

    response = await client.post(_url(project, f"/fixes/{record['id']}/undo"), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    assert _row(response.json()) is not None
    back = await _read(async_db_session, column_id)
    assert back.height == 0.0 and abs(back.pos_z - 0.0) < 1e-9 and not back.properties.get("input_review")
    # 取り消すと区分も地上部に戻る
    assert getattr(back.location_type, "value", back.location_type) == "ABOVE_GROUND"
