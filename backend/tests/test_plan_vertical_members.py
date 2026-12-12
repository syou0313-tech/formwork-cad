"""伏図の柱・壁が、どの階のものか（2026-11-11・計画の追記 2 の確認 2-3）。

小さな案件で 2 つの描き方を再現する。階は 基礎・1F・2F・3F・RF。柱リストには 1F〜3F の行がある（基礎階の行は無い）。

- 「下の階」の描き方（_building）: N 階の伏図が、N−1 階の柱を描く。SC1 は 2F から、C9 は 3F から始まる柱で、
  それぞれ 1 つ上の階（3 階・屋上）の伏図にだけ現れる。
- 「その階の床から上」の描き方（_above_building）: 実務の構造図で見た形。下の階で終わる柱（1F だけの C3・C5）が
  2 階伏図に枠だけで描かれ、読取がそれも柱として数えている。3F から始まる C4 は 3 階伏図にある。
  これを「下の階」と判定してはいけない。
"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, MemberSchedule, Project
from src.services import plan_vertical_members as pvm
from src.services.import_pipeline_service import ImportPipelineService



def _column(floor, name, x, page, **extra):
    """伏図から読んだ未確認の柱（高さは階の高さの差から入った値・基準は「階の床から立ち上がる」の既定）。"""
    height = extra.pop("height", 5.0)
    values = dict(
        id=uuid4(), floor_id=floor.id, type="COL", name=name, width=1.1, depth=1.1, height=height,
        pos_x=x, pos_y=0.0, pos_z=height / 2, source_page=page, is_confirmed=False, needs_review=True,
        ai_extracted={
            "height_source": "floor_elevation", "schedule_status": "matched", "confidence": 0.5,
            "input_evidence": {"level": {"reference": "bottom", "value_m": 0.0, "datum": "floor",
                                         "source_text": "既定: 柱は、階の床から立ち上がる"},
                               "unresolved_fields": ["level.assumed"]},
        },
    )
    values.update(extra)
    return Member(**values)


FLOORS = (("基礎", -1.5), ("1F", 0.0), ("2F", 5.0), ("3F", 9.5), ("RF", 14.0))


async def _project(db, org, user, schedule):
    project = Project(id=uuid4(), organization_id=org.id, name="柱の階", created_by=user.id)
    floors = {name: Floor(id=uuid4(), project_id=project.id, name=name, elevation=elevation)
              for name, elevation in FLOORS}
    db.add_all([project, *floors.values()])
    await db.commit()          # 符号表・部材より先に案件と階を確定する（外部キーの順）
    for scope, symbols in schedule:
        for symbol in symbols:
            size = 0.8 if symbol == "SC1" else 1.1
            db.add(MemberSchedule(id=uuid4(), project_id=project.id, floor_scope=scope, symbol=symbol,
                                  member_type="COL", width=size, depth=size, confidence=0.9))
    return project, floors


async def _building(db, org, user, *, schedule=True):
    """「下の階」の描き方の図面を、今までどおり（その階の伏図の階に）取り込んだ直後の状態。"""
    project, floors = await _project(db, org, user, (
        ("1F", ("C1", "C3")), ("2F", ("C1", "SC1")), ("3F", ("C1", "C9"))) if schedule else ())
    members = {
        # 一番下の伏図（基礎）: その階の柱と壁
        "p37_c1a": _column(floors["基礎"], "C1", 0.0, 37, height=1.5),
        "p37_c1b": _column(floors["基礎"], "C1", 8.0, 37, height=1.5),
        "p37_wall": Member(id=uuid4(), floor_id=floors["基礎"].id, type="WAL", name="W20", width=6.0, depth=0.2,
                           height=1.5, pos_x=4.0, pos_y=3.0, pos_z=0.75, source_page=37, is_confirmed=False,
                           ai_extracted={"height_source": "floor_elevation", "input_evidence": {}}),
        # 1 階伏図: 基礎階の柱を描いている（基礎伏図と同じ位置）。柱リストに基礎階の行は無い
        "p38_c1a": _column(floors["1F"], "C1", 0.0, 38),
        "p38_c1b": _column(floors["1F"], "C1", 8.0, 38),
        # 2 階伏図: 1 階の柱。C3 は 1F にだけある
        "p39_c1": _column(floors["2F"], "C1", 0.0, 39, height=4.5),
        "p39_c3a": _column(floors["2F"], "C3", 8.0, 39, height=4.5, width=0.0, depth=0.0),
        "p39_c3b": _column(floors["2F"], "C3", 16.0, 39, height=4.5, width=0.0, depth=0.0),
        "p39_confirmed": _column(floors["2F"], "C3", 24.0, 39, height=4.5, is_confirmed=True),
        # 3 階伏図: 2 階の柱。SC1 は 2F から始まる柱で、2 階伏図には無い
        "p40_c1": _column(floors["3F"], "C1", 0.0, 40, height=4.5),
        "p40_sc1": _column(floors["3F"], "SC1", 8.0, 40, height=4.5, width=0.0, depth=0.0),
        # 屋上伏図: 3 階の柱。C9 は 3F から始まる柱。上の階が無いので高さは未入力だった
        "p41_c1": _column(floors["RF"], "C1", 0.0, 41, height=0.0, pos_z=0.0),
        "p41_c9": _column(floors["RF"], "C9", 8.0, 41, height=0.0, pos_z=0.0, width=0.0, depth=0.0),
    }
    for key in ("p41_c1", "p41_c9"):
        members[key].ai_extracted = {**members[key].ai_extracted, "height_source": "missing"}
    db.add_all(members.values())
    await db.commit()
    return project, floors, {key: member.id for key, member in members.items()}


async def _above_building(db, org, user, *, second_start=False):
    """「その階の床から上」の描き方の図面。下の階で終わる柱（枠だけ）も、読取が柱として数えている。"""
    project, floors = await _project(db, org, user, (
        ("1F", ("C1", "C3", "C5")), ("2F", ("C1", "C6") if second_start else ("C1",)), ("3F", ("C1", "C4"))))
    members = {
        "p38_c1": _column(floors["1F"], "C1", 0.0, 38),
        "p38_c3": _column(floors["1F"], "C3", 8.0, 38),
        "p38_c5": _column(floors["1F"], "C5", 16.0, 38),
        # 2 階伏図: C3・C5 は 1 階で終わる柱（図面では枠だけ）。読取はこれも柱として数えた
        "p39_c1": _column(floors["2F"], "C1", 0.0, 39, height=4.5),
        "p39_c3_outline": _column(floors["2F"], "C3", 8.0, 39, height=4.5, width=0.0, depth=0.0),
        "p39_c5_outline": _column(floors["2F"], "C5", 16.0, 39, height=4.5, width=0.0, depth=0.0),
        # 3 階伏図: C4 は 3F から始まる柱（塗りつぶし）
        "p40_c1": _column(floors["3F"], "C1", 0.0, 40, height=4.5),
        "p40_c4a": _column(floors["3F"], "C4", 24.0, 40, height=4.5),
        "p40_c4b": _column(floors["3F"], "C4", 32.0, 40, height=4.5),
        # 屋上伏図: 3 階で終わる柱（枠だけ）を、読取が柱として数えた
        "p41_c1_outline": _column(floors["RF"], "C1", 0.0, 41, height=0.0, pos_z=0.0, width=0.0, depth=0.0),
        "p41_c4_outline": _column(floors["RF"], "C4", 24.0, 41, height=0.0, pos_z=0.0, width=0.0, depth=0.0),
    }
    if second_start:
        members["p39_c6"] = _column(floors["2F"], "C6", 40.0, 39, height=4.5)
    db.add_all(members.values())
    await db.commit()
    return project, floors, {key: member.id for key, member in members.items()}


async def _choose_below_and_move(db, project, floors):
    """人が案件の設定で「下の階」を選び、一括取込と同じ順（下の階の伏図から）で、各階の伏図の柱・壁を移す。"""
    await db.execute(text("""
        UPDATE projects SET settings = COALESCE(settings, '{}'::jsonb) || CAST(:s AS jsonb) WHERE id = :id
    """), {"s": '{"plan_vertical_members": "below"}', "id": project.id})
    await db.commit()
    totals = {"moved": 0, "kept_lowest": 0, "duplicates_removed": 0, "unresolved_sections": 0}
    for name, _ in FLOORS:
        moved = await pvm.move_floor_verticals_below(db, project.id, floors[name].id)
        for key in totals:
            totals[key] += moved[key]
    await db.commit()
    return totals


async def _rows(db, ids):
    rows = (await db.execute(text("""
        SELECT m.id, f.name AS floor, m.width, m.depth, m.height, m.pos_z, m.review_reason,
               m.ai_extracted->>'plan_vertical' AS plan_vertical,
               m.ai_extracted->>'plan_floor_name' AS plan_floor,
               m.ai_extracted->>'schedule_status' AS schedule_status
        FROM members m JOIN floors f ON f.id = m.floor_id WHERE m.id = ANY(:ids)
    """), {"ids": list(ids.values())})).all()
    by_id = {row.id: row for row in rows}
    return {key: by_id.get(member_id) for key, member_id in ids.items()}


def test_only_the_human_choice_moves_members_a_suggestion_alone_does_not():
    assert pvm.effective(None) == pvm.ABOVE
    assert pvm.effective({}) == pvm.ABOVE
    assert pvm.effective({pvm.SETTING_KEY: "below"}) == pvm.BELOW
    # 一括取込が残した候補だけでは、扱いは変わらない（人が選ぶまで今のまま）
    assert pvm.effective({pvm.SUGGESTION_KEY: {"value": "below"}}) == pvm.ABOVE
    assert pvm.suggested_value({pvm.SUGGESTION_KEY: {"value": "below"}}) == pvm.BELOW
    assert pvm.effective({pvm.SETTING_KEY: "above", pvm.SUGGESTION_KEY: {"value": "below"}}) == pvm.ABOVE
    assert pvm.effective({pvm.SETTING_KEY: "sideways"}) == pvm.ABOVE
    assert pvm.setting_value({pvm.SETTING_KEY: "sideways"}) == pvm.AUTO
    assert pvm.suggested_value({pvm.SUGGESTION_KEY: {"value": "sideways"}}) is None


def test_decision_needs_a_clear_majority():
    assert pvm.decide({"below": 3, "above": 0}) == pvm.BELOW
    assert pvm.decide({"below": 0, "above": 4}) == pvm.ABOVE
    assert pvm.decide({"below": 1, "above": 0}) is None          # 1 件の読み違いで決めない
    assert pvm.decide({"below": 3, "above": 2}) is None          # 割れている
    assert pvm.decide({"below": 0, "above": 0}) is None


async def test_votes_come_from_columns_that_start_at_a_floor(async_db_session, test_organization, test_user):
    db = async_db_session
    project, _, _ = await _building(db, test_organization, test_user)
    votes = await pvm.collect_votes(db, project.id)
    # SC1（2F から始まる）は 2 階伏図に無く 3 階伏図にある。C9（3F から始まる）は 3 階伏図に無く屋上伏図にある。
    # 1F の符号は、基礎階が柱リストに無いので数えない。2 階伏図の C3（1F にだけある）は証拠にしない
    assert (votes["below"], votes["above"]) == (2, 0)
    assert votes["floors"] == 2
    assert votes["examples"] == [
        "SC1（柱リストで 2F から始まる）は 2F の伏図に無く、3F の伏図に 1 本あります",
        "C9（柱リストで 3F から始まる）は 3F の伏図に無く、RF の伏図に 1 本あります",
    ]
    assert pvm.reason_text(votes) == "・".join(votes["examples"])


async def test_one_starting_symbol_alone_does_not_decide(async_db_session, test_organization, test_user):
    """証拠が 1 組だけの時は決めない（断面リストの 1 行の読み違いで、建物全体の柱を動かさない）。"""
    db = async_db_session
    project, _, ids = await _building(db, test_organization, test_user)
    await db.execute(text("DELETE FROM member_schedules WHERE project_id = :pid AND symbol = 'C9'"),
                     {"pid": project.id})
    await db.commit()
    votes = await pvm.collect_votes(db, project.id)
    assert (votes["below"], votes["above"]) == (1, 0)
    assert await pvm.suggest_for_project(db, project.id) is None
    assert (await _rows(db, ids))["p39_c3a"].floor == "2F"


async def test_columns_that_end_below_are_not_evidence_for_the_lower_floor_reading(
        async_db_session, test_organization, test_user):
    """「その階の床から上」の図面で、下の階で終わる柱（枠だけ）が柱として読まれていても、「下の階」と決めない。

    実務の構造図（2026-11-11）: 2 階伏図の C3・C5（1 階にだけある柱）は枠だけの柱だった。これを「下の階の柱を
    描いている証拠」に数えると、建物全体の柱を 1 階ぶん下へ動かしてしまう。
    """
    db = async_db_session
    project, _, ids = await _above_building(db, test_organization, test_user)
    votes = await pvm.collect_votes(db, project.id)
    # 証拠は、3F から始まる C4 が 3 階伏図にあること（above に 1 票）だけ
    assert (votes["below"], votes["above"]) == (0, 1)
    assert votes["examples"] == ["C4（柱リストで 3F から始まる）は 3F の伏図に 2 本あります"]
    assert await pvm.suggest_for_project(db, project.id) is None
    await db.commit()
    rows = await _rows(db, ids)
    assert rows["p39_c3_outline"].floor == "2F" and rows["p40_c4a"].floor == "3F"
    settings = await pvm.project_settings(db, project.id)
    assert pvm.effective(settings) == pvm.ABOVE and pvm.SUGGESTION_KEY not in settings


async def test_two_starting_symbols_on_their_own_plans_record_the_above_reading_and_move_nothing(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project, _, ids = await _above_building(db, test_organization, test_user, second_start=True)
    result = await pvm.suggest_for_project(db, project.id)
    await db.commit()
    assert result["value"] == pvm.ABOVE
    settings = await pvm.project_settings(db, project.id)
    assert settings[pvm.SUGGESTION_KEY]["value"] == pvm.ABOVE and settings[pvm.SUGGESTION_KEY]["above_votes"] == 2
    rows = await _rows(db, ids)
    assert all(row.plan_vertical is None for row in rows.values())
    assert not await pvm.has_moved_members(db, project.id)


async def test_no_schedule_means_no_decision_and_nothing_moves(async_db_session, test_organization, test_user):
    db = async_db_session
    project, _, ids = await _building(db, test_organization, test_user, schedule=False)
    assert await pvm.suggest_for_project(db, project.id) is None
    await db.commit()
    rows = await _rows(db, ids)
    assert rows["p39_c3a"].floor == "2F" and rows["p39_c3a"].plan_vertical is None
    settings = (await db.execute(text("SELECT settings FROM projects WHERE id=:id"), {"id": project.id})).scalar()
    assert pvm.SUGGESTION_KEY not in (settings or {})


async def test_suggestion_is_recorded_without_moving_then_the_human_choice_moves_one_floor_down(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project, floors, ids = await _building(db, test_organization, test_user)
    assert not await pvm.has_moved_members(db, project.id)
    suggestion = await pvm.suggest_for_project(db, project.id)
    await db.commit()

    # 一括取込の最後: 候補（下の階）と理由を残す。部材は動かさない
    assert suggestion["value"] == pvm.BELOW
    assert "SC1" in suggestion["reason"] and "C9" in suggestion["reason"]
    settings = (await db.execute(text("SELECT settings FROM projects WHERE id=:id"), {"id": project.id})).scalar()
    assert settings[pvm.SUGGESTION_KEY]["value"] == pvm.BELOW
    assert settings[pvm.SUGGESTION_KEY]["below_votes"] == 2
    assert pvm.effective(settings) == pvm.ABOVE
    assert all(row.plan_vertical is None for row in (await _rows(db, ids)).values())
    assert await pvm.suggest_for_project(db, project.id) is None          # 同じ候補は繰り返し知らせない

    # 人が「下の階」を選んで取り込み直した時と同じ処理（各階の伏図の柱・壁を、下の階から順に移す）
    result = await _choose_below_and_move(db, project, floors)

    rows = await _rows(db, ids)
    # 2 階伏図の柱 → 1F。高さは 1 階の階高（2F の床 5.0 − 1F の床 0.0）、中心はその半分。断面は 1F の行
    for key in ("p39_c1", "p39_c3a", "p39_c3b"):
        row = rows[key]
        assert (row.floor, row.plan_vertical, row.plan_floor) == ("1F", "below", "2F"), key
        assert (row.height, row.pos_z) == (5.0, 2.5), key
        assert (row.width, row.depth, row.schedule_status) == (1.1, 1.1, "matched"), key
    # 3 階伏図の柱 → 2F。高さは 2 階の階高（9.5 − 5.0）。SC1 は 2F の断面
    assert (rows["p40_sc1"].floor, rows["p40_sc1"].height, rows["p40_sc1"].pos_z) == ("2F", 4.5, 2.25)
    assert (rows["p40_sc1"].width, rows["p40_sc1"].schedule_status) == (0.8, "matched")
    assert rows["p40_c1"].floor == "2F"
    # 屋上伏図の柱 → 3F。上の階が無く高さが未入力だった柱にも、3 階の階高（14.0 − 9.5）が入る。C9 は 3F の断面
    assert (rows["p41_c9"].floor, rows["p41_c9"].height, rows["p41_c9"].pos_z) == ("3F", 4.5, 2.25)
    assert (rows["p41_c9"].width, rows["p41_c9"].schedule_status) == (1.1, "matched")
    assert rows["p41_c1"].floor == "3F"
    # 人が確認した柱は動かさない
    assert rows["p39_confirmed"].floor == "2F" and rows["p39_confirmed"].plan_vertical is None
    # 一番下の伏図の柱・壁は、その階のまま
    for key in ("p37_c1a", "p37_c1b", "p37_wall"):
        assert (rows[key].floor, rows[key].plan_vertical) == ("基礎", "lowest"), key
    # 1 階伏図の柱は基礎階へ移るが、基礎伏図の柱と同じ位置なので重ねて作らない
    assert rows["p38_c1a"] is None and rows["p38_c1b"] is None
    assert (result["moved"], result["kept_lowest"], result["duplicates_removed"]) == (7, 3, 2)

    # もう一度呼んでも、何も動かない
    for floor in floors.values():
        assert (await pvm.move_floor_verticals_below(db, project.id, floor.id))["moved"] == 0
    assert await pvm.has_moved_members(db, project.id)


async def test_lower_floor_without_a_section_row_gets_no_borrowed_section(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project, floors, ids = await _building(db, test_organization, test_user)
    # 基礎伏図を取り込んでいない案件: 1 階伏図の柱は基礎階へ移り、柱リストに基礎階の行が無いので断面は入らない
    await db.execute(text("DELETE FROM members WHERE source_page = 37 AND floor_id = :fid"),
                     {"fid": floors["基礎"].id})
    await db.commit()
    result = await _choose_below_and_move(db, project, floors)
    rows = await _rows(db, ids)
    row = rows["p38_c1a"]
    assert (row.floor, row.plan_vertical, row.schedule_status) == ("基礎", "below", "unresolved_floor")
    assert (row.width, row.depth) == (0.0, 0.0)
    assert (row.height, row.pos_z) == (1.5, 0.75)
    assert "基礎 の断面が無い符号です" in row.review_reason and "流用していません" in row.review_reason
    assert result["unresolved_sections"] == 2 and result["duplicates_removed"] == 0


async def test_explicit_choices_win_over_the_evidence(async_db_session, test_organization, test_user):
    db = async_db_session
    project, floors, ids = await _building(db, test_organization, test_user)
    await db.execute(text("UPDATE projects SET settings = CAST(:s AS jsonb) WHERE id = :id"),
                     {"s": '{"plan_vertical_members": "above"}', "id": project.id})
    await db.commit()
    # 人が「その階の床から上」を選んでいれば、証拠があっても候補を出さない
    assert await pvm.suggest_for_project(db, project.id) is None
    assert pvm.effective(await pvm.project_settings(db, project.id)) == pvm.ABOVE
    assert (await _rows(db, ids))["p39_c3a"].floor == "2F"

    # 人が「下の階」を選んでいれば、その階の伏図の柱だけを移せる（証拠は要らない。候補も出さない）
    await db.execute(text("UPDATE projects SET settings = CAST(:s AS jsonb) WHERE id = :id"),
                     {"s": '{"plan_vertical_members": "below"}', "id": project.id})
    await db.commit()
    assert pvm.effective(await pvm.project_settings(db, project.id)) == pvm.BELOW
    assert await pvm.suggest_for_project(db, project.id) is None
    moved = await pvm.move_floor_verticals_below(db, project.id, floors["2F"].id)
    await db.commit()
    assert moved["moved"] == 3 and moved["from_floors"] == ["2F"] and moved["to_floors"] == ["1F"]
    rows = await _rows(db, ids)
    assert rows["p39_c3a"].floor == "1F" and rows["p40_sc1"].floor == "3F"


async def test_unmoved_columns_of_the_lower_page_are_not_treated_as_duplicates(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project, floors, ids = await _building(db, test_organization, test_user)
    # 3 階伏図だけを「下の階」の扱いで移す。2F には、2 階伏図から読んだまま動かしていない柱が同じ位置にあるが、
    # それは 2F の柱と決まっていない（1F へ移るはずの柱）ので、重なりの相手にしない
    moved = await pvm.move_floor_verticals_below(db, project.id, floors["3F"].id)
    await db.commit()
    assert (moved["moved"], moved["duplicates_removed"]) == (2, 0)
    rows = await _rows(db, ids)
    assert rows["p40_c1"].floor == "2F" and rows["p39_c1"].floor == "2F"


@pytest.mark.parametrize("source_floor", ["基礎", "1F"])
async def test_regional_columns_and_walls_need_review_when_origins_can_differ(
        async_db_session, test_organization, test_user, source_floor):
    db = async_db_session
    project, floors = await _project(db, test_organization, test_user, ())
    source, target = floors[source_floor], floors["基礎"]
    left = [{"x1": 0, "y1": 0, "x2": 5, "y2": 5}]
    right = [{"x1": 10, "y1": 0, "x2": 15, "y2": 5}]

    def make(x, key, regions, *, previous=False, kind="COL", origin=source):
        ai = {"jww_regions": regions, "import_floor_id": str(origin.id)}
        if key:
            ai["import_source_key"] = key
        if previous:
            ai["plan_vertical"] = "lowest"
        return _column(target if previous else source, f"C{x}", x, 1, type=kind, ai_extracted=ai)

    old = [
        make(0, "left", left, previous=True),
        make(0, "third", left, previous=True),  # 既存が2本でも新規1本の確認
        make(2, None, [], previous=True, kind="WAL"),
        make(4, "right", right, previous=True),
        make(6, "left", left, previous=True, origin=floors["2F"]),
        make(8, "right", right, previous=True),
        make(10, "whole", [], previous=True),
    ]
    retained = [
        make(0, "right", right), make(2, "left", left, kind="WAL"),
        make(4, "whole", []), make(6, "left", left),
    ]
    duplicates = [make(8, "right", right), make(10, "another-whole", [])]
    db.add_all([*old, *retained, *duplicates])
    await db.commit()
    result = await pvm.move_floor_verticals_below(db, project.id, source.id)
    await db.commit()
    assert result["unresolved_duplicates"] == len(retained)
    assert result["duplicates_removed"] == len(duplicates)
    assert result["kept_lowest" if source == target else "moved"] == len(retained)
    rows = await _rows(db, {m.id: m.id for m in [*old, *retained, *duplicates]})
    assert all(rows[m.id].floor == target.name for m in [*old, *retained])
    assert all(rows[m.id] is None for m in duplicates)


async def test_replace_under_below_keeps_columns_owned_by_the_upper_page(
        async_db_session, test_organization, test_user):
    """「下の階」の案件で 1 階伏図を取り込み直しても、2 階伏図から移ってきた 1F の柱は消さない。"""
    db = async_db_session
    project, floors, ids = await _building(db, test_organization, test_user)
    await _choose_below_and_move(db, project, floors)
    # 1F に、1 階伏図から読んだ梁（この頁の持ち物）を置く
    beam_id = uuid4()
    db.add(Member(id=beam_id, floor_id=floors["1F"].id, type="GIR", name="G1", width=0.5, depth=8.0, height=0.9,
                  pos_x=4.0, pos_y=0.0, pos_z=-0.45, source_page=38, is_confirmed=False))
    await db.commit()

    result = await ImportPipelineService.run_import_pipeline(
        db=db, project_id=project.id, image_data=b"", floor_id=floors["1F"].id, use_mock=True,
        page=38, mode="replace", run_calculation=False,
    )
    assert result["status"] == "SUCCESS"

    alive = set((await db.execute(text(
        "SELECT m.id FROM members m JOIN floors f ON f.id = m.floor_id WHERE f.project_id = :pid"),
        {"pid": project.id})).scalars())
    # 2 階伏図から移ってきた 1F の柱（上の頁の持ち物）は残る
    for key in ("p39_c1", "p39_c3a", "p39_c3b"):
        assert ids[key] in alive, key
    # この頁の持ち物（1F の梁）は置き換えで消える
    assert beam_id not in alive
    # 取り込み直した頁の柱・壁は、基礎階へ移っている（1F には、この頁の柱・壁は残らない）
    here = (await db.execute(text("""
        SELECT count(*) FROM members WHERE floor_id = :fid AND source_page = 38 AND type = ANY(:types)
    """), {"fid": floors["1F"].id, "types": list(pvm.VERTICAL_TYPES)})).scalar_one()
    assert here == 0
    assert any(w["code"] == "W_PLAN_VERTICALS_BELOW" for w in result["warnings"]) \
        or (result.get("members_created") or 0) > 0


async def test_symbol_missing_from_the_schedule_keeps_the_section_read_from_the_plan(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project, floors, _ = await _building(db, test_organization, test_user)
    # 符号表に符号そのものが無い柱（伏図で断面を読めた）。下の階へ移しても、読んだ断面を消さない
    odd = _column(floors["2F"], "X9", 32.0, 39, height=4.5, width=0.7, depth=0.9)
    odd.ai_extracted = {**odd.ai_extracted, "schedule_status": "missing"}
    db.add(odd)
    await db.commit()
    odd_id = odd.id
    await pvm.move_floor_verticals_below(db, project.id, floors["2F"].id)
    await db.commit()
    row = (await _rows(db, {"odd": odd_id}))["odd"]
    assert (row.floor, row.schedule_status) == ("1F", "missing")
    assert (row.width, row.depth) == (0.7, 0.9)


async def test_reimport_after_switching_back_to_above_cleans_up_its_own_moved_columns(
        async_db_session, test_organization, test_user):
    """「下の階」で登録した後に「その階の床から上」へ変えて 2 階伏図を取り込み直す。

    2 階伏図から読んで 1F へ移してあった柱は消す（この階の伏図の持ち物。残すと 1F が二重になる）。
    3 階伏図から 2F へ移ってきた柱は消さない（上の階の伏図の持ち物。3 階伏図を取り込み直した時に片付く）。
    """
    db = async_db_session
    project, floors, ids = await _building(db, test_organization, test_user)
    await _choose_below_and_move(db, project, floors)
    await db.execute(text("""
        UPDATE projects SET settings = settings || CAST(:s AS jsonb) WHERE id = :id
    """), {"s": '{"plan_vertical_members": "above"}', "id": project.id})
    await db.commit()

    result = await ImportPipelineService.run_import_pipeline(
        db=db, project_id=project.id, image_data=b"", floor_id=floors["2F"].id, use_mock=True,
        page=39, mode="replace", run_calculation=False,
    )
    assert result["status"] == "SUCCESS"
    alive = set((await db.execute(text(
        "SELECT m.id FROM members m JOIN floors f ON f.id = m.floor_id WHERE f.project_id = :pid"),
        {"pid": project.id})).scalars())
    for key in ("p39_c1", "p39_c3a", "p39_c3b"):
        assert ids[key] not in alive, key          # 1F へ移してあった、この階の伏図の柱
    for key in ("p40_c1", "p40_sc1"):
        assert ids[key] in alive, key              # 3 階伏図から 2F へ移ってきた柱
    assert ids["p39_confirmed"] in alive           # 人が確認した柱
    # 取り込み直した柱・壁は、今の扱い（その階の床から上）なので 2F にある
    moved_now = (await db.execute(text("""
        SELECT count(*) FROM members m JOIN floors f ON f.id = m.floor_id
        WHERE f.project_id = :pid AND m.source_page = 39 AND m.ai_extracted->>'plan_vertical' = 'below'
    """), {"pid": project.id})).scalar_one()
    assert moved_now == 0
    assert not any(w["code"] == "W_PLAN_VERTICALS_BELOW" for w in result["warnings"])


async def test_columns_not_listed_for_the_floor_are_set_aside_as_columns_ending_below(
        async_db_session, test_organization, test_user):
    """「その階の床から上」の図面で、下の階で終わる柱（枠だけ）を柱として読んだものを外す（復元できる）。"""
    db = async_db_session
    project, floors, ids = await _above_building(db, test_organization, test_user)
    outlines = ("p39_c3_outline", "p39_c5_outline", "p41_c1_outline", "p41_c4_outline")
    await db.execute(text("""
        UPDATE members SET ai_extracted = ai_extracted || '{"schedule_status": "unresolved_floor"}'::jsonb
        WHERE id = ANY(:ids)
    """), {"ids": [ids[key] for key in outlines]})
    # 基礎階の柱（柱リストに基礎階の行が無い）と、人が確認した柱も、その階の断面が無い状態にしておく
    stub = _column(floors["基礎"], "C1", 0.0, 37, height=1.5, width=0.0, depth=0.0)
    confirmed = _column(floors["2F"], "C3", 48.0, 39, height=4.5, is_confirmed=True)
    for member in (stub, confirmed):
        member.ai_extracted = {**member.ai_extracted, "schedule_status": "unresolved_floor"}
    db.add_all([stub, confirmed])
    await db.commit()
    stub_id, confirmed_id = stub.id, confirmed.id
    everything = [*ids.values(), stub_id, confirmed_id]

    second = await pvm.remove_columns_ending_below(db, project.id, floors["2F"].id, everything)
    top = await pvm.remove_columns_ending_below(db, project.id, floors["RF"].id, everything)
    lowest = await pvm.remove_columns_ending_below(db, project.id, floors["基礎"].id, everything)
    third = await pvm.remove_columns_ending_below(db, project.id, floors["3F"].id, everything)
    await db.commit()

    # 2F: 柱リストに 2F の行がある → 2F に無い符号（C3・C5）の柱は外す。RF: 行のあるどの階よりも上 → 外す
    assert second == {"removed": 2, "symbols": {"C3": 1, "C5": 1}}
    assert top == {"removed": 2, "symbols": {"C1": 1, "C4": 1}}
    # 基礎階: 行のある階より下 → 外さない。3F: その階の符号の柱だけなので、外すものが無い
    assert lowest["removed"] == 0 and third["removed"] == 0
    state = dict((await db.execute(text(
        "SELECT id, is_deleted FROM members WHERE id = ANY(:ids)"), {"ids": everything})).all())
    for key in outlines:
        assert state[ids[key]] is True, key
    for key in ("p38_c3", "p39_c1", "p40_c4a", "p40_c1"):
        assert not state[ids[key]], key
    assert not state[stub_id] and not state[confirmed_id]
    reason = (await db.execute(text("SELECT review_reason FROM members WHERE id = :id"),
                               {"id": ids["p39_c3_outline"]})).scalar_one()
    assert reason == pvm.ENDED_BELOW_REASON

    # 「下の階」を選んでいる案件では何もしない
    await db.execute(text("UPDATE members SET is_deleted = FALSE WHERE id = ANY(:ids)"), {"ids": everything})
    await db.execute(text("UPDATE projects SET settings = CAST(:s AS jsonb) WHERE id = :id"),
                     {"s": '{"plan_vertical_members": "below"}', "id": project.id})
    await db.commit()
    assert (await pvm.remove_columns_ending_below(db, project.id, floors["2F"].id, everything))["removed"] == 0


@pytest.mark.parametrize("value,accepted", [("auto", True), ("above", True), ("below", True),
                                            (None, True), ("sideways", False), (1, False)])
def test_project_settings_accept_only_the_defined_choices(value, accepted):
    from pydantic import ValidationError

    from src.api.projects import ProjectUpdate

    payload = {"settings": {pvm.SETTING_KEY: value}}
    if accepted:
        assert ProjectUpdate(**payload).settings[pvm.SETTING_KEY] == value
    else:
        with pytest.raises(ValidationError, match="伏図の柱・壁の階"):
            ProjectUpdate(**payload)


async def test_moving_down_remakes_the_import_value_contract(async_db_session, test_organization, test_user):
    """取込の時の値の契約（読取のハーネス 段 1 の (2)）は、下の階へ移した後の値と出どころで作り直す。契約の無い部材には作らない"""
    from sqlalchemy import select

    from src.services.import_value_contract import with_import_contract
    from src.services.value_contract import VALUE_CONTRACT_KEY
    from src.services.value_sources import load_rows

    db = async_db_session
    project, floors, ids = await _building(db, test_organization, test_user)
    for key in ("p39_c1", "p41_c9"):
        member = await db.get(Member, ids[key])
        member.properties = with_import_contract(member)
    await db.commit()
    before = (await db.get(Member, ids["p41_c9"])).properties[VALUE_CONTRACT_KEY]["fields"]

    await _choose_below_and_move(db, project, floors)

    sources = {row["id"]: row["sources"] for row in await load_rows(db, project.id, None)}
    for key in ("p39_c1", "p41_c9"):
        member = (await db.execute(select(Member).where(Member.id == ids[key]).execution_options(
            populate_existing=True))).scalar_one()
        saved = member.properties[VALUE_CONTRACT_KEY]["fields"]
        assert {f: c["state"] for f, c in saved.items()} == {f: s["state"] for f, s in sources[str(member.id)].items()}, key
        for field in ("width", "depth", "height"):
            if "value" in saved[field]:
                assert saved[field]["value"] == pytest.approx(getattr(member, field)), (key, field)
    # 屋上伏図で高さが 0 だった柱は、移した後（3 階の階高 4.5）の契約に替わる
    after = (await db.get(Member, ids["p41_c9"])).properties[VALUE_CONTRACT_KEY]["fields"]
    assert after["height"] != before["height"] and after["height"].get("value") == pytest.approx(4.5)
    other = (await db.execute(select(Member).where(Member.id == ids["p40_c1"]))).scalar_one()
    assert VALUE_CONTRACT_KEY not in (other.properties or {})
