"""取込んだ頁の部材の位置を、ほかの階と通り芯が重なるようにそろえる（2026-11-11）。

取込は頁ごとに「位置の基準の柱」を原点にする。階によって建物の大きさが違うと原点がずれる
（実務の構造図で、基礎〜2 階は XA1 が 0、3 階〜屋上は XA2 が 0。上の階が 8.4m ずれていた）。

確かめること:
  - 同じ名前の通り芯がほかの階と同じ位置になるように、その取込で作った部材だけが平行移動する
  - 共通の通り芯が 2 本未満・間隔が合わない時は動かさない（推測で動かさない）
  - この階に前からある部材（確認済みで残した部材）があれば、それに合わせる
  - そろっている階へは、その階に無い名前の通り芯を案件の位置から補う（そろっていない階には補わない）
"""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.services.floor_origin_alignment import align_new_members, axis_shift, plan_shift
from src.services.grid_positions import grids_from_placements, with_borrowed_lines

LOWER, UPPER = "floor-2f", "floor-3f"
SPAN = 8.4


def row(member_id, floor, x, y, grid_x, grid_y, kind="COL", direction=None):
    return SimpleNamespace(id=member_id, floor_id=floor, type=kind, pos_x=x, pos_y=y,
                           placement={"grid_x": grid_x, "grid_y": grid_y, "direction": direction})


def lower_floor():
    """XA1 が 0 の階（XA1〜XA4・YA7〜YA6）"""
    return [row(f"l{i}{j}", LOWER, -SPAN * i, 12.8 * j, f"XA{i + 1}", f"YA{7 - j}") for i in range(4) for j in range(2)]


def upper_floor(shift=SPAN):
    """XA1 の無い上の階（XA2〜XA4）。位置の基準の柱が XA2 なので、XA2 が 0"""
    return [row(f"u{i}{j}", UPPER, -SPAN * i + shift, 12.8 * j, f"XA{i + 1}", f"YA{7 - j}")
            for i in range(1, 4) for j in range(2)]


# ---------------------------------------------------------------- ずれの出し方
def test_axis_shift_moves_only_when_two_or_more_lines_agree():
    assert axis_shift({"XA2": 0.0, "XA3": -8.4}, {"XA1": 0.0, "XA2": -8.4, "XA3": -16.8}) == {
        "shift": -8.4, "common": 2, "spread": 0.0, "status": "move"}
    assert axis_shift({"XA2": -8.4, "XA3": -16.8}, {"XA2": -8.4, "XA3": -16.8})["status"] == "aligned"
    assert axis_shift({"XA2": 0.0}, {"XA2": -8.4}) == {"shift": 0.0, "common": 1, "spread": None, "status": "too_few"}
    # 間隔が合わない（こちらは 8.4m、相手は 9.0m）→ 動かさない
    inconsistent = axis_shift({"XA2": 0.0, "XA3": -8.4}, {"XA2": -8.4, "XA3": -17.4})
    assert inconsistent["status"] == "inconsistent" and inconsistent["shift"] == 0.0
    # 1cm ほどの読みの揺れは同じ間隔と見る
    assert axis_shift({"XA2": 0.0, "XA3": -8.41}, {"XA2": -8.4, "XA3": -16.8})["status"] == "move"


def test_plan_shift_aligns_the_upper_floor_to_the_other_floors():
    rows = lower_floor() + upper_floor()
    plan = plan_shift(rows, UPPER, {r.id for r in rows if r.floor_id == UPPER})
    assert (plan["dx"], plan["dy"]) == (-SPAN, 0.0)
    assert plan["reference"] == {"X": "other_floors", "Y": "other_floors"}
    assert plan["axes"]["X"]["status"] == "move" and plan["axes"]["Y"]["status"] == "aligned"
    # 最初の頁（ほかの階がまだ無い）は動かさない
    first = plan_shift(lower_floor(), LOWER, {r.id for r in lower_floor()})
    assert (first["dx"], first["dy"]) == (0.0, 0.0) and first["axes"]["X"]["status"] == "too_few"


def test_plan_shift_prefers_members_already_on_the_same_floor():
    # この階に、前の取込で残した確認済みの柱（そろえる前の位置＝XA2 が 0）がある。新しい部材はそれに合わせる
    kept = [row("k1", UPPER, 0.0, 0.0, "XA2", "YA7"), row("k2", UPPER, -SPAN, 12.8, "XA3", "YA6")]
    new = upper_floor()
    plan = plan_shift(lower_floor() + kept + new, UPPER, {r.id for r in new})
    assert plan["reference"]["X"] == "same_floor" and (plan["dx"], plan["dy"]) == (0.0, 0.0)


