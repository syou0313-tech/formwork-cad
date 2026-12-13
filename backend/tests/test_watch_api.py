"""見張り（見落としの疑い）の API（2026-11-12・計画の追記 9）。

  GET /api/projects/{id}/watch          … 疑い・確かめた項目・合計（読むだけ）
  PUT /api/projects/{id}/watch/answers  … 答えと区切りの値の上書き（書く入口はここだけ）

守りたいこと:
- 見張りは数量も設定も変えない。答えは面積を変えず、操作の記録に残す
- 部材が変わった後の古い画面の答え（指紋が違う）・選択肢の外・理由の無い区切りの値の上書きは断る
- 案件の設定の更新（PUT /api/projects/{id}）からは答えを書けない・消せない（古い写しで戻らない）
- 承認済みの案件には答えられない。積算準備と確定前の確認に、片付いていない疑いが出る（止めない）
"""
from uuid import uuid4

from sqlalchemy import select

from src.db.models import Floor, Member, OperationLog, Project
from src.services.watches import SETTING_ANSWERS

SPAN = 6.0
LEVELS = (("1F", 0.0), ("2F", 4.0), ("RF", 8.0))


# この試験の建物は基礎を入れていない（床の見張りの試験）。柱の置かれ方の問い（最下階の柱・基礎柱）は
# test_watch_lowest_columns.py で見るので、ここでは「柱は階の床から」の設定で出さない（2026-11-14）
NO_COLUMN_QUESTIONS = {"lowest_column_bottom": "floor"}


async def _project(db, organization, user, *, first_floor_slabs=False, settings=None):
    """3×2 の柱の格子の 2 階建て。1 階の床板は既定で無い（見張りが気づく形）"""
    project = Project(id=uuid4(), name="見張り", organization_id=organization.id, created_by=user.id,
                      settings={**NO_COLUMN_QUESTIONS, **(settings or {})})
    floors = {name: Floor(id=uuid4(), project_id=project.id, name=name, elevation=z) for name, z in LEVELS}
    db.add_all([project, *floors.values()])
    await db.commit()
    members = []
    for (name, z), (_, z_next) in zip(LEVELS, LEVELS[1:]):
        for i in range(4):
            for j in range(3):
                members.append(Member(id=uuid4(), floor_id=floors[name].id, name="C1", type="COL", width=0.6,
                                      depth=0.6, height=z_next - z, pos_x=i * SPAN, pos_y=j * SPAN,
                                      pos_z=(z_next - z) / 2))
    for name, _ in LEVELS:
        if name == "1F" and not first_floor_slabs:
            continue
        for i in range(3):
            for j in range(2):
                members.append(Member(id=uuid4(), floor_id=floors[name].id, name="S1", type="SLB", width=SPAN,
                                      depth=SPAN, height=0.15, pos_x=(i + 0.5) * SPAN, pos_y=(j + 0.5) * SPAN,
                                      pos_z=-0.075))
    for name, _ in LEVELS:   # 床を受ける大梁（天端が階の高さ）。梁も床板も無い高さは比べないため
        for j in range(3):
            members.append(Member(id=uuid4(), floor_id=floors[name].id, name="G1", type="GIR", width=3 * SPAN,
                                  depth=0.4, height=0.7, pos_x=1.5 * SPAN, pos_y=j * SPAN, pos_z=-0.35))
    # 有るはずの物（段 2）: 外周の壁（柱の間・梁の下まで）・階段・屋上のパラペット。そろった建物にしておく
    for (name, z), (_, z_next) in zip(LEVELS, LEVELS[1:]):
        h = z_next - z - 0.7
        bays = [((i + 0.5) * SPAN, y, SPAN - 0.6, 0.2) for i in range(3) for y in (0, 2 * SPAN)]
        bays += [(x, (j + 0.5) * SPAN, 0.2, SPAN - 0.6) for j in range(2) for x in (0, 3 * SPAN)]
        members += [Member(id=uuid4(), floor_id=floors[name].id, name="W1", type="WAL", width=w, depth=d, height=h,
                           pos_x=x, pos_y=y, pos_z=h / 2) for x, y, w, d in bays]
        members.append(Member(id=uuid4(), floor_id=floors[name].id, name="ST", type="STR", width=1.2, depth=5.0,
                              height=z_next - z, pos_x=3.0, pos_y=3.0, pos_z=(z_next - z) / 2))
    members.append(Member(id=uuid4(), floor_id=floors["RF"].id, name="PA", type="PAR", width=3 * SPAN, depth=0.15,
                          height=0.6, pos_x=1.5 * SPAN, pos_y=0.0, pos_z=0.3))
    db.add_all(members)
    await db.commit()
    return project


