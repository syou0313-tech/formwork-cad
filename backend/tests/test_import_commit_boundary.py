"""AI取込の保存境界と、保存後失敗の契約。

部材置換は snapshot/delete/insert/audit/stale が全部そろって初めて保存済みとする。
境界より前の失敗・中止は旧データを残し、境界より後の失敗は保存済みの事実を
PARTIALとして返す。
"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Anchor, BackgroundTask, Floor, Member, Project, TaskStatus
from src.services.import_pipeline_service import ImportPipelineService
from src.services.task_progress import TaskInactiveError, TaskProgressReporter


async def _make_existing_floor(db, org, user):
    project = Project(
        id=uuid4(), organization_id=org.id,
        name="取込コミット境界テスト", created_by=user.id,
    )
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    old = Member(
        id=uuid4(), floor_id=floor.id, type="COL", name="旧部材",
        width=0.5, depth=0.5, height=3.0,
        pos_x=0.0, pos_y=0.0, pos_z=1.5,
    )
    old_anchor = Anchor(
        id=uuid4(), project_id=project.id, type="WIDTH",
        start_x=0.0, start_y=0.0, end_x=4.0, end_y=0.0,
        length=4.0, original_length=4.0, confidence=1.0,
    )
    db.add_all([project, floor, old, old_anchor])
    await db.commit()
    return project, floor, old


async def _state(db, project_id, floor_id):
    member_names = (await db.execute(text(
        "SELECT name FROM members WHERE floor_id = :fid ORDER BY name"
    ), {"fid": str(floor_id)})).scalars().all()
    snapshot_count = (await db.execute(text(
        "SELECT count(*) FROM snapshots WHERE project_id = :pid"
    ), {"pid": str(project_id)})).scalar_one()
    audit_actions = (await db.execute(text(
        "SELECT action_type FROM operation_logs WHERE project_id = :pid ORDER BY seq"
    ), {"pid": str(project_id)})).scalars().all()
    stale = (await db.execute(text(
        "SELECT calculation_stale_at FROM projects WHERE id = :pid"
    ), {"pid": str(project_id)})).scalar_one()
    anchors = (await db.execute(text(
        "SELECT type, length FROM anchors WHERE project_id = :pid ORDER BY type"
    ), {"pid": str(project_id)})).all()
    return member_names, snapshot_count, audit_actions, stale, anchors


class TestPreCommitFailure:
    async def test_audit_failure_rolls_back_old_members_snapshot_and_audit(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        project, floor, _old = await _make_existing_floor(
            async_db_session, test_organization, test_user,
        )
        project_id, floor_id = project.id, floor.id

        async def fail_audit(_db, _entries):
            raise RuntimeError("audit unavailable")

        monkeypatch.setattr(
            "src.services.import_pipeline_service.log_operations", fail_audit,
        )
        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project_id, image_data=b"",
            floor_id=floor_id, use_mock=True, mode="replace",
            run_calculation=False,
        )

        assert result["status"] == "FAILED"
        assert result.get("data_committed") is False
        names, snapshots, audits, stale, anchors = await _state(
            async_db_session, project_id, floor_id,
        )
        assert names == ["旧部材"]
        assert snapshots == 0
        assert audits == []
        assert stale is None
        assert [(a.type, a.length) for a in anchors] == [("WIDTH", 4.0)]

    async def test_append_audit_failure_rolls_back_insert_anchor_and_stale(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        project, floor, _old = await _make_existing_floor(
            async_db_session, test_organization, test_user,
        )
        project_id, floor_id = project.id, floor.id

        async def fail_audit(_db, _entries):
            raise RuntimeError("audit unavailable")

        monkeypatch.setattr(
            "src.services.import_pipeline_service.log_operations", fail_audit,
        )
        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session,
            project_id=project_id,
            image_data=b"",
            floor_id=floor_id,
            use_mock=True,
            mode="append",
            run_calculation=False,
        )

        assert result["status"] == "FAILED"
        assert result["data_committed"] is False
        names, snapshots, audits, stale, anchors = await _state(
            async_db_session, project_id, floor_id,
        )
        assert names == ["旧部材"]
        assert snapshots == 0
        assert audits == []
        assert stale is None
        assert [(a.type, a.length) for a in anchors] == [("WIDTH", 4.0)]

    async def test_cancel_checkpoint_before_commit_rolls_back_and_propagates(
        self, async_db_session, async_session_factory, test_organization, test_user,
    ):
        project, floor, _old = await _make_existing_floor(
            async_db_session, test_organization, test_user,
        )
        project_id, floor_id = project.id, floor.id
        task = BackgroundTask(
            id=uuid4(), organization_id=test_organization.id,
            name="ai-import-cancelled", status=TaskStatus.FAILED,
            result={"status": "cancelled"},
        )
        async_db_session.add(task)
        await async_db_session.commit()
        reporter = TaskProgressReporter(async_session_factory, task.id)

        with pytest.raises(TaskInactiveError):
            await ImportPipelineService.run_import_pipeline(
                db=async_db_session, project_id=project_id, image_data=b"",
                floor_id=floor_id, use_mock=True, mode="replace",
                run_calculation=False, progress=reporter,
            )

        names, snapshots, audits, stale, anchors = await _state(
            async_db_session, project_id, floor_id,
        )
        assert names == ["旧部材"]
        assert snapshots == 0
        assert audits == []
        assert stale is None
        assert [(a.type, a.length) for a in anchors] == [("WIDTH", 4.0)]


class TestPostCommitFailure:
    async def test_coordinate_failure_keeps_committed_replacement_and_returns_partial(
        self, async_db_session, test_organization, test_user, monkeypatch,
    ):
        project, floor, _old = await _make_existing_floor(
            async_db_session, test_organization, test_user,
        )
        project_id, floor_id = project.id, floor.id

        async def fail_coordinates(_db, _project_id):
            raise RuntimeError("coordinate test failure")

        monkeypatch.setattr(
            "src.services.coordinate_resolver_service."
            "CoordinateResolverService.resolve_coordinates",
            fail_coordinates,
        )
        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project_id, image_data=b"",
            floor_id=floor_id, use_mock=True, mode="replace",
            run_calculation=True,
        )

        assert result["status"] == "PARTIAL"
        assert result["data_committed"] is True
        assert result["calculation_completed"] is False
        assert result["members_created"] > 0
        assert result["snapshot_id"]
        assert result["error_code"] == "E_IMPORT_POST_COMMIT"
        assert "保存済み" in result["warning"]
        assert "再取込" in result["warning"]

        names, snapshots, audits, stale, anchors = await _state(
            async_db_session, project_id, floor_id,
        )
        assert "旧部材" not in names
        assert len(names) == result["members_created"]
        assert snapshots == 1
        pre_import_anchor_length = (await async_db_session.execute(text(
            "SELECT (data->'anchors'->0->>'length')::float "
            "FROM snapshots WHERE project_id = :pid"
        ), {"pid": str(project_id)})).scalar_one()
        assert pre_import_anchor_length == 4.0
        assert "DELETE" in audits
        assert "IMPORT" in audits
        assert stale is not None
        assert {(a.type, a.length) for a in anchors} == {
            ("WIDTH", 7.0), ("DEPTH", 6.0),
        }
