"""処理担当の仕事が途中で失敗した時、利用者にどう見えるか（2026-11-15・処理担当の洗い出し・完成の条件 4「失わない」）。

洗い出し（読むだけ・docs/verification/2026-11-15-after-v19/README.md の表）の (b)「途中で確定し、後ろで失敗すると
半分だけ残る所」を 1 つずつ、わざと失敗させて確かめる。見る物は 3 つ:
- 要再計算の印（projects.calculation_stale_at）
- 失敗の表示（処理の行の状態と文）
- 古い数量が新しい物に見えない事（印が下りているなら、数量はその回の計算の値）

数量を誤って見せていた 3 か所は直した（守りを外すと、この試験が落ちる）:
- b4: 最適化の経路が体積の照合で落ちた後、照合の無い別の経路が数量を書いて印を下ろしていた
- 7: 取込の後ろの段（座標の解決・位置合わせ）の間に始まった再計算が、取込の印を下ろせた
- 3 の b2: 一括取込の符号表の頁の失敗で、途中まで足した行が次の頁の確定で保存された
"""
import asyncio
from contextlib import ExitStack
from datetime import datetime
from io import BytesIO
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.config import settings
from src.db.models import BackgroundTask, Member, Project, TaskStatus
from src.services.calculation_constants import VerificationResult
from src.services.calculation_staleness import STALE_EXPORT_MESSAGE, mark_stale
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.tasks.calculation_tasks import calculate_project_geometries, export_project_excel
from tests.test_lowest_column_geometry import _column, _project, _ring

INVALID = VerificationResult(False, 1.0, 1.1, -0.1, 0, ["試験: わざと不合格"])


def _url(async_db_engine) -> str:
    return async_db_engine.url.render_as_string(hide_password=False)


async def _seed(db, organization, user):
    """柱 1 本と、そのまわりの基礎梁 4 本（実際の形の計算が通る小さな案件）"""
    project, floor = await _project(db, organization, user, {})
    members = [_column(floor)] + _ring(floor)
    db.add_all(members)
    row = BackgroundTask(id=uuid4(), name=f"Calculate Quantities for Project {project.id}", status=TaskStatus.PENDING,
                         organization_id=organization.id, result={"progress": 0})
    db.add(row)
    await db.commit()
    return project.id, [m.id for m in members], row.id


async def _new_row(db, organization_id, project_id):
    """2 回目の処理の行（組織の id は先に取っておく。_state の expire_all の後に ORM の属性を読まない）"""
    row_id = uuid4()
    db.add(BackgroundTask(id=row_id, name=f"Calculate Quantities for Project {project_id}", status=TaskStatus.PENDING,
                          organization_id=organization_id, result={"progress": 0}))
    await db.commit()
    return row_id


async def _run(project_id, task_id, url, force=False):
    with patch.object(settings, "DATABASE_URL", url), patch.object(calculate_project_geometries, "update_state"):
        return await asyncio.to_thread(calculate_project_geometries.run, str(project_id), force, str(task_id))


async def _state(db, project_id, member_ids, task_id):
    db.expire_all()
    project = (await db.execute(select(Project).where(Project.id == project_id))).scalar_one()
    rows = (await db.execute(select(Member).where(Member.id.in_(member_ids)).order_by(Member.name))).scalars().all()
    task = (await db.execute(select(BackgroundTask).where(BackgroundTask.id == task_id))).scalar_one()
    errors = (await db.execute(text(
        "SELECT count(*) FROM calculation_reasons WHERE project_id = :p AND calculation_type = 'formwork_b_error'"),
        {"p": project_id})).scalar_one()
    return project, {m.name: (m.formwork_area, m.formwork_area_sfcgal, m.concrete_volume) for m in rows}, task, errors


