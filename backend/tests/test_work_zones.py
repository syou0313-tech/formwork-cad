"""工区（施工の範囲）で部材を切る（板 T-K0 の (4)(5)・判断表 ER-SRC-25）

守りたいこと:
- 境は通り芯の名前と、工区ごとの側の通り芯の名前で決まる。座標の正負の向きに依らない
- 部材は 工区の中・もう一方・またぐ に分かれ、2mm 以内のはみ出しは接するとみる
- またぐ部材は境に直交する向きの長さで按分（境の線の上に芯がある柱・梁は半分ずつ）
- 両工区＋位置の読めない部材の合計は、工区を分けない総量と 1 桁もずれない（按分の丸めで合計がずれない）
- 位置の読めない部材はどちらの工区とも言わない（黙って落とさない）。片方を選んだ時は確定にしない
- 合計に入らない部材（excluded）は工区に分けても 0
- 決めごとが読めない時は理由を返す（黙って既定にしない）。API は他の組織の案件を 404、操作を記録に残す
"""
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.db.models import EstimatingConvention, Floor, Grid, Member, OperationLog, Project
from src.services import work_zones as wz

# 岐阜と同じ向き: XA8 は XA7 より座標が小さい（負の向き）。A は XA8 側
GRIDS = {"f1": {"X": {"XA6": -42.0, "XA7": -50.4, "XA8": -58.8}}}
SPEC = {"axis": "X", "grid": "XA7", "zones": [{"name": "A", "toward": "XA8"}, {"name": "B", "toward": "XA6"}]}


def _spec(**more):
    spec, errors = wz.parse_spec({**SPEC, **more})
    assert errors == []
    return spec


def _row(mid, x0, x1, area, status="calculated", volume=0.0, floor="f1"):
    return {"id": mid, "floor_id": floor, "floor_name": "1F", "type": "SLB", "formwork_area": area,
            "concrete_volume": volume, "calculation_status": status,
            "box": None if x0 is None else (x0, x1, 0.0, 1.0)}


def test_boundary_side_follows_grid_names_not_coordinate_sign():
    spec = _spec()
    boundary, reason = wz.resolve_boundary(spec, GRIDS, "f1")
    assert reason is None and boundary.coordinate == -50.4 and boundary.first_positive is False
    # 座標の向きが逆の図面でも、名前で決まる
    flipped = {"f1": {"X": {"XA6": 42.0, "XA7": 50.4, "XA8": 58.8}}}
    boundary, _ = wz.resolve_boundary(spec, flipped, "f1")
    assert boundary.first_positive is True
    assert wz.first_share(55.0, 56.0, boundary) == 1.0
    assert wz.first_share(44.0, 45.0, boundary) == 0.0


def test_unreadable_boundaries_give_reasons():
    spec = _spec()
    assert wz.resolve_boundary(spec, {"f1": {"X": {"XA6": -42.0, "XA8": -58.8}}}, "f1")[1].startswith("境の通り芯 XA7")
    same_side = {"f1": {"X": {"XA6": -60.0, "XA7": -50.4, "XA8": -58.8}}}
    assert "同じ側" in wz.resolve_boundary(spec, same_side, "f1")[1]
    # 階に無い通り芯は、案件の通り芯の位置で補う
    boundary, reason = wz.resolve_boundary(spec, {"f1": {"X": {}}, "f2": GRIDS["f1"]}, "f1")
    assert reason is None and boundary.coordinate == -50.4


@pytest.mark.parametrize("value, message", [
    ({"axis": "Z"}, "向き"),
    ({"grid": ""}, "境の通り芯の名前"),
    ({"zones": [{"name": "A", "toward": "XA8"}]}, "2 つ"),
    ({"zones": [{"name": "A", "toward": "XA8"}, {"name": "A", "toward": "XA6"}]}, "重なって"),
    ({"zones": [{"name": "A", "toward": "XA7"}, {"name": "B", "toward": "XA6"}]}, "違う 2 本"),
    ({"selected": "C"}, "拾う工区"),
    ({"straddle": "whole"}, "またぐ"),
])
def test_parse_refuses_unreadable_specs(value, message):
    spec, errors = wz.parse_spec({**SPEC, **value})
    assert spec is None and any(message in e for e in errors), errors


