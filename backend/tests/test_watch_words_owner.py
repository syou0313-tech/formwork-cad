"""図面の文字を読む依頼の所有と保存の直前の照合（2026-11-18・残作業 03 §4 の 3 の前半）。

取込の後に読み直しを頼む合図（§4 の 3 の後半）を入れる前に、古い仕事の遅い保存で新しい記録を上書きしないことを守る。

守りたいこと:
- 新しく頼んだ時だけ、対象の図面の最新の依頼をその仕事に書き換える。同じ仕事を返す時は変えない
- 図面ごとの最新の依頼でない仕事の成功も失敗も、記録に残さない（旧読取中の新依頼・新結果の後の旧成功・旧失敗）。
  全部を読む古い仕事は、後の依頼に渡した図面だけを断り、ほかの図面は残す
- 一部の図面を後の依頼に渡した全部を読む仕事は、「図面の文字を読む」で返さない（新しく頼む）
- 読んでいる間に消えた・差し替わった図面には残さない
- 頼めなかった時は、待ちの行だけを失敗にする（処理担当がもう動かした行を失敗に戻さない）。失敗にした時は、その仕事が
  持つ最新の依頼を頼む前の仕事へ戻す（動いている前の仕事の結果を残せる。前が無ければ外す）
- API の接続（REPEATABLE READ）で、案件の行の鍵を待つ間に他が案件を書いても、頼み直して受け付ける
- 最新の依頼の記録は案件の応答に出ず、案件の設定の保存で書けない・消せない
"""
import asyncio
import threading
from uuid import UUID, uuid4

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.db.models import BackgroundTask, Drawing, Project, TaskStatus
from src.services.watches.drawing_words import SETTING_OWNERS, SETTING_WORDS, record_drawing, start_reading


async def _project(db, organization, user, drawings=("A", "B")):
    project = Project(id=uuid4(), name="依頼の所有", organization_id=organization.id, created_by=user.id,
                      settings={"safety_factor": 1.0})
    db.add(project)
    await db.commit()
    rows = {}
    for name in drawings:
        rows[name] = Drawing(id=uuid4(), project_id=project.id, filename=f"{name}.pdf", mime="application/pdf",
                             size_bytes=1, page_count=1, path="/nonexistent", content_sha256=f"sha-{name}")
    db.add_all(rows.values())
    await db.commit()
    return project, rows


def _capture(monkeypatch):
    from src.tasks import watch_tasks

    sent = []
    monkeypatch.setattr(watch_tasks.read_drawing_words_task, "apply_async",
                        lambda args, task_id: sent.append(args))
    return sent


async def _settings(db, project):
    return (await db.execute(select(Project.settings).where(Project.id == project.id)
                             .execution_options(populate_existing=True))).scalar_one()


def _record(tag):
    return {"pages": {"1": {"title": tag}}, "unreadable": []}


async def test_older_task_results_never_overwrite_a_newer_request(
        async_db_session, test_organization, test_user, monkeypatch):
    """全部を読む古い仕事 T1 が動いている間に図面 A だけの依頼 T2 が来る。T1 の A は成功も失敗も残さず、B は残す。
    T2 の結果の後に T1 が遅れて成功・失敗しても、T2 の記録はそのまま"""
    db = async_db_session
    sent = _capture(monkeypatch)
    project, rows = await _project(db, test_organization, test_user)
    a, b = str(rows["A"].id), str(rows["B"].id)
    t1, started = await start_reading(db, project.id, test_organization.id)
    assert started and sent[-1] == (str(project.id), str(t1.id), None)
    assert (await _settings(db, project))[SETTING_OWNERS] == {a: str(t1.id), b: str(t1.id)}
    t1.status = TaskStatus.RUNNING
    await db.commit()

    t2, started = await start_reading(db, project.id, test_organization.id, [a])
    assert started and t2.id != t1.id
    owners = (await _settings(db, project))[SETTING_OWNERS]
    assert owners == {a: str(t2.id), b: str(t1.id)}

    # 旧読取中の新依頼: T1 の A は断る、B は残す
    assert await record_drawing(db, project.id, a, "sha-A", _record("T1"), task_id=str(t1.id)) is False
    assert await record_drawing(db, project.id, b, "sha-B", _record("T1"), task_id=str(t1.id)) is True
    await db.commit()
    # 新結果の後の旧成功・旧失敗
    assert await record_drawing(db, project.id, a, "sha-A", _record("T2"), task_id=str(t2.id)) is True
    await db.commit()
    assert await record_drawing(db, project.id, a, "sha-A", _record("T1 遅い成功"), task_id=str(t1.id)) is False
    assert await record_drawing(db, project.id, a, "sha-A", {"error": "古い失敗", "pages": {}, "unreadable": []},
                                task_id=str(t1.id)) is False
    await db.commit()
    words = (await _settings(db, project))[SETTING_WORDS]
    assert words[a]["pages"]["1"]["title"] == "T2" and "error" not in words[a]
    assert words[b]["pages"]["1"]["title"] == "T1"
    # 所有の記録は保存で変わらない（次の古い仕事も断れる）
    assert (await _settings(db, project))[SETTING_OWNERS] == {a: str(t2.id), b: str(t1.id)}


