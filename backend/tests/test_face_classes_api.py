"""型枠の区分（面ごと）の API（2026-11-11・計画の追記 2 の確認 3）。

  GET / PUT /api/projects/{id}/face-classes … 区分の一覧と決まり（書く入口はここだけ）
  部材の side_class / bottom_class … 作成・部分更新・一括更新

守りたいこと:
- 区分と決まりは面積を変えない。要再計算の印を付けず、入力の確認も外さない。操作の記録には残す
- 一覧に無い区分は部材へ入れられない。部材が使っている区分は一覧から消せない
- 案件の設定の更新（PUT /api/projects/{id}）からは一覧と決まりを書けない（古い画面の写しで戻らない）
"""
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.db.models import Floor, Grid, Member, MemberSchedule, OperationLog, Project

DECK = {"code": "FERRO_DECK", "name": "フェローデッキ", "total": "separate"}
DECORATIVE = {"code": "DECORATIVE", "name": "化粧打放型枠", "total": "conventional"}


async def _project(db, organization, user, settings=None):
    project = Project(id=uuid4(), name="面ごとの区分", organization_id=organization.id, created_by=user.id,
                      settings=settings)
    floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=5.0)
    slab = Member(id=uuid4(), floor_id=floor.id, name="S15", type="SLB", width=4, depth=3, height=.15,
                  pos_x=2, pos_y=1.5, pos_z=0)
    beam = Member(id=uuid4(), floor_id=floor.id, name="G1", type="GIR", width=5, depth=.4, height=.6,
                  pos_x=10, pos_y=0, pos_z=0)
    grids = [Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label=label, coordinate=value)
             for label, value in (("X1", 0.0), ("X2", 8.0))]
    schedule = MemberSchedule(id=uuid4(), project_id=project.id, floor_scope="共通", symbol="S15", member_type="SLB",
                              width=0.15, remarks="スラブ厚150 ニューフェローデッキ同等品(S15)に読替可 ［スラブリスト］")
    # 断面リストの行は案件との関連を ORM で持たないので、案件を先に確定してから足す
    db.add_all([project, floor])
    await db.commit()
    db.add_all([slab, beam, *grids, schedule])
    await db.commit()
    return project, floor, slab, beam


async def _logs(db, project_id, action=None):
    rows = (await db.execute(select(OperationLog).where(
        OperationLog.project_id == project_id).order_by(OperationLog.seq))).scalars().all()
    return [row for row in rows if action is None or row.action_type == action]


def _url(project):
    return f"/api/projects/{project.id}/face-classes"