# ---------------------------------------------------------------------------------------------
# 再計算（calculate_project_geometries）
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fallback", [False, True], ids=["normal", "fallback"])
@pytest.mark.parametrize("base_error,wall_error", [(True, False), (False, True), (True, True)])
async def test_preparation_failure_keeps_warning_until_recalculated(
        async_db_session, async_db_engine, test_organization, test_user, fallback, base_error, wall_error):
    """底盤の既定・壁の同期に失敗しても計算は続け、以前の印も含めて成功時まで保持する。"""
    db = async_db_session
    organization_id = test_organization.id
    project_id, member_ids, task_id = await _seed(db, test_organization, test_user)
    if wall_error:
        previous = await mark_stale(db, project_id, "柱を変更")
        await db.commit()
    with ExitStack() as stack:
        if base_error:
            stack.enter_context(patch("src.services.base_slab_defaults.apply_base_slab_defaults",
                                      AsyncMock(side_effect=ValueError("底盤の試験"))))
        if wall_error:
            stack.enter_context(patch("src.services.wall_answer_apply.sync_answered_walls",
                                      AsyncMock(side_effect=RuntimeError("壁の試験"))))
        if fallback:
            stack.enter_context(patch.object(SpatialCalculationServiceV2, "run_optimized_pipeline",
                                             AsyncMock(side_effect=RuntimeError("別の経路へ"))))
        outcome = await _run(project_id, task_id, _url(async_db_engine))
    project, quantities, task, _errors = await _state(db, project_id, member_ids, task_id)
    result = task.result
    assert outcome["status"] == result["status"] == "warning"
    assert (result["mode"] == "legacy_fallback") == fallback
    assert task.status == TaskStatus.COMPLETED
    assert result["stale_cleared"] is False and "要再計算" in result["message"]
    assert project.calculation_stale_at is not None
    assert all(area is not None and area > 0 for area, _b, _v in quantities.values())
    if base_error:
        assert "底盤" in result["message"]
        assert result["base_slab_defaults"] == {"status": "error", "changed": False, "error": "ValueError"}
    if wall_error:
        assert "壁" in result["message"]
        assert result["wall_answers"] == {"status": "error", "changed": False, "error": "RuntimeError"}
        assert project.calculation_stale_at == previous and project.calculation_stale_reason == "柱を変更"

    again = await _new_row(db, organization_id, project_id)
    await _run(project_id, again, _url(async_db_engine))
    project, _, task, _ = await _state(db, project_id, member_ids, again)
    assert project.calculation_stale_at is None and task.result["stale_cleared"] is True
    assert task.result["base_slab_defaults"]["status"] == "ok"


async def test_b4_verification_failure_on_both_paths_keeps_the_mark_and_fails(
        async_db_session, async_db_engine, test_organization, test_user):
    """照合が別の経路でも不合格 → 処理は失敗・印は立ったまま・数量は書かない（直す前は「計算完了（フォールバック）」で
    印が下り、照合で落ちた形から数量を書いていた）"""
    project_id, member_ids, task_id = await _seed(async_db_session, test_organization, test_user)
    with (patch.object(SpatialCalculationServiceV2, "verify_calculation", AsyncMock(return_value=INVALID)) as verify,
          patch.object(settings, "DATABASE_URL", _url(async_db_engine)),
          patch.object(calculate_project_geometries, "update_state") as progress):
        with pytest.raises(Exception, match="検証"):
            await asyncio.to_thread(calculate_project_geometries.run, str(project_id), False, str(task_id))
    assert "FAILURE" not in [call.kwargs["state"] for call in progress.call_args_list]
    project, quantities, task, errors = await _state(async_db_session, project_id, member_ids, task_id)
    assert verify.await_count == 2                    # 最適化の経路と、別の経路の両方で照合した
    assert task.status == TaskStatus.FAILED
    assert "検証" in (task.error or "")
    assert project.calculation_stale_at is not None   # 要再計算のまま
    assert all(values == (None, None, None) for values in quantities.values()), quantities
    assert errors == len(member_ids)                  # 失敗の根拠（旧数量を採用しない印）は部材ごとに 1 行（2 重にしない）


def test_export_failure_does_not_overwrite_celery_exception_with_status_text():
    problem = RuntimeError("synthetic delivery failure")
    with patch.object(export_project_excel, "update_state", side_effect=problem) as progress:
        with pytest.raises(RuntimeError) as raised:
            export_project_excel.run(str(uuid4()), "unused.xlsx")
    assert raised.value is problem
    assert [call.kwargs["state"] for call in progress.call_args_list] == ["PROGRESS"]


async def test_b4_fallback_verifies_before_it_writes_quantities(
        async_db_session, async_db_engine, test_organization, test_user):
    """最適化の経路だけが照合で落ち、別の経路の照合は合格 → 別の経路の数量で完了し、印が下りる（照合を通った数量だけ）"""
    project_id, member_ids, task_id = await _seed(async_db_session, test_organization, test_user)
    original = SpatialCalculationServiceV2.verify_calculation
    calls = []

    async def first_fails(db, pid):
        calls.append(pid)
        return INVALID if len(calls) == 1 else await original(db, pid)

    with patch.object(SpatialCalculationServiceV2, "verify_calculation", first_fails):
        outcome = await _run(project_id, task_id, _url(async_db_engine))
    project, quantities, task, _errors = await _state(async_db_session, project_id, member_ids, task_id)
    assert len(calls) == 2
    assert outcome["mode"] == "legacy_fallback" and outcome["status"] == "success"
    assert task.status == TaskStatus.COMPLETED
    assert project.calculation_stale_at is None
    assert all(area is not None and area > 0 for area, _b, _v in quantities.values()), quantities


