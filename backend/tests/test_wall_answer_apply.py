"""壁の答えから作る壁を、計算の前に部材として DB に入れる（段A の A-3 の後半・2026-11-19）。

独立期待値は手計算（`test_wall_answer_sync.py` と同じ形）: 通り X1(0)・X2(6) に 0.6 角の柱、2 階（高さ 4.0）の壁。
下は基礎梁の天端 4.0、上は大梁の下端 7.3。帯は Y1（0.0）の上の厚さ 0.2。腰壁 650 → 壁の部材は中心 (3.0, 0.0)・
階の高さから 1.65・幅 5.4・奥行 0.2・高さ 3.3、開口は下端 0.65・高さ 2.65・幅 5.4。腰壁 1150 → 開口 1.15・2.15。
図面の記録と取込の頁の対応は、読む入口（`load_drawing_inputs`）を差し替えて渡す（取込の部材から対応を取り戻す
処理は別の試験が見る）。読む入口そのものは、図面の無い案件で「今の区間に無い」になることだけを見る。
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.orm import selectinload

from src.db.models import Floor, Member, OperationLog, Project
from src.services import wall_answer_apply
from src.services.calculation_staleness import is_stale
from src.services.wall_answer_apply import sync_answered_walls
from src.services.wall_answers import SETTING_KEY, answer_key
from src.services.wall_bands import BAND_COLUMNS
from src.tasks import calculation_tasks

WANT = {"pos_x": 3.0, "pos_y": 0.0, "pos_z": 1.65, "width": 5.4, "depth": 0.2, "height": 3.3}


def _band():
    band = {"orient": "h", "box": [0.0, (10.0 - 0.1) / 100.0, 0.06, (10.0 + 0.1) / 100.0],
            "thickness_mm": 200, "width_mm": 200, "place": "on_line"}
    return [band.get(column) for column in BAND_COLUMNS]


def _frame(floor_id):
    return {"source": "import_grid", "floor_id": str(floor_id), "model_x": {"X1": 0.0, "X2": 6.0},
            "model_y": {"Y1": 0.0, "Y2": 8.0},
            "fit_x": {"slope": 100.0, "intercept": 0.0}, "fit_y": {"slope": -100.0, "intercept": 10.0}}


def _answer(floor_id, kind="koshi", koshi_mm=650.0):
    value = {"floor_id": str(floor_id), "line": "Y1", "start": "X2", "end": "X1", "kind": kind, "reason": "",
             "by": "u", "at": "2026-11-19T00:00:00"}
    if kind in ("koshi", "koshi_tare"):
        value.update(koshi_mm=koshi_mm, koshi_from="floor")
    return value


def _member(floor, type_, w, d, h, x, y, z, **extra):
    return Member(id=uuid4(), floor_id=floor.id, type=type_, name=type_, width=w, depth=d, height=h,
                  pos_x=x, pos_y=y, pos_z=z, is_deleted=False, is_locked=False, **extra)


@pytest.fixture
def drawing_inputs(monkeypatch):
    state = {}

    async def fake(db, project_id, settings):
        f2 = state["f2"]
        if state.get("stale"):           # 図面 d1 の記録が古い（読み直し待ち）→ 今の記録に入らない
            return {}, {"d1": {3: _frame(f2)}}, {}, {"d1"}
        record = {"pages": {"3": {"wall_bands": {"band_columns": list(BAND_COLUMNS), "bands": [_band()],
                                                 "measures": {}}}}}
        return {"d1": record}, {"d1": {3: _frame(f2)}}, {}, set()

    monkeypatch.setattr(wall_answer_apply, "load_drawing_inputs", fake)
    return state


async def _setup(db, organization, user, answers=None, settings=None):
    project = Project(id=uuid4(), name="壁の答えの部材", organization_id=organization.id, created_by=user.id,
                      settings=dict(settings or {}))
    f1 = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    f2 = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=4.0)
    f3 = Floor(id=uuid4(), project_id=project.id, name="3F", elevation=8.0)
    db.add_all([project, f1, f2, f3])
    await db.flush()
    db.add_all([
        _member(f2, "COL", 0.6, 0.6, 4.0, 0.0, 0.0, 2.0),
        _member(f2, "COL", 0.6, 0.6, 4.0, 6.0, 0.0, 2.0),
        _member(f2, "FGB", 5.4, 0.4, 0.6, 3.0, 0.0, -0.3),
        _member(f3, "GIR", 5.4, 0.4, 0.7, 3.0, 0.0, -0.35),
    ])
    key = answer_key(str(f2.id), "Y1", "X1", "X2")
    if answers is not None:
        project.settings = {**project.settings, SETTING_KEY: {key: answers(f2.id)}}
    await db.commit()
    return project, f2, key


def _pid(project):
    # 確定の後に期限切れになった行の id を、DB を引かずに取る
    return inspect(project).identity[0]


async def _walls(db, project):
    pid = _pid(project)
    db.expire_all()
    return (await db.execute(select(Member).join(Floor, Member.floor_id == Floor.id)
                             .where(Floor.project_id == pid, Member.type == "WAL")
                             .options(selectinload(Member.openings)))).scalars().all()


async def _logs(db, project):
    return (await db.execute(select(OperationLog).where(OperationLog.project_id == _pid(project))
                             .order_by(OperationLog.seq))).scalars().all()


async def _set_answer(db, project, key, value):
    project = await db.get(Project, _pid(project))
    project.settings = {**project.settings, SETTING_KEY: ({key: value} if value else {})}
    await db.commit()


async def test_creates_the_wall_with_its_opening_logs_it_and_marks_stale(async_db_session, test_organization,
                                                                         test_user, drawing_inputs):
    db = async_db_session
    project, f2, key = await _setup(db, test_organization, test_user, answers=_answer)
    drawing_inputs["f2"] = f2.id
    got = await sync_answered_walls(db, _pid(project))
    assert got["changed"] is True and (got["created"], got["updated"], got["deleted"]) == (1, 0, 0)
    assert got["asks"] == 0 and got["unmatched"] == 0 and got["answers"] == 1
    walls = await _walls(db, project)
    assert len(walls) == 1
    wall = walls[0]
    assert {k: getattr(wall, k) for k in WANT} == pytest.approx(WANT)
    assert wall.floor_id == _pid(f2) and wall.is_confirmed is False and wall.is_locked is False
    assert wall.name == "壁 Y1 X2-X1" and wall.properties["wall_answer"]["key"] == key
    assert [(o.offset_x, o.offset_z, o.width, o.height) for o in wall.openings] == [pytest.approx((0.0, 0.65, 5.4, 2.65))]
    assert wall.openings[0].type == "OTHER"
    logs = await _logs(db, project)
    assert [(log.action_type, log.target_table, log.user_id) for log in logs] == [("INSERT", "members", None)]
    assert logs[0].target_id == wall.id
    assert await is_stale(db, _pid(project))


async def test_second_run_keeps_the_wall_and_writes_nothing(async_db_session, test_organization, test_user,
                                                            drawing_inputs):
    db = async_db_session
    project, f2, _key = await _setup(db, test_organization, test_user, answers=_answer)
    drawing_inputs["f2"] = f2.id
    await sync_answered_walls(db, _pid(project))
    before = [w.id for w in await _walls(db, project)]
    got = await sync_answered_walls(db, _pid(project))
    assert got["changed"] is False and got["kept"] == 1 and got["created"] == 0 and got["asks"] == 0
    assert [w.id for w in await _walls(db, project)] == before
    assert len(await _logs(db, project)) == 1


async def test_changed_answer_rewrites_values_and_replaces_the_opening(async_db_session, test_organization,
                                                                        test_user, drawing_inputs):
    db = async_db_session
    project, f2, key = await _setup(db, test_organization, test_user, answers=_answer)
    drawing_inputs["f2"] = f2.id
    await sync_answered_walls(db, _pid(project))
    wall_id = (await _walls(db, project))[0].id
    await _set_answer(db, project, key, _answer(_pid(f2), koshi_mm=1150.0))
    got = await sync_answered_walls(db, _pid(project))
    assert (got["created"], got["updated"], got["deleted"]) == (0, 1, 0)
    walls = await _walls(db, project)
    assert [w.id for w in walls] == [wall_id]
    assert [(o.offset_z, o.height) for o in walls[0].openings] == [pytest.approx((1.15, 2.15))]
    # 全高に答え直すと開口が無くなる
    await _set_answer(db, project, key, _answer(_pid(f2), kind="full"))
    await sync_answered_walls(db, _pid(project))
    walls = await _walls(db, project)
    assert walls[0].openings == [] and walls[0].height == pytest.approx(3.3)
    assert [log.action_type for log in await _logs(db, project)] == ["INSERT", "UPDATE", "UPDATE"]


async def test_removed_answer_deletes_the_wall(async_db_session, test_organization, test_user, drawing_inputs):
    db = async_db_session
    project, f2, key = await _setup(db, test_organization, test_user, answers=_answer)
    drawing_inputs["f2"] = f2.id
    await sync_answered_walls(db, _pid(project))
    await _set_answer(db, project, key, None)
    got = await sync_answered_walls(db, _pid(project))
    assert got["deleted"] == 1 and got["deleted_why"] == {"answer_removed": 1}
    assert await _walls(db, project) == []
    assert [log.action_type for log in await _logs(db, project)] == ["INSERT", "DELETE"]
    # 答えも印の付いた部材も無い案件は何も読まない
    assert await sync_answered_walls(db, _pid(project)) == {"status": "none", "changed": False}


async def test_locked_or_human_modified_wall_is_held(async_db_session, test_organization, test_user, drawing_inputs):
    db = async_db_session
    project, f2, key = await _setup(db, test_organization, test_user, answers=_answer)
    drawing_inputs["f2"] = f2.id
    await sync_answered_walls(db, _pid(project))
    wall = (await _walls(db, project))[0]
    wall.is_locked = True
    await db.commit()
    await _set_answer(db, project, key, _answer(_pid(f2), koshi_mm=1150.0))
    got = await sync_answered_walls(db, _pid(project))
    assert got["changed"] is False and got["held"] == 1 and got["held_why"] == {"locked": 1}
    walls = await _walls(db, project)
    assert [(o.offset_z, o.height) for o in walls[0].openings] == [pytest.approx((0.65, 2.65))]
    wall = walls[0]
    wall.is_locked = False
    wall.properties = {**wall.properties, "human_modified": True}
    await db.commit()
    got = await sync_answered_walls(db, _pid(project))
    assert got["changed"] is False and got["held_why"] == {"human_modified": 1}


async def test_approved_project_is_not_touched(async_db_session, test_organization, test_user, drawing_inputs):
    db = async_db_session
    project, f2, _key = await _setup(db, test_organization, test_user, answers=_answer,
                                     settings={"status": "approved"})
    drawing_inputs["f2"] = f2.id
    assert await sync_answered_walls(db, _pid(project)) == {"status": "approved", "changed": False}
    assert await _walls(db, project) == []


async def test_real_inputs_without_drawings_leave_the_answer_unmatched(async_db_session, test_organization,
                                                                       test_user):
    # 読む入口は差し替えない（図面が無い→記録も対応も無い→答えは今の区間に無い。消さずに数を返す）
    db = async_db_session
    project, _f2, _key = await _setup(db, test_organization, test_user, answers=_answer)
    got = await sync_answered_walls(db, _pid(project))
    assert got["changed"] is False and got["unmatched"] == 1 and got["created"] == 0
    assert await _walls(db, project) == []
    db.expire_all()
    assert (await db.get(Project, _pid(project))).settings[SETTING_KEY]


async def test_sync_failure_does_not_stop_the_calculation(async_db_session, monkeypatch):
    async def broken(db, project_id):
        raise RuntimeError("boom")

    monkeypatch.setattr(wall_answer_apply, "sync_answered_walls", broken)
    got = await calculation_tasks.sync_walls_before_calculation(async_db_session, str(uuid4()))
    assert got == {"status": "error", "changed": False, "error": "RuntimeError"}


def test_summary_counts_sections_counted_by_an_existing_wall():
    # 段A の A-4: 既にある壁で数えた区間は、作った・聞いたと別に数と面積（答えの形の片面）を残す
    plan = {"create": [], "update": [], "delete": [{"id": "w1", "key": "k1", "why": "covered_by_existing"}],
            "keep": [], "held": [], "asks": [{"key": "k3", "code": "existing_wall"}], "unmatched": [], "pages": {},
            "covered": [{"key": "k1", "code": "existing_wall_covers", "cover": {"target_m2": 3.51}},
                        {"key": "k2", "code": "existing_wall_covers", "cover": {"target_m2": 12.0}}]}
    got = wall_answer_apply.summary(plan, 3)
    assert got["covered"] == 2 and got["covered_m2"] == 15.51
    assert got["asks_by"] == {"existing_wall": 1} and got["deleted_why"] == {"covered_by_existing": 1}


async def test_unbuildable_answer_is_recorded_for_the_watch_without_marking_stale(
        async_db_session, test_organization, test_user, drawing_inputs):
    # 段A の A-5: 作れない区間（腰壁 3,300 は内法の高さ 3.3 以上）を、階 × 理由ごとに設定へ残す。数量の入力でないので
    # 要再計算の印は立てない。同じ中身ならもう一度流しても書かない。答えを消すと記録も消える
    from src.services.watches.wall_answer_asks import SETTING_ASKS

    db = async_db_session
    project, f2, key = await _setup(db, test_organization, test_user, answers=lambda fid: _answer(fid, koshi_mm=3300.0))
    drawing_inputs["f2"] = f2_id = inspect(f2).identity[0]
    got = await sync_answered_walls(db, _pid(project))
    assert got["changed"] is False and got["asks"] == 1 and got["asks_record"] == "written"
    db.expire_all()
    saved = await db.get(Project, _pid(project))
    group = saved.settings[SETTING_ASKS]["groups"][0]
    # 両端の通りの間 6.0 × 2 階の高さ 4.0 × 2 面 = 48.0
    assert (group["floor_id"], group["code"], group["count"], group["high_m2"], group["keys"]) == (
        str(f2_id), "no_opening_height", 1, 48.0, [key])
    assert not await is_stale(db, _pid(project)) and await _walls(db, project) == []
    again = await sync_answered_walls(db, _pid(project))
    assert "asks_record" not in again
    await _set_answer(db, project, key, None)
    cleared = await sync_answered_walls(db, _pid(project))
    assert cleared["asks_record"] == "cleared"
    db.expire_all()
    assert SETTING_ASKS not in (await db.get(Project, _pid(project))).settings


async def test_wall_is_kept_while_the_drawing_record_is_stale_and_rebuilt_after_reading(
        async_db_session, test_organization, test_user, drawing_inputs):
    """図面の記録が古い間（読みの版を上げた後など）は、答えから作った壁を消さずに据え置き、件数を結果と見張りの記録に
    出す（2026-11-21 C1 (2)）。部材を変えないので要再計算の印は立てない。読み直すと記録が消え、壁はそのまま"""
    from src.services.calculation_staleness import clear_stale
    from src.services.watches.wall_answer_asks import SETTING_ASKS, STALE

    db = async_db_session
    project, f2, key = await _setup(db, test_organization, test_user, answers=_answer)
    drawing_inputs["f2"] = f2_id = inspect(f2).identity[0]
    await sync_answered_walls(db, _pid(project))
    (wall,) = await _walls(db, project)
    wall_id = wall.id
    await clear_stale(db, _pid(project), datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=24))
    await db.commit()

    drawing_inputs["stale"] = True
    got = await sync_answered_walls(db, _pid(project))
    assert (got["deleted"], got["stale_kept"], got["unmatched"], got["changed"]) == (0, 1, 0, False)
    assert [w.id for w in await _walls(db, project)] == [wall_id]
    assert not await is_stale(db, _pid(project))
    db.expire_all()
    (group,) = (await db.get(Project, _pid(project))).settings[SETTING_ASKS]["groups"]
    assert (group["floor_id"], group["code"], group["count"], group["keys"]) == (str(f2_id), STALE, 1, [key])

    drawing_inputs["stale"] = False
    back = await sync_answered_walls(db, _pid(project))
    assert (back["stale_kept"], back["kept"], back["deleted"], back.get("asks_record")) == (0, 1, 0, "cleared")
    assert [w.id for w in await _walls(db, project)] == [wall_id]


async def test_real_inputs_name_drawings_without_a_current_record_as_pending(async_db_session, test_organization,
                                                                             test_user, tmp_path):
    # 読む入口は差し替えない: 図面はあるが文字の記録が無い（まだ読んでいない）→ 読み直し待ちの図面に入る
    from src.db.models import Drawing

    db = async_db_session
    project, _f2, _key = await _setup(db, test_organization, test_user, answers=_answer)
    drawing = Drawing(id=uuid4(), project_id=_pid(project), filename="plan.pdf", mime="application/pdf",
                      size_bytes=13, page_count=1, path=str(tmp_path / "plan.pdf"), content_sha256="abc")
    db.add(drawing)
    await db.commit()
    records, _frames, _shifts, pending = await wall_answer_apply.load_drawing_inputs(db, _pid(project), {})
    assert records == {} and pending == {str(drawing.id)}
