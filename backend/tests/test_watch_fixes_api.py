"""見張りの「直す」と「取り消す」の API（2026-11-13・括弧つきの梁）。わざと作った小さな図で、
見つける → 質問に答える（直す）→ 直る → 取り消せる、を通す（顧客の図面は使わない）。

  POST /api/projects/{id}/watch/fixes             … 疑いの直し方で部材を直す（部材の更新の決まった道）
  POST /api/projects/{id}/watch/fixes/{fix}/undo  … 直した記録から取り消す

守りたいこと:
- 直すと、部材の天端（採用の高さと中心の高さ）が注記の値になり、確認の印が外れ（読取確認で確かめ直す）、要再計算になる。
  操作の記録と直した記録（watch_fixes）が同じ取引で残り、疑いは消える
- 取り消すと元の値に戻る。2 回目の取り消し・直した後に人が部材を変えた後の取り消しは、何も変えずに断る
- 古い画面（疑いの指紋が違う）からは直せない。案件の設定の更新からは直した記録を書けない・消せない。承認済みは直せない
"""
from uuid import uuid4

from sqlalchemy import select

from src.db.models import Drawing, Floor, Member, OperationLog, Project
from src.services.watches.drawing_words import page_record, record_drawing
from src.services.watches.fixes import SETTING_FIXES


def word(text, x0, y0, x1, y1):
    return {"text": text, "bbox_2d": [x0, y0, x1, y1]}


def vertical_label(symbol, x, y, kind=None):
    words = [word(symbol, x, y, x + 0.0046, y + 0.0131)]
    if kind:
        words += [word(kind[1], x, y - 0.0066, x + 0.0046, y), word(kind[0], x, y + 0.0131, x + 0.0046, y + 0.0197)]
    return words, {"x": round(x + 0.0023, 5), "y": round(y + 0.00655, 5), "text": symbol}


def note_words(*lines):
    return [word(text, 0.70, 0.05 + i * 0.02, 0.70 + 0.006 * len(text), 0.056 + i * 0.02) for i, text in enumerate(lines)]


async def _project(db, organization, user, *, settings=None):
    """基礎伏図 1 頁: 【FG4B】（SGL-500）と、括弧の無い FG1（SGL-250）。どちらも取込の既定（基礎の床）で入り、人が確認済み"""
    project = Project(id=uuid4(), name="梁の天端", organization_id=organization.id, created_by=user.id, settings=settings)
    base = Floor(id=uuid4(), project_id=project.id, name="基礎", elevation=-0.4)
    first = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="構造図.pdf", mime="application/pdf", size_bytes=1,
                      page_count=1, path="/nonexistent", content_sha256="abc",
                      page_roles=[{"page": 1, "role": "FLOOR_PLAN", "title": "基礎伏図", "floor_label": "基礎"}])
    db.add(project)
    await db.commit()
    db.add_all([base, first, drawing])
    await db.commit()
    bracketed, at1 = vertical_label("FG4B", 0.50, 0.50, "【】")
    plain, at2 = vertical_label("FG1", 0.60, 0.50)
    members = []
    for name, at, x in (("FG4B", at1, 2.0), ("FG1", at2, 8.0)):
        members.append(Member(
            id=uuid4(), floor_id=base.id, name=name, type="FGB", width=0.5, depth=6.0, height=1.0,
            pos_x=x, pos_y=3.0, pos_z=-0.5, offset_z=-0.5, source_drawing_id=drawing.id, source_page=1, is_confirmed=True,
            ai_extracted={"plan_read": {"input_evidence": {
                "label": at, "level": {"datum": "floor", "value_m": 0.0, "reference": "top",
                                       "source_text": "既定: 梁の天端は、階の床の高さ"},
                "unresolved_fields": ["level.assumed"]}}},
            properties={"input_review": {"basis": "design", "note": f"読取確認: {name}", "level_datum": "floor",
                                         "level_value_m": 0.0, "level_reference": "top",
                                         "dimensions_checked": True, "position_checked": True}}))
    db.add_all(members)
    await db.commit()
    words = bracketed + plain + note_words("1FL = SGL+150", "基礎梁天端は、SGL-250とする。",
                                           "【 】付き符号の梁天端は、SGL-500とする。")
    await record_drawing(db, project.id, drawing.id, "abc", {"pages": {"1": page_record(words)}, "unreadable": []})
    await db.commit()
    return project, {m.name: m.id for m in members}


def _url(project, tail=""):
    return f"/api/projects/{project.id}/watch{tail}"


async def _watch(client, project, cookies):
    response = await client.get(_url(project), cookies=cookies)
    assert response.status_code == 200, response.text
    return response.json()