def test_split_inside_outside_straddle_and_touch_tolerance():
    rows = [
        _row("a", -58.0, -51.0, 10.00),          # A の中
        _row("b", -49.0, -43.0, 20.00),          # B の中
        _row("t", -55.0, -50.399, 5.00),         # 境に 1mm はみ出す＝接するとみて A
        _row("c", -50.7, -50.1, 3.33),           # 境の線の上の柱（芯が境）＝半分ずつ
        _row("s", -54.4, -46.4, 8.00),           # 長さ 8m のうち A 側 4m＝半分
        _row("q", -51.4, -47.4, 1.00),           # A 側 1m／4m
    ]
    split = wz.split_members(rows, _spec(), GRIDS)
    zone = {m["id"]: m["zone"] for m in split["members"]}
    assert zone == {"a": "A", "b": "B", "t": "A", "c": "straddle", "s": "straddle", "q": "straddle"}
    share = {m["id"]: m["share"] for m in split["members"]}
    assert share["c"] == pytest.approx(0.5) and share["s"] == pytest.approx(0.5) and share["q"] == pytest.approx(0.25)
    a, b = split["zones"]
    # 按分: c 3.33×0.5＝1.665 → A 1.67・B 1.66（残り）／s 4.00・4.00／q 0.25・0.75
    assert a["area_m2"] == pytest.approx(10.00 + 5.00 + 1.67 + 4.00 + 0.25)
    assert b["area_m2"] == pytest.approx(20.00 + 1.66 + 4.00 + 0.75)
    assert split["both"]["area_m2"] == pytest.approx(47.33)
    assert split["sum_minus_both_m2"] == 0
    assert split["straddle"] == {"members": 3, "area_m2": 12.33, "volume_m3": 0.0}
    assert a["inside_members"] == 2 and a["members"] == 5 and b["inside_members"] == 1 and b["members"] == 4


def test_sum_never_drifts_with_many_prorated_members():
    # 按分の丸めが片寄る形（どれも 0.005 の端数）を 999 本並べても、両工区の合計は総量と同じ
    rows = [_row(str(i), -50.4 - 0.3, -50.4 + 0.3, 0.01 * (2 * i + 1)) for i in range(999)]
    split = wz.split_members(rows, _spec(), GRIDS)
    assert split["sum_minus_both_m2"] == 0
    a, b = split["zones"]
    assert a["area_m2"] + b["area_m2"] == pytest.approx(split["both"]["area_m2"], abs=1e-6)


def test_unplaced_and_excluded_members_are_counted_not_dropped():
    rows = [_row("a", -58.0, -51.0, 10.0), _row("u", None, None, 4.0), _row("x", -49.0, -43.0, 9.0, "excluded"),
            _row("p", -49.0, -43.0, 2.0, "provisional")]
    split = wz.split_members(rows, _spec(selected="A"), GRIDS)
    assert split["unplaced"]["members"] == 1 and split["unplaced"]["area_m2"] == 4.0
    assert split["unplaced"]["reasons"] == {"平面の位置が読めていません": 1}
    assert split["both"] == {"area_m2": 16.0, "volume_m3": 0.0, "members": 4}   # 外した 9.0 は入れない
    a, b = split["zones"]
    assert a["area_m2"] == 10.0 and b["area_m2"] == 2.0 and b["provisional_area_m2"] == 2.0
    assert split["sum_minus_both_m2"] == 0
    # 位置の読めない部材がある間は、片方を選んでも確定にしない
    assert split["selected_area_m2"] == 10.0 and split["selected_settled"] is False
    # 境の通り芯が無い階の部材も、位置が読めない側に理由つきで数える
    split = wz.split_members([_row("g", -58.0, -51.0, 1.0, floor="f9")], _spec(), {"f9": {"X": {"XA6": -42.0}}})
    assert split["unplaced"]["reasons"] == {"境の通り芯 XA7 の位置が読めていません": 1}


