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
    assert before == {"configured": False, "spec": None, "errors": [], "split": None, "answered": False,
                      "texts": None, "source": None}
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


# --- 拾う工区を選んだ時の合計（板 T-K0 の (4) の 2 まとまり目） ---
# 守りたいこと:
# - 範囲外の部材は合計・未計算の数に入らない。またぐ部材は按分した拾う側だけが入る（部材の保存値は変えない）
# - 両方を選んだ時の合計は、工区の決めごとが無い時と 1 桁も変わらない
# - A を選んだ合計＋B を選んだ合計＝両方（按分の丸めは小計と同じ）
# - 位置の読めない部材は、片方を選んでも全部を仮で入れる（黙って落とさない・確定にしない）
# - 画面（積算の実行）と帳票（保存値の読み出し）が同じ合計になる

def test_selection_takes_inside_outside_straddle_and_unplaced():
    rows = [{"id": "in", "floor_id": "f1", "box": (-60.0, -55.0, 0, 1)},
            {"id": "out", "floor_id": "f1", "box": (-45.0, -43.0, 0, 1)},
            {"id": "cross", "floor_id": "f1", "box": (-52.4, -48.4, 0, 1)},   # A 側 2m／4m
            {"id": "nowhere", "floor_id": "f1", "box": None}]
    for selected, inside, outside in (("A", "in", "out"), ("B", "out", "in")):
        spec = _spec(selected=selected)
        shares, reasons = wz.member_shares(rows, spec, GRIDS)
        selection = wz.Selection(spec=spec, shares=shares, reasons=reasons)
        assert selection.zone(inside) == wz.INSIDE and selection.zone(outside) == wz.OUTSIDE
        assert selection.take(outside, 10.0, 1.0) == (0.0, 0.0, wz.OUTSIDE)
        assert selection.take(inside, 10.0, 1.0) == (10.0, 1.0, wz.INSIDE)
        assert selection.zone("cross") == wz.STRADDLE and selection.fraction("cross") == pytest.approx(0.5)
        assert selection.take("nowhere", 3.0, 0.3) == (3.0, 0.3, wz.UNPLACED)
        assert selection.fraction("nowhere") == 1.0 and reasons == {"nowhere": "平面の位置が読めていません"}
    # A の取り分と B の取り分の和は、部材の数量と 1 桁もずれない（1 つ目の側を丸め、もう一方は残り）
    for area, volume, share in ((10.01, 1.003, 1 / 3), (0.07, 0.001, 0.5), (123.45, 6.789, 0.123456)):
        a = wz.selected_part(area, volume, share, True)
        b = wz.selected_part(area, volume, share, False)
        assert round(a[0] + b[0], 2) == area and round(a[1] + b[1], 3) == volume


def test_other_area_columns_take_the_same_share():
    """正味の方式など、基準の値以外の面積も、またぐ部材だけを基準の側と同じ丸めで按分する"""
    straddle = {"work_zone": wz.STRADDLE, "zone_share_first": 0.25, "zone_take_first": False}
    assert wz.detail_zone_area(straddle, 8.0) == 6.0
    assert wz.detail_zone_area({**straddle, "zone_take_first": True}, 8.0) == 2.0
    assert wz.detail_zone_area({"work_zone": wz.INSIDE}, 8.0) == 8.0 and wz.detail_zone_area({}, 8.0) == 8.0


async def _put_zone(client, cookies, project, selected):
    response = await client.put(f"/api/projects/{project.id}/work-zones", cookies=cookies,
                                json={**ZONE_BODY, "selected": selected})
    assert response.status_code == 200, response.text