async def test_full_reading_is_reused_only_while_it_owns_every_drawing(
        async_db_session, test_organization, test_user, monkeypatch):
    """全部の図面の最新の依頼が待ち・実行中の T1 なら返す（所有は変えない）。A を後の依頼に渡した T1 は返さず、
    新しい T3 がすべてを持つ。その後の T1 の B の保存も断る"""
    db = async_db_session
    sent = _capture(monkeypatch)
    project, rows = await _project(db, test_organization, test_user)
    a, b = str(rows["A"].id), str(rows["B"].id)
    t1, _ = await start_reading(db, project.id, test_organization.id)
    again, started = await start_reading(db, project.id, test_organization.id)
    assert started is False and again.id == t1.id and len(sent) == 1
    assert (await _settings(db, project))[SETTING_OWNERS] == {a: str(t1.id), b: str(t1.id)}

    t2, _ = await start_reading(db, project.id, test_organization.id, [a])
    t3, started = await start_reading(db, project.id, test_organization.id)
    assert started is True and t3.id not in (t1.id, t2.id) and len(sent) == 3
    assert (await _settings(db, project))[SETTING_OWNERS] == {a: str(t3.id), b: str(t3.id)}
    assert await record_drawing(db, project.id, b, "sha-B", _record("T1"), task_id=str(t1.id)) is False
    assert await record_drawing(db, project.id, b, "sha-B", _record("T3"), task_id=str(t3.id)) is True
    await db.commit()


async def test_vanished_or_replaced_drawings_are_not_recorded(
        async_db_session, test_organization, test_user, monkeypatch):
    """読んでいる間に図面が消えた・中身が差し替わった時は残さない。消えた図面の所有と記録は、次の保存で片付く"""
    db = async_db_session
    _capture(monkeypatch)
    project, rows = await _project(db, test_organization, test_user, drawings=("A", "B", "C"))
    a, b, c = (str(rows[n].id) for n in "ABC")
    t1, _ = await start_reading(db, project.id, test_organization.id)
    assert await record_drawing(db, project.id, a, "sha-A", _record("A"), task_id=str(t1.id)) is True
    await db.commit()
    await db.execute(update(Drawing).where(Drawing.id == rows["B"].id).values(content_sha256="sha-B2"))
    await db.delete(rows["A"])
    await db.commit()
    assert await record_drawing(db, project.id, b, "sha-B", _record("B 古い中身"), task_id=str(t1.id)) is False
    assert await record_drawing(db, project.id, a, "sha-A", _record("A 消えた"), task_id=str(t1.id)) is False
    assert await record_drawing(db, project.id, c, "sha-C", _record("C"), task_id=str(t1.id)) is True
    await db.commit()
    settings = await _settings(db, project)
    assert set(settings[SETTING_WORDS]) == {c}
    assert settings[SETTING_OWNERS] == {b: str(t1.id), c: str(t1.id)}


