"""取込の頁と図の対応を、取り込んだ部材から取り戻す部品（page_frames.py・2026-11-15 壁打ちの直し 1）の試験。

守りたいこと:
- 通り芯の交点の柱の箱（中心が交点の頁の位置）と通り芯の名前と図の座標から、名前ごとの頁の位置と図の座標を出す
- 動かした柱が少数あっても、名前ごとの多数で取り戻す。多数が合わない名前は使わない（名前を残す）
- 外していない柱を使う。頁に外していない柱が無い時だけ外した柱を使い、印を付ける
- 名前の無い取込は柱の箱の当てはめだけ（外れを残す）。柱が足りない頁は対応なし
顧客の図面と部材は使わない（合成の行）。
"""
from __future__ import annotations

import pytest

from src.services.page_frames import fit_line, page_frames

XR = {"X1": 0.20, "X2": 0.35, "X3": 0.50}          # 通り芯の頁の位置（割合）
YR = {"Y1": 0.70, "Y2": 0.50}
SPAN_M = 8.4


def column(gx: str | None, gy: str | None, cx: float, cy: float, mx: float, my: float, page: int = 1,
           deleted: bool = False, floor: str = "f1", drawing: str = "d1", kind: str = "COL") -> dict:
    half = 0.006
    placement = {"grid_x": gx, "grid_y": gy} if gx or gy else {}
    return {"type": kind, "source_drawing_id": drawing, "source_page": page,
            "source_bbox": [cx - half, cy - half, cx + half, cy + half],
            "ai_extracted": {"input_evidence": {"placement": placement}},
            "pos_x": mx, "pos_y": my, "floor_id": floor, "is_deleted": deleted}


def grid_columns(**kwargs) -> list[dict]:
    rows = []
    for i, (gx, rx) in enumerate(XR.items()):
        for j, (gy, ry) in enumerate(YR.items()):
            rows.append(column(gx, gy, rx, ry, i * SPAN_M, j * SPAN_M, **kwargs))
    return rows


def test_grid_names_give_the_page_position_and_the_model_coordinate_of_each_line():
    frame = page_frames(grid_columns())["d1"][1]
    assert frame["source"] == "import_grid" and frame["points"] == 6 and frame["members"] == 6
    assert frame["x"] == pytest.approx(XR) and frame["y"] == pytest.approx(YR)
    assert frame["model_x"] == pytest.approx({"X1": 0.0, "X2": 8.4, "X3": 16.8})
    # 頁の割合 0.15 で 8.4m → 傾き 56m/割合。外れ 0
    assert frame["fit_x"]["slope"] == pytest.approx(56.0) and frame["fit_x"]["residual_m"] == pytest.approx(0.0, abs=1e-9)
    assert frame["fit_y"]["slope"] == pytest.approx(-42.0)
    assert frame["from_deleted"] is False


def test_one_moved_column_does_not_move_the_line_but_a_split_name_is_not_used():
    rows = grid_columns()
    rows.append(column("X2", "Y1", 0.35, 0.70, 8.4, 0.0))       # X2 は 3 本中 2 本が合う → 使う
    rows[2]["pos_x"] = 9.9                                      # X2・Y1 の 1 本を人が動かした
    frame = page_frames(rows)["d1"][1]
    assert frame["model_x"]["X2"] == pytest.approx(8.4)
    split = grid_columns()
    split[4]["pos_x"] = 30.0                                    # X3 の 2 本のうち 1 本が違う → 多数が無いので使わない
    frame = page_frames(split)["d1"][1]
    assert "X3" not in frame["x"] and frame["dropped_labels"] == ["X3"]


def test_live_columns_are_used_and_removed_columns_only_when_the_page_has_no_live_column():
    # 外した柱（位置合わせの前の古い位置のまま・3 本）を混ぜると、X1 の位置が外した側に動く
    live_and_removed = grid_columns() + [column("X1", gy, 0.9, 0.9, 50.0, 50.0, deleted=True) for gy in ("Y1", "Y2", "Y1")]
    frame = page_frames(live_and_removed)["d1"][1]
    assert frame["from_deleted"] is False and frame["x"]["X1"] == pytest.approx(0.20)
    only_removed = grid_columns(deleted=True) + [
        {"type": "FGB", "source_drawing_id": "d1", "source_page": 1, "source_bbox": [0.2, 0.69, 0.5, 0.71],
         "ai_extracted": None, "pos_x": 8.4, "pos_y": 0.0, "floor_id": "f1", "is_deleted": False}]
    frame = page_frames(only_removed)["d1"][1]
    assert frame["source"] == "import_grid" and frame["from_deleted"] is True
    assert frame["members"] == 1                                # 外していない部材の数（読む頁を決める）