async def test_selected_zone_changes_screen_and_report_totals(
        client, async_db_session, test_organization, test_user, auth_cookies):
    from src.services.calculation_service import CalculationService
    from src.services.quantity_read_service import QuantityReadService

    project = await _zoned_project(async_db_session, test_organization, test_user)

    async def totals():
        screen = await CalculationService.calculate_project_formwork(async_db_session, project.id,
                                                                      save_history=False)
        report = await QuantityReadService.read_project_quantities(async_db_session, project.id)
        return screen, report

    plain, plain_report = await totals()
    assert plain["total_formwork_area"] == 26.5 and "work_zone" not in plain
    assert plain_report["work_zone"] is None and plain_report["summary"]["total_formwork"] == 26.5
    sums = {}
    for selected in ("both", "A", "B"):
        await _put_zone(client, auth_cookies, project, selected)
        screen, report = await totals()
        sums[selected] = screen["total_formwork_area"]
        # 画面と帳票が同じ合計（内訳の行の和も同じ）
        assert report["summary"]["total_formwork"] == screen["total_formwork_area"], selected
        assert round(sum(row["formwork_area"] for row in report["summary"]["by_breakdown"]), 2) == sums[selected]
        assert screen["work_zone"]["selected"] == selected
    assert sums == {"both": 26.5, "A": 13.5, "B": 13.0}   # A＝S1 12.5＋S3 の 1/4、B＝S2 10.0＋S3 の 3/4
    screen, report = await totals()   # B を選んだまま
    zones = {d["name"]: (d["work_zone"], d["formwork_area"], d["full_formwork_area"])
             for d in screen["details"]}
    # 範囲外の S1 は部材の一覧（画面・帳票・汎用の出力）に載せず、どれを外したかを残す
    assert zones == {"S2": ("inside", 10.0, 10.0), "S3": ("straddle", 3.0, 4.0)}
    s1 = (await async_db_session.execute(select(Member.id).where(Member.name == "S1"))).scalar_one()
    assert screen["work_zone"]["outside_ids"] == [str(s1)] and screen["work_zone"]["outside_count"] == 1
    assert screen["work_zone"]["counts"]["straddle"] == 1
    assert screen["completion"]["calculated_count"] == 2   # 範囲外の S1 は数えない
    assert {r["member_name"] for r in report["results"]} == {"S2", "S3"}
    assert report["work_zone"]["outside_ids"] == [str(s1)]
    faces = await QuantityReadService.read_face_parts(async_db_session, project.id)
    assert {m["member_name"]: m["adopted_area"] for m in faces["members"]} == {"S2": 10.0, "S3": 3.0}
    # 部材の保存値は変えない
    saved = {m.name: m.formwork_area for m in (await async_db_session.execute(select(Member).where(
        Member.floor_id.in_(select(Floor.id).where(Floor.project_id == project.id))))).scalars()}
    assert saved == {"S1": 12.5, "S2": 10.0, "S3": 4.0}


async def test_unplaced_member_is_kept_in_full_as_provisional(
        client, async_db_session, test_organization, test_user, auth_cookies):
    from src.services.calculation_service import CalculationService

    project = await _zoned_project(async_db_session, test_organization, test_user)
    floor = (await async_db_session.execute(select(Floor).where(Floor.project_id == project.id))).scalar_one()
    async_db_session.add(Member(id=uuid4(), floor_id=floor.id, name="S4", type="SLB", width=1.0, depth=1.0,
                                height=0.15, pos_x=0.5, pos_y=0.5, pos_z=-0.075, formwork_area=2.0,
                                concrete_volume=0.15, geometry=None))
    await async_db_session.commit()
    await _put_zone(client, auth_cookies, project, "B")
    screen = await CalculationService.calculate_project_formwork(async_db_session, project.id, save_history=False)
    s4 = next(d for d in screen["details"] if d["name"] == "S4")
    assert s4["work_zone"] == "unplaced" and s4["formwork_area"] == 2.0
    assert s4["calculation_status"] == "provisional" and s4["provisional_reasons"] == [wz.UNPLACED_REASON]
    assert screen["total_formwork_area"] == 15.0 and screen["completion"]["status"] == "partial"


# --- 取込の最初の 1 問（板 T-K0 の (3) の 3 まとまり目・決定 24 の例外） ---
# 守りたいこと:
# - 工区の決めごとがある現場だけで聞く（行が無い＝工区の図が無い現場では聞かない）
# - 人が答えるまで（decided_by が無い＝AI の読み・既定のまま）は「答えが要る」で、質問の一覧の段 1 の最初に出る
# - 人が画面で答えると「済」になり、答えた範囲が合計に効く（選び直すと合計が変わる）
# - 決めごとが読めない時は、黙って既定にせず「決め直して」と聞く

