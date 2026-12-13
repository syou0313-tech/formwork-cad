"""見張り「伏図の頁の断面の図」の答えで腰壁・立上りを作る（決定 16・2026-11-24・描き方の知識 49）。

わざと作った小さな図（顧客の図面は使わない）: 1 階に基礎梁 2 本と基礎 1 個（伏図の頁 1 から作った部材）。頁の文字に
「A-A断面」。腰壁・立上りは渡された図面に描かれていない（別の図面にある）。守りたいこと:
- 質問は「長さと高さを入れて壁を作る」口（fix.walls）を持ち、初めの階はこの頁の部材の階
- 人が別の図面で数えた階・長さ・高さ・厚さ・区分を答えると、両面の型枠の壁（HRW）ができる（未確認・印 watch_fill つき・
  下端は階の床・ほかの部材に接しない仮の位置）。側面の参考面積は長さ×高さ×2 面。疑いは消える（作った壁も壁として数える）。
  もとからある部材の数量は 1 つも変わらない。取り消すと消え、疑いが戻る
- 違う疑いへの壁の寸法・寸法の無い答え・ほかの直し方を混ぜた答え・案件に無い階・範囲の外・古い画面は断る
"""
from uuid import uuid4

from sqlalchemy import select

from src.db.models import Drawing, Floor, Member, Project
from src.services.estimation_service import EstimationService
from src.services.watches.drawing_words import SECTION_VIEWS_READER, page_record, record_drawing
from src.services.watches.equipment_fix import GAP_M
from src.services.watches.plan_sections import KIND
from src.services.watches.section_walls_fix import wall_name, wall_size_text


def test_names_and_sizes_are_written_in_mm():
    assert wall_size_text(66.75, 1.0, 0.15) == "L66750×H1000×t150"
    assert wall_size_text(10.0001, .3009, .1205) == "L10000.1×H300.9×t120.5"
    assert wall_name(None, 10.0001, .3009, .1205) == "腰壁 L10000.1×H300.9×t120.5"
    assert wall_size_text(1999.9999, .300, .120) == "L1999999.9×H300×t120"
    assert wall_name(None, 66.75, 1.0, 0.15) == "腰壁 L66750×H1000×t150"
    assert wall_name("  内部立上り ", 9.6, 1.0, 0.15) == "内部立上り"
    assert len(wall_name("あ" * 60, 1.0, 1.0, 0.15)) == 40


def _word(text, x, y, w=0.04):
    return {"text": text, "bbox_2d": [x, y, x + w, y + 0.01]}


async def _project(db, organization, user):
    project = Project(id=uuid4(), name="腰壁", organization_id=organization.id, created_by=user.id)
    first = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="基礎伏図.pdf", mime="application/pdf", size_bytes=1,
                      page_count=1, path="/nonexistent", content_sha256="abc",
                      page_roles=[{"page": 1, "role": "FLOOR_PLAN", "title": "基礎伏図"}])
    db.add(project)
    await db.commit()
    db.add_all([first, drawing])
    await db.commit()
    common = dict(floor_id=first.id, source_drawing_id=drawing.id, source_page=1)
    beams = [Member(id=uuid4(), name="FG1", type="FGB", width=10.0, depth=0.4, height=0.6, pos_x=5.0, pos_y=0.0,
                    pos_z=-0.3, **common),
             Member(id=uuid4(), name="FG1", type="FGB", width=0.4, depth=8.0, height=0.6, pos_x=0.0, pos_y=4.0,
                    pos_z=-0.3, **common),
             Member(id=uuid4(), name="F1", type="FND", width=1.6, depth=1.6, height=0.45, pos_x=0.0, pos_y=0.0,
                    pos_z=-0.675, **common)]
    db.add_all(beams)
    await db.commit()
    words = [_word("A-A断面", 0.80, 0.10), _word("FG1", 0.5, 0.5)]
    await record_drawing(db, project.id, drawing.id, "abc", {"pages": {"1": page_record(words)}, "unreadable": [],
                                                              "section_views_reader": SECTION_VIEWS_READER})
    await db.commit()
    return project, first.id, [m.id for m in beams]


def _url(project, tail=""):
    return f"/api/projects/{project.id}/watch{tail}"


def _row(data):
    found = [row for row in data["suspicions"] if row["kind"] == KIND]
    return found[0] if found else None


async def _areas(db, project_id):
    result = await EstimationService.calculate_project(db, project_id)
    return {row["member_id"]: row["net_area"] for row in result["results"]}