async def test_records_from_requests_before_owners_existed_are_kept(
        async_db_session, test_organization, test_user):
    """所有の記録が無い図面（この仕組みの前に頼んだ仕事・公開中の行）は、今までどおり残す"""
    db = async_db_session
    project, rows = await _project(db, test_organization, test_user, drawings=("A",))
    assert await record_drawing(db, project.id, rows["A"].id, "sha-A", _record("前の仕事"),
                                task_id=str(uuid4())) is True
    await db.commit()
    settings = await _settings(db, project)
    assert SETTING_OWNERS not in settings and settings[SETTING_WORDS][str(rows["A"].id)]["pages"]["1"]["title"] == "前の仕事"


def _run_in_thread(coro_factory):
    """同期の apply_async の中から、別の接続で DB を書く（処理担当が先に動いた状況を作る）"""
    errors = []

    def target():
        try:
            asyncio.run(coro_factory())
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    thread = threading.Thread(target=target)
    thread.start()
    thread.join()
    if errors:
        raise errors[0]


async def test_failed_dispatch_only_fails_a_waiting_row(
        async_db_session, test_organization, test_user, monkeypatch):
    """送る時に例外になっても、処理担当がもう受け取って動かした行は失敗に戻さない（待ちの行だけ失敗にする）"""
    from src.tasks import watch_tasks

    db = async_db_session
    project, _rows = await _project(db, test_organization, test_user)
    url = db.bind.url

    def claimed_then_raise(args, task_id):
        async def claim():
            engine = create_async_engine(url, poolclass=NullPool)
            try:
                async with engine.begin() as conn:
                    await conn.execute(update(BackgroundTask).where(BackgroundTask.id == UUID(args[1]))
                                       .values(status=TaskStatus.RUNNING))
            finally:
                await engine.dispose()
        _run_in_thread(claim)
        raise RuntimeError("返事が届かなかった")

    monkeypatch.setattr(watch_tasks.read_drawing_words_task, "apply_async", claimed_then_raise)
    try:
        await start_reading(db, project.id, test_organization.id)
        raise AssertionError("例外を返すはず")
    except RuntimeError:
        pass
    row = (await db.execute(select(BackgroundTask).where(BackgroundTask.name == f"watch-words-{project.id}")
                            .execution_options(populate_existing=True))).scalar_one()
    assert row.status == TaskStatus.RUNNING and row.error is None
    # 処理担当が動かした行は最新の依頼のまま（戻さない）
    assert set((await _settings(db, project))[SETTING_OWNERS].values()) == {str(row.id)}

    def refuse(args, task_id):
        raise RuntimeError("broker unavailable")

    row.status = TaskStatus.COMPLETED
    await db.commit()
    monkeypatch.setattr(watch_tasks.read_drawing_words_task, "apply_async", refuse)
    try:
        await start_reading(db, project.id, test_organization.id)
        raise AssertionError("例外を返すはず")
    except RuntimeError:
        pass
    rows = (await db.execute(select(BackgroundTask).where(BackgroundTask.name == f"watch-words-{project.id}")
                             .order_by(BackgroundTask.created_at)
                             .execution_options(populate_existing=True))).scalars().all()
    assert [r.status for r in rows] == [TaskStatus.COMPLETED, TaskStatus.FAILED]