def test_points_without_grid_names_give_a_fit_with_its_residual():
    rows = [column(None, None, rx, ry, i * SPAN_M + (0.05 if (i + j) % 2 else 0.0), j * SPAN_M)
            for i, rx in enumerate(XR.values()) for j, ry in enumerate(YR.values())]
    frame = page_frames(rows)["d1"][1]
    assert frame["source"] == "import_points" and "x" not in frame
    assert frame["fit_x"]["slope"] == pytest.approx(56.0, rel=0.02)
    assert 0.02 < frame["fit_x"]["residual_m"] < 0.05


def test_pages_with_too_few_columns_have_no_frame_and_rows_without_a_page_are_ignored():
    rows = [column(None, None, 0.2, 0.2, 0.0, 0.0), column(None, None, 0.4, 0.4, 8.0, 8.0),
            {"type": "WAL", "source_drawing_id": "d1", "source_page": 1, "source_bbox": [0.1, 0.1, 0.5, 0.12],
             "ai_extracted": None, "pos_x": 0.0, "pos_y": 0.0, "floor_id": "f1", "is_deleted": False},
            {"type": "COL", "source_drawing_id": None, "source_page": None, "source_bbox": None,
             "ai_extracted": None, "pos_x": 0.0, "pos_y": 0.0, "floor_id": "f1", "is_deleted": False}]
    frames = page_frames(rows)
    assert list(frames) == ["d1"] and frames["d1"][1]["source"] is None and frames["d1"][1]["members"] == 3


def test_the_floor_with_more_columns_gives_the_frame():
    rows = grid_columns(floor="2F") + [column("X1", "Y1", 0.2, 0.7, 100.0, 100.0, floor="1F"),
                                       column("X2", "Y2", 0.35, 0.5, 108.4, 108.4, floor="1F")]
    frame = page_frames(rows)["d1"][1]
    assert frame["floor_id"] == "2F" and frame["floors"] == 2 and frame["model_x"]["X1"] == pytest.approx(0.0)


def test_a_narrow_fit_is_not_used_for_a_scale():
    assert fit_line([(0.50, 0.0), (0.52, 8.4)]) is None
    assert fit_line([(0.50, 0.0), (0.60, 8.4)])["span_m"] == pytest.approx(8.4)


async def test_frames_are_loaded_from_the_members_of_the_project(async_db_session, test_organization, test_user):
    """DB の部材（図面・頁・箱・通り芯の名前・図の座標）から、案件の図面ごとの対応を読む。ほかの案件の部材は混ぜない"""
    from uuid import uuid4

    from src.db.models import Drawing, Floor, Member, Project
    from src.services.page_frames import load_page_frames

    def project_with_columns(name: str, shift: float):
        project = Project(id=uuid4(), name=name, organization_id=test_organization.id, created_by=test_user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        drawing = Drawing(id=uuid4(), project_id=project.id, filename="構造図.pdf", mime="application/pdf", size_bytes=1,
                          page_count=3, path="/nonexistent", content_sha256="abc")
        members = []
        for i, (gx, rx) in enumerate(XR.items()):
            for j, (gy, ry) in enumerate(YR.items()):
                members.append(Member(
                    id=uuid4(), floor_id=floor.id, name="C1", type="COL", width=0.6, depth=0.6, height=3.0,
                    pos_x=i * SPAN_M + shift, pos_y=j * SPAN_M, pos_z=1.5, source_drawing_id=drawing.id, source_page=2,
                    source_bbox=[rx + shift / 1000 - 0.006, ry - 0.006, rx + shift / 1000 + 0.006, ry + 0.006],
                    ai_extracted={"input_evidence": {"placement": {"grid_x": gx, "grid_y": gy}}}))
        return project, floor, drawing, members

    mine = project_with_columns("取込の対応", 0.0)
    other = project_with_columns("ほかの案件", 3.0)
    for project, floor, drawing, members in (mine, other):
        async_db_session.add(project)
        await async_db_session.commit()
        async_db_session.add_all([floor, drawing])
        await async_db_session.commit()
        async_db_session.add_all(members)
        await async_db_session.commit()
    frames = await load_page_frames(async_db_session, mine[0].id)
    assert list(frames) == [str(mine[2].id)] and list(frames[str(mine[2].id)]) == [2]
    frame = frames[str(mine[2].id)][2]
    assert frame["source"] == "import_grid" and frame["points"] == 6
    assert frame["x"] == pytest.approx(XR) and frame["model_x"]["X3"] == pytest.approx(16.8, abs=0.01)