def _url(project, tail=""):
    return f"/api/projects/{project.id}/watch{tail}"


async def _first(client, project, cookies):
    response = await client.get(_url(project), cookies=cookies)
    assert response.status_code == 200, response.text
    return response.json()


async def test_get_lists_the_missing_first_floor_and_changes_nothing(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    data = await _first(client, project, auth_cookies)
    assert [row["location"]["floors"] for row in data["suspicions"]] == [["1F"]]
    row = data["suspicions"][0]
    assert row["state"] == "unanswered" and row["fingerprint"] and row["recommended"] == "add"
    assert {o["value"] for o in row["options"]} == {"add", "void", "ground", "separate"}
    assert 0 < row["low_m2"] <= row["high_m2"]
    assert {c["result"] for c in data["checks"] if c["watch"] == "floor_coverage"} == {"suspect", "ok"}
    assert data["totals"]["unresolved"] == 1
    assert data["words"] == {"drawings": 0, "read": 0, "unread": 0, "failed": 0, "wall_stale": 0, "unreadable_pages": 0}
    await async_db_session.refresh(project)
    assert not (project.settings or {}).get(SETTING_ANSWERS)


async def test_complete_project_has_no_suspicion(client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user, first_floor_slabs=True)
    data = await _first(client, project, auth_cookies)
    assert data["suspicions"] == [] and data["totals"]["count"] == 0


async def test_answer_resolves_writes_a_condition_and_is_logged(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    row = (await _first(client, project, auth_cookies))["suspicions"][0]
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": row["key"], "answer": "separate", "reason": "別工事", "fingerprint": row["fingerprint"]}]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["suspicions"][0]["state"] == "answered" and data["suspicions"][0]["resolved"]
    assert data["totals"]["unresolved"] == 0 and "別途" in data["conditions"][0]
    await async_db_session.refresh(project)
    saved = project.settings[SETTING_ANSWERS][row["key"]]
    assert saved["answer"] == "separate" and saved["reason"] == "別工事" and saved["fingerprint"] == row["fingerprint"]
    logs = (await async_db_session.execute(select(OperationLog).where(
        OperationLog.project_id == project.id))).scalars().all()
    assert any(log.action_type == "SETTINGS_UPDATE" and SETTING_ANSWERS in (log.new_value or {}) for log in logs)
    # 答えを外す
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies,
                                json={"answers": [{"key": row["key"], "answer": None}]})
    assert response.status_code == 200 and response.json()["totals"]["unresolved"] == 1


async def test_stale_unknown_or_invalid_answers_are_refused(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    row = (await _first(client, project, auth_cookies))["suspicions"][0]
    cases = [
        ({"key": row["key"], "answer": "separate", "fingerprint": "old"}, 409),
        ({"key": "floor_coverage:99.000", "answer": "separate", "fingerprint": row["fingerprint"]}, 409),
        ({"key": row["key"], "answer": "nothing", "fingerprint": row["fingerprint"]}, 422),
        ({"key": row["key"], "answer": "separate"}, 422),                       # 指紋が無い
        ({"key": "threshold:flag_min_m2", "answer": 50}, 422),                   # 理由が無い
        ({"key": "threshold:flag_min_m2", "answer": -1, "reason": "x"}, 422),    # 範囲の外
        ({"key": "threshold:no_such", "answer": 1, "reason": "x"}, 422),
    ]
    for answer, expected in cases:
        response = await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [answer]})
        assert response.status_code == expected, (answer, response.text)
    await async_db_session.refresh(project)
    assert not (project.settings or {}).get(SETTING_ANSWERS)