# ---------------------------------------------------------------- 読み出し
async def test_fresh_project_lists_builtin_classes_presets_and_remark_suggestions(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project, floor, _, _ = await _project(async_db_session, test_organization, test_user)
    response = await client.get(_url(project), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    data = response.json()
    assert [(c["code"], c["name"], c["total"], c["builtin"]) for c in data["classes"]] == [
        ("NORMAL", "普通型枠", "conventional", True), ("EXPOSED", "打放型枠", "conventional", True)]
    assert [p["code"] for p in data["presets"]] == ["DECORATIVE", "FLAT_DECK", "FERRO_DECK", "INSULATION_FORM"]
    assert data["rules"] == []
    assert data["floors"] == [{"id": str(floor.id), "name": "2F", "elevation": 5.0}]
    assert data["grid_labels"] == {"X": ["X1", "X2"], "Y": []}
    assert data["member_types"] == ["GIR", "SLB"]
    # 断面リストの備考から、底面の区分の候補（符号ごと・理由つき）。採用するまで何も変わらない
    assert data["suggestions"] == [{
        "class": "FERRO_DECK", "face": "bottom", "member_type": "SLB", "names": ["S15"],
        "remarks": ["スラブ厚150 ニューフェローデッキ同等品(S15)に読替可 ［スラブリスト］"]}]


async def test_other_organization_gets_404(client, async_db_session, test_organization, test_user, other_auth_cookies):
    project, *_ = await _project(async_db_session, test_organization, test_user)
    assert (await client.get(_url(project), cookies=other_auth_cookies)).status_code == 404
    assert (await client.put(_url(project), cookies=other_auth_cookies,
                             json={"classes": [DECK], "rules": []})).status_code == 404


# ---------------------------------------------------------------- 一覧と決まりの保存
async def test_put_saves_classes_and_rules_without_stale_mark_and_with_audit(
        client, async_db_session, test_organization, test_user, auth_cookies):
    db = async_db_session
    project, floor, _, _ = await _project(db, test_organization, test_user)
    rule = {"id": "r1", "face": "bottom", "class": "FERRO_DECK", "floors": [str(floor.id)], "types": ["SLB"],
            "names": ["S15"], "grid": {"x": ["X1", "X2"]}}
    response = await client.put(_url(project), cookies=auth_cookies, json={"classes": [DECK], "rules": [rule]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert [c["code"] for c in data["classes"]] == ["NORMAL", "EXPOSED", "FERRO_DECK"]
    assert data["classes"][2]["rules"] == 1 and data["rules"] == [rule]
    assert [p["code"] for p in data["presets"]] == ["DECORATIVE", "FLAT_DECK", "INSULATION_FORM"]
    assert data["suggestions"] == []          # 同じ符号・同じ面の決まりができたので、候補から外れる

    await db.refresh(project)
    assert project.settings["formwork_classes"] == [DECK] and project.settings["face_class_rules"] == [rule]
    # 面積は変わらないので、要再計算の印は付かない。誰が何を変えたかは操作の記録に残る
    assert project.calculation_stale_at is None
    logs = await _logs(db, project.id, "SETTINGS_UPDATE")
    assert len(logs) == 1 and logs[0].target_table == "projects"
    assert logs[0].old_value == {"formwork_classes": None, "face_class_rules": None}
    assert logs[0].new_value == {"formwork_classes": [DECK], "face_class_rules": [rule]}

    # 同じ内容を保存し直しても、記録は増えない
    again = await client.put(_url(project), cookies=auth_cookies, json={"classes": [DECK], "rules": [rule]})
    assert again.status_code == 200 and len(await _logs(db, project.id, "SETTINGS_UPDATE")) == 1
    # 空に戻すと、設定のキーごと消える
    cleared = await client.put(_url(project), cookies=auth_cookies, json={"classes": [], "rules": []})
    assert cleared.status_code == 200
    await db.refresh(project)
    assert "formwork_classes" not in project.settings and "face_class_rules" not in project.settings


@pytest.mark.parametrize("body,message", [
    ({"classes": [{"code": "NORMAL", "name": "別の普通", "total": "conventional"}], "rules": []}, "重なっています"),
    ({"classes": [{"code": "deck", "name": "デッキ", "total": "separate"}], "rules": []}, "コードは"),
    ({"classes": [DECK], "rules": [{"id": "r1", "face": "bottom", "class": "FLAT_DECK"}]}, "区分の一覧にありません"),
    ({"classes": [DECK], "rules": [{"id": "r1", "face": "bottom", "class": "FERRO_DECK",
                                    "floors": ["00000000-0000-0000-0000-000000000000"]}]}, "決まり 1 の階に、この案件に無い階"),
    # 区分の名前は帳票の欄の先頭に来る。表計算ソフトで式になる文字で始められない
    ({"classes": [{"code": "FLAT_DECK", "name": "=デッキ", "total": "separate"}], "rules": []}, "先頭に"),
    ({"classes": [{"code": "FLAT_DECK", "name": "＝デッキ", "total": "separate"}], "rules": []}, "先頭に"),
    ({"classes": [{"code": "FLAT_DECK", "name": "+デッキ", "total": "separate"}], "rules": []}, "先頭に"),
    ({"classes": [{"code": "FLAT_DECK", "name": "@デッキ", "total": "separate"}], "rules": []}, "先頭に"),
])
async def test_put_rejects_invalid_input_in_japanese(
        client, async_db_session, test_organization, test_user, auth_cookies, body, message):
    project, *_ = await _project(async_db_session, test_organization, test_user)
    response = await client.put(_url(project), cookies=auth_cookies, json=body)
    assert response.status_code == 422, response.text
    assert message in response.text
    await async_db_session.refresh(project)
    assert not (project.settings or {}).get("formwork_classes")


async def test_class_used_by_a_member_cannot_be_removed(
        client, async_db_session, test_organization, test_user, auth_cookies):
    db = async_db_session
    project, _, slab, _ = await _project(db, test_organization, test_user, settings={"formwork_classes": [DECK]})
    slab.bottom_class = "FERRO_DECK"
    await db.commit()
    response = await client.put(_url(project), cookies=auth_cookies, json={"classes": [], "rules": []})
    assert response.status_code == 422
    assert "部材が使っている区分は一覧から消せません（フェローデッキ）" in response.text
    usage = (await client.get(_url(project), cookies=auth_cookies)).json()["classes"][2]
    assert usage["code"] == "FERRO_DECK" and usage["members"] == {"side": 0, "bottom": 1, "trashed": 0}


async def test_class_used_only_by_a_trashed_member_cannot_be_removed(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """外した（復元できる）部材が使っている区分も消せない。消せると、復元した時に一覧に無い区分を指す部材ができる"""
    db = async_db_session
    project, _, slab, _ = await _project(db, test_organization, test_user, settings={"formwork_classes": [DECK]})
    slab.bottom_class = "FERRO_DECK"
    slab.is_deleted = True
    await db.commit()
    usage = (await client.get(_url(project), cookies=auth_cookies)).json()["classes"][2]
    assert usage["members"] == {"side": 0, "bottom": 0, "trashed": 1}
    response = await client.put(_url(project), cookies=auth_cookies, json={"classes": [], "rules": []})
    assert response.status_code == 422
    assert "部材が使っている区分は一覧から消せません（フェローデッキ）" in response.text
    assert "外した部材" in response.text
    await db.refresh(project)
    assert project.settings["formwork_classes"] == [DECK]


async def test_save_is_refused_when_another_screen_saved_first(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """読んだ時点の版を送り返すと、ほかの画面が先に保存していた時は断られる（黙って上書きしない）"""
    db = async_db_session
    project, *_ = await _project(db, test_organization, test_user)
    opened = (await client.get(_url(project), cookies=auth_cookies)).json()
    # 別の画面が、決まりを 1 件足して保存した
    rule = {"id": "r1", "face": "bottom", "class": "FERRO_DECK", "types": ["SLB"]}
    other = await client.put(_url(project), cookies=auth_cookies, json={
        "classes": [DECK], "rules": [rule], "expected_revision": opened["revision"]})
    assert other.status_code == 200, other.text
    assert other.json()["revision"] != opened["revision"]
    # 古い版のまま、名前だけ直して保存しようとする
    stale = await client.put(_url(project), cookies=auth_cookies, json={
        "classes": [{**DECK, "name": "デッキ"}], "rules": [], "expected_revision": opened["revision"]})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "FACE_CLASSES_CHANGED"
    assert stale.json()["error"]["details"]["revision"] == other.json()["revision"]
    await db.refresh(project)
    assert project.settings["formwork_classes"] == [DECK] and project.settings["face_class_rules"] == [rule]
    # 読み直した版を送れば保存できる。版を送らない保存（道具から）は今までどおり通る
    fresh = await client.put(_url(project), cookies=auth_cookies, json={
        "classes": [{**DECK, "name": "デッキ"}], "rules": [rule], "expected_revision": other.json()["revision"]})
    assert fresh.status_code == 200, fresh.text
    assert (await client.put(_url(project), cookies=auth_cookies,
                             json={"classes": [DECK], "rules": [rule]})).status_code == 200


async def test_rule_effects_show_how_many_members_each_rule_decides(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """決まりごとに、その決まりで区分が決まる部材の数と、通り芯の範囲を判定できなかった部材の数が出る"""
    db = async_db_session
    project, floor, slab, beam = await _project(db, test_organization, test_user)
    rules = [
        {"id": "typo", "face": "bottom", "class": "FERRO_DECK", "names": ["S99"]},              # 当たる部材が無い
        {"id": "no-grid", "face": "bottom", "class": "FERRO_DECK", "types": ["GIR"], "grid": {"x": ["X1", "X9"]}},
        {"id": "slab", "face": "bottom", "class": "FERRO_DECK", "names": ["Ｓ１５"]},            # 全角で打っても当たる
        {"id": "later", "face": "bottom", "class": "FERRO_DECK", "types": ["SLB", "GIR"]},      # 上の決まりの残りだけ
        {"id": "side", "face": "side", "class": "FERRO_DECK", "types": ["SLB"]},
    ]
    saved = await client.put(_url(project), cookies=auth_cookies, json={"classes": [DECK], "rules": rules})
    assert saved.status_code == 200, saved.text
    assert saved.json()["rule_effects"] == {
        "typo": {"decides": 0, "undecided": 0},
        "no-grid": {"decides": 0, "undecided": 1},     # 梁: この階に X9 が無いので判定できない
        "slab": {"decides": 1, "undecided": 0},        # 床板 S15
        "later": {"decides": 1, "undecided": 0},       # 梁（床板は上の決まりで決まった）
        "side": {"decides": 1, "undecided": 0},
    }
    # 部材ごとの指定がある面には、決まりは数えない
    slab.bottom_class = "FERRO_DECK"
    slab.side_class = "FERRO_DECK"
    await db.commit()
    effects = (await client.get(_url(project), cookies=auth_cookies)).json()["rule_effects"]
    assert effects["slab"] == {"decides": 0, "undecided": 0} and effects["side"] == {"decides": 0, "undecided": 0}
    assert effects["later"] == {"decides": 1, "undecided": 0}


async def test_suggestions_use_the_symbols_as_written_on_the_members(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """断面リストの符号は大文字・ハイフン抜きで保存されている。候補は、部材の符号（図面どおり）で出す"""
    db = async_db_session
    project, floor, slab, _ = await _project(db, test_organization, test_user)
    slab.name = "s-15"
    db.add(Member(id=uuid4(), floor_id=floor.id, name="S15", type="SLB", width=4, depth=3, height=.15,
                  pos_x=30, pos_y=1.5, pos_z=0))
    await db.commit()
    data = (await client.get(_url(project), cookies=auth_cookies)).json()
    assert [(item["class"], item["face"], sorted(item["names"])) for item in data["suggestions"]] == [
        ("FERRO_DECK", "bottom", ["S15", "s-15"])]
    # 採用して保存すると、どちらの書き方の部材にも当たる（当たった数が出る）
    rule = {"id": "r1", "face": "bottom", "class": "FERRO_DECK", "names": data["suggestions"][0]["names"]}
    saved = await client.put(_url(project), cookies=auth_cookies, json={"classes": [DECK], "rules": [rule]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["rule_effects"] == {"r1": {"decides": 2, "undecided": 0}}
    assert saved.json()["suggestions"] == []


async def test_generic_settings_update_cannot_overwrite_classes_or_rules(
        client, async_db_session, test_organization, test_user, auth_cookies):
    db = async_db_session
    rule = {"id": "r1", "face": "bottom", "class": "FERRO_DECK"}
    project, *_ = await _project(db, test_organization, test_user,
                                 settings={"formwork_classes": [DECK], "face_class_rules": [rule]})
    # 古い画面の写し（一覧も決まりも無い）を、設定の全体として送り返す
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies, json={
        "settings": {"formwork_classes": [], "face_class_rules": [], "embedded_hardware": []}})
    assert response.status_code == 200, response.text
    await db.refresh(project)
    assert project.settings["formwork_classes"] == [DECK] and project.settings["face_class_rules"] == [rule]
    # 一覧が無い案件へ、設定の更新から足すこともできない
    other, *_ = await _project(db, test_organization, test_user)
    await client.put(f"/api/projects/{other.id}", cookies=auth_cookies,
                     json={"settings": {"formwork_classes": [DECK]}})
    await db.refresh(other)
    assert "formwork_classes" not in (other.settings or {})


# ---------------------------------------------------------------- 部材の指定
async def test_member_patch_sets_and_clears_face_classes_without_stale_or_unconfirm(
        client, async_db_session, test_organization, test_user, auth_cookies):
    db = async_db_session
    project, _, slab, _ = await _project(db, test_organization, test_user, settings={"formwork_classes": [DECK]})
    response = await client.patch(f"/api/members/{slab.id}", cookies=auth_cookies, json={
        "changes": {"bottom_class": "FERRO_DECK"}, "expected": {"bottom_class": None}})
    assert response.status_code == 200, response.text
    saved = response.json()["member"] if "member" in response.json() else response.json()
    assert saved["bottom_class"] == "FERRO_DECK" and saved["side_class"] is None
    await db.refresh(project)
    assert project.calculation_stale_at is None       # 面積は変わらない
    logs = await _logs(db, project.id, "UPDATE")
    assert logs[-1].old_value["bottom_class"] is None and logs[-1].new_value["bottom_class"] == "FERRO_DECK"

    # 案件の読み出しにも載る
    loaded = (await client.get(f"/api/projects/{project.id}", cookies=auth_cookies)).json()
    members = {m["name"]: m for floor in loaded["floors"] for m in floor["members"]}
    assert members["S15"]["bottom_class"] == "FERRO_DECK" and members["G1"]["bottom_class"] is None

    # null で「指定なし」へ戻す
    cleared = await client.patch(f"/api/members/{slab.id}", cookies=auth_cookies, json={
        "changes": {"bottom_class": None}, "expected": {"bottom_class": "FERRO_DECK"}})
    assert cleared.status_code == 200, cleared.text
    await db.refresh(slab)
    assert slab.bottom_class is None
    await db.refresh(project)
    assert project.calculation_stale_at is None


@pytest.mark.parametrize("value", ["FLAT_DECK", "ferro", "X" * 40])
async def test_member_patch_rejects_classes_outside_the_project_list(
        client, async_db_session, test_organization, test_user, auth_cookies, value):
    project, _, slab, _ = await _project(async_db_session, test_organization, test_user,
                                         settings={"formwork_classes": [DECK]})
    response = await client.patch(f"/api/members/{slab.id}", cookies=auth_cookies, json={
        "changes": {"side_class": value}, "expected": {"side_class": None}})
    assert response.status_code == 422, response.text
    await async_db_session.refresh(slab)
    assert slab.side_class is None


async def test_bulk_update_sets_face_classes_for_many_members(
        client, async_db_session, test_organization, test_user, auth_cookies):
    db = async_db_session
    project, floor, slab, beam = await _project(db, test_organization, test_user,
                                                settings={"formwork_classes": [DECK, DECORATIVE]})
    url = f"/api/floors/{floor.id}/members/bulk-update"
    response = await client.patch(url, cookies=auth_cookies, json={
        "member_ids": [str(slab.id), str(beam.id)],
        "updates": {"bottom_class": "FERRO_DECK", "side_class": "DECORATIVE"}})
    assert response.status_code == 200, response.text
    for member in (slab, beam):
        await db.refresh(member)
        assert (member.side_class, member.bottom_class) == ("DECORATIVE", "FERRO_DECK")
    await db.refresh(project)
    assert project.calculation_stale_at is None
    # 一覧に無い区分は断る（何も変えない）
    rejected = await client.patch(url, cookies=auth_cookies, json={
        "member_ids": [str(slab.id)], "updates": {"bottom_class": "FLAT_DECK"}})
    assert rejected.status_code == 422 and "区分の一覧にありません" in rejected.text
    # null で指定を外す
    cleared = await client.patch(url, cookies=auth_cookies, json={
        "member_ids": [str(slab.id), str(beam.id)], "updates": {"bottom_class": None}})
    assert cleared.status_code == 200, cleared.text
    await db.refresh(slab)
    assert slab.bottom_class is None and slab.side_class == "DECORATIVE"


async def test_new_member_can_carry_face_classes(client, async_db_session, test_organization, test_user, auth_cookies):
    db = async_db_session
    project, floor, *_ = await _project(db, test_organization, test_user, settings={"formwork_classes": [DECK]})
    body = {"name": "S18", "type": "SLB", "width": 4, "depth": 3, "height": 0.18, "pos_x": 30, "pos_y": 0, "pos_z": 0,
            "offset_x": 30, "offset_y": 0, "offset_z": 0, "bottom_class": "FERRO_DECK"}
    created = await client.post(f"/api/floors/{floor.id}/members", cookies=auth_cookies, json=body)
    assert created.status_code in (200, 201), created.text
    assert created.json()["bottom_class"] == "FERRO_DECK"
    rejected = await client.post(f"/api/floors/{floor.id}/members", cookies=auth_cookies,
                                 json={**body, "name": "S19", "bottom_class": "FLAT_DECK"})
    assert rejected.status_code == 422


async def test_changing_other_fields_together_with_a_class_still_marks_stale(
        client, async_db_session, test_organization, test_user, auth_cookies):
    db = async_db_session
    project, _, slab, _ = await _project(db, test_organization, test_user, settings={"formwork_classes": [DECK]})
    response = await client.patch(f"/api/members/{slab.id}", cookies=auth_cookies, json={
        "changes": {"bottom_class": "FERRO_DECK", "height": 0.18},
        "expected": {"bottom_class": None, "height": 0.15}})
    assert response.status_code == 200, response.text
    await db.refresh(project)
    assert project.calculation_stale_at is not None      # 寸法を変えたら、今までどおり要再計算


async def test_class_change_together_with_a_new_outline_marks_stale(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """輪郭は操作の記録の差分に載らない。輪郭と区分を一緒に変えた保存を「区分だけ」と見て、印を落とさない"""
    db = async_db_session
    project, _, slab, _ = await _project(db, test_organization, test_user, settings={"formwork_classes": [DECK]})
    # 外寸は 4×3 のまま（中心 (2, 1.5)）で、切り欠きだけがある輪郭。床板の面積が変わる
    notched = "POLYGON((0 0,4 0,4 1,1 1,1 3,0 3,0 0))"
    response = await client.patch(f"/api/members/{slab.id}", cookies=auth_cookies, json={
        "changes": {"geometry": notched, "bottom_class": "FERRO_DECK"},
        "expected": {"geometry": None, "bottom_class": None}})
    assert response.status_code == 200, response.text
    await db.refresh(project)
    assert project.calculation_stale_at is not None


async def test_class_only_change_on_an_imported_unconfirmed_member_does_not_mark_stale(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """図面から取込んだ未確認の部材は、保存のたびに要確認の理由の文が書き直される。それで印を立てない"""
    db = async_db_session
    project, floor, _, _ = await _project(db, test_organization, test_user, settings={"formwork_classes": [DECK]})
    imported = Member(id=uuid4(), floor_id=floor.id, name="S18", type="SLB", width=4, depth=3, height=.18,
                      pos_x=20, pos_y=1.5, pos_z=0, is_confirmed=False, needs_review=True,
                      review_reason="原図と照合し、寸法・位置・高さの基準と適用範囲を確認してください",
                      ai_extracted={"input_evidence": {"unresolved_fields": []}})
    db.add(imported)
    await db.commit()
    response = await client.patch(f"/api/members/{imported.id}", cookies=auth_cookies, json={
        "changes": {"bottom_class": "FERRO_DECK"}, "expected": {"bottom_class": None}})
    assert response.status_code == 200, response.text
    await db.refresh(project)
    await db.refresh(imported)
    assert imported.bottom_class == "FERRO_DECK" and imported.is_confirmed is False
    assert project.calculation_stale_at is None
    # 区分と一緒に寸法も変えれば、今までどおり要再計算
    response = await client.patch(f"/api/members/{imported.id}", cookies=auth_cookies, json={
        "changes": {"bottom_class": None, "height": 0.2}, "expected": {"bottom_class": "FERRO_DECK", "height": 0.18}})
    assert response.status_code == 200, response.text
    await db.refresh(project)
    assert project.calculation_stale_at is not None


async def test_bulk_update_with_a_member_that_already_has_the_class_does_not_mark_stale(
        client, async_db_session, test_organization, test_user, auth_cookies):
    db = async_db_session
    project, floor, slab, beam = await _project(db, test_organization, test_user,
                                                settings={"formwork_classes": [DECK, DECORATIVE]})
    slab.side_class = "DECORATIVE"
    await db.commit()
    url = f"/api/floors/{floor.id}/members/bulk-update"
    response = await client.patch(url, cookies=auth_cookies, json={
        "member_ids": [str(slab.id), str(beam.id)], "updates": {"side_class": "DECORATIVE"}})
    assert response.status_code == 200, response.text
    await db.refresh(project)
    await db.refresh(beam)
    assert beam.side_class == "DECORATIVE"
    assert project.calculation_stale_at is None
    # 区分でない項目が一緒なら、今までどおり要再計算
    response = await client.patch(url, cookies=auth_cookies, json={
        "member_ids": [str(slab.id), str(beam.id)], "updates": {"side_class": None, "location_type": "FOUNDATION"}})
    assert response.status_code == 200, response.text
    await db.refresh(project)
    assert project.calculation_stale_at is not None


async def test_undo_of_a_class_only_change_keeps_confirmation_and_does_not_mark_stale(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """操作履歴の「元に戻す」で区分だけを戻す時は、区分を付けた時と同じ扱い（確認を外さない・印を付けない）"""
    db = async_db_session
    project, floor, _, _ = await _project(db, test_organization, test_user, settings={"formwork_classes": [DECK]})
    review = {"basis": project.quantity_basis, "note": "原図で照合", "level_reference": "top", "level_value_m": 0.0,
              "level_datum": "floor", "dimensions_checked": True, "position_checked": True}
    imported = Member(id=uuid4(), floor_id=floor.id, name="S18", type="SLB", width=4, depth=3, height=.18,
                      pos_x=20, pos_y=1.5, pos_z=-0.09, offset_z=-0.09, is_confirmed=False,
                      ai_extracted={"height_source": "declared"}, properties={"input_review": review})
    db.add(imported)
    await db.commit()
    # 取込んだ部材を、製品の入口で確認済みにする（確認の記録が部材に残る）
    loaded = (await client.get(f"/api/members/{imported.id}", cookies=auth_cookies)).json()
    confirmed = await client.patch(f"/api/members/{imported.id}", cookies=auth_cookies, json={
        "changes": {}, "expected": {}, "confirm_input": True,
        "expected_input_fingerprint": loaded["input_status"]["input_fingerprint"]})
    assert confirmed.status_code == 200, confirmed.text
    await db.refresh(imported)
    assert imported.is_confirmed is True
    # 確認の保存で付いた印を消してから、区分だけの変更を見る（読み直さないと、手元の値が古く UPDATE が出ない）
    await db.refresh(project)
    project.calculation_stale_at = None
    await db.commit()

    response = await client.patch(f"/api/members/{imported.id}", cookies=auth_cookies, json={
        "changes": {"bottom_class": "FERRO_DECK"}, "expected": {"bottom_class": None}})
    assert response.status_code == 200, response.text
    await db.refresh(imported)
    await db.refresh(project)
    assert imported.bottom_class == "FERRO_DECK" and imported.is_confirmed is True
    assert project.calculation_stale_at is None

    undo = await client.post(f"/api/operation-logs/undo?project_id={project.id}", cookies=auth_cookies)
    assert undo.status_code == 200 and undo.json()["success"] is True, undo.text
    await db.refresh(imported)
    await db.refresh(project)
    assert imported.bottom_class is None
    assert imported.is_confirmed is True
    assert project.calculation_stale_at is None
    assert [log.action_type for log in await _logs(db, project.id)] == ["UPDATE", "UPDATE", "UNDO"]

    # 寸法の変更を戻す時は、今までどおり（取込んだ部材の確認を外し、要再計算）
    response = await client.patch(f"/api/members/{imported.id}", cookies=auth_cookies, json={
        "changes": {"width": 4.2}, "expected": {"width": 4.0}})
    assert response.status_code == 200, response.text
    await db.refresh(project)
    project.calculation_stale_at = None
    await db.commit()
    undo = await client.post(f"/api/operation-logs/undo?project_id={project.id}", cookies=auth_cookies)
    assert undo.status_code == 200 and undo.json()["success"] is True, undo.text
    await db.refresh(imported)
    await db.refresh(project)
    assert imported.width == 4.0 and imported.is_confirmed is False
    assert project.calculation_stale_at is not None


async def test_grid_labels_also_come_from_what_the_import_left_on_members(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """図面の取込は通り芯の表を作らない。部材に残った通り芯の名前と位置から、選択肢を出す。

    外した（復元できる）部材にしか無い通り芯は、外していない部材と位置が一致する通り芯が 1 本でもあれば使う
    （下の階で終わる柱を外した階の、端の通り芯）。一致を確かめられない・食い違う時は使わない
    （外した部材が、位置をそろえる前の古い位置のままかもしれない）。
    """
    db = async_db_session
    project, floor, *_ = await _project(db, test_organization, test_user)
    def column(x, y, grid_x, grid_y, deleted=False):
        return Member(id=uuid4(), floor_id=floor.id, name="C1", type="COL", width=.6, depth=.6, height=3,
                      pos_x=x, pos_y=y, pos_z=1.5, is_deleted=deleted,
                      ai_extracted={"input_evidence": {"placement": {"grid_x": grid_x, "grid_y": grid_y}}})
    live = [column(-8.4, 12.8, "XA2", "YA6"), column(-16.8, 21.2, "XA3", "YA5")]
    # 外した柱 2 本: XA2・YA5 は外していない柱と同じ位置。XA1・YA4 は外した柱にしか無い
    trashed = [column(-8.4, 29.6, "XA2", "YA4", deleted=True), column(0.0, 21.2, "XA1", "YA5", deleted=True)]
    db.add_all([*live, *trashed])
    await db.commit()
    data = (await client.get(_url(project), cookies=auth_cookies)).json()
    # 座標の順。通り芯の表の X1（0.0）・X2（8.0）と、部材から出した XA1〜XA3・YA4〜YA6
    assert data["grid_labels"] == {"X": ["XA3", "XA2", "X1", "XA1", "X2"], "Y": ["YA6", "YA5", "YA4"]}
    # 外した柱の位置が、外していない柱と食い違う（古い位置のまま）時は、外した柱にしか無い通り芯を使わない
    for member in trashed:
        member.pos_x += 8.4
    await db.commit()
    data = (await client.get(_url(project), cookies=auth_cookies)).json()
    assert data["grid_labels"] == {"X": ["XA3", "XA2", "X1", "X2"], "Y": ["YA6", "YA5", "YA4"]}