async def test_b1_failure_before_the_first_commit_keeps_the_previous_result(
        async_db_session, async_db_engine, test_organization, test_user):
    """最初の確定より前（柱の決め）で両方の経路が失敗 → 処理は失敗。前の計算の数量と、印の無い状態がそのまま残る
    （入力は前の計算から変わっていないので、前の数量は今の入力の数量）"""
    organization_id = test_organization.id
    project_id, member_ids, task_id = await _seed(async_db_session, test_organization, test_user)
    await _run(project_id, task_id, _url(async_db_engine))
    _project_row, before, _task, _errors = await _state(async_db_session, project_id, member_ids, task_id)
    assert all(area is not None for area, _b, _v in before.values())
    again = await _new_row(async_db_session, organization_id, project_id)
    with patch("src.services.lowest_column_records.record_column_decisions",
               AsyncMock(side_effect=RuntimeError("柱の決めで失敗"))):
        with pytest.raises(Exception):
            await _run(project_id, again, _url(async_db_engine), force=True)
    project, after, task, errors = await _state(async_db_session, project_id, member_ids, again)
    assert task.status == TaskStatus.FAILED
    assert project.calculation_stale_at is None
    assert after == before
    assert errors == 0


@pytest.mark.parametrize("fallback", [False, True], ids=["normal", "fallback"])
@pytest.mark.parametrize("previous", [False, True], ids=["no-previous", "previous"])
@pytest.mark.parametrize("stage", ["estimation", "summary"])
async def test_b5_failure_notice_matches_saved_values_and_success_clears_it(
        client, auth_cookies, async_db_session, async_db_engine, test_organization, test_user,
        fallback, previous, stage):
    """印だけでは新旧を断定しない。保存前の失敗なら新しい面積と旧体積、集計だけの失敗なら新しい数量が残る。
    旧値なしの保存前失敗は体積未保存なので内訳書は409。通常・代替経路を実計算し、実際のExcel/PDFも読む。
    """
    from tests.test_report_preview_rendering import pdf_text

    db = async_db_session
    organization_id = test_organization.id
    project_id, member_ids, task_id = await _seed(db, test_organization, test_user)
    input_at = None
    if previous:
        await _run(project_id, task_id, _url(async_db_engine))
        _, before, _, _ = await _state(db, project_id, member_ids, task_id)
        await db.execute(update(Member).where(Member.id == member_ids[0]).values(height=6.0))
        input_at = await mark_stale(db, project_id, "柱の高さの変更")
        task_id = await _new_row(db, organization_id, project_id)
    else:
        before = {"C1": (None, None, None)}

    failure_target = ("src.services.estimation_service.EstimationService.calculate_project"
                      if stage == "estimation" else "src.services.estimation_service.build_summary")
    with ExitStack() as stack:
        failure = stack.enter_context(patch(failure_target, AsyncMock(side_effect=RuntimeError("試験: 途中失敗"))))
        if fallback:
            stack.enter_context(patch.object(SpatialCalculationServiceV2, "run_optimized_pipeline",
                                             AsyncMock(side_effect=RuntimeError("試験: 代替経路へ"))))
        outcome = await _run(project_id, task_id, _url(async_db_engine))
    project, quantities, task, _errors = await _state(db, project_id, member_ids, task_id)
    assert failure.await_count == 1
    assert outcome["status"] == "warning"
    assert task.status == TaskStatus.COMPLETED and task.result["stale_cleared"] is False
    assert "要再計算" in task.result["message"]
    assert project.calculation_stale_at is not None
    if previous:
        assert project.calculation_stale_at == input_at
        assert project.calculation_stale_reason == "柱の高さの変更"
    a, b, volume = quantities["C1"]
    assert b is not None and b > 0
    if stage == "estimation":
        assert (a, volume) == (before["C1"][0], before["C1"][2])
    else:
        assert a is not None and volume is not None
        assert (a, volume) != (before["C1"][0], before["C1"][2])
    if previous:
        assert b != before["C1"][1]

    readiness = await client.get(f"/api/projects/{project_id}/readiness", cookies=auth_cookies)
    assert readiness.status_code == 200, readiness.text
    warning = next(row for row in readiness.json()["items"] if row["key"] == "calculation_stale")
    assert STALE_EXPORT_MESSAGE in warning["hint_ja"]
    assert "現在の入力・設定での計算が完了していません" in warning["hint_ja"]
    assert "途中まで更新された値が含まれる場合があります" in warning["hint_ja"]
    assert "変更前" not in warning["hint_ja"]

    # 出力は保存値を読み、失敗状態を変えない（印を手で立てただけの模擬状態ではない）。
    for kind in ("excel", "pdf", "internal-breakdown"):
        response = await client.get(f"/api/projects/{project_id}/export/{kind}", cookies=auth_cookies)
        if kind == "internal-breakdown" and not previous and stage == "estimation":
            assert response.status_code == 409 and "PROJECT_NOT_CALCULATED" in response.text
            continue
        assert response.status_code == 200, response.text[:200]
        if kind == "pdf":
            printed = pdf_text(response.content)
        else:
            book = load_workbook(BytesIO(response.content), data_only=True)
            printed = "\n".join(str(v) for sheet in book for row in sheet.values for v in row if v is not None)
            if kind == "excel":
                rows = list(book["Details"].values)
                column = next(dict(zip(rows[0], row)) for row in rows[1:]
                              if row[rows[0].index("name")] == "C1")
                assert column["formwork_area"] == (b if volume is not None else None)
                assert column["concrete_volume"] == volume
        compact = "".join(printed.split())
        assert "未確定" in compact and "再計算待ち" in compact
        assert "更新途中の数量を含む場合があります" in compact
        assert "変更前の保存値" not in compact and "数量は前回の積算の値" not in compact
    after_project, after_values, _, _ = await _state(db, project_id, member_ids, task_id)
    assert after_values == quantities and after_project.calculation_stale_at is not None

    again = await _new_row(db, organization_id, project_id)
    await _run(project_id, again, _url(async_db_engine))
    project, values, task, _ = await _state(db, project_id, member_ids, again)
    assert project.calculation_stale_at is None and task.result["stale_cleared"] is True
    assert all(a is not None and b is not None and v is not None for a, b, v in values.values())
    if stage == "summary":
        assert values == quantities  # 失敗したのは集計だけ。保存数量は既に新しい。
    response = await client.get(f"/api/projects/{project_id}/export/excel", cookies=auth_cookies)
    assert response.status_code == 200
    book = load_workbook(BytesIO(response.content), data_only=True)
    assert "再計算待ち" not in str(list(book["Summary"].values))