class _ConventionRow:
    def __init__(self, value, decided_by=None):
        self.value = value
        self.decided_by = decided_by


def test_question_texts_name_both_zones_the_boundary_and_the_current_choice():
    texts = wz.question_texts(_spec())
    assert texts["question"] == (
        "この現場は A 工区・B 工区に分かれています（境は XA7・A 工区は XA7 より XA8 側・B 工区は XA7 より XA6 側）。"
        "拾うのはどちらですか（A・B・両方）。境の線の上の部材はどう扱いますか")
    assert texts["selected"] == "両方（A 工区・B 工区）"
    assert texts["straddle"].startswith("境で切って")
    assert wz.question_texts(_spec(selected="B"))["selected"] == "B 工区（境 XA7 より XA6 側）"
    # 名前に工区が入っていれば重ねない
    named = wz.parse_spec({**SPEC, "zones": [{"name": "1工区", "toward": "XA8"}, {"name": "2工区", "toward": "XA6"}]})[0]
    assert "1工区・2工区に分かれています" in wz.question_texts(named)["question"]


def test_question_state_is_open_until_a_person_answers():
    assert wz.question_state(None) is None
    proposed = wz.question_state(_ConventionRow({**SPEC, "selected": "both"}))
    assert proposed["answered"] is False and proposed["errors"] == [] and proposed["texts"]["question"]
    answered = wz.question_state(_ConventionRow({**SPEC, "selected": "A"}, decided_by=uuid4()))
    assert answered["answered"] is True
    broken = wz.question_state(_ConventionRow({"axis": "Z"}, decided_by=uuid4()))
    assert broken["answered"] is False and broken["errors"] and broken["texts"] is None


def _questions(zone):
    from src.services.question_list import build_question_list
    readiness = {"items": [], "calculation_scope": {"issues": [], "summary": {"blockers": 0}},
                 "summary": {"can_approve": True}}
    return build_question_list(readiness, floors_without_height=["2F"], work_zone=zone)["questions"]


def test_question_list_asks_the_zone_first_only_where_zones_exist():
    assert not [q for q in _questions(None) if q["source"] == "work_zone"]
    proposed = _questions(wz.question_state(_ConventionRow(SPEC)))
    first = proposed[0]
    assert first["source"] == "work_zone" and first["stage"] == 1 and first["state"] == "open"
    assert first["target"] == "work_zone" and first["title"].startswith("この現場は A 工区・B 工区に")
    assert first["recommended"].startswith("両方（A 工区・B 工区）・境をまたぐ部材は境で切って")
    # 同じ段 1 のほかの問い（階高）より先
    assert [q["source"] for q in proposed if q["stage"] == 1][:2] == ["work_zone", "floors"]
    done = _questions(wz.question_state(_ConventionRow({**SPEC, "selected": "A"}, decided_by=uuid4())))[0]
    assert done["state"] == "done" and done["detail"].startswith("拾う範囲: A 工区（境 XA7 より XA8 側）")
    from src.services.question_list import build_question_list
    readiness = {"items": [], "calculation_scope": {"issues": [], "summary": {"blockers": 0}},
                 "summary": {"can_approve": True}}
    locked = build_question_list(readiness, approved=True, work_zone=wz.question_state(_ConventionRow(SPEC)))
    locked_row = locked["questions"][0]
    assert locked_row["source"] == "work_zone" and locked_row["state"] == "info"
    broken = _questions(wz.question_state(_ConventionRow({"axis": "Z"})))[0]
    assert broken["state"] == "open" and "決め直して" in broken["title"] and broken["detail"]