def test_borrowed_lines_only_for_floors_that_agree_with_the_project():
    aligned = grids_from_placements(lower_floor() + upper_floor(shift=0.0))
    borrowed = with_borrowed_lines(aligned)
    assert "XA1" not in aligned[UPPER]["X"] and borrowed[UPPER]["X"]["XA1"] == 0.0     # 上の階に無い XA1 を補う
    # そろっていない階（上の階の XA2 が 0）には補わない
    misaligned = with_borrowed_lines(grids_from_placements(lower_floor() + upper_floor()))
    assert "XA1" not in misaligned[UPPER]["X"]


# ---------------------------------------------------------------- DB での平行移動
async def test_align_new_members_translates_only_the_new_members(async_db_session, test_organization, test_user):
    db = async_db_session
    project = Project(id=uuid4(), name="階の位置", created_by=test_user.id, organization_id=test_organization.id)
    lower = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=5.0)
    upper = Floor(id=uuid4(), project_id=project.id, name="3F", elevation=9.5)
    db.add_all([project, lower, upper])
    await db.commit()

    def column(floor, x, y, grid_x, grid_y, **extra):
        return Member(id=uuid4(), floor_id=floor.id, name="C1", type="COL", width=.8, depth=.8, height=4.5,
                      pos_x=x, pos_y=y, pos_z=2.25, relative_x=x, relative_y=y,
                      ai_extracted={"input_evidence": {"placement": {"grid_x": grid_x, "grid_y": grid_y}}}, **extra)

    lower_columns = [column(lower, -SPAN * i, 12.8 * j, f"XA{i + 1}", f"YA{7 - j}") for i in range(4) for j in range(2)]
    upper_columns = [column(upper, -SPAN * (i - 1), 12.8 * j, f"XA{i + 1}", f"YA{7 - j}", is_anchor=(i == 1 and j == 0))
                     for i in range(1, 4) for j in range(2)]
    slab = Member(id=uuid4(), floor_id=upper.id, name="S15", type="SLB", width=8.4, depth=12.8, height=.15,
                  pos_x=-4.2, pos_y=6.4, pos_z=4.4, relative_x=-4.2, relative_y=6.4, ai_extracted={})
    db.add_all([*lower_columns, *upper_columns, slab])
    await db.commit()
    await db.execute(text("UPDATE members SET geometry = ST_MakeEnvelope(pos_x - width / 2, pos_y - depth / 2, "
                          "pos_x + width / 2, pos_y + depth / 2, 0) WHERE floor_id = :fid"), {"fid": upper.id})
    await db.commit()

    new_ids = [m.id for m in (*upper_columns, slab)]
    result = await align_new_members(db, project.id, upper.id, new_ids)
    await db.commit()
    assert result["moved"] == 7 and (result["dx"], result["dy"]) == (-SPAN, 0.0)

    saved = (await db.execute(text("""
        SELECT m.name, m.type, round(m.pos_x::numeric, 3) AS x, round(m.pos_y::numeric, 3) AS y,
               round(m.relative_x::numeric, 3) AS rx, m.is_anchor,
               round(ST_XMin(m.geometry)::numeric, 3) AS gx0, round(ST_XMax(m.geometry)::numeric, 3) AS gx1,
               m.ai_extracted -> 'input_evidence' -> 'placement' ->> 'grid_x' AS grid_x, f.name AS floor
        FROM members m JOIN floors f ON f.id = m.floor_id WHERE f.project_id = :pid
    """), {"pid": project.id})).fetchall()
    for item in saved:
        if item.type == "COL":
            # 同じ名前の通り芯は、どの階でも同じ位置（XA(n) = −8.4 × (n − 1)）
            assert float(item.x) == pytest.approx(-SPAN * (int(item.grid_x[2:]) - 1)), (item.floor, item.grid_x)
            assert float(item.rx) == float(item.x)
        if item.floor == "3F":
            assert item.is_anchor is False          # 動かした階の「位置の基準の柱」の印は外す
    moved_slab = next(item for item in saved if item.type == "SLB")
    assert (float(moved_slab.x), float(moved_slab.gx0), float(moved_slab.gx1)) == (-12.6, -16.8, -8.4)
    # もう一度かけても動かない
    again = await align_new_members(db, project.id, upper.id, new_ids)
    assert again["moved"] == 0 and again["axes"]["X"]["status"] == "aligned"