@pytest.mark.parametrize("fallback", [False, True], ids=["normal", "fallback"])
async def test_b5_failure_preserves_a_concurrent_input_change(
        async_db_session, async_db_engine, test_organization, test_user, fallback):
    """形の計算が保存された後、別の取引で入力を変える。失敗時の印は新しい理由・時刻を上書きしない。"""
    db = async_db_session
    organization_id = test_organization.id
    project_id, member_ids, task_id = await _seed(db, test_organization, test_user)
    changed_at = []

    async def change_then_fail(task_db, pid):
        async with async_sessionmaker(task_db.bind, expire_on_commit=False)() as other:
            await other.execute(update(Member).where(Member.id == member_ids[0]).values(height=6.0))
            changed_at.append(await mark_stale(other, pid, "計算中の柱の高さの変更"))
            await other.commit()
        raise RuntimeError("試験: 入力変更後に失敗")

    with ExitStack() as stack:
        stack.enter_context(patch("src.services.estimation_service.EstimationService.calculate_project", change_then_fail))
        if fallback:
            stack.enter_context(patch.object(SpatialCalculationServiceV2, "run_optimized_pipeline",
                                             AsyncMock(side_effect=RuntimeError("試験: 代替経路へ"))))
        await _run(project_id, task_id, _url(async_db_engine))
    project, _, _, _ = await _state(db, project_id, member_ids, task_id)
    assert changed_at and project.calculation_stale_at == changed_at[0]
    assert project.calculation_stale_reason == "計算中の柱の高さの変更"
    again = await _new_row(db, organization_id, project_id)
    await _run(project_id, again, _url(async_db_engine))
    project, _, _, _ = await _state(db, project_id, member_ids, again)
    assert project.calculation_stale_at is None