async def _walls(db, floor_id):
    return list((await db.execute(select(Member).where(Member.floor_id == floor_id, Member.type == "HRW")
                                  .execution_options(populate_existing=True))).scalars().all())


async def test_wall_length_cannot_be_shorter_than_thickness(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """画面と同じ2行。片方が逆転していれば全行を保留。等しい辺と0.1mm単位の高さはそのまま保存。"""
    project, floor_id, _ = await _project(async_db_session, test_organization, test_user)
    row = _row((await client.get(_url(project), cookies=auth_cookies)).json())
    first = dict(name="腰壁", floor_id=str(floor_id), length_m=10.0001, height_m=.3001, thickness_m=.1201)
    second = dict(name="立上り", floor_id=str(floor_id), length_m=.3, height_m=1, thickness_m=.3)
    url = _url(project, "/fixes")
    body = dict(key=row["key"], fingerprint=row["fingerprint"], answer_fingerprint=row["answer_fingerprint"])
    for length in (.1, .2999, .29999):
        result = await client.post(url, cookies=auth_cookies, json={
            **body, "walls": [first, {**second, "length_m": length}],
        })
        assert result.status_code == 422
        assert result.json()["error"]["message"] == "2 行目の長さが厚さより短くなっています。長さと厚さの入力欄と単位を確認してください。"
        assert await _walls(async_db_session, floor_id) == []
    result = await client.post(url, cookies=auth_cookies, json={**body, "walls": [first, second]})
    assert result.status_code == 200, result.text
    assert result.json()["fixed"]["count"] == 2
    walls = {m.name: m for m in await _walls(async_db_session, floor_id)}
    wall = walls["腰壁"]
    assert (wall.width, wall.height, wall.depth) == (10.0001, .3001, .1201)
    assert wall.pos_z == wall.offset_z == .15005
    assert wall.pos_z - wall.height / 2 == 0
    assert wall.pos_z + wall.height / 2 == wall.properties["input_review"]["level_value_m"] == .3001
    assert walls["立上り"].width == walls["立上り"].depth == .3


async def test_answer_creates_two_sided_walls_without_changing_the_others_and_undo(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project, floor_id, _beams = await _project(async_db_session, test_organization, test_user)
    row = _row((await client.get(_url(project), cookies=auth_cookies)).json())
    assert row is not None and row["recommended"] is None
    assert row["fix"] == {"walls": True, "floors": [str(floor_id)]}
    before = await _areas(async_db_session, project.id)

    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies, json={
        "key": row["key"], "fingerprint": row["fingerprint"], "walls": [
            {"floor_id": str(floor_id), "length_m": 66.75, "height_m": 1.0, "thickness_m": 0.15,
             "side_class": "EXPOSED"},
            {"floor_id": str(floor_id), "length_m": 4.0, "height_m": 0.6, "thickness_m": 0.15, "name": "内部立上り"}]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["fixed"]["count"] == 2 and body["fixed"]["floor_ids"] == [str(floor_id)]
    assert _row(body) is None                                   # 作った壁も壁として数える
    made = {m.name: m for m in await _walls(async_db_session, floor_id)}
    assert sorted(made) == ["内部立上り", "腰壁 L66750×H1000×t150"]
    long_wall, upstand = made["腰壁 L66750×H1000×t150"], made["内部立上り"]
    assert long_wall.side_class == "EXPOSED" and upstand.side_class is None
    assert long_wall.location_type == "ABOVE_GROUND"
    for m in made.values():
        assert m.type == "HRW" and not m.is_confirmed
        assert m.properties["watch_fill"]["part"] == "section_wall"
        assert m.properties["input_review"]["position_checked"] is False
        assert "仮の位置" in m.properties["input_review"]["note"]
        assert "側面のみの参考面積" in m.properties["input_review"]["note"]
        assert "小口と接続部の控除" in m.properties["input_review"]["note"]
        assert "位置によらない" not in m.properties["input_review"]["note"]
        assert abs(m.pos_z - m.height / 2) < 1e-6                # 下端は階の床
    a, b = ((m.pos_x - m.width / 2, m.pos_y - m.depth / 2, m.pos_x + m.width / 2, m.pos_y + m.depth / 2)
            for m in made.values())
    assert a[2] + GAP_M <= b[0] + 1e-3 or b[2] + GAP_M <= a[0] + 1e-3 or a[3] + GAP_M <= b[1] + 1e-3 \
        or b[3] + GAP_M <= a[1] + 1e-3                         # 作った壁どうしは接しない

    after = await _areas(async_db_session, project.id)
    assert {k: v for k, v in after.items() if k in before} == before   # もとからある部材の数量は変わらない
    assert after[str(long_wall.id)] == 133.5                           # 66.75 × 1.0 × 2 面
    assert after[str(upstand.id)] == 4.8                               # 4.0 × 0.6 × 2 面


async def test_undo_removes_the_walls_and_brings_the_question_back(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project, floor_id, _beams = await _project(async_db_session, test_organization, test_user)
    row = _row((await client.get(_url(project), cookies=auth_cookies)).json())
    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies, json={
        "key": row["key"], "fingerprint": row["fingerprint"],
        "walls": [{"floor_id": str(floor_id), "length_m": 12.0, "height_m": 1.0, "thickness_m": 0.15}]})
    assert response.status_code == 200, response.text
    record_id = response.json()["fixed"]["id"]
    undone = await client.post(_url(project, f"/fixes/{record_id}/undo"), cookies=auth_cookies)
    assert undone.status_code == 200, undone.text
    assert undone.json()["undone"]["count"] == 1
    assert await _walls(async_db_session, floor_id) == []
    assert _row(undone.json()) is not None


async def test_wrong_wall_answers_are_refused(client, async_db_session, test_organization, test_user, auth_cookies):
    project, floor_id, _beams = await _project(async_db_session, test_organization, test_user)
    row = _row((await client.get(_url(project), cookies=auth_cookies)).json())
    one = {"floor_id": str(floor_id), "length_m": 10.0, "height_m": 1.0, "thickness_m": 0.15}
    url = _url(project, "/fixes")

    async def post(**body):
        return await client.post(url, cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"], **body})

    assert (await post()).status_code == 422                                       # 寸法が無い
    assert (await post(walls=[one], thickness_m=0.15)).status_code == 422          # ほかの直し方を混ぜない
    assert (await post(walls=[one], skip=["x"])).status_code == 422
    assert (await post(walls=[{**one, "floor_id": str(uuid4())}])).status_code == 422   # 案件に無い階
    assert (await post(walls=[{**one, "height_m": 0}])).status_code == 422          # 範囲の外
    assert (await post(walls=[{k: v for k, v in one.items() if k != "thickness_m"}])).status_code == 422  # 厚さは要る
    assert (await post(walls=[{**one, "side_class": "NOT_A_CLASS"}])).status_code == 422   # 区分の一覧に無い
    other = await client.post(url, cookies=auth_cookies,
                              json={"key": "expected_equipment", "fingerprint": "x", "walls": [one]})
    assert other.status_code == 422                                                # 違う疑いへの壁の寸法
    other = await client.post(url, cookies=auth_cookies,
                              json={"key": "floor_fill:0.000", "fingerprint": "x", "walls": [one]})
    assert other.status_code == 422
    stale = await client.post(url, cookies=auth_cookies,
                              json={"key": row["key"], "fingerprint": "0" * 16, "walls": [one]})
    assert stale.status_code == 409                                                # 古い画面
    assert await _walls(async_db_session, floor_id) == []


async def test_the_import_reading_reaches_the_question_and_the_answer_still_makes_the_walls(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """取込が残した断面の読み（案件の設定 section_readings・W5 の (5)）が、質問の根拠・内訳・推奨に出る。
    候補は確定前なので部材にはならず、人が長さと高さを答えた時だけ壁ができる（数量は読みで変わらない）"""
    from sqlalchemy.orm.attributes import flag_modified

    project, floor_id, _beams = await _project(async_db_session, test_organization, test_user)
    drawing_id = (await async_db_session.execute(select(Drawing.id).where(Drawing.project_id == project.id))).scalar_one()
    plain = _row((await client.get(_url(project), cookies=auth_cookies)).json())
    before = await _areas(async_db_session, project.id)
    saved = (await async_db_session.execute(select(Project).where(Project.id == project.id))).scalar_one()
    saved.settings = {**(saved.settings or {}), "section_readings": [{
        "drawing_id": str(drawing_id), "floor_id": str(floor_id), "page": 1, "at": "2026-11-28T12:00:00+00:00",
        "version": 1, "reader": 1, "knowledge": "reading-knowledge-1", "status": "ok",
        "figures": [{"title": "A-A断面", "status": "read"}],
        "candidates": [{"grid": "Y1", "shape_id": "s1", "kind": "upstand", "state": "derived", "thickness_mm": 150.0,
                        "height_mm": 600.0, "figure_title": "A-A断面", "evidence": {"page": 1}}],
        "questions": [], "excluded": []}]}
    flag_modified(saved, "settings")
    await async_db_session.commit()

    row = _row((await client.get(_url(project), cookies=auth_cookies)).json())
    assert row["recommended"] == "add" and row["fingerprint"] == plain["fingerprint"]
    assert "1 つのうち 1 つを通りごとに読みました" in row["evidence"]
    assert row["details"] == ["候補（確定前）: A-A断面の通り Y1 に立上り 高さ 600・厚さ 150mm"]
    assert await _walls(async_db_session, floor_id) == []                    # 読みだけでは部材を作らない
    assert await _areas(async_db_session, project.id) == before              # 数量も変わらない

    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies, json={
        "key": row["key"], "fingerprint": row["fingerprint"], "walls": [
            {"floor_id": str(floor_id), "length_m": 10.0, "height_m": 0.6, "thickness_m": 0.15}]})
    assert response.status_code == 200, response.text
    assert [m.name for m in await _walls(async_db_session, floor_id)] == ["腰壁 L10000×H600×t150"]


async def test_answer_is_stale_after_a_new_section_reading_and_old_form_cannot_add_twice(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """同じ頁の読取が変われば除外の再確認を求める。他の階で作った後の再送も断る。"""
    project, floor_id, _ = await _project(async_db_session, test_organization, test_user)
    third = Floor(id=uuid4(), project_id=project.id, name="別階", elevation=10, story_height=3)
    middle = Floor(id=uuid4(), project_id=project.id, name="中間階", elevation=6, story_height=3)
    async_db_session.add_all([third, middle])
    await async_db_session.commit()
    pid, third_id = project.id, third.id
    url, fixes, answers = _url(project), _url(project, "/fixes"), _url(project, "/answers")
    first = _row((await client.get(url, cookies=auth_cookies)).json())
    key = first["key"]
    body = {"answers": [{"key": key, "fingerprint": first["answer_fingerprint"], "answer": "none"}]}
    reply = await client.put(answers, cookies=auth_cookies, json=body)
    assert reply.status_code == 200 and _row(reply.json())["resolved"]
    fix = {"key": key, "fingerprint": first["fingerprint"], "walls": [
        {"floor_id": str(third.id), "length_m": 3, "height_m": .3, "thickness_m": .12}]}
    # 古い判定のまま解決済みの問いへ追加しない。
    assert (await client.post(fixes, cookies=auth_cookies, json=fix)).status_code == 409
    saved = await async_db_session.get(Project, pid, populate_existing=True)
    saved.settings = {**saved.settings, "section_readings": [{
        "drawing_id": first["location"]["drawing_id"], "floor_id": str(floor_id), "page": 1, "status": "ok",
        "candidates": [{"kind": "upstand", "state": "derived", "figure_title": "A-A断面",
                        "grid": "Y1", "height_mm": 300, "thickness_mm": 120, "evidence": {"page": 1}}]}]}
    await async_db_session.commit()
    new = _row((await client.get(url, cookies=auth_cookies)).json())
    assert new["state"] == "stale" and not new["resolved"]
    assert (await client.put(answers, cookies=auth_cookies, json=body)).status_code == 409
    assert (await client.post(fixes, cookies=auth_cookies, json=fix)).status_code == 409
    fix["answer_fingerprint"] = first["answer_fingerprint"]
    assert (await client.post(fixes, cookies=auth_cookies, json=fix)).status_code == 409
    fix["answer_fingerprint"] = new["answer_fingerprint"]
    old_cancel = {"answers": [{**body["answers"][0], "answer": None}]}
    assert (await client.put(answers, cookies=auth_cookies, json=old_cancel)).status_code == 409
    result = await client.post(fixes, cookies=auth_cookies, json=fix)
    assert result.status_code == 200 and _row(result.json()) is None
    review, = [r for r in result.json()["suspicions"] if r["kind"] == "section_reconciliation"]
    assert not review["resolved"]
    linked, = review["location"]["section_walls"]
    wall, = await _walls(async_db_session, third_id)
    assert linked == dict(member_id=str(wall.id), floor_id=str(third_id), name=wall.name, from_question=True)
    assert (await client.post(fixes, cookies=auth_cookies, json=fix)).status_code == 409
    assert len(await _walls(async_db_session, third_id)) == 1
