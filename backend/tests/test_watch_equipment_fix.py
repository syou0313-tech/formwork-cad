"""設備基礎の質問の答えで部材を作る（優先表 C5・2026-11-22・決定 10「設備基礎は外さず寸法を聞いて入れる」）。

わざと作った小さな図（顧客の図面は使わない）: 1 階の柱、R 階の床板・大梁・立上りの壁。意匠の図面の文字に
「設備基礎 / 600x600xH600」。見張り「設備基礎がありません」に、階・幅・奥行・高さ・個数を答えると:
- 型 FND・区分「設備基礎」の部材ができる（未確認・印 watch_fill つき）。追加の問いは消え、未確認の仮配置を別に知らせる
- 置く所は、ほかの部材に接しない床の上（接すると隣の壁の端の型枠が減る＝下の対照の試験）。
  作った後も、もとからある部材の数量は 1 つも変わらない。設備基礎の型枠は周長×高さ
- 違う疑いへの寸法・寸法の無い答え・案件に無い階・古い画面は断る
"""
from uuid import uuid4

from sqlalchemy import select

from src.db.models import Drawing, Floor, Member, Project
from src.services.estimation_service import EstimationService
from src.services.watches.drawing_words import EQUIPMENT_READER, page_record, record_drawing
from src.services.watches.equipment_fix import GAP_M, overlaps_height, place_blocks

KEY = "expected_equipment"


# ---- 置き場所の部品 ----------------------------------------------------------------------------------------


def _apart(a, b, gap):
    """2 つの箱 (x0, y0, x1, y1) が gap 以上離れているか"""
    return a[2] + gap <= b[0] + 1e-3 or b[2] + gap <= a[0] + 1e-3 or a[3] + gap <= b[1] + 1e-3 or b[3] + gap <= a[1] + 1e-3


def _rect(center, size):
    (x, y), (w, d) = center[:2], size
    return (x - w / 2, y - d / 2, x + w / 2, y + d / 2)


def test_blocks_keep_away_from_members_and_each_other_inside_the_area():
    area = (0.0, 0.0, 12.0, 6.0)
    obstacles = [(-0.4, -0.4, 0.4, 0.4), (5.6, -0.4, 6.4, 0.4), (0.0, -0.1, 12.0, 0.1)]   # 柱 2 本と壁 1 枚
    sizes = [(0.6, 0.6)] * 5 + [(1.2, 0.8)]
    centers = place_blocks(sizes, obstacles, area)
    rects = [_rect(c, s) for c, s in zip(centers, sizes)]
    assert all(inside for _x, _y, inside in centers)
    for r in rects:
        assert area[0] <= r[0] and r[2] <= area[2] and area[1] <= r[1] and r[3] <= area[3]
        assert all(_apart(r, o, GAP_M) for o in obstacles)
    for i, a in enumerate(rects):
        assert all(_apart(a, b, GAP_M) for b in rects[i + 1:])
    # 決まった入力に決まった答え
    assert place_blocks(sizes, obstacles, area) == centers


def test_blocks_that_do_not_fit_go_outside_in_a_row():
    area = (0.0, 0.0, 2.0, 2.0)
    centers = place_blocks([(1.0, 1.0), (3.0, 3.0), (3.0, 1.0)], [(0.9, 0.9, 1.1, 1.1)], area)
    assert [c[2] for c in centers] == [False, False, False]   # 真ん中の柱で、1m 角も間を取って入らない
    rects = [_rect(c, s) for c, s in zip(centers, [(1.0, 1.0), (3.0, 3.0), (3.0, 1.0)])]
    assert all(r[0] >= 2.0 + 1.0 - 1e-6 for r in rects)
    assert all(_apart(a, b, 0.9) for i, a in enumerate(rects) for b in rects[i + 1:])
    # 範囲も避ける物も無い時は原点の横から並べる（落ちない）
    assert place_blocks([(1.0, 1.0)], [], None) == [(1.5, 0.5, False)]


def test_heights_that_only_touch_do_not_overlap():
    assert not overlaps_height(-0.7, 0.0, 0.0, 0.6)     # 天端が床の大梁
    assert not overlaps_height(0.6, 3.5, 0.0, 0.6)
    assert overlaps_height(0.0, 3.5, 0.0, 0.6)          # 床から立つ柱
    assert overlaps_height(-0.2, 0.1, 0.0, 0.6)         # 床から少し上がった床板