def test_wkt_box():
    assert wz.wkt_box("POLYGON((-0.1 -0.1, 1.1 -0.1, 1.1 1.1, -0.1 1.1, -0.1 -0.1))") == (-0.1, 1.1, -0.1, 1.1)
    assert wz.wkt_box("POLYGON EMPTY") is None and wz.wkt_box(None) is None


async def _zoned_project(db, organization, user):
    project = Project(id=uuid4(), name="工区", organization_id=organization.id, created_by=user.id, settings={})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add_all([project, floor])
    await db.commit()
    db.add_all([Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label=label, coordinate=x)
                for label, x in (("X1", 0.0), ("X2", 6.0), ("X3", 12.0))])
    # 境 X2（x=6）。A は X1 側。床板 3 枚: A の中・B の中・またぐ（A 側 1m／4m）
    for name, x0, x1, area in (("S1", 0.0, 5.0, 12.5), ("S2", 7.0, 11.0, 10.0), ("S3", 5.0, 9.0, 4.0)):
        db.add(Member(id=uuid4(), floor_id=floor.id, name=name, type="SLB", width=x1 - x0, depth=2.0, height=0.15,
                      pos_x=(x0 + x1) / 2, pos_y=1.0, pos_z=-0.075, formwork_area=area, concrete_volume=1.0,
                      geometry=f"POLYGON(({x0} 0, {x1} 0, {x1} 2, {x0} 2, {x0} 0))"))
    await db.commit()
    return project


ZONE_BODY = {"axis": "X", "grid": "X2", "zones": [{"name": "A", "toward": "X1"}, {"name": "B", "toward": "X3"}],
             "selected": "A", "reason": "工区わけ説明の図（境は X2）"}


async def test_api_writes_the_convention_and_reports_subtotals(
        client, async_db_session, test_organization, test_user, auth_cookies, other_auth_cookies):
    project = await _zoned_project(async_db_session, test_organization, test_user)
    url = f"/api/projects/{project.id}/work-zones"
    before = (await client.get(url, cookies=auth_cookies)).json()
    assert before == {"configured": False, "spec": None, "errors": [], "split": None}
    bad = await client.put(url, cookies=auth_cookies, json={**ZONE_BODY, "selected": "C"})
    assert bad.status_code == 422
    for method, kwargs in (("GET", {}), ("PUT", {"json": ZONE_BODY})):
        response = await client.request(method, url, cookies=other_auth_cookies, **kwargs)
        assert response.status_code == 404, (method, response.status_code)
    response = await client.put(url, cookies=auth_cookies, json=ZONE_BODY)
    assert response.status_code == 200, response.text
    data = response.json()
    split = data["split"]
    assert split["both"]["area_m2"] == data["total_formwork_area"]
    assert split["sum_minus_both_m2"] == 0
    zones = {z["name"]: z["area_m2"] for z in split["zones"]}
    assert zones == {"A": 13.5, "B": 13.0}
    assert split["straddle"]["members"] == 1 and split["unplaced"]["members"] == 0
    assert split["selected_area_m2"] == 13.5 and split["selected_settled"] is True
    rows = (await async_db_session.execute(select(EstimatingConvention).where(
        EstimatingConvention.project_id == project.id))).scalars().all()
    assert len(rows) == 1 and rows[0].key == "work_zone" and rows[0].value["selected"] == "A"
    logs = (await async_db_session.execute(select(OperationLog).where(
        OperationLog.target_table == "estimating_conventions"))).scalars().all()
    assert len(logs) == 1 and logs[0].new_value["work_zone"]["grid"] == "X2"
    # 同じ値をもう一度書いても記録を重ねない。承認済みの案件は断る
    assert (await client.put(url, cookies=auth_cookies, json=ZONE_BODY)).status_code == 200
    logs = (await async_db_session.execute(select(OperationLog).where(
        OperationLog.target_table == "estimating_conventions"))).scalars().all()
    assert len(logs) == 1
    project.settings = {"status": "approved"}
    await async_db_session.commit()
    response = await client.put(url, cookies=auth_cookies, json={**ZONE_BODY, "selected": "B"})
    assert response.status_code in (403, 409), response.text