async def test_threshold_override_with_a_reason_changes_the_judgement(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": "threshold:flag_min_m2", "answer": 10000, "reason": "小さな建物なので大きい不足だけを見る"}]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["suspicions"] == [] and data["thresholds"]["flag_min_m2"] == 10000


async def test_project_settings_update_cannot_write_or_drop_answers(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    row = (await _first(client, project, auth_cookies))["suspicions"][0]
    await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": row["key"], "answer": "separate", "fingerprint": row["fingerprint"]}]})
    await async_db_session.refresh(project)
    saved = project.settings[SETTING_ANSWERS]
    for sent in ({SETTING_ANSWERS: {}}, {SETTING_ANSWERS: {row["key"]: {"answer": "ground"}}}, {"safety_factor": 1.1}):
        response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies, json={"settings": sent})
        assert response.status_code == 200, response.text
        await async_db_session.refresh(project)
        assert project.settings[SETTING_ANSWERS] == saved, sent


async def test_approved_project_refuses_answers(client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user, settings={"status": "approved"})
    row = (await _first(client, project, auth_cookies))["suspicions"][0]
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": row["key"], "answer": "separate", "fingerprint": row["fingerprint"]}]})
    assert response.status_code == 409, response.text


async def test_readiness_and_scope_review_show_unresolved_suspicions_without_blocking(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    response = await client.get(f"/api/projects/{project.id}/readiness", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    data = response.json()
    item = next(i for i in data["items"] if i["key"] == "watch_suspicions")
    assert item["level"] == "warning" and item["count"] == 1 and "見込み" in item["hint_ja"]
    issues = {i["code"]: i for i in data["calculation_scope"]["issues"]}
    assert issues["WATCH_SUSPICIONS_UNRESOLVED"]["level"] == "review"
    assert data["calculation_scope"]["watch"]["totals"]["unresolved"] == 1


async def test_watch_failure_is_reported_without_breaking_readiness(
        client, async_db_session, test_organization, test_user, auth_cookies, monkeypatch):
    """案件の入力（図面の記録）が読めない時は、見張り全体を流せなかったと出す（積算準備は止めない）"""
    from src.services.watches import service

    def broken(*args, **kwargs):
        raise RuntimeError("壊れた記録")

    monkeypatch.setattr(service, "current_records", broken)
    project = await _project(async_db_session, test_organization, test_user)
    response = await client.get(f"/api/projects/{project.id}/readiness", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    item = next(i for i in response.json()["items"] if i["key"] == "watch_suspicions")
    assert item["level"] == "warning" and item["label_ja"] == "見落としの疑いを確かめられませんでした"
    data = await _first(client, project, auth_cookies)
    assert data["error"] == "RuntimeError" and "見張りを流せませんでした" in data["checks"][0]["detail"]


async def test_one_broken_watch_does_not_stop_the_others_and_is_named_in_readiness(
        client, async_db_session, test_organization, test_user, auth_cookies, monkeypatch):
    """1 つの見張りが落ちても、ほかの見張りは流れる（2026-11-21・C0 (4)）。落ちた見張りと、その結果を使う見張りは
    確かめた項目と failed_watches に名前で残り、積算準備は「疑いなし」と出さない"""
    from src.services.watches import service

    project = await _project(async_db_session, test_organization, test_user)
    whole = await _first(client, project, auth_cookies)
    assert whole["failed_watches"] == []

    def broken(*args, **kwargs):
        raise RuntimeError("壊れた見張り")

    monkeypatch.setattr(service, "floor_coverage", broken)
    data = await _first(client, project, auth_cookies)
    assert "error" not in data
    assert [(f["watch"], f["error"], f["skipped_by"]) for f in data["failed_watches"]] == [
        ("floor_coverage", "RuntimeError", None), ("floor_fill", None, "floor_coverage"),
        ("slab_tops", None, "floor_fill")]
    skipped = {c["watch"]: c["detail"] for c in data["checks"] if c["result"] == "skipped"}
    assert "流せませんでした（RuntimeError）" in skipped["floor_coverage"]
    assert "「床の網羅」を流せなかった" in skipped["floor_fill"]
    # ほかの見張りの確かめた項目は、落ちる前と同じに残る（落ちた 3 つの分だけ減る）
    others = {c["watch"] for c in whole["checks"]} - {"floor_coverage", "floor_fill", "slab_tops"}
    assert others and others <= {c["watch"] for c in data["checks"]}
    assert data["words"] == whole["words"] and data["overcount"] == whole["overcount"]

    response = await client.get(f"/api/projects/{project.id}/readiness", cookies=auth_cookies)
    item = next(i for i in response.json()["items"] if i["key"] == "watch_suspicions")
    assert item["level"] == "warning" and item["label_ja"] == "見落としの疑いを一部確かめられませんでした"
    assert "確かめられなかった見張り 3 件（床の網羅・床の候補・梁と床板の上下）" in item["hint_ja"]
    # 承認の記録にも名前が残る
    assert [f["watch"] for f in response.json()["calculation_scope"]["watch"]["failed_watches"]] == [
        "floor_coverage", "floor_fill", "slab_tops"]


async def test_answers_of_vanished_suspicions_can_be_removed_and_are_tidied(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    row = (await _first(client, project, auth_cookies))["suspicions"][0]
    await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": row["key"], "answer": "add", "fingerprint": row["fingerprint"]}]})
    # 1 階の床板を足すと、疑いは消える。前の答えは外せる
    floor = (await async_db_session.execute(select(Floor).where(
        Floor.project_id == project.id, Floor.name == "1F"))).scalar_one()
    async_db_session.add_all([Member(id=uuid4(), floor_id=floor.id, name="S1", type="SLB", width=SPAN, depth=SPAN,
                                     height=0.15, pos_x=(i + 0.5) * SPAN, pos_y=(j + 0.5) * SPAN, pos_z=-0.075)
                              for i in range(3) for j in range(2)])
    await async_db_session.commit()
    assert (await _first(client, project, auth_cookies))["suspicions"] == []
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies,
                                json={"answers": [{"key": row["key"], "answer": None}]})
    assert response.status_code == 200, response.text
    await async_db_session.refresh(project)
    assert not (project.settings or {}).get(SETTING_ANSWERS)
    # 今の疑いに無い答えは、ほかの答えを保存した時に片付く（区切りの値の上書きは残る）
    project.settings = {**(project.settings or {}), SETTING_ANSWERS: {"floor_coverage:9.000": {"answer": "void"}}}
    await async_db_session.commit()
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": "threshold:small_m2", "answer": 5, "reason": "小さな穴も聞く"}]})
    assert response.status_code == 200, response.text
    await async_db_session.refresh(project)
    assert list(project.settings[SETTING_ANSWERS]) == ["threshold:small_m2"]


async def test_read_words_dispatches_once_and_reuses_a_running_task(
        client, async_db_session, test_organization, test_user, auth_cookies, monkeypatch):
    """図面の文字を読む処理を頼む（AI を使わない）。待ち・実行中なら同じ処理を返す。頼めなければ 503 で行は失敗にする"""
    from src.db.models import BackgroundTask, TaskStatus
    from src.tasks import watch_tasks

    sent = []
    monkeypatch.setattr(watch_tasks.read_drawing_words_task, "apply_async",
                        lambda args, task_id: sent.append((args, task_id)))
    project = await _project(async_db_session, test_organization, test_user)
    first = await client.post(_url(project, "/read-words"), cookies=auth_cookies)
    assert first.status_code == 202, first.text
    assert first.json()["started"] is True and len(sent) == 1 and sent[0][0][0] == str(project.id)
    again = await client.post(_url(project, "/read-words"), cookies=auth_cookies)
    assert again.status_code == 202 and again.json()["started"] is False
    assert again.json()["task_id"] == first.json()["task_id"] and len(sent) == 1

    def refuse(args, task_id):
        raise RuntimeError("broker unavailable")

    task = await async_db_session.get(BackgroundTask, __import__("uuid").UUID(first.json()["task_id"]))
    task.status = TaskStatus.COMPLETED
    await async_db_session.commit()
    monkeypatch.setattr(watch_tasks.read_drawing_words_task, "apply_async", refuse)
    failed = await client.post(_url(project, "/read-words"), cookies=auth_cookies)
    assert failed.status_code == 503, failed.text
    rows = (await async_db_session.execute(select(BackgroundTask).where(
        BackgroundTask.name == f"watch-words-{project.id}").order_by(BackgroundTask.created_at))).scalars().all()
    assert rows[-1].status == TaskStatus.FAILED


async def test_read_words_records_cues_and_project_settings_update_cannot_touch_them(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """読んだ手がかりは案件の設定の保護するキーに残る（画面の古い写しで消えない）。見張りは手がかりで比べる"""
    from src.db.models import Drawing
    from src.services.watches.drawing_words import SETTING_WORDS, record_drawing

    project = await _project(async_db_session, test_organization, test_user, first_floor_slabs=True)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="構造図.pdf", mime="application/pdf", size_bytes=1,
                      page_count=2, path="/nonexistent", content_sha256="abc",
                      page_roles=[{"page": 1, "role": "FLOOR_PLAN", "title": "1階伏図", "floor_label": "1F"}])
    async_db_session.add(drawing)
    await async_db_session.commit()
    await record_drawing(async_db_session, project.id, drawing.id, "abc",
                         {"pages": {"2": {"cues": ["elevator"], "title": "2階伏図"}}, "unreadable": [1]})
    await async_db_session.commit()
    data = await _first(client, project, auth_cookies)
    assert data["words"]["read"] == 1 and data["words"]["unreadable_pages"] == 1
    assert "expected_elevator" in {row["kind"] for row in data["suspicions"]}
    await async_db_session.refresh(project)
    saved = project.settings[SETTING_WORDS]
    for sent in ({SETTING_WORDS: {}}, {"safety_factor": 1.1}):
        response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies, json={"settings": sent})
        assert response.status_code == 200, response.text
        await async_db_session.refresh(project)
        assert project.settings[SETTING_WORDS] == saved, sent
        # 記録量（2026-11-18・残作業 03）: 応答の設定には大きな手がかりの記録を入れない。ほかの設定は返す
        assert SETTING_WORDS not in response.json()["settings"], sent
    assert response.json()["settings"]["safety_factor"] == 1.1
    opened = await client.get(f"/api/projects/{project.id}", cookies=auth_cookies)
    assert opened.status_code == 200, opened.text
    assert SETTING_WORDS not in opened.json()["settings"]
    assert opened.json()["settings"]["safety_factor"] == 1.1
    # 画面が受け取った設定をそのまま送り返しても、DB の記録は残る
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": opened.json()["settings"]})
    assert response.status_code == 200, response.text
    await async_db_session.refresh(project)
    assert project.settings[SETTING_WORDS] == saved


async def test_watches_leave_out_wall_bands_read_with_old_materials_and_offer_to_read_again(
        client, async_db_session, test_organization, test_user, auth_cookies, monkeypatch):
    """使う側の鮮度（2026-11-18 残作業 03 §4 の 1）: 壁の帯を読んだ後に符号表が変わったら、見張りはその図面の壁の帯を
    使わず（文字の手がかりは使う）、「壁の帯の材料」の項目と数を出す。DB の記録は変えない。材料が今と同じなら使う"""
    from src.db.models import Drawing, MemberSchedule
    from src.services.wall_bands import schedule_from_rows
    from src.services.watches import service as watch_service
    from src.services.watches.drawing_words import SETTING_WORDS, record_drawing, wall_basis

    project = await _project(async_db_session, test_organization, test_user, first_floor_slabs=True)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="構造図.pdf", mime="application/pdf", size_bytes=1,
                      page_count=2, path="/nonexistent", content_sha256="abc")
    async_db_session.add(drawing)
    await async_db_session.commit()
    bands = {"version": 1, "status": "ok", "bands": [{"symbol": "W18"}]}
    # 今の材料（取込の部材は図面に結び付いていない・符号表は空）で読んだ記録
    await record_drawing(async_db_session, project.id, drawing.id, "abc",
                         {"pages": {"2": {"cues": ["elevator"], "title": "2階伏図", "wall_bands": bands}},
                          "unreadable": [], "wall_basis": wall_basis({}, schedule_from_rows([]))})
    await async_db_session.commit()
    seen: list[dict] = []
    original = watch_service.beam_tops

    def spy(drawings, records, *args, **kwargs):
        seen.append(records)
        return original(drawings, records, *args, **kwargs)

    monkeypatch.setattr(watch_service, "beam_tops", spy)
    data = await _first(client, project, auth_cookies)
    assert data["words"]["read"] == 1 and data["words"]["wall_stale"] == 0
    assert "wall_bands_basis" not in {row["watch"] for row in data["checks"]}
    assert seen[-1][str(drawing.id)]["pages"]["2"]["wall_bands"] == bands

    # 読んだ後に符号表に壁を足した → 鍵が違うので、帯を外して知らせる
    async_db_session.add(MemberSchedule(id=uuid4(), project_id=project.id, floor_scope="共通", symbol="W18",
                                        member_type="WAL", width=0.18))
    await async_db_session.commit()
    data = await _first(client, project, auth_cookies)
    assert data["words"]["read"] == 1 and data["words"]["wall_stale"] == 1
    check = next(row for row in data["checks"] if row["watch"] == "wall_bands_basis")
    assert check["result"] == "skipped" and "図面の文字を読む" in check["detail"]
    used = seen[-1][str(drawing.id)]
    assert "wall_bands" not in used["pages"]["2"] and used["pages"]["2"]["cues"] == ["elevator"]
    words_check = next(row for row in data["checks"] if row["watch"] == "drawing_words")
    assert words_check["result"] == "ok"
    await async_db_session.refresh(project)
    assert project.settings[SETTING_WORDS][str(drawing.id)]["pages"]["2"]["wall_bands"] == bands   # DB はそのまま


async def test_read_words_does_not_reuse_a_task_that_reads_only_an_uploaded_drawing(
        client, async_db_session, test_organization, test_user, auth_cookies, monkeypatch):
    """図面を保管した時の仕事（その図面だけを読む）が動いていても、「図面の文字を読む」は全部を読む仕事を新しく頼む"""
    from src.db.models import BackgroundTask, TaskStatus
    from src.tasks import watch_tasks

    sent = []
    monkeypatch.setattr(watch_tasks.read_drawing_words_task, "apply_async",
                        lambda args, task_id: sent.append(args))
    project = await _project(async_db_session, test_organization, test_user)
    async_db_session.add(BackgroundTask(organization_id=test_organization.id, name=f"watch-words-{project.id}-upload",
                                        status=TaskStatus.RUNNING, result={"progress": 10}))
    await async_db_session.commit()
    response = await client.post(_url(project, "/read-words"), cookies=auth_cookies)
    assert response.status_code == 202 and response.json()["started"] is True
    assert sent == [(str(project.id), response.json()["task_id"], None)]


async def test_partial_watch_failure_does_not_discard_saved_answers(
        client, async_db_session, test_organization, test_user, auth_cookies, monkeypatch):
    from src.services.watches import service

    project = await _project(async_db_session, test_organization, test_user)
    key = "floor_coverage:9.000"
    project.settings = {**(project.settings or {}), SETTING_ANSWERS: {key: {"answer": "void"}}}
    await async_db_session.commit()

    def broken(*args, **kwargs):
        raise RuntimeError("壊れた見張り")

    monkeypatch.setattr(service, "floor_coverage", broken)
    response = await client.put(_url(project, "/answers"), cookies=auth_cookies, json={"answers": [
        {"key": "threshold:small_m2", "answer": 5, "reason": "小さな穴も聞く"}]})
    assert response.status_code == 200 and response.json()["failed_watches"]
    await async_db_session.refresh(project)
    assert project.settings[SETTING_ANSWERS][key] == {"answer": "void"}