async def test_proposed_zone_is_asked_first_and_the_answer_changes_the_total(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """AI の読み（人の答えの無い決めごと）→ 質問の一覧の最初に出る → 画面で答える → 済になり、合計が範囲だけになる"""
    project = await _zoned_project(async_db_session, test_organization, test_user)
    value = {key: val for key, val in ZONE_BODY.items() if key != "reason"}
    async_db_session.add(EstimatingConvention(
        organization_id=test_organization.id, scope="project", project_id=project.id, key="work_zone",
        value={**value, "selected": "both", "straddle": wz.STRADDLE_PRORATE}, standard_value={"selected": "both"}))
    await async_db_session.commit()
    url = f"/api/projects/{project.id}/work-zones"
    report = (await client.get(url, cookies=auth_cookies)).json()
    assert report["answered"] is False and report["texts"]["selected"] == "両方（A 工区・B 工区）"
    assert report["split"]["selected_area_m2"] == report["split"]["both"]["area_m2"] == 26.5
    questions = await client.get(f"/api/projects/{project.id}/questions", cookies=auth_cookies)
    assert questions.status_code == 200, questions.text
    first = questions.json()["questions"][0]
    assert (first["source"], first["state"], first["target"]) == ("work_zone", "open", "work_zone")
    await _put_zone(client, auth_cookies, project, "A")
    report = (await client.get(url, cookies=auth_cookies)).json()
    assert report["answered"] is True and report["split"]["selected_area_m2"] == 13.5
    first = (await client.get(f"/api/projects/{project.id}/questions", cookies=auth_cookies)).json()["questions"][0]
    assert (first["source"], first["state"]) == ("work_zone", "done")


# --- 帳票に拾う範囲と工区ごとの小計を刷る・底受けと補助の項目も範囲で絞る（板 T-K0 の 4 まとまり目） ---
# 守りたいこと:
# - 工区の決めごとが無い案件の帳票は今までと同じ（注記も別紙も足さない）
# - 拾う範囲を全部の帳票の注記に刷る。人がまだ確かめていない範囲・読めない決めごと・位置の読めない部材がある間は確定にしない
# - 工区ごとの小計（両工区・またぐ・位置が読めない・両方）を Excel の別紙と PDF の別頁に刷る
# - 底受けの読み出しと補助の項目の壁の延長も、合計と同じ取り分（範囲外は外す・またぐ部材は同じ丸めで按分）

def test_selected_length_splits_a_wall_without_drift():
    part_first, part_second = (0.37, True, 0.0), (0.37, False, 0.0)
    assert wz.selected_length(4.0, None) == 4.0
    assert wz.selected_length(4.0, (0.25, True, 0.0)) == 1.0 and wz.selected_length(4.0, (0.25, False, 0.0)) == 3.0
    for length in (3.333, 7.019, 12.5):
        assert abs(wz.selected_length(length, part_first) + wz.selected_length(length, part_second) - length) < 1e-9


def _notice(zone, status="approved"):
    from src.services.export_notice import report_notice

    return report_notice({"completion": {"status": "complete"}, "report_status": status, "results": [],
                          **({"work_zone": zone} if zone is not None else {})})


def report_notice_with(zone, zone_report):
    from src.services.export_notice import report_notice

    return report_notice({"completion": {"status": "complete"}, "report_status": "approved", "results": [],
                          "work_zone": zone, "work_zone_report": zone_report})


def test_report_notice_prints_the_range_and_stays_draft_until_answered():
    assert _notice(None)["label"] == "承認済み" and "拾う範囲" not in _notice(None)["notice"]
    labels = wz.question_texts(_spec(selected="A"))
    picked = {"selected": "A", "selected_label": labels["selected"], "straddle_label": labels["straddle"],
              "answered": True, "errors": [], "outside_count": 3,
              "counts": {"inside": 4, "outside": 3, "straddle": 2, "unplaced": 0}}
    settled = _notice(picked)
    assert settled["label"] == "承認済み"
    assert ("拾う範囲: A 工区（境 XA7 より XA8 側）・範囲外の部材 3件は合計に入れない・境をまたぐ部材 2件は境で切って"
            in settled["notice"])
    # 人がまだ確かめていない（AI の読み・既定のまま）間は確定にしない
    waiting = _notice({**picked, "answered": False})
    assert waiting["is_draft"] and "（確かめ待ち・仮の範囲）" in waiting["notice"]
    # 位置の読めない部材がある間も確定にしない（全部を仮で入れている）
    unplaced = _notice({**picked, "counts": {**picked["counts"], "unplaced": 1}})
    assert unplaced["is_draft"] and "位置が読めない部材 1件は全部を仮で入れる" in unplaced["notice"]
    broken = _notice({"selected": None, "errors": ["境の通り芯がありません"], "answered": False})
    assert broken["is_draft"] and "工区の決めごとが読めません" in broken["notice"]
    failed = report_notice_with({**picked}, {"error": "OperationalError"})
    assert failed["is_draft"] and "工区ごとの小計を読めませんでした" in failed["notice"]
    both = _notice({"selected": "both", "selected_label": "両方（A 工区・B 工区）", "answered": True, "errors": []})
    assert both["label"] == "承認済み" and "拾う範囲: 両方（A 工区・B 工区）" in both["notice"]
    assert "範囲外" not in both["notice"]


def test_zone_subtotal_sheet_and_lines_carry_every_bucket():
    from openpyxl import Workbook

    from src.services.export_notice import append_work_zone_sheet, work_zone_report_lines

    split = wz.split_members([_row("m1", -60.0, -55.0, 10.0), _row("m2", -48.0, -44.0, 6.0),
                              _row("m3", -52.0, -48.0, 4.0), _row("m4", None, None, 2.0)],
                             _spec(selected="B"), GRIDS)
    split.pop("members")
    data = {"work_zone_report": {"split": split}}
    lines = work_zone_report_lines(data)
    # m3（-52〜-48）は境 -50.4 の A 側（XA8 側＝小さい側）に 1.6/4＝0.4 → A＝10＋1.6、B＝6＋2.4
    assert lines[1].startswith("A 工区: 11.6㎡") and lines[2].startswith("B 工区（拾う範囲）: 8.4㎡")
    assert "境をまたぐ部材: 1件" in lines[3] and "位置が読めない部材: 1件・2.0㎡" in lines[4]
    assert "両工区の合計: 22.0㎡（工区に分けた和との差 0.0㎡）" == lines[5]
    workbook = Workbook()
    append_work_zone_sheet(workbook, data)
    rows = [[cell.value for cell in row] for row in workbook["工区ごとの小計"].iter_rows()]
    assert rows[1][:4] == ["A 工区", 11.6, 0.0, 2] and rows[2][6] == "拾う範囲"
    assert rows[5][:2] == ["両工区の合計", 22.0]
    # 決めごとが無い案件は足さない。小計が読めなかった時は読めなかったと刷る
    empty = Workbook()
    append_work_zone_sheet(empty, {})
    assert empty.sheetnames == ["Sheet"] and work_zone_report_lines({}) == []
    assert work_zone_report_lines({"work_zone_report": {"error": "OperationalError"}})[1] == \
        "工区ごとの小計を読めませんでした（OperationalError）"


async def test_reports_bottom_formwork_and_wall_length_follow_the_selected_zone(
        client, async_db_session, test_organization, test_user, auth_cookies):
    from src.db.models import CalculationReason
    from src.services.export_notice import report_notice, work_zone_report_lines
    from src.services.quantity_read_service import QuantityReadService, attach_watch

    project = await _zoned_project(async_db_session, test_organization, test_user)
    floor = (await async_db_session.execute(select(Floor).where(Floor.project_id == project.id))).scalar_one()
    # 境 X2（x=6）をまたぐ壁（A 側 1m／4m）
    async_db_session.add(Member(id=uuid4(), floor_id=floor.id, name="W1", type="WAL", width=4.0, depth=0.2, height=3.0,
                                pos_x=7.0, pos_y=0.1, pos_z=1.5, formwork_area=24.0, concrete_volume=2.4,
                                geometry="POLYGON((5 0, 9 0, 9 0.2, 5 0.2, 5 0))"))
    members = {m.name: m for m in (await async_db_session.execute(select(Member).where(
        Member.floor_id == floor.id))).scalars()}
    for name, net in (("S1", 10.0), ("S2", 8.0), ("S3", 3.0)):   # 底受けの内訳（S3 は境をまたぐ）
        async_db_session.add(CalculationReason(
            project_id=project.id, member_id=members[name].id, calculation_type="formwork", rule_applied="試験",
            output_value=0.0, input_values={"bottom_formwork": {
                "source": "formula_a", "gross_area_m2": net, "net_area_m2": net, "status": "complete",
                "calculation_run": "run-1"}}))
    await async_db_session.commit()

    async def read():
        report = await attach_watch(async_db_session, project.id,
                                    await QuantityReadService.read_project_quantities(async_db_session, project.id))
        joint = next(i for i in report["summary"]["auxiliary_items"] if i["name"] == "打継目地棒")
        bottom = await QuantityReadService.read_bottom_formwork(async_db_session, project.id)
        return report, joint["auto_quantity"], bottom

    plain, plain_length, plain_bottom = await read()
    assert "work_zone_report" not in plain and "拾う範囲" not in report_notice(plain)["notice"]
    assert plain_length == 4.0 and plain_bottom["summary"]["known_area_m2"] == 21.0
    assert "work_zone" not in plain_bottom
    lengths, bottoms = {}, {}
    for selected in ("both", "A", "B"):
        await _put_zone(client, auth_cookies, project, selected)
        report, lengths[selected], bottom = await read()
        bottoms[selected] = bottom["summary"]["known_area_m2"]
        assert report["work_zone_report"]["split"]["selected"] == selected
        notice = report_notice(report)["notice"]
        assert "拾う範囲: " + report["work_zone"]["selected_label"] in notice and "確かめ待ち" not in notice
        assert work_zone_report_lines(report)[0].startswith("工区ごとの小計")
    assert lengths == {"both": 4.0, "A": 1.0, "B": 3.0}
    # S3 の底面 3.0㎡ は A 側 1/4＝0.75（1 つ目の側を丸め）、B 側は残り 2.25
    assert bottoms == {"both": 21.0, "A": 10.75, "B": 10.25}
    bottom = (await read())[2]   # B を選んだまま
    assert {r["member_name"]: (r["work_zone"], r.get("zone_net_area_m2")) for r in bottom["rows"]} == {
        "S2": ("inside", None), "S3": ("straddle", 2.25), "W1": ("straddle", None)}
    assert bottom["work_zone"]["outside_count"] == 1
    api = await client.get(f"/api/projects/{project.id}/quantities/bottom-formwork", cookies=auth_cookies)
    assert api.status_code == 200, api.text
    assert api.json()["summary"]["known_area_m2"] == 10.25 and api.json()["work_zone"]["selected"] == "B"
    # Excel と PDF の帳票が通る（工区ごとの小計の別紙・別頁つき）
    for fmt in ("excel", "pdf"):
        response = await client.get(f"/api/projects/{project.id}/export/{fmt}", cookies=auth_cookies)
        assert response.status_code == 200, (fmt, response.text[:300])
    from io import BytesIO

    from openpyxl import load_workbook
    response = await client.get(f"/api/projects/{project.id}/export/internal-breakdown", cookies=auth_cookies)
    assert response.status_code == 200, response.text[:300]
    assert "工区ごとの小計" in load_workbook(BytesIO(response.content)).sheetnames


# --- 取込で AI に読ませる範囲（板 T-K0 の (4)・判断表 ER-SRC-28） ---
# 守りたいこと:
# - 工区を分けない・両方を拾う・人がまだ選んでいない（AI の読み・既定のまま）時は絞らない（今までどおり全部を読む）
# - 人が 1 つ選んだ時は、境の向こう側の次の通り芯（1 スパン）までを読み、その先は読まない。向きは名前で決まる
# - 境や工区の側の通り芯が頁に無い・境の向こうに通り芯が足りない頁は、理由つきで全部を読む

# 頁の画素: 左から XA8・XA7・XA6・XA5（岐阜と同じ並び。A は XA8 側＝画素の小さい側）
PAGE_X = [("XA8", 100.0), ("XA7", 300.0), ("XA6", 500.0), ("XA5", 700.0)]


def test_read_window_is_off_for_both_or_no_zone():
    assert wz.read_window(None, PAGE_X) == (None, None)
    assert wz.read_window(_spec(), PAGE_X) == (None, None)


def test_read_window_keeps_one_span_beyond_the_boundary():
    window, note = wz.read_window(_spec(selected="A"), PAGE_X)
    assert note is None and (window.edge, window.low) == ("XA6", None)
    assert window.high == pytest.approx(500.0 + 0.25 * 200.0)
    assert [window.keeps(p) for p in (50.0, 300.0, 499.0, 548.0, 560.0, 700.0)] == [True] * 4 + [False] * 2
    # B を選ぶと向きが逆（境の向こうは XA8 だけ＝1 スパンしかないので絞らない）
    window, note = wz.read_window(_spec(selected="B"), PAGE_X)
    assert window is None and "少ない" in note
    window, note = wz.read_window(_spec(selected="B"), [("XA9", -100.0), *PAGE_X])
    assert (window.edge, window.high) == ("XA8", None) and window.low == pytest.approx(100.0 - 50.0)
    # 工区の側の通り芯の片方だけが頁にあっても向きが決まる（全角・空白の違いは同じ名前）
    window, _ = wz.read_window(_spec(selected="A"), [("ＸＡ７", 300.0), ("XA6", 500.0), (" XA5", 700.0)])
    assert window is not None and window.edge == "XA6" and window.high == pytest.approx(550.0)
    # 読む幅の先に通り芯が 1 本も無い頁は絞らない（切っても読まない所が無い）
    assert wz.read_window(_spec(selected="A"), PAGE_X, spans=2)[0] is None
    assert wz.read_window(_spec(selected="A"), [*PAGE_X, ("XA4", 900.0)], spans=2)[0].edge == "XA5"


def test_read_window_reads_everything_when_the_page_cannot_tell():
    assert "XA7" in wz.read_window(_spec(selected="A"), [("XA6", 500.0), ("XA5", 700.0)])[1]
    assert "工区の側" in wz.read_window(_spec(selected="A"), [("XA7", 300.0), ("XA4", 900.0)])[1]


async def test_read_spec_waits_for_a_person_to_choose_one_zone(async_db_session, test_organization, test_user):
    project = await _zoned_project(async_db_session, test_organization, test_user)
    assert await wz.load_read_spec(async_db_session, project.id) is None
    value = {key: val for key, val in ZONE_BODY.items() if key != "reason"}
    row = EstimatingConvention(organization_id=test_organization.id, scope="project", project_id=project.id,
                               key="work_zone", value={**value, "selected": "A"}, standard_value={"selected": "both"})
    async_db_session.add(row)
    await async_db_session.commit()
    assert await wz.load_read_spec(async_db_session, project.id) is None, "AI の読み・既定のまま（人の答えが無い）"
    row.decided_by = test_user.id
    await async_db_session.commit()
    assert (await wz.load_read_spec(async_db_session, project.id)).selected == "A"
    row.value = {**value, "selected": "both"}
    await async_db_session.commit()
    assert await wz.load_read_spec(async_db_session, project.id) is None, "両方を拾う時は全部を読む"


async def test_import_plan_carries_the_chosen_zone_to_the_label_reading(
        async_db_session, test_organization, test_user, monkeypatch):
    """取込の入口（符号の一覧を使う読取の計画）が、人の選んだ拾う工区を読取へ渡す。選ぶ前は渡さない（全部を読む）"""
    from src.config import settings
    from src.services.import_pipeline_service import ImportPipelineService

    monkeypatch.setattr(settings, "LABEL_READING_MIN_LABELS", 1)
    project = await _zoned_project(async_db_session, test_organization, test_user)
    words = [{"text": text, "bbox_2d": [x, 0.5, x + 0.02, 0.52]} for text, x in (("G1", 0.1), ("B1", 0.4), ("S1", 0.7))]

    async def plan():
        return await ImportPipelineService._plan_label_reading(async_db_session, project.id, words, fallback=True)

    assert (await plan())["work_zone"] is None
    value = {key: val for key, val in ZONE_BODY.items() if key != "reason"}
    async_db_session.add(EstimatingConvention(
        organization_id=test_organization.id, scope="project", project_id=project.id, key="work_zone",
        value={**value, "selected": "A"}, standard_value={"selected": "both"}, decided_by=test_user.id))
    await async_db_session.commit()
    chosen = (await plan())["work_zone"]
    assert (chosen.grid, chosen.selected) == ("X2", "A")