def _fix_row(data):
    rows = [row for row in data["suspicions"] if row["key"].startswith("beam_tops:fix:")]
    assert len(rows) == 1, data["suspicions"]
    return rows[0]


async def _member(db, member_id):
    return (await db.execute(select(Member).where(Member.id == member_id)
                             .execution_options(populate_existing=True))).scalar_one()


async def test_find_answer_fix_and_undo(client, async_db_session, test_organization, test_user, auth_cookies):
    project, ids = await _project(async_db_session, test_organization, test_user)
    row = _fix_row(await _watch(client, project, auth_cookies))
    assert row["fix"]["count"] == 1 and [m["name"] for m in row["fix"]["members"]] == ["FG4B"]
    assert row["recommended"] == "fix" and any("SGL-500" in line for line in row["details"])

    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["fixed"]["count"] == 1 and data["fixed"]["floor_ids"]
    assert not [r for r in data["suspicions"] if r["key"].startswith("beam_tops:")]
    assert data["fixes"][0]["count"] == 1 and data["fixes"][0]["undone_at"] is None

    fixed = await _member(async_db_session, ids["FG4B"])
    review = fixed.properties["input_review"]
    assert review["level_value_m"] == -0.25 and "見張りで直した" in review["note"] and review["dimensions_checked"]
    assert fixed.pos_z == -0.75 and fixed.is_confirmed is False          # 天端 −0.25・高さ 1.0
    untouched = await _member(async_db_session, ids["FG1"])
    assert untouched.pos_z == -0.5 and untouched.is_confirmed is True
    await async_db_session.refresh(project)
    assert project.calculation_stale_at is not None
    (record,) = project.settings[SETTING_FIXES]
    assert record["members"][0]["before"]["level_value_m"] == 0.0 and record["members"][0]["after"]["level_value_m"] == -0.25
    logs = (await async_db_session.execute(select(OperationLog).where(OperationLog.project_id == project.id))).scalars().all()
    assert any(log.target_table == "members" and log.target_id == ids["FG4B"] for log in logs)
    assert any(log.action_type == "SETTINGS_UPDATE" and SETTING_FIXES in (log.new_value or {}) for log in logs)

    # 案件の設定の更新からは、直した記録を書けない・消せない（取り消せなくならない）
    for sent in ({SETTING_FIXES: []}, {"safety_factor": 1.1}):
        response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies, json={"settings": sent})
        assert response.status_code == 200, response.text
        await async_db_session.refresh(project)
        assert len(project.settings[SETTING_FIXES]) == 1

    # 取り消す → 元の値に戻り、疑いがまた出る
    response = await client.post(_url(project, f"/fixes/{record['id']}/undo"), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    assert response.json()["undone"]["count"] == 1
    restored = await _member(async_db_session, ids["FG4B"])
    assert restored.properties["input_review"]["level_value_m"] == 0.0 and restored.pos_z == -0.5
    assert _fix_row(response.json())["fix"]["count"] == 1
    await async_db_session.refresh(project)
    assert project.settings[SETTING_FIXES][0]["undone_at"]
    again = await client.post(_url(project, f"/fixes/{record['id']}/undo"), cookies=auth_cookies)
    assert again.status_code == 409 and again.json()["error"]["code"] == "WATCH_CHANGED"


async def test_undo_is_refused_when_a_person_changed_the_member_after_the_fix(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project, ids = await _project(async_db_session, test_organization, test_user)
    row = _fix_row(await _watch(client, project, auth_cookies))
    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    fix_id = response.json()["fixes"][0]["id"]
    member = await _member(async_db_session, ids["FG4B"])
    review = dict(member.properties["input_review"])
    patched = await client.patch(f"/api/members/{member.id}", cookies=auth_cookies, json={
        "changes": {"properties": {"input_review": {**review, "level_value_m": -0.3}}},
        "expected": {"properties": {"input_review": review}}})
    assert patched.status_code == 200, patched.text
    refused = await client.post(_url(project, f"/fixes/{fix_id}/undo"), cookies=auth_cookies)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "WATCH_CHANGED"
    after = await _member(async_db_session, ids["FG4B"])
    assert after.properties["input_review"]["level_value_m"] == -0.3       # 何も変えていない
    await async_db_session.refresh(project)
    assert project.settings[SETTING_FIXES][0]["undone_at"] is None


async def test_stale_or_unknown_suspicions_and_approved_projects_are_refused(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project, ids = await _project(async_db_session, test_organization, test_user)
    row = _fix_row(await _watch(client, project, auth_cookies))
    stale = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                              json={"key": row["key"], "fingerprint": "0" * 24})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "WATCH_CHANGED"
    unknown = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                json={"key": "beam_tops:fix:nothing:1", "fingerprint": row["fingerprint"]})
    assert unknown.status_code == 409
    missing = await client.post(_url(project, f"/fixes/{uuid4()}/undo"), cookies=auth_cookies)
    assert missing.status_code == 404
    member = await _member(async_db_session, ids["FG4B"])
    assert member.properties["input_review"]["level_value_m"] == 0.0

    approved, _ = await _project(async_db_session, test_organization, test_user, settings={"status": "approved"})
    row = _fix_row(await _watch(client, approved, auth_cookies))
    refused = await client.post(_url(approved, "/fixes"), cookies=auth_cookies,
                                json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert refused.status_code in (403, 409), refused.text


async def test_undo_restores_the_height_of_a_member_that_had_no_adopted_height(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """取り消しは、直す前の状態に戻す: 採用の高さの記録（input_review）が無かった部材は、中心の高さも戻す"""
    project, ids = await _project(async_db_session, test_organization, test_user)
    bare = await _member(async_db_session, ids["FG4B"])
    # 読取確認の前の部材（採用の高さの記録が無い）にする
    bare.properties = None
    bare.is_confirmed = False
    await async_db_session.commit()
    row = _fix_row(await _watch(client, project, auth_cookies))
    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    fixed = await _member(async_db_session, ids["FG4B"])
    assert fixed.pos_z == -0.75 and fixed.properties["input_review"]["level_value_m"] == -0.25
    fix_id = response.json()["fixes"][0]["id"]
    response = await client.post(_url(project, f"/fixes/{fix_id}/undo"), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    restored = await _member(async_db_session, ids["FG4B"])
    assert restored.pos_z == -0.5 and restored.offset_z == -0.5
    # 採用の高さの記録は直す前と同じく無い。直す・取り消すは人の操作なので「人が変えた」印は残る（取込で上書きしない）
    assert "input_review" not in (restored.properties or {}) and restored.properties.get("human_modified") is True


async def test_undone_members_are_confirmed_again_in_the_reading_review(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """確認済みの部材: 直すと確認が外れる。取り消しても確認の印は戻さない（製品の決まり: 値を元に戻しただけでは古い確認の
    証明を戻さない）。取り消した後は、読取確認でそのまま確認できる（確かめる項目が残っていない）"""
    from src.services.member_input_review import build_input_status, confirm_input

    other, other_ids = await _project(async_db_session, test_organization, test_user)
    member = await _member(async_db_session, other_ids["FG4B"])
    confirm_input(member, test_user.id, "design")
    await async_db_session.commit()
    member = await _member(async_db_session, other_ids["FG4B"])
    assert build_input_status(member, "design")["is_confirmed"]
    row = _fix_row(await _watch(client, other, auth_cookies))
    response = await client.post(_url(other, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    assert (await _member(async_db_session, other_ids["FG4B"])).is_confirmed is False
    fix_id = response.json()["fixes"][0]["id"]
    response = await client.post(_url(other, f"/fixes/{fix_id}/undo"), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    back = await _member(async_db_session, other_ids["FG4B"])
    status = build_input_status(back, "design")
    assert back.is_confirmed is False and not status["is_confirmed"] and status["can_confirm"], status["issues"]
    assert back.properties["input_review"]["level_value_m"] == 0.0 and back.pos_z == -0.5


async def _slab_project(db, organization, user):
    """2 階: 床板 S15A（天端 2FL-10・厚さ 0.15）の 4 辺の梁がすべて 2FL-500（梁だけを直した後の岐阜の 2 階の形）。
    図面は無い（梁と床板の上下は部材の高さだけで見る）"""
    project = Project(id=uuid4(), name="床板の天端", organization_id=organization.id, created_by=user.id)
    second = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=3.5)
    db.add(project)
    await db.commit()
    db.add(second)
    await db.commit()
    review = {"basis": "design", "note": "読取確認", "level_datum": "floor", "level_reference": "top",
              "dimensions_checked": True, "position_checked": True}
    slab = Member(id=uuid4(), floor_id=second.id, name="S15A", type="SLB", width=6.0, depth=6.0, height=0.15,
                  pos_x=3.0, pos_y=3.0, offset_x=3.0, offset_y=3.0, pos_z=-0.085, offset_z=-0.085,
                  properties={"input_review": {**review, "level_value_m": -0.01}})
    beams = [Member(id=uuid4(), floor_id=second.id, name=name, type="GIR", width=w, depth=d, height=0.7,
                    pos_x=x, pos_y=y, offset_x=x, offset_y=y, pos_z=-0.85, offset_z=-0.85,
                    properties={"input_review": {**review, "level_value_m": -0.5}})
             for name, x, y, w, d in (("G1", 3.0, 0.0, 6.0, 0.4), ("G1", 3.0, 6.0, 6.0, 0.4),
                                      ("G2", 0.0, 3.0, 0.4, 6.0), ("G2", 6.0, 3.0, 0.4, 6.0))]
    db.add_all([slab, *beams])
    await db.commit()
    return project, slab.id


def _slab_row(data):
    rows = [row for row in data["suspicions"] if row["key"].startswith("slab_tops:") and row.get("fix")]
    assert len(rows) <= 1, data["suspicions"]
    return rows[0] if rows else None


async def test_slab_question_lower_undo_and_other_value(client, async_db_session, test_organization, test_user,
                                                        auth_cookies):
    """床板の質問（2026-11-13・反省の台帳 12）: 見つける → 推奨なしで聞く → 「梁の天端に合わせて下げる」→ 床板が下がり
    疑いが消える → 取り消す → 疑いが戻る → 「その他の値」で直す（入れた値が記録に残る）"""
    project, slab_id = await _slab_project(async_db_session, test_organization, test_user)
    row = _slab_row(await _watch(client, project, auth_cookies))
    assert row is not None and row["recommended"] is None and row["state"] == "unanswered"
    assert [o["value"] for o in row["options"]] == ["fix", "fix_value", "as_is"] and row["fix"]["value"] is True
    assert row["options"][0]["label"] == "梁がすべて下の床板だけ、梁の天端に合わせて下げる（2FL-500 1 枚）"

    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    assert response.json()["fixed"]["count"] == 1 and _slab_row(response.json()) is None
    lowered = await _member(async_db_session, slab_id)
    assert lowered.properties["input_review"]["level_value_m"] == -0.5 and lowered.pos_z == -0.575
    assert "床板の天端の質問の答え「梁の天端に合わせて下げる」（2FL-500）" in lowered.properties["input_review"]["note"]
    fix_id = response.json()["fixes"][0]["id"]

    response = await client.post(_url(project, f"/fixes/{fix_id}/undo"), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    back = await _member(async_db_session, slab_id)
    assert back.properties["input_review"]["level_value_m"] == -0.01 and abs(back.pos_z - -0.085) < 1e-9
    row = _slab_row(response.json())
    assert row is not None

    # 「その他の値」: 2FL-450（梁の天端 2FL-500 が床板の厚みの中に入るので、疑いは消える）
    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"], "value_m": -0.45})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["fixed"]["count"] == 1 and _slab_row(data) is None
    valued = await _member(async_db_session, slab_id)
    assert valued.properties["input_review"]["level_value_m"] == -0.45 and abs(valued.pos_z - -0.525) < 1e-9
    assert data["fixes"][0]["details"][0] == "床板の天端の質問の答え「その他の値」（2FL-450）"
    await async_db_session.refresh(project)
    assert project.calculation_stale_at is not None


async def test_other_value_is_refused_where_the_question_has_no_value_and_out_of_range(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """値を入れて直せるのは床板の質問だけ（梁の天端の「直す」は注記の値で直す）。範囲の外の値は断る（何も変えない）"""
    project, ids = await _project(async_db_session, test_organization, test_user)
    row = _fix_row(await _watch(client, project, auth_cookies))
    refused = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                json={"key": row["key"], "fingerprint": row["fingerprint"], "value_m": -0.3})
    assert refused.status_code == 422, refused.text
    slab_project, slab_id = await _slab_project(async_db_session, test_organization, test_user)
    slab_row = _slab_row(await _watch(client, slab_project, auth_cookies))
    assert slab_row is not None
    far = await client.post(_url(slab_project, "/fixes"), cookies=auth_cookies,
                            json={"key": slab_row["key"], "fingerprint": slab_row["fingerprint"], "value_m": 25.0})
    assert far.status_code == 422, far.text
    assert (await _member(async_db_session, ids["FG4B"])).properties["input_review"]["level_value_m"] == 0.0
    assert (await _member(async_db_session, slab_id)).properties["input_review"]["level_value_m"] == -0.01


async def _legend_project(db, organization, user):
    """2 階伏図 1 頁（2026-11-13・案 B）: 凡例（白＝2FL-10・右上がりの実線の斜線＝2FL-500）と網掛けの升目、梁 8 本
    （符号の文字の位置つき・天端 2FL-10）と、実線の網掛けの中の床板 1 枚（天端 2FL±0）。合成の記録（顧客の図面は使わない）"""
    from src.services.slab_legend import CELL_PT, CODES

    project = Project(id=uuid4(), name="床板の凡例", organization_id=organization.id, created_by=user.id)
    second = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=3.5)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="構造図.pdf", mime="application/pdf", size_bytes=1,
                      page_count=1, path="/nonexistent", content_sha256="abc",
                      page_roles=[{"page": 1, "role": "FLOOR_PLAN", "title": "2階伏図", "floor_label": "2F"}])
    db.add(project)
    await db.commit()
    db.add_all([second, drawing])
    await db.commit()

    def page_of(x, y):            # 平面（m）→ 頁の割合（1m ＝ 頁の幅の 1%）
        return 0.1 + x / 100.0, 0.9 - y / 100.0

    review = {"basis": "design", "note": "読取確認", "level_datum": "floor", "level_reference": "top",
              "dimensions_checked": True, "position_checked": True}
    beams = []
    for i, (x, y) in enumerate([(3, 0), (9, 0), (15, 0), (21, 0), (3, 12), (9, 12), (15, 12), (21, 12)]):
        px, py = page_of(x, y)
        beams.append(Member(
            id=uuid4(), floor_id=second.id, name="G1", type="GIR", width=6.0, depth=0.4, height=0.7, pos_x=x, pos_y=y,
            pos_z=-0.36, offset_z=-0.36, source_drawing_id=drawing.id, source_page=1,
            ai_extracted={"plan_read": {"input_evidence": {"label": {"x": px + 0.003, "y": py - 0.002, "text": "G1"}}}},
            properties={"input_review": {**review, "level_value_m": -0.01}}))
    slab = Member(id=uuid4(), floor_id=second.id, name="S15", type="SLB", width=6.0, depth=6.0, height=0.15,
                  pos_x=9.0, pos_y=3.0, offset_x=9.0, offset_y=3.0, pos_z=-0.075, offset_z=-0.075,
                  properties={"input_review": {**review, "level_value_m": 0.0}})
    db.add_all([*beams, slab])
    await db.commit()
    size = (1191.0, 842.0)
    cols, rows = int(size[0] // CELL_PT) + 1, int(size[1] // CELL_PT) + 1
    (px0, py1), (px1, py0) = page_of(6, 0), page_of(18, 12)
    grid = []
    for r in range(rows):
        inside = int(py0 * size[1] // CELL_PT) <= r <= int(py1 * size[1] // CELL_PT)
        c0, c1 = int(px0 * size[0] // CELL_PT), int(px1 * size[0] // CELL_PT)
        grid.append(f"0x{c0},{CODES['135-solid']}x{c1 - c0 + 1},0x{cols - c1 - 1}" if inside else f"0x{cols}")
    legend = {"heading": "6.スラブ天端は、下記による。", "heading_box": [0.764, 0.834, 0.83, 0.84], "notes": [],
              "rows": [{"text": "2FL-10", "datum": "2FL", "offset_m": -0.01, "pattern": "blank"},
                       {"text": "2FL-500", "datum": "2FL", "offset_m": -0.5, "pattern": "135-solid"}],
              "cell_pt": CELL_PT, "size": list(size), "grid": grid}
    notes = {"default": [{"subject": "大梁および小梁", "datum": "2FL", "offset_m": -0.01,
                          "text": "大梁および小梁天端は、2FL-10とする。"}]}
    await record_drawing(db, project.id, drawing.id, "abc", {"pages": {"1": {"title": "2階伏図", "slab_legend": legend,
                                                                            "top_notes": notes}}, "unreadable": []})
    await db.commit()
    return project, drawing.id, slab.id


async def test_slab_legend_fix_and_undo(client, async_db_session, test_organization, test_user, auth_cookies):
    """床板の天端の凡例（案 B）: 凡例の値と違う床板を見つける → 推奨つきで聞く（梁の天端の既定と凡例の白が同じ基準）
    → 「凡例の値に直す」→ 床板の天端が 2FL-500 になり疑いが消える → 取り消すと戻り、疑いも戻る"""
    project, drawing_id, slab_id = await _legend_project(async_db_session, test_organization, test_user)
    key = f"slab_legend:fix:{drawing_id}:1:2FL-500"
    data = await _watch(client, project, auth_cookies)
    (row,) = [r for r in data["suspicions"] if r["key"] == key]
    assert row["recommended"] == "fix" and row["fix"]["count"] == 1 and row["convention"] == 18
    assert [o["value"] for o in row["options"]] == ["fix", "as_is", "review"]

    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["fixed"]["count"] == 1 and not [r for r in data["suspicions"] if r["key"] == key]
    lowered = await _member(async_db_session, slab_id)
    assert lowered.properties["input_review"]["level_value_m"] == -0.5 and abs(lowered.pos_z - -0.575) < 1e-9
    assert lowered.is_confirmed is False
    await async_db_session.refresh(project)
    assert project.calculation_stale_at is not None

    fix_id = data["fixes"][0]["id"]
    response = await client.post(_url(project, f"/fixes/{fix_id}/undo"), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    back = await _member(async_db_session, slab_id)
    assert back.properties["input_review"]["level_value_m"] == 0.0 and abs(back.pos_z - -0.075) < 1e-9
    assert [r for r in response.json()["suspicions"] if r["key"] == key]


async def _fill_project(db, organization, user, *, schedule=True):
    """床の候補（2026-11-13・1 階の床の段）: 1 階に床板が無く、基礎梁（天端 1FL-400）で閉じた 2 区画。1 階の小梁 6 本に
    符号の文字の位置（頁を合わせる）、2 階・屋上は床板と大梁（比べる階）。伏図の注記の既定 S15 と符号表の厚さ 150"""
    from src.db.models import MemberSchedule

    project = Project(id=uuid4(), name="床の候補", organization_id=organization.id, created_by=user.id)
    floors = {name: Floor(id=uuid4(), project_id=project.id, name=name, elevation=z)
              for name, z in (("基礎", -0.4), ("1F", 0.0), ("2F", 3.5), ("RF", 7.0))}
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="構造図.pdf", mime="application/pdf", size_bytes=1,
                      page_count=1, path="/nonexistent", content_sha256="abc")
    db.add(project)
    await db.commit()
    db.add_all([*floors.values(), drawing])
    if schedule:
        db.add(MemberSchedule(project_id=project.id, floor_scope="共通", symbol="S15", member_type="SLB", width=0.15))
    await db.commit()

    def page_of(x, y):
        return 0.1 + x / 100.0, 0.9 - y / 100.0

    rows = []
    for name, z0, z1 in (("1F", 0.0, 3.5), ("2F", 3.5, 7.0)):
        for i in range(3):
            for j in range(2):
                rows.append(Member(id=uuid4(), floor_id=floors[name].id, name="C1", type="COL", width=0.8, depth=0.8,
                                   height=z1 - z0, pos_x=i * 6.0, pos_y=j * 6.0, pos_z=(z1 - z0) / 2))
    for name in ("2F", "RF"):
        for i in range(2):
            rows.append(Member(id=uuid4(), floor_id=floors[name].id, name="S15", type="SLB", width=6.0, depth=6.0,
                               height=0.15, pos_x=3.0 + 6.0 * i, pos_y=3.0, pos_z=-0.085))
        for j in range(2):
            rows.append(Member(id=uuid4(), floor_id=floors[name].id, name="G1", type="GIR", width=12.0, depth=0.4,
                               height=0.7, pos_x=6.0, pos_y=6.0 * j, pos_z=-0.36))
    for j in range(2):
        rows.append(Member(id=uuid4(), floor_id=floors["基礎"].id, name="FG1", type="FGB", width=12.0, depth=0.6,
                           height=2.0, pos_x=6.0, pos_y=6.0 * j, pos_z=-1.0))
    for i in range(3):
        rows.append(Member(id=uuid4(), floor_id=floors["基礎"].id, name="FG2", type="FGB", width=0.6, depth=6.0,
                           height=2.0, pos_x=6.0 * i, pos_y=3.0, pos_z=-1.0))
    for x, y, along in [(3, 0, "x"), (9, 0, "x"), (3, 6, "x"), (9, 6, "x"), (0, 3, "y"), (12, 3, "y")]:
        px, py = page_of(x, y)
        width, depth = (6.0, 0.35) if along == "x" else (0.35, 6.0)
        rows.append(Member(id=uuid4(), floor_id=floors["1F"].id, name="b70", type="BEM", width=width, depth=depth,
                           height=0.7, pos_x=x, pos_y=y, pos_z=-0.51, source_drawing_id=drawing.id, source_page=1,
                           ai_extracted={"plan_read": {"input_evidence": {
                               "label": {"x": px + 0.003, "y": py - 0.002, "text": "b70"}}}}))
    db.add_all(rows)
    await db.commit()
    await record_drawing(db, project.id, drawing.id, "abc", {"pages": {
        "1": {"title": "1階伏図", "slab_default": {"symbol": "S15", "text": "スラブは、S15とする。"}},
        "5": {"title": "軸組図（1）", "upstand_notes": ["4.印は、増打ちを示す。"]}}, "unreadable": []})
    await db.commit()
    # 階の行は番号だけ返す（部材の更新の道は取引を巻き戻すので、行の値は失効する）
    return project, {name: floor.id for name, floor in floors.items()}


async def _slabs_on(db, floor_id):
    return list((await db.execute(select(Member).where(Member.floor_id == floor_id, Member.type == "SLB")
                                  .execution_options(populate_existing=True))).scalars().all())


def _row(data, key):
    found = [row for row in data["suspicions"] if row["key"] == key]
    return found[0] if found else None


async def test_floor_fill_create_choose_no_double_relation_and_undo(client, async_db_session, test_organization,
                                                                   test_user, auth_cookies):
    """床の候補: 区画を 1 つ外して作る → 同じ答えの 2 回目は 409 で増えない → 基礎梁と床板の間（軸組図の根拠で
    「つながる」が推奨）→ 増打ちを足す → 増打ちを取り消す → 床板を取り消すと候補が戻る"""
    from types import SimpleNamespace

    # 部材を作る道は、409 で断る時も取引を巻き戻す（試験と API が同じ取引を使うので、行の値が失効する）。番号を先に控える
    project, floors = await _fill_project(async_db_session, test_organization, test_user)
    project = SimpleNamespace(id=project.id)
    row = _row(await _watch(client, project, auth_cookies), "floor_fill:0.000")
    assert row is not None and row["recommended"] == "fix" and row["fix"]["choose"] and len(row["fix"]["create"]) == 2
    keep, skip = row["fix"]["create"]
    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"], "skip": [skip["key"]]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["fixed"]["count"] == 1 and data["fixes"][0]["created"] == 1
    (made,) = await _slabs_on(async_db_session, floors["1F"])
    assert made.name == "S15" and abs(made.height - 0.15) < 1e-9 and made.is_confirmed is False
    assert made.properties["watch_fill"]["part"] == "slab" and made.properties["watch_fill"]["key"] == keep["key"]
    assert abs((made.pos_x or 0) - (keep["x0"] + keep["x1"]) / 2) < 1e-6
    logs = (await async_db_session.execute(select(OperationLog).where(OperationLog.project_id == project.id))).scalars().all()
    assert any(log.action_type == "INSERT" and log.target_id == made.id for log in logs)
    assert (await async_db_session.execute(select(Project.calculation_stale_at).where(Project.id == project.id))
            ).scalar_one() is not None

    again = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                              json={"key": row["key"], "fingerprint": row["fingerprint"], "skip": [skip["key"]]})
    assert again.status_code == 409, again.text
    assert len(await _slabs_on(async_db_session, floors["1F"])) == 1          # 二重に作らない
    left = _row(await _watch(client, project, auth_cookies), "floor_fill:0.000")
    assert left is not None and [c["key"] for c in left["fix"]["create"]] == [skip["key"]]

    data = await _watch(client, project, auth_cookies)
    relation = _row(data, "floor_fill:relation:0.000")
    assert relation is not None and relation["recommended"] == "fix" and "確かめる頁: 5 頁" in relation["evidence"]
    assert not [r for r in data["suspicions"] if r["key"].startswith("slab_tops:")]   # 作った床板は上下の質問に出ない
    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": relation["key"], "fingerprint": relation["fingerprint"]})
    assert response.status_code == 200, response.text
    upstands = list((await async_db_session.execute(select(Member).where(Member.floor_id == floors["基礎"],
                                                                         Member.name == "増打ち"))).scalars().all())
    # 凡例が無い頁なので床板の天端は階の床（下端 -0.15）。増打ちは基礎梁の天端 -0.4 から床板の下端まで 0.25m
    assert len(upstands) == 4 and all(u.type == "FGB" and abs(u.height - 0.25) < 1e-6 for u in upstands)
    assert all(u.properties["watch_fill"]["part"] == "upstand" for u in upstands)
    assert _row(response.json(), "floor_fill:relation:0.000") is None

    fixes = response.json()["fixes"]
    undone = await client.post(_url(project, f"/fixes/{fixes[0]['id']}/undo"), cookies=auth_cookies)
    assert undone.status_code == 200, undone.text
    assert not (await async_db_session.execute(select(Member).where(Member.name == "増打ち",
                                                                     Member.floor_id == floors["基礎"]))).scalars().all()
    undone = await client.post(_url(project, f"/fixes/{fixes[1]['id']}/undo"), cookies=auth_cookies)
    assert undone.status_code == 200, undone.text
    assert await _slabs_on(async_db_session, floors["1F"]) == []
    back = _row(undone.json(), "floor_fill:0.000")
    assert back is not None and len(back["fix"]["create"]) == 2


async def test_floor_fill_undo_refused_after_a_person_changed_it_and_thickness_is_asked(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """作った後に人が変えた床板があれば取り消さない（何も消さずに 409）。厚さが読めない時は入れないと作らない"""
    from types import SimpleNamespace

    # 部材の更新の道は取引を巻き戻すので、試験の用意した行の値が失効する。番号を先に控える
    organization, user = SimpleNamespace(id=test_organization.id), SimpleNamespace(id=test_user.id)
    project, floors = await _fill_project(async_db_session, organization, user)
    project = SimpleNamespace(id=project.id)
    row = _row(await _watch(client, project, auth_cookies), "floor_fill:0.000")
    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    fix_id = response.json()["fixes"][0]["id"]
    slab = (await _slabs_on(async_db_session, floors["1F"]))[0]
    patched = await client.patch(f"/api/members/{slab.id}", cookies=auth_cookies,
                                 json={"changes": {"name": "S18"}, "expected": {"name": "S15"}})
    assert patched.status_code == 200, patched.text
    refused = await client.post(_url(project, f"/fixes/{fix_id}/undo"), cookies=auth_cookies)
    assert refused.status_code == 409, refused.text
    assert len(await _slabs_on(async_db_session, floors["1F"])) == 2

    other, other_floors = await _fill_project(async_db_session, organization, user, schedule=False)
    other = SimpleNamespace(id=other.id)
    row = _row(await _watch(client, other, auth_cookies), "floor_fill:0.000")
    assert row["recommended"] is None and row["fix"]["thickness_required"] is True
    missing = await client.post(_url(other, "/fixes"), cookies=auth_cookies,
                                json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert missing.status_code == 422, missing.text
    response = await client.post(_url(other, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"], "thickness_m": 0.2})
    assert response.status_code == 200, response.text
    assert all(abs(s.height - 0.2) < 1e-9 for s in await _slabs_on(async_db_session, other_floors["1F"]))


async def test_floor_fill_mark_is_server_only_and_undo_refused_after_a_person_reclassified_it(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """作った印は画面から消せない・付けられない。寸法と位置が同じでも、作った後に人が区分（底の扱い）を変えた床板が
    あれば取り消さない（人の判断を黙って消さない・レビューの指摘 2026-11-13）。床の候補の鍵で、もう出ていない疑いは
    409（その理由の文）、値を入れて直す答えは 422"""
    from types import SimpleNamespace

    organization, user = SimpleNamespace(id=test_organization.id), SimpleNamespace(id=test_user.id)
    project, floors = await _fill_project(async_db_session, organization, user)
    project = SimpleNamespace(id=project.id)
    row = _row(await _watch(client, project, auth_cookies), "floor_fill:0.000")
    valued = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                               json={"key": row["key"], "fingerprint": row["fingerprint"], "value_m": 0.1})
    assert valued.status_code == 422, valued.text
    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    fix_id = response.json()["fixes"][0]["id"]
    gone = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                             json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert gone.status_code == 409 and "出ていません" in gone.json()["error"]["message"], gone.text

    slab = (await _slabs_on(async_db_session, floors["1F"]))[0]
    mark = slab.properties["watch_fill"]
    stripped = await client.patch(f"/api/members/{slab.id}", cookies=auth_cookies, json={
        "changes": {"properties": {"watch_fill": None}}, "expected": {"properties": {"watch_fill": mark}}})
    assert stripped.status_code == 200, stripped.text
    assert all(s.properties.get("watch_fill") for s in await _slabs_on(async_db_session, floors["1F"]))
    forged = await client.post(f"/api/floors/{floors['2F']}/members", cookies=auth_cookies, json={
        "type": "SLB", "name": "S15", "width": 1.0, "depth": 1.0, "height": 0.15, "pos_x": 20.0, "pos_y": 20.0,
        "pos_z": -0.075, "properties": {"watch_fill": {"part": "slab", "key": "偽"}}})
    assert forged.status_code == 200, forged.text
    made = (await async_db_session.execute(select(Member).where(Member.id == forged.json()["id"])
                                           .execution_options(populate_existing=True))).scalar_one()
    assert "watch_fill" not in (made.properties or {})

    # 底の扱いだけを変える（寸法・位置・名前は同じ）→ 取り消しは何も消さずに断る
    reclassified = await client.patch(f"/api/members/{slab.id}", cookies=auth_cookies, json={
        "changes": {"bottom_face_policy": "include"}, "expected": {"bottom_face_policy": None}})
    assert reclassified.status_code == 200, reclassified.text
    refused = await client.post(_url(project, f"/fixes/{fix_id}/undo"), cookies=auth_cookies)
    assert refused.status_code == 409 and "確かめられた" in refused.json()["error"]["message"], refused.text
    assert len(await _slabs_on(async_db_session, floors["1F"])) == 2