async def test_repeatable_read_caller_retries_when_the_project_changes_while_waiting(
        async_db_engine, async_db_session, test_organization, test_user, monkeypatch):
    """API と同じ REPEATABLE READ の接続で、案件の行の鍵を別の取引が持ったまま案件を書いて確定しても、
    頼み直して受け付ける（500 にしない）。別の取引が書いた設定は残る"""
    from src.services.watches import drawing_words

    sent = _capture(monkeypatch)
    attempts = []
    real_accept = drawing_words._accept

    async def counted(*args, **kwargs):
        attempts.append(1)
        return await real_accept(*args, **kwargs)

    monkeypatch.setattr(drawing_words, "_accept", counted)
    project, rows = await _project(async_db_session, test_organization, test_user)
    rr = async_sessionmaker(async_db_engine.execution_options(isolation_level="REPEATABLE READ"),
                            class_=AsyncSession, expire_on_commit=False)
    other = async_sessionmaker(async_db_engine, class_=AsyncSession, expire_on_commit=False)
    async with rr() as api_db, other() as holder:
        # 呼び出し側（認証・案件の確認）が古い写しを持っている
        await api_db.execute(select(Project.id).where(Project.id == project.id))
        await holder.execute(select(Project).where(Project.id == project.id).with_for_update())
        waiting = asyncio.create_task(start_reading(api_db, project.id, test_organization.id))
        blocked = 0
        for _ in range(50):
            await asyncio.sleep(0.1)
            blocked = (await async_db_session.execute(text(
                # 他の接続の鍵待ち（別の pytest の advisory lock など）を数えない: 案件の行の鍵を取る文だけを見る
                "select count(*) from pg_stat_activity where wait_event_type = 'Lock' and datname = current_database()"
                " and query ilike '%from projects%for update%' and pid <> pg_backend_pid()"
            ))).scalar_one()
            await async_db_session.commit()
            if blocked:
                break
        assert blocked, "受付が案件の行の鍵を待っていない"
        await holder.execute(update(Project).where(Project.id == project.id)
                             .values(settings={"safety_factor": 1.2}))
        await holder.commit()
        task, started = await asyncio.wait_for(waiting, timeout=10)
    assert started is True and len(sent) == 1
    assert len(attempts) >= 2, "直列化の失敗からの頼み直しを通っていない"
    settings = await _settings(async_db_session, project)
    assert settings["safety_factor"] == 1.2
    assert settings[SETTING_OWNERS] == {str(rows["A"].id): str(task.id), str(rows["B"].id): str(task.id)}


async def test_owner_record_is_not_in_responses_and_cannot_be_written_by_settings_update(
        client, async_db_session, test_organization, test_user, auth_cookies, monkeypatch):
    """最新の依頼の記録は、案件の応答に出さず、設定の保存で書けない・消せない"""
    _capture(monkeypatch)
    project, _rows = await _project(async_db_session, test_organization, test_user)
    response = await client.post(f"/api/projects/{project.id}/watch/read-words", cookies=auth_cookies)
    assert response.status_code == 202, response.text
    owners = (await _settings(async_db_session, project))[SETTING_OWNERS]
    assert set(owners.values()) == {response.json()["task_id"]}
    opened = await client.get(f"/api/projects/{project.id}", cookies=auth_cookies)
    assert opened.status_code == 200 and SETTING_OWNERS not in opened.json()["settings"]
    for sent in ({SETTING_OWNERS: {}}, {SETTING_OWNERS: {"x": "y"}}, {"safety_factor": 1.1}):
        updated = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies, json={"settings": sent})
        assert updated.status_code == 200, updated.text
        assert SETTING_OWNERS not in updated.json()["settings"]
        assert (await _settings(async_db_session, project))[SETTING_OWNERS] == owners, sent


async def test_worker_hands_over_drawings_owned_by_a_newer_request(
        async_db_engine, async_db_session, test_organization, test_user, monkeypatch):
    """処理担当の仕事の本体: 後の依頼に渡した図面は残さず「残さなかった図面」に数え、ほかの図面は今までどおり残す
    （実体の無い図面は「読めなかった」として残す。黙って捨てない）"""
    from src.tasks import watch_tasks

    db = async_db_session
    _capture(monkeypatch)
    project, rows = await _project(db, test_organization, test_user)
    a, b = str(rows["A"].id), str(rows["B"].id)
    t1, _ = await start_reading(db, project.id, test_organization.id)
    t2, _ = await start_reading(db, project.id, test_organization.id, [a])
    monkeypatch.setattr(watch_tasks.settings, "DATABASE_URL",
                        async_db_engine.url.render_as_string(hide_password=False))
    outcome = await asyncio.to_thread(watch_tasks.read_drawing_words_task.run, str(project.id), str(t1.id), None)
    assert outcome == {"drawings": 0, "failed": 1, "handed": 1}
    row = (await db.execute(select(BackgroundTask).where(BackgroundTask.id == t1.id)
                            .execution_options(populate_existing=True))).scalar_one()
    assert row.status == TaskStatus.COMPLETED and row.result["handed"] == 1 and row.result["failed"] == 1
    assert "残さなかった図面 1 件" in row.result["message"] and "読めなかった図面 1 件" in row.result["message"]
    settings = await _settings(db, project)
    assert set(settings[SETTING_WORDS]) == {b} and settings[SETTING_WORDS][b]["error"]
    assert settings[SETTING_OWNERS] == {a: str(t2.id), b: str(t1.id)}