# ---- 答えで部材を作る API ------------------------------------------------------------------------------------


def _word(text, x, y, w=0.04):
    return {"text": text, "bbox_2d": [x, y, x + w, y + 0.01]}


async def _project(db, organization, user):
    project = Project(id=uuid4(), name="設備基礎", organization_id=organization.id, created_by=user.id)
    first = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    roof = Floor(id=uuid4(), project_id=project.id, name="RF", elevation=3.5)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="意匠図.pdf", mime="application/pdf", size_bytes=1,
                      page_count=1, path="/nonexistent", content_sha256="abc")
    db.add(project)
    await db.commit()
    db.add_all([first, roof, drawing])
    await db.commit()
    rows = []
    for i in range(3):
        for j in range(2):
            rows.append(Member(id=uuid4(), floor_id=first.id, name="C1", type="COL", width=0.8, depth=0.8, height=3.5,
                               pos_x=i * 6.0, pos_y=j * 6.0, pos_z=1.75))
    for i in range(2):
        rows.append(Member(id=uuid4(), floor_id=roof.id, name="S15", type="SLB", width=6.0, depth=6.0, height=0.15,
                           pos_x=3.0 + 6.0 * i, pos_y=3.0, pos_z=-0.075))
    for j in range(2):
        rows.append(Member(id=uuid4(), floor_id=roof.id, name="G1", type="GIR", width=12.0, depth=0.4, height=0.7,
                           pos_x=6.0, pos_y=6.0 * j, pos_z=-0.35))
    # R 階の立上りの壁（床から 1.0m）: 設備基礎が避ける相手
    wall = Member(id=uuid4(), floor_id=roof.id, name="W1", type="WAL", width=6.0, depth=0.2, height=1.0,
                  pos_x=3.0, pos_y=3.0, pos_z=0.5)
    rows.append(wall)
    db.add_all(rows)
    await db.commit()
    words = [_word("設備基礎", 0.50, 0.30), _word("600x600xH600", 0.49, 0.312, 0.06)]
    await record_drawing(db, project.id, drawing.id, "abc", {"pages": {"1": page_record(words)}, "unreadable": [],
                                                              "equipment_reader": EQUIPMENT_READER})
    await db.commit()
    return project, {"1F": first.id, "RF": roof.id}, wall.id


def _url(project, tail=""):
    return f"/api/projects/{project.id}/watch{tail}"


def _row(data):
    found = [row for row in data["suspicions"] if row["key"] == KEY]
    return found[0] if found else None


async def _areas(db, project_id):
    result = await EstimationService.calculate_project(db, project_id)
    return {row["member_id"]: row["net_area"] for row in result["results"]}


async def _equipment(db, floor_id):
    return list((await db.execute(select(Member).where(
        Member.floor_id == floor_id, Member.location_type == "EQUIPMENT_FOUNDATION")
        .execution_options(populate_existing=True))).scalars().all())


