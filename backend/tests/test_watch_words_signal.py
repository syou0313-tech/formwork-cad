"""取込・符号表の保存の後に、図面の文字の読み直しを頼む合図（2026-11-18・残作業 03 §4 の 3 の後半）。

守りたいこと:
- 読み直しが要る時だけ頼む（未読の図面がある・壁の帯の材料〈取込の対応・符号表〉が記録の鍵と違う・読む仕事が
  実行中）。要らない時・図面が無い案件・読めなかった図面だけの時は頼まない（合図のたびに仕事を増やさない）
- 待ちの全部を読む仕事は返す（続けて保存しても 1 回）。実行中の仕事は返さない（始めた時の古い材料で読んでいる）。
  新しい仕事が図面の最新の依頼になり、実行中の古い仕事の保存は断られる
- 頼めなかった時も例外を出さない（取込・保存は成功のまま）。次の合図で新しく頼み直す（失敗にした行を返さない）
- 符号表の保存（手の追加）で合図が出る。一括の取込は全頁の後に 1 回（一部の頁の失敗でも）、単頁の取込は保存の後に 1 回
"""
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from src.db.models import BackgroundTask, Drawing, MemberSchedule, Project, TaskStatus
from src.services.elevation_walls import READER_VERSION as ELEVATION_READER
from src.services.wall_bands import schedule_from_rows
from src.services.watches import drawing_words
from src.services.watches.drawing_words import (
    DIM_PAIRS_READER, SECTION_VIEWS_READER, SETTING_OWNERS, record_drawing, request_rereading, start_reading, wall_basis,
)