async def test_failed_dispatch_keeps_the_original_error_when_marking_the_row_fails(
        async_db_session, test_organization, test_user, monkeypatch):
    """頼めなかった行を失敗にする書込み自体が DB で失敗しても、送出の元の例外を返し、接続は次の取引を使える
    （アップロードの保管を 500 にしない）"""
    from sqlalchemy.exc import DBAPIError

    from src.tasks import watch_tasks

    db = async_db_session
    project, _rows = await _project(db, test_organization, test_user)
    pid, org_id = project.id, test_organization.id   # 巻き戻しの後は ORM の値が期限切れになる

    def refuse(args, task_id):
        raise RuntimeError("broker unavailable")

    monkeypatch.setattr(watch_tasks.read_drawing_words_task, "apply_async", refuse)
    real_execute = db.execute

    async def failing_update(statement, *args, **kwargs):
        if getattr(statement, "is_update", False):
            raise DBAPIError("UPDATE background_tasks", {}, Exception("could not serialize access"))
        return await real_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db, "execute", failing_update)
    try:
        await start_reading(db, pid, org_id)
        raise AssertionError("例外を返すはず")
    except RuntimeError as exc:
        assert str(exc) == "broker unavailable"
    monkeypatch.setattr(db, "execute", real_execute)
    assert (await db.execute(select(Project.id).where(Project.id == pid))).scalar_one() == pid


async def test_failed_dispatch_gives_the_drawings_back_to_the_earlier_request(
        async_db_session, test_organization, test_user, monkeypatch):
    """全部を読む仕事 T1 が動いている間に、図面 A だけの依頼 T2 を頼めなかった。A の最新の依頼は T1 に戻り、
    T1 が読んだ A を残せる（戻さないと、押し直すまで A が未読のまま）。前の依頼が無い図面は所有を外す"""
    from src.tasks import watch_tasks

    db = async_db_session
    sent = _capture(monkeypatch)
    project, rows = await _project(db, test_organization, test_user)
    a, b = str(rows["A"].id), str(rows["B"].id)
    pid, org_id = project.id, test_organization.id
    t1, started = await start_reading(db, pid, org_id)
    assert started and len(sent) == 1
    t1.status = TaskStatus.RUNNING
    await db.commit()

    def refuse(args, task_id):
        raise RuntimeError("broker unavailable")

    monkeypatch.setattr(watch_tasks.read_drawing_words_task, "apply_async", refuse)
    try:
        await start_reading(db, pid, org_id, [a])
        raise AssertionError("例外を返すはず")
    except RuntimeError:
        pass
    t2 = (await db.execute(select(BackgroundTask).where(BackgroundTask.status == TaskStatus.FAILED)
                           .where(BackgroundTask.organization_id == org_id)
                           .execution_options(populate_existing=True))).scalar_one()
    assert t2.id != t1.id
    assert (await _settings(db, project))[SETTING_OWNERS] == {a: str(t1.id), b: str(t1.id)}
    assert await record_drawing(db, pid, a, "sha-A", _record("T1"), task_id=str(t1.id)) is True
    await db.commit()
    assert (await _settings(db, project))[SETTING_WORDS][a]["pages"]["1"]["title"] == "T1"

    # 前の依頼が無い図面（この仕組みの前の記録だけの案件）は、頼めなかった仕事の所有を外す
    project2, rows2 = await _project(db, test_organization, test_user, drawings=("C",))
    try:
        await start_reading(db, project2.id, org_id)
        raise AssertionError("例外を返すはず")
    except RuntimeError:
        pass
    assert (await _settings(db, project2)).get(SETTING_OWNERS, {}) == {}