# ---------------------------------------------------------------- 取込の経路（読取は合成の結果に差し替える）
def _reading(lines_x, columns):
    """伏図 1 枚の読取の結果。lines_x: [(通り芯の名前, その頁での位置)]。columns: [(通り芯 X, 通り芯 Y)]。先頭が位置の基準の柱

    取込は、通り芯で決まる位置を「頁の通り芯の位置 − 位置の基準の柱の通り芯の位置」から出す
    （import_reading_adoption.relative_from_grid）。頁の通り芯の位置は、その頁の左端の通り芯が 0。
    """
    x_of = dict(lines_x)
    y_of = {"Y1": 0.0, "Y2": 6.0}
    anchor_x, anchor_y = x_of[columns[0][0]], y_of[columns[0][1]]
    members = [{"type": "COL", "name": "C1", "width": 0.8, "depth": 0.8, "height": 4.5,
                "is_anchor": index == 0, "relative_x": x_of[grid_x] - anchor_x, "relative_y": y_of[grid_y] - anchor_y,
                "pickup_order": index + 1, "confidence": 1.0, "grid_x": grid_x, "grid_y": grid_y,
                "bbox_2d": [0.1 + 0.1 * index, 0.2, 0.15 + 0.1 * index, 0.25]}
               for index, (grid_x, grid_y) in enumerate(columns)]
    positions = [position for _, position in lines_x]
    return {"success": True, "members": members,
            "building_dimensions": {
                "width": max(positions) - min(positions), "depth": 6.0,
                "grid_spacings_x": [b - a for a, b in zip(positions, positions[1:])], "grid_spacings_y": [6.0],
                "grid_labels_x": [{"label": label, "position": position} for label, position in lines_x],
                "grid_labels_y": [{"label": label, "position": position} for label, position in y_of.items()]},
            "scale_info": {"unit": "mm", "scale": "1/100"}}


async def test_import_aligns_an_upper_floor_whose_anchor_sits_on_another_grid_line(
        async_db_session, test_organization, test_user, monkeypatch):
    from src.services.ai_vision_service import AIVisionService
    from src.services.import_pipeline_service import ImportPipelineService

    db = async_db_session
    project = Project(id=uuid4(), name="階の位置（取込）", created_by=test_user.id, organization_id=test_organization.id)
    lower = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=5.0)
    upper = Floor(id=uuid4(), project_id=project.id, name="3F", elevation=9.5)
    db.add_all([project, lower, upper])
    await db.commit()

    readings = [
        # 2 階伏図: X1〜X3（7m 間隔）。位置の基準の柱は X1-Y1
        _reading([("X1", 0.0), ("X2", 7.0), ("X3", 14.0)],
                 [("X1", "Y1"), ("X2", "Y1"), ("X3", "Y1"), ("X1", "Y2"), ("X2", "Y2"), ("X3", "Y2")]),
        # 3 階伏図: 建物が小さく X1 が無い。頁の左端は X2（X2 が 0）。位置の基準の柱は X2-Y1
        _reading([("X2", 0.0), ("X3", 7.0)], [("X2", "Y1"), ("X3", "Y1"), ("X2", "Y2"), ("X3", "Y2")]),
    ]
    monkeypatch.setattr(AIVisionService, "mock_extraction", lambda self: readings.pop(0))

    first = await ImportPipelineService.run_import_pipeline(
        db=db, project_id=project.id, image_data=b"", floor_id=lower.id, use_mock=True,
        mode="replace", run_calculation=False)
    assert first["status"] == "SUCCESS", first
    assert not [w for w in first["warnings"] if w["code"].startswith("W_FLOOR_ORIGIN")]     # 最初の頁は動かさない

    second = await ImportPipelineService.run_import_pipeline(
        db=db, project_id=project.id, image_data=b"", floor_id=upper.id, use_mock=True,
        mode="replace", run_calculation=False)
    assert second["status"] == "SUCCESS", second
    rows = (await db.execute(text("""
        SELECT f.name AS floor, m.ai_extracted -> 'input_evidence' -> 'placement' ->> 'grid_x' AS grid_x,
               round(m.pos_x::numeric, 3) AS x, m.is_anchor
        FROM members m JOIN floors f ON f.id = m.floor_id WHERE f.project_id = :pid ORDER BY f.name, m.pos_x
    """), {"pid": project.id})).fetchall()
    seen = [(item.floor, item.grid_x, None if item.x is None else float(item.x), item.is_anchor) for item in rows]
    aligned = [w for w in second["warnings"] if w["code"] == "W_FLOOR_ORIGIN_ALIGNED"]
    assert len(aligned) == 1, ([w["code"] for w in second["warnings"]], seen)
    assert aligned[0]["detail"]["dx"] == 7.0 and aligned[0]["detail"]["dy"] == 0.0 and aligned[0]["detail"]["moved"] == 4
    assert "X +7.000 m" in aligned[0]["message"]

    expected = {"X1": 0.0, "X2": 7.0, "X3": 14.0}
    assert len(rows) == 10
    for item in rows:
        # 同じ名前の通り芯は、どの階でも同じ位置（輪郭は積算の時に作るので、この時点ではまだ無い。
        # 輪郭の平行移動は、上の DB の試験で確かめている）
        assert float(item.x) == expected[item.grid_x], seen
    assert sum(1 for item in rows if item.floor == "2F" and item.is_anchor) == 1      # 動かしていない階の印は残る
    assert not [item for item in rows if item.floor == "3F" and item.is_anchor]       # 動かした階の印は外れる