async def test_answer_creates_equipment_foundations_without_changing_the_others_and_undo(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project, floors, wall_id = await _project(async_db_session, test_organization, test_user)
    data = (await client.get(_url(project), cookies=auth_cookies)).json()
    row = _row(data)
    assert row["recommended"] == "add"
    assert row["fix"]["equipment"] is True
    assert row["fix"]["specs"] == [{"width_mm": 600, "depth_mm": 600, "height_mm": 600, "notes": 1}]
    before = await _areas(async_db_session, project.id)

    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies, json={
        "key": KEY, "fingerprint": row["fingerprint"], "equipment": [
            {"floor_id": str(floors["RF"]), "width_m": 0.6, "depth_m": 0.6, "height_m": 0.6, "count": 3},
            {"floor_id": str(floors["RF"]), "width_m": 1.2, "depth_m": 0.8, "height_m": 0.15, "count": 1,
             "name": "空調機の台"}]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["fixed"]["count"] == 4 and body["fixed"]["floor_ids"] == [str(floors["RF"])]
    assert _row(body) is None
    review, = [r for r in body["suspicions"] if r["key"] == "equipment_review"]
    assert not review["resolved"] and review["fix"] is None
    assert len(review["location"]["member_ids"]) == 4
    made = await _equipment(async_db_session, floors["RF"])
    assert len(made) == 4
    assert sorted(m.name for m in made) == ["空調機の台"] + ["設備基礎 600×600×H600"] * 3
    for m in made:
        assert m.type == "FND" and not m.is_confirmed
        assert m.properties["watch_fill"]["part"] == "equipment"
        assert m.properties["input_review"]["position_checked"] is False
        assert "仮の位置" in m.properties["input_review"]["note"]
        mine = (m.pos_x - m.width / 2, m.pos_y - m.depth / 2, m.pos_x + m.width / 2, m.pos_y + m.depth / 2)
        assert 0.0 <= mine[0] and mine[2] <= 12.0 and 0.0 <= mine[1] and mine[3] <= 6.0   # 床板の上
        assert _apart(mine, (0.0, 2.9, 6.0, 3.1), GAP_M)                                    # 立上りの壁から離す
        assert abs(m.pos_z - m.height / 2) < 1e-6                                           # 床の上に載る

    after = await _areas(async_db_session, project.id)
    assert {k: v for k, v in after.items() if k in before} == before   # もとからある部材の数量は変わらない
    assert sorted(after[str(m.id)] for m in made) == [0.6, 1.44, 1.44, 1.44]   # 周長×高さ

    record_id = body["fixed"]["id"]
    undone = await client.post(_url(project, f"/fixes/{record_id}/undo"), cookies=auth_cookies)
    assert undone.status_code == 200, undone.text
    assert undone.json()["undone"]["count"] == 4
    assert await _equipment(async_db_session, floors["RF"]) == []
    assert _row(undone.json()) is not None
    assert wall_id   # 壁は残る


async def test_a_block_touching_the_wall_end_would_change_the_wall(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """対照: 設備基礎を壁の端に接して置くと、壁の端の型枠が減る（だから仮の位置は接しない所にする）"""
    project, floors, wall_id = await _project(async_db_session, test_organization, test_user)
    before = await _areas(async_db_session, project.id)
    async_db_session.add(Member(id=uuid4(), floor_id=floors["RF"], name="設備基礎", type="FND",
                                location_type="EQUIPMENT_FOUNDATION", width=0.6, depth=0.6, height=0.6,
                                pos_x=6.3, pos_y=3.0, pos_z=0.3))
    await async_db_session.commit()
    after = await _areas(async_db_session, project.id)
    assert after[str(wall_id)] < before[str(wall_id)]


async def test_wrong_answers_are_refused(client, async_db_session, test_organization, test_user, auth_cookies):
    project, floors, _wall = await _project(async_db_session, test_organization, test_user)
    row = _row((await client.get(_url(project), cookies=auth_cookies)).json())
    one = {"floor_id": str(floors["RF"]), "width_m": 0.6, "depth_m": 0.6, "height_m": 0.6, "count": 1}
    url = _url(project, "/fixes")   # 断った後は取引が巻き戻り、行の値は失効する（先に作っておく）

    async def post(**body):
        return await client.post(url, cookies=auth_cookies,
                                 json={"key": KEY, "fingerprint": row["fingerprint"], **body})

    assert (await post()).status_code == 422                                     # 寸法が無い
    assert (await post(equipment=[one], thickness_m=0.15)).status_code == 422    # ほかの直し方を混ぜない
    assert (await post(equipment=[{**one, "floor_id": str(uuid4())}])).status_code == 422   # 案件に無い階
    assert (await post(equipment=[{**one, "height_m": 0}])).status_code == 422   # 範囲の外
    assert (await post(equipment=[{**one, "count": 300}, {**one, "count": 1}])).status_code == 422   # 上限
    other = await client.post(url, cookies=auth_cookies,
                              json={"key": "floor_fill:0.000", "fingerprint": "x", "equipment": [one]})
    assert other.status_code == 422                                              # 違う疑いへの寸法
    stale = await client.post(url, cookies=auth_cookies,
                              json={"key": KEY, "fingerprint": "0" * 16, "equipment": [one]})
    assert stale.status_code == 409                                              # 古い画面
    assert await _equipment(async_db_session, floors["RF"]) == []