async def _project(db, organization, user, drawings=("A", "B")):
    project = Project(id=uuid4(), name="読み直しの合図", organization_id=organization.id, created_by=user.id,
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


def _capture(monkeypatch, fail_first: int = 0):
    from src.tasks import watch_tasks

    sent = []
    failures = {"left": fail_first}

    def apply_async(args, task_id):
        if failures["left"]:
            failures["left"] -= 1
            raise ConnectionError("処理担当の受付に届かない")
        sent.append(args)

    monkeypatch.setattr(watch_tasks.read_drawing_words_task, "apply_async", apply_async)
    return sent


async def _settings(db, project):
    return (await db.execute(select(Project.settings).where(Project.id == project.id)
                             .execution_options(populate_existing=True))).scalar_one()


async def _tasks(db, project):
    return (await db.execute(select(func.count()).select_from(BackgroundTask)
                             .where(BackgroundTask.name.like(f"%{project.id}%")))).scalar_one()


async def _read_all_with_current_materials(db, project, rows, elevation_reader=ELEVATION_READER,
                                           section_views_reader=SECTION_VIEWS_READER,
                                           dim_pairs_reader=DIM_PAIRS_READER):
    """全部の図面に、今の材料（取込の部材なし・今の符号表・今の軸組図の読みの版）で読んだ記録を残す。
    elevation_reader=None は軸組図の読みの前（2026-11-20 より前）の記録、section_views_reader=None は頁の中の断面の図の
    題を読む前（2026-11-23 より前）の記録、dim_pairs_reader=None は寸法線の組を読む前（2026-11-24 より前）の記録"""
    schedule = schedule_from_rows((await db.execute(
        select(MemberSchedule).where(MemberSchedule.project_id == project.id))).scalars().all())
    for name, drawing in rows.items():
        record = {"pages": {"1": {"title": name}}, "unreadable": [], "wall_basis": wall_basis(None, schedule)}
        if elevation_reader is not None:
            record["elevation_reader"] = elevation_reader
        if section_views_reader is not None:
            record["section_views_reader"] = section_views_reader
        if dim_pairs_reader is not None:
            record["dim_pairs_reader"] = dim_pairs_reader
        assert await record_drawing(db, project.id, drawing.id, f"sha-{name}", record)
    await db.commit()


async def test_signal_reads_records_from_before_the_elevation_reader(
        async_db_session, test_organization, test_user, monkeypatch):
    """軸組図の読みの前の記録（壁の帯の材料は今と同じ）は、全部を読む仕事を 1 回頼む（軸組図の頁を読むため・2026-11-20）"""
    db = async_db_session
    sent = _capture(monkeypatch)
    project, rows = await _project(db, test_organization, test_user)
    await _read_all_with_current_materials(db, project, rows, elevation_reader=None)
    task = await request_rereading(db, project.id, test_organization.id)
    assert task is not None and sent == [(str(project.id), str(task.id), None)]


async def test_signal_reads_records_from_before_the_section_view_titles(
        async_db_session, test_organization, test_user, monkeypatch):
    """頁の中の断面の図の題を読む前の記録（ほかの材料は今と同じ）も、全部を読む仕事を 1 回頼む（2026-11-23 決定 16）"""
    db = async_db_session
    sent = _capture(monkeypatch)
    project, rows = await _project(db, test_organization, test_user)
    await _read_all_with_current_materials(db, project, rows, section_views_reader=None)
    task = await request_rereading(db, project.id, test_organization.id)
    assert task is not None and sent == [(str(project.id), str(task.id), None)]


async def test_signal_reads_records_from_before_the_dimension_pairs(
        async_db_session, test_organization, test_user, monkeypatch):
    """寸法線の組を読む前の記録（2026-11-24 より前）は、読み直しの合図で全部の図面の文字を読み直す（AI を使わない。
    見張り「独立基礎の縦横と伏図の寸法線」が比べられるように）"""
    db = async_db_session
    sent = _capture(monkeypatch)
    project, rows = await _project(db, test_organization, test_user)
    await _read_all_with_current_materials(db, project, rows, dim_pairs_reader=None)
    task = await request_rereading(db, project.id, test_organization.id)
    assert task is not None and sent == [(str(project.id), str(task.id), None)]


async def test_signal_reads_only_when_wall_materials_changed(
        async_db_session, test_organization, test_user, monkeypatch):
    """今の材料で読んだ記録だけなら頼まない。符号表に壁を足すと（符号表だけの変更）全部を読む仕事を 1 回頼み、
    続けて保存しても待ちの同じ仕事を返す"""
    db = async_db_session
    sent = _capture(monkeypatch)
    project, rows = await _project(db, test_organization, test_user)
    await _read_all_with_current_materials(db, project, rows)

    assert await request_rereading(db, project.id, test_organization.id) is None
    assert sent == [] and await _tasks(db, project) == 0

    db.add(MemberSchedule(project_id=project.id, symbol="W18", member_type="WAL", width=0.18))
    await db.commit()
    task = await request_rereading(db, project.id, test_organization.id)
    assert task is not None and sent == [(str(project.id), str(task.id), None)]
    owners = (await _settings(db, project))[SETTING_OWNERS]
    assert owners == {str(d.id): str(task.id) for d in rows.values()}

    db.add(MemberSchedule(project_id=project.id, symbol="W20", member_type="WAL", width=0.20))
    await db.commit()
    again = await request_rereading(db, project.id, test_organization.id)
    assert again is not None and again.id == task.id and len(sent) == 1


async def test_signal_does_not_return_a_running_reading(
        async_db_session, test_organization, test_user, monkeypatch):
    """待ちの全部を読む仕事は返す。実行中になった仕事は返さず新しく頼み、古い仕事の保存は断る。
    画面の「図面の文字を読む」は今どおり実行中の仕事を返す"""
    db = async_db_session
    sent = _capture(monkeypatch)
    project, rows = await _project(db, test_organization, test_user)
    a = str(rows["A"].id)
    t1, started = await start_reading(db, project.id, test_organization.id)
    assert started
    reused = await request_rereading(db, project.id, test_organization.id)
    assert reused.id == t1.id and len(sent) == 1

    t1.status = TaskStatus.RUNNING
    await db.commit()
    button, started = await start_reading(db, project.id, test_organization.id)
    assert started is False and button.id == t1.id and len(sent) == 1

    t2 = await request_rereading(db, project.id, test_organization.id)
    assert t2 is not None and t2.id != t1.id and len(sent) == 2
    assert (await _settings(db, project))[SETTING_OWNERS] == {str(d.id): str(t2.id) for d in rows.values()}
    assert await record_drawing(db, project.id, a, "sha-A", {"pages": {}, "unreadable": []},
                                task_id=str(t1.id)) is False
    assert await record_drawing(db, project.id, a, "sha-A", {"pages": {}, "unreadable": []},
                                task_id=str(t2.id)) is True
    await db.commit()


async def test_running_reading_alone_asks_again(
        async_db_session, test_organization, test_user, monkeypatch):
    """記録が今の材料と同じでも、読む仕事が実行中なら（変更の前の材料で読んでいるかもしれない）新しく頼む"""
    db = async_db_session
    sent = _capture(monkeypatch)
    project, rows = await _project(db, test_organization, test_user)
    await _read_all_with_current_materials(db, project, rows)
    upload, started = await start_reading(db, project.id, test_organization.id, [str(rows["A"].id)])
    assert started and len(sent) == 1
    upload.status = TaskStatus.RUNNING
    await db.commit()

    task = await request_rereading(db, project.id, test_organization.id)
    assert task is not None and task.id != upload.id and len(sent) == 2
    assert (await _settings(db, project))[SETTING_OWNERS][str(rows["A"].id)] == str(task.id)


async def test_signal_after_a_failed_dispatch_asks_again(
        async_db_session, test_organization, test_user, monkeypatch):
    """頼めなかった合図は例外を出さず、行を失敗にして所有を外す。次の合図は失敗の行を返さず新しく頼む"""
    db = async_db_session
    sent = _capture(monkeypatch, fail_first=1)
    project, rows = await _project(db, test_organization, test_user)

    assert await request_rereading(db, project.id, test_organization.id) is None
    failed = (await db.execute(select(BackgroundTask).where(BackgroundTask.name.like(f"%{project.id}%"))
                               .execution_options(populate_existing=True))).scalars().all()
    assert [row.status for row in failed] == [TaskStatus.FAILED] and sent == []
    assert (await _settings(db, project)).get(SETTING_OWNERS) == {}

    task = await request_rereading(db, project.id, test_organization.id)
    assert task is not None and task.id != failed[0].id and task.status == TaskStatus.PENDING
    assert sent == [(str(project.id), str(task.id), None)]


async def test_signal_skips_projects_without_drawings_or_with_only_unreadable_ones(
        async_db_session, test_organization, test_user, monkeypatch):
    db = async_db_session
    sent = _capture(monkeypatch)
    empty, _ = await _project(db, test_organization, test_user, drawings=())
    assert await request_rereading(db, empty.id) is None

    project, rows = await _project(db, test_organization, test_user, drawings=("A",))
    assert await record_drawing(db, project.id, rows["A"].id, "sha-A",
                                {"error": "壊れた図面", "pages": {}, "unreadable": []})
    await db.commit()
    assert await request_rereading(db, project.id, test_organization.id) is None
    assert sent == [] and await _tasks(db, empty) == 0 and await _tasks(db, project) == 0


async def test_adding_a_schedule_row_signals(client, async_db_session, test_organization, test_user,
                                             auth_cookies, monkeypatch):
    """符号表だけの変更（手の追加）でも合図が出る（保存は成功のまま）"""
    db = async_db_session
    sent = _capture(monkeypatch)
    project, rows = await _project(db, test_organization, test_user, drawings=("A",))
    await _read_all_with_current_materials(db, project, rows)
    response = await client.post(f"/api/projects/{project.id}/schedules", cookies=auth_cookies,
                                 json={"symbol": "W18", "member_type": "WAL", "width_mm": 180})
    assert response.status_code == 200, response.text
    assert len(sent) == 1 and sent[0][0] == str(project.id) and sent[0][2] is None


async def test_failed_signal_keeps_the_schedule_saved(client, async_db_session, test_organization, test_user,
                                                      auth_cookies, monkeypatch):
    db = async_db_session
    _capture(monkeypatch, fail_first=1)
    project, _rows = await _project(db, test_organization, test_user, drawings=("A",))
    response = await client.post(f"/api/projects/{project.id}/schedules", cookies=auth_cookies,
                                 json={"symbol": "W18", "member_type": "WAL", "width_mm": 180})
    assert response.status_code == 200, response.text
    saved = (await db.execute(select(func.count()).select_from(MemberSchedule)
                              .where(MemberSchedule.project_id == project.id))).scalar_one()
    assert saved == 1


class _Result:
    def __init__(self, value=None):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def first(self):
        return self.value


class _Session:
    def __init__(self, log, org):
        self.log, self.org = log, org

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def execute(self, statement, *_args, **_kwargs):
        text = str(statement)
        self.log.append(text.split()[0])
        if "organization_id FROM projects" in text:
            return _Result((self.org,))
        return _Result(SimpleNamespace(id=uuid4()))

    async def commit(self):
        self.log.append("commit")


@pytest.fixture
def fake_worker(monkeypatch):
    """取込の処理担当の DB と AI を差し替え、合図の回数だけを数える"""
    from src.services.ai_vision_service import AIVisionService  # noqa: F401
    from src.services.batch_import_service import BatchImportService
    from src.services.drawing_service import DrawingService
    from src.services.import_pipeline_service import ImportPipelineService
    from src.services.settings_service import SettingsService
    from src.tasks import calculation_tasks as tasks

    org = uuid4()
    state = SimpleNamespace(log=[], signals=[], org=org)

    class Engine:
        async def dispose(self):
            return None

    monkeypatch.setattr("sqlalchemy.ext.asyncio.create_async_engine", lambda *_a, **_k: Engine())
    monkeypatch.setattr("sqlalchemy.orm.sessionmaker", lambda *_a, **_k: lambda: _Session(state.log, org))

    async def claim(*_args, **_kwargs):
        return True

    async def signal(db, project_id, organization_id=None):
        state.signals.append((str(project_id), organization_id, len(state.log)))
        return None

    async def validated(_db, _drawing):
        return b"%PDF", 3

    async def no_key(*_args):
        return None

    async def models(*_args):
        return None, None

    async def batch(**_kwargs):
        state.log.append("batch")
        return {"task_status": "COMPLETED",
                "result": {"status": "warning", "pages": [{"page": 1, "status": "done"},
                                                          {"page": 2, "status": "failed"}]}}

    async def pipeline(**kwargs):
        state.log.append("pipeline")
        return {"status": "SUCCESS", "members_created": 1, "data_committed": True}

    async def complete(db, _task_id, _result):
        await db.commit()
        return True

    monkeypatch.setattr(tasks, "claim_pending_background_task", claim)
    monkeypatch.setattr(tasks, "_claim_pending_background_task_once", lambda *_a, **_k: True)
    monkeypatch.setattr(tasks, "complete_running_ai_import_task", complete)
    monkeypatch.setattr(drawing_words, "request_rereading", signal)
    monkeypatch.setattr(DrawingService, "validated_content", validated)
    monkeypatch.setattr(SettingsService, "get_ai_api_key", no_key)
    monkeypatch.setattr(SettingsService, "get_ai_models", models)
    monkeypatch.setattr("src.services.ai_vision_service.AIVisionService", lambda **_k: object())
    monkeypatch.setattr(BatchImportService, "run", batch)
    monkeypatch.setattr(ImportPipelineService, "run_import_pipeline", pipeline)
    monkeypatch.setattr(tasks.import_ai_layout_task, "update_state", lambda **_k: None)
    return tasks, state


def test_batch_import_signals_once_after_every_page_even_when_some_failed(fake_worker, caplog):
    import json
    import logging

    caplog.set_level(logging.INFO, logger="src.core.reading_trace")
    task_id = str(uuid4())
    tasks, state = fake_worker
    project_id = str(uuid4())
    result = tasks.import_ai_batch_task.run(project_id, str(uuid4()), str(uuid4()), "replace",
                                            [{"page": 1, "role": "FLOOR_PLAN"}, {"page": 2, "role": "FLOOR_PLAN"}],
                                            task_id)
    events = [json.loads(r.message.removeprefix("drawing_read ")) for r in caplog.records
              if r.name == "src.core.reading_trace"]
    assert [event["event"] for event in events] == [
        "worker_received", "worker_started", "drawing_validated", "worker_warning",
    ]
    assert all(event["task_id"] == task_id for event in events)
    assert result == {"status": "warning", "project_id": project_id}
    assert [(p, o) for p, o, _ in state.signals] == [(project_id, state.org)]
    # 全頁の処理と、仕事の行の終わりの確定の後に出す
    at = state.signals[0][2]
    assert "batch" in state.log[:at] and state.log[at - 1] == "commit"


def test_single_page_import_signals_after_the_save(fake_worker, tmp_path):
    tasks, state = fake_worker
    path = tmp_path / "page.pdf"
    path.write_bytes(b"%PDF")
    project_id = str(uuid4())
    result = tasks.import_ai_layout_task.run(project_id, str(uuid4()), str(path), False, 1, str(uuid4()),
                                             "append", True, None)
    assert result["status"] == "success"
    assert [UUID(p) for p, _o, _ in state.signals] == [UUID(project_id)]
    at = state.signals[0][2]
    assert "pipeline" in state.log[:at] and state.log[at - 1] == "commit"