async def test_b7_clearing_the_mark_fails_once_then_the_fallback_finishes_clean(
        async_db_session, async_db_engine, test_organization, test_user):
    """印を下ろす所で 1 回だけ失敗 → 別の経路でやり直し、最後に印が下りる（数量は 1 回の計算と同じ）"""
    from src.services import calculation_staleness

    project_id, member_ids, task_id = await _seed(async_db_session, test_organization, test_user)
    original = calculation_staleness.clear_stale
    calls = []

    async def fail_once(db, pid, since):
        calls.append(since)
        if len(calls) == 1:
            raise RuntimeError("印を下ろす所で失敗")
        return await original(db, pid, since)

    with patch.object(calculation_staleness, "clear_stale", fail_once):
        outcome = await _run(project_id, task_id, _url(async_db_engine))
    project, quantities, task, _errors = await _state(async_db_session, project_id, member_ids, task_id)
    assert len(calls) == 2 and outcome["mode"] == "legacy_fallback"
    assert task.status == TaskStatus.COMPLETED
    assert project.calculation_stale_at is None
    assert all(area is not None and area > 0 for area, _b, _v in quantities.values())


# ---------------------------------------------------------------------------------------------
# 取込（7: 取込の後ろの段の間に始まった再計算）
# ---------------------------------------------------------------------------------------------
async def test_import_mark_is_newer_than_the_last_member_move(async_db_session, test_organization, test_user):
    """取込の印の時刻は、取込が部材を動かし終えた後。位置合わせの前に始まった再計算は、取込の印を下ろせない
    （直す前は、印を部材を入れた時に立てたきりで、位置合わせの前に始まった再計算が印を下ろせた）"""
    from src.services import floor_origin_alignment
    from src.services.calculation_staleness import clear_stale
    from src.services.import_pipeline_service import ImportPipelineService
    from tests.test_import_commit_boundary import _make_existing_floor

    project, floor, _old = await _make_existing_floor(async_db_session, test_organization, test_user)
    project_id, floor_id = project.id, floor.id
    original = floor_origin_alignment.align_new_members
    started = []

    async def recalculation_starts_here(db, pid, fid, ids):
        started.append(datetime.utcnow())     # ここで再計算が始まり、動く前の部材を読んだとする
        await asyncio.sleep(0.01)
        return await original(db, pid, fid, ids)

    with patch.object(floor_origin_alignment, "align_new_members", recalculation_starts_here):
        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=project_id, image_data=b"", floor_id=floor_id, use_mock=True,
            mode="replace", run_calculation=False)
    assert result["status"] in ("SUCCESS", "PARTIAL") and result.get("data_committed")
    assert started
    async_db_session.expire_all()
    stale_at = (await async_db_session.execute(
        select(Project.calculation_stale_at).where(Project.id == project_id))).scalar_one()
    assert stale_at > started[0]
    # その再計算の終わり: 計算の開始より古い印だけを下ろす → 取込の印は下りない
    assert await clear_stale(async_db_session, project_id, started[0]) is False


# ---------------------------------------------------------------------------------------------
# 一括取込（3 の b2: 符号表の頁の失敗）
# ---------------------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_failed_schedule_page_rows_are_not_saved_by_the_next_page(monkeypatch):
    """符号表の 1 頁目が行を足した途中で失敗し、2 頁目が確定する → 1 頁目の行は保存されない（失敗と表示した頁の
    行が、部材の断面に使われない）。直す前は、2 頁目の確定で 1 頁目の途中の行も保存された"""
    from src.services.batch_import_service import BatchImportService
    from src.services.member_schedule_service import MemberScheduleService
    from src.services.task_progress import NullProgressReporter
    from tests.test_import_batch_pages import TestBatchOrdering

    calls: list = []
    TestBatchOrdering._patch_pipeline(monkeypatch, calls)
    ai = TestBatchOrdering._make_ai(calls)

    class FakeDB:
        def __init__(self):
            self.pending: list[str] = []
            self.saved: list[str] = []

        async def rollback(self):
            self.pending.clear()

        async def commit(self):
            self.saved.extend(self.pending)
            self.pending.clear()

    async def save(db, project_id, schedules, source_page=None, floor_scope=None):
        db.pending.append(f"{source_page} 頁の行")
        if source_page == 2:
            raise RuntimeError("行の途中で失敗")
        await db.commit()
        return {"saved": 1, "skipped_manual": 0}

    monkeypatch.setattr(MemberScheduleService, "save_extracted", staticmethod(save))
    db = FakeDB()
    outcome = await BatchImportService.run(
        db=db, ai=ai, content=b"pdf", project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(),
        mode="replace", pages_plan=[{"page": 2, "role": "SCHEDULE", "floor_id": None},
                                    {"page": 3, "role": "SCHEDULE", "floor_id": None}],
        reporter=NullProgressReporter())
    pages = {entry["page"]: entry["status"] for entry in outcome["result"]["pages"]}
    assert pages == {2: "failed", 3: "done"}
    assert db.saved == ["3 頁の行"]
