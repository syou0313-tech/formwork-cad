"""図の上で指す答え（I2）: 第5段の支えの位置・輪郭の足りない線、第6段の外周と周長。

切り出しの画素と紙の pt の換算は q8_view.crop_frame の 1 か所だけで決める。段が問いに残した「指す材料」で
画面の欄を作り、変換は段の受け取りと同じ照合をする。受けた答えは実際の段に渡して閉じることを確かめ、
受けない答えは理由を返す（段が受けなかった答えは問いに理由を残す）。
"""

import json
import sqlite3

import pytest

from src.services.harness_v2 import q8_view, s5_geometry, s5_stage, s6_stage, support_tags
from src.services.harness_v2.pipeline_view import Questions, _crop
from src.services.harness_v2.view_answers import answer_field, convert_view_answers

AXES = {"軸": {"X": {"図の向き": "x", "向き": 1, "ずらし_mm": 0}, "Y": {"図の向き": "y", "向き": 1, "ずらし_mm": 0}}}


def projected(inquiry, stage):
    db = sqlite3.connect(":memory:")
    Questions(db).add(stage, inquiry)
    body, = (json.loads(text) for text, in db.execute("SELECT body FROM question"))
    return {**body, "状態": "開いている"}


def convert(question, fields):
    return convert_view_answers({"問い": [question]}, {question["番号"]: fields})


def accepted(question, fields):
    result = convert(question, fields)
    assert not result["直せなかった答え"], result["直せなかった答え"]
    return result["答え"][question["番号"]]


def rejected(question, fields):
    result = convert(question, fields)
    assert not result["答え"]
    return result["直せなかった答え"][0]["理由"]


# ---- 換算（1 か所の式）の往復 ----

@pytest.mark.parametrize("box", [(0, 0, 100, 80), (80, 80, 180, 160), (12.5, 307.25, 61.75, 399.5), (0, 0, 10, 700)])
def test_crop_frame_round_trips_paper_and_pixels(box):
    frame = q8_view.crop_frame(box, q8_view.SIDE_PX)
    assert max(frame["size_px"]) == q8_view.SIDE_PX
    for point in ([box[0], box[1]], [box[2], box[3]], [(box[0] + box[2]) / 2, box[1] + 0.3]):
        assert q8_view.paper_of(frame, q8_view.pixel_of(frame, point)) == pytest.approx(point, abs=1e-9)
    for pixel in ([0, 0], [17, 431], list(frame["size_px"])):
        assert q8_view.pixel_of(frame, q8_view.paper_of(frame, pixel)) == pytest.approx(pixel, abs=1e-9)
    # 画素 (0, 0) は切り出しの左上。描く範囲は原点の画素から始める（pdftoppm の -x/-y と同じ丸め）。
    assert q8_view.paper_of(frame, [0, 0]) == pytest.approx([box[0], box[1]], abs=1 / frame["scale_px_per_pt"])


def test_render_region_draws_exactly_the_frame(monkeypatch):
    seen = {}

    def fake_run(args, **_):
        seen["args"] = args
        raise q8_view.subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(q8_view.subprocess, "run", fake_run)
    box = (12.5, 307.25, 61.75, 399.5)
    frame = q8_view.crop_frame(box, q8_view.SIDE_PX)
    with pytest.raises(ValueError):
        q8_view.render_region(b"pdf", 1, box, q8_view.SIDE_PX)
    args = seen["args"]
    value = {args[i]: args[i + 1] for i in range(len(args) - 1) if args[i] in ("-x", "-y", "-W", "-H")}
    assert [int(value["-x"]), int(value["-y"])] == frame["origin_px"]
    assert [int(value["-W"]), int(value["-H"])] == frame["size_px"]


# ---- 第5段: 輪郭の足りない線（5-2） ----

def open_outline_plan():
    from test_harness_v2_s5 import foundation_plan, outline

    args = foundation_plan()
    segments = outline(10, 39, 30, 61)
    # 足りない辺は破線で描かれていて、輪郭の線から外れている。原線は残っている。
    segments[3] = (*segments[3][:5], True, *segments[3][6:])
    args[-1][1].segments = segments
    args[-1][1].words = []
    args[4]["スパン"] = []
    return args


def gap_question(args, answers=None):
    result = s5_stage.run_stage(*args, answers=answers)
    q = next(q for q in result["questions"] if q.get("手") == "5-2")
    return q, result


def test_gap_material_mirrors_the_receiver_and_a_converted_answer_closes_the_question():
    args = open_outline_plan()
    q, _ = gap_question(args)
    material = q["指す材料"]
    assert material["足りない辺_紙pt"] == [[10.0, 39.0], [10.0, 61.0]]
    assert material["原線の候補"] == [3]
    assert material["種類の候補"] == ["独立基礎", "杭"]
    shown = projected(q, "S5")
    assert answer_field(shown) == {"種類": "足りない線", "材料": material}
    for kind in material["種類の候補"]:
        # 開いた端の近く（許容差の内）を逆の順に指しても、開いた端の位置で渡す。原線は一つなら選ばなくてよい。
        answer = accepted(shown, {"選んだ": kind, "辺_紙pt": [[10.4, 60.7], [9.8, 39.3]]})
        assert answer == {"選んだ": kind, "原線": [3], "辺_紙pt": [[10.0, 61.0], [10.0, 39.0]]}
        closed, _ = gap_question(args, {q["番号"]: answer})
        assert closed["状態"] == "閉じた" and closed["答え"] == answer


@pytest.mark.parametrize("fields, reason", [
    ({"選んだ": "柱", "辺_紙pt": [[10, 39], [10, 61]]}, "照合できる候補から"),
    ({"選んだ": "独立基礎", "原線": "2", "辺_紙pt": [[10, 39], [10, 61]]}, "両端を通る線の候補"),
    ({"選んだ": "独立基礎", "原線": "三", "辺_紙pt": [[10, 39], [10, 61]]}, "両端を通る線の候補"),
    ({"選んだ": "独立基礎", "辺_紙pt": [[10, 39], [30, 61]]}, "開いた端"),
    ({"選んだ": "独立基礎", "辺_紙pt": [[10, 39]]}, "2点を指して"),
    ({"選んだ": "独立基礎", "辺_紙pt": [[10, 39], [500, 61]]}, "図の範囲の外"),
    ({"選んだ": "独立基礎", "辺_紙pt": [[10, 39], ["10", 61]]}, "数の組"),
    ({"選んだ": "独立基礎"}, "両端を指して"),
    ({"選んだ": "独立基礎", "辺_紙pt": [[10, 39], [10, 61]], "周長_mm": "100"}, "種類・原線"),
])
def test_gap_rejects_what_the_stage_would_drop(fields, reason):
    q, _ = gap_question(open_outline_plan())
    assert reason in rejected(projected(q, "S5"), fields)


def test_stage_keeps_the_reason_for_a_gap_answer_it_does_not_take():
    args = open_outline_plan()
    q, _ = gap_question(args)
    kept, _ = gap_question(args, {q["番号"]: {"選んだ": "柱", "原線": [3], "辺_紙pt": [[10.0, 39.0], [10.0, 61.0]]}})
    assert kept["状態"] == "開いている"
    assert "照合できる種類" in kept["受けなかった答え"]


def test_gap_without_a_through_line_explains_why_the_screen_cannot_answer():
    from test_harness_v2_s5 import outline

    args = open_outline_plan()
    args[-1][1].segments = outline(10, 39, 30, 61)[:3]
    q, _ = gap_question(args)
    assert q["指す材料"]["原線の候補"] == []
    field = answer_field(projected(q, "S5"))
    assert field["種類"] == "未接続" and "原線がありません" in field["理由"]


# ---- 第5段: 支えの位置（5-1） ----

def crossing(x, y):
    return {"通り": {"X": str(x), "Y": str(y)}, "位置_mm": [x, y]}


def point_job(lines=()):
    return {"番号": "plan-job", "図": "plan", "頁": "p1", "棟": None, "床の階": "基礎", "柱の階": "1階",
            "線": lines, "破線の根拠": {}, "頼った値": ["raw", "grid"], "図の範囲_紙pt": [0, 0, 2000, 2000],
            "土台": {"交点": [crossing(0, 0), crossing(6000, 0)], "縮尺_mm_per_紙pt": 10, "建物の座標": AXES}}


def grid_question(kind, answers=None, xy=(12000, 9000)):
    from test_harness_v2_support_tags import edges, link, shape

    box = shape(9000, 9000)
    job = point_job(edges(box))
    row = link(xy=xy, kind=kind, section={"幅_mm": 360, "せい_mm": 480})
    found = support_tags.build_support_tags(job, [row])
    pending, questions = support_tags._confirm_grid(job, [row], found, answers or {}, 1500.0)
    return questions[0], found, pending


def test_free_point_far_from_a_crossing_asks_for_confirmation_then_the_stage_places_it():
    q, _, _ = grid_question("基礎")
    shown = projected(q, "S5")
    field = answer_field(shown)
    assert field["種類"] == "図の点"
    material = field["材料"]
    assert material["交点_紙pt"] == [[0.0, 0.0], [600.0, 0.0]] and material["交点の外"] is True
    assert material["交点の名前"] == ["0-0", "6000-0"]
    reason = rejected(shown, {"点_紙pt": [902, 901]})
    assert "いちばん近い通り芯の交点から" in reason and "確かめて" in reason
    answer = accepted(shown, {"点_紙pt": [902, 901], "確かめた": "はい"})
    assert answer == {"点_紙pt": [902.0, 901.0]}
    closed, found, pending = grid_question("基礎", {q["番号"]: answer})
    assert closed["状態"] == "閉じた" and not pending and found["候補"][0]["値"]["交点の出どころ"] == "人"


def test_free_point_near_a_crossing_needs_no_confirmation():
    q, _, _ = grid_question("基礎")
    assert accepted(projected(q, "S5"), {"点_紙pt": [600.5, 0.5]}) == {"点_紙pt": [600.5, 0.5]}


@pytest.mark.parametrize("fields, reason", [
    ({"点_紙pt": [300, 300]}, "交点を一つ指して"),
    ({"点_紙pt": [3000, 0]}, "図の範囲の外"),
    ({"点_紙pt": [1, 2, 3]}, "数の組"),
    ({"点_紙pt": [0, 0], "周長_mm": "10"}, "図の上の点"),
    ({"選んだ": "柱"}, "図の上の点"),
])
def test_column_point_must_be_one_crossing(fields, reason):
    q, _, _ = grid_question("柱")
    shown = projected(q, "S5")
    assert answer_field(shown)["材料"]["交点の外"] is False
    assert reason in rejected(shown, fields)


def test_column_point_on_a_crossing_is_taken():
    q, _, _ = grid_question("柱")
    assert accepted(projected(q, "S5"), {"点_紙pt": [0.4, 0.3]}) == {"点_紙pt": [0.4, 0.3]}


def test_point_on_held_tag_is_refused_with_the_stage_reason():
    from test_harness_v2_support_tags import edges, link, shape

    job = point_job(edges(shape(9000, 9000)))
    row = link(xy=(12000, 9000), kind="基礎", section={"幅_mm": 360, "せい_mm": 480})
    row["値"]["所属の保留"] = True
    found = support_tags.build_support_tags(job, [row])
    _, questions = support_tags._confirm_grid(job, [row], found, {}, 1500.0)
    field = answer_field(projected(questions[0], "S5"))
    assert field["種類"] == "未接続" and "図を確定" in field["理由"]


def test_position_choices_require_a_point_inside_exactly_one_rectangle():
    shown = projected({
        "番号": "Q-pos", "段": "S5", "手": "5-1", "問い": "この支えの位置を図で指してください", "理由": "r",
        "入力の型": "I2", "受ける形": {"点_紙pt": "支えの内側の点"}, "状態": "開いている",
        "指す材料": support_tags.pick_material(point_job(), [crossing(0, 0)], free=False, shapes=[
            {"外周_mm": [[0, 0], [400, 0], [400, 400], [0, 400]]},
            {"外周_mm": [[1000, 0], [1400, 0], [1400, 400], [1000, 400]]}]),
    }, "S5")
    assert answer_field(shown)["材料"]["四角_紙pt"][1] == [[100.0, 0.0], [140.0, 0.0], [140.0, 40.0], [100.0, 40.0]]
    assert accepted(shown, {"点_紙pt": [120, 20]}) == {"点_紙pt": [120.0, 20.0]}
    assert "どれか一つの中" in rejected(shown, {"点_紙pt": [70, 20]})


def test_crop_includes_the_pick_targets():
    q, _, _ = grid_question("柱")
    crop = _crop(q)
    # 符号の札は紙の (3, 4)-(5, 6)。いちばん近い交点 (0, 0) も切り出しに入る。
    assert crop["範囲_紙pt"][0] <= 0 and crop["範囲_紙pt"][1] <= 0
    assert crop["印"] == [[3, 4, 5, 6]]


# ---- 第6段: 外周と周長（6-0） ----

def outline_run(answers=None):
    from test_harness_v2_s4 import fixture, line
    from test_harness_v2_s6 import edges, ring

    truth, roles, base, lists, raw = fixture()
    base["図の土台"]["渡す図"]["plan"]["縮尺_mm_per_紙pt"] = 10
    raw[1].words = []
    raw[1].segments = [line(*a, *b) for a, b in edges(ring(10, 20, 50, 60))[:-1]]
    result = s6_stage.run_stage(truth, roles, base, lists, {}, {}, raw, answers=answers, evidence={
        "図": {"plan": {"外形線_mm": edges(ring(100, 200, 500, 600))[:-1]}},
    })
    return next(q for q in result["questions"] if q.get("手") == "6-0"), result


OUTLINE = [[10, 20], [50, 20], [50, 60], [10, 60]]


def test_outline_without_dimensions_is_not_answerable_and_the_stage_keeps_the_reason():
    q, _ = outline_run()
    material = q["指す材料"]
    assert sorted(v["紙pt"] for v in material["頂点"]) == sorted([[10.0, 20.0], [50.0, 20.0], [50.0, 60.0], [10.0, 60.0]])
    assert "通り芯の寸法が読めていない" in material["受けない理由"]
    assert answer_field(projected(q, "S6"))["種類"] == "未接続"
    kept, _ = outline_run({q["番号"]: {"外周_紙pt": OUTLINE, "周長_mm": 1600}})
    assert kept["状態"] == "開いている" and "通り芯の寸法の和を測れません" in kept["受けなかった答え"]


def dimensioned_outline(answers=None):
    """外形の 3 辺が描かれ、4 辺とも通り芯の寸法がある図。本物の _perimeter_dimensions で照合する。"""
    corners = [(100, 200), (500, 200), (500, 600), (100, 600)]
    edges = [[corners[i], corners[(i + 1) % 4]] for i in range(4)]
    job = {"番号": "plan-job", "頁": "S-TEST", "図": "plan", "頁番号": 1, "棟": None, "床の階": "1階",
           "土台": {"建物の座標": AXES, "縮尺_mm_per_紙pt": 10}, "図の範囲_紙pt": [0, 0, 119, 109],
           "紙面に戻す": lambda p: (p[0] / 10, p[1] / 10), "線": [], "頼った値": [],
           "寸法の根拠": [{"端_mm": edge, "寸法_mm": 400, "記録": f"dim-{i}"} for i, edge in enumerate(edges)]}
    row, q, _ = s6_stage._outline(job, edges[:3], answers or {}, tolerance=s5_geometry.TOLERANCE_MM)
    return q, row


def test_outline_answer_from_the_marked_corners_closes_the_real_receiver():
    q, _ = dimensioned_outline()
    shown = projected(q, "S6")
    assert answer_field(shown)["種類"] == "外周"
    answer = accepted(shown, {"外周_紙pt": OUTLINE, "周長_mm": "1,600"})
    assert answer == {"外周_紙pt": [[10.0, 20.0], [50.0, 20.0], [50.0, 60.0], [10.0, 60.0]], "周長_mm": 1600}
    closed, row = dimensioned_outline({q["番号"]: answer})
    assert closed["状態"] == "閉じた"
    assert row["値"]["外周の通り芯間の和_mm"] == 1600 and row["値"]["外形の長さ_mm"] == pytest.approx(1600)


def test_corner_off_by_half_a_millimetre_is_refused_by_both_and_the_reason_is_the_real_one():
    q, _ = dimensioned_outline()
    shifted = [[10.05, 20], *OUTLINE[1:]]
    assert "印の付いた頂点" in rejected(projected(q, "S6"), {"外周_紙pt": shifted, "周長_mm": "1600"})
    # 段に直接渡しても、0.5 mm ずれた角では寸法の和を測れない。理由はその原因を言う。
    kept, _ = dimensioned_outline({q["番号"]: {"外周_紙pt": shifted, "周長_mm": 1600}})
    assert kept["状態"] == "開いている" and "通り芯の寸法の和を測れません" in kept["受けなかった答え"]
    kept, _ = dimensioned_outline({q["番号"]: {"外周_紙pt": OUTLINE, "周長_mm": 1590}})
    assert "通り芯の寸法の和 1600 mm と合いません" in kept["受けなかった答え"]


def test_outline_vertices_are_not_truncated():
    from test_harness_v2_s6 import edges, ring

    many = [edge for i in range(150) for edge in edges(ring(i * 20, 0, i * 20 + 10, 10))]
    job = {"番号": "j", "図の範囲_紙pt": [0, 0, 1000, 1000], "土台": {"縮尺_mm_per_紙pt": 1}, "紙面に戻す": lambda p: p,
           "寸法の根拠": [{}]}
    material = s6_stage._outline_material(job, None, many, None, 20.0)
    assert len(material["頂点"]) == 600 and "受けない理由" not in material


@pytest.mark.parametrize("fields, reason", [
    ({"外周_紙pt": OUTLINE, "周長_mm": "1.6"}, "m で入力したようです"),
    ({"外周_紙pt": OUTLINE, "周長_mm": "160"}, "cm で入力したようです"),
    ({"外周_紙pt": OUTLINE, "周長_mm": "1700"}, "合いません"),
    ({"外周_紙pt": OUTLINE, "周長_mm": "0"}, "正の数"),
    ({"外周_紙pt": OUTLINE}, "周長_mm）を入力"),
    ({"外周_紙pt": OUTLINE[:2], "周長_mm": "800"}, "3 点以上"),
    ({"外周_紙pt": [[10, 20], [50, 60], [50, 20], [10, 60]], "周長_mm": "1600"}, "閉じた外周になりません"),
    ({"外周_紙pt": [[10, 20], [50, 20], [50, 600], [10, 60]], "周長_mm": "1600"}, "図の範囲の外"),
    ({"外周_紙pt": OUTLINE, "周長_mm": "1600", "原線": "1"}, "通り芯の寸法の和で答えて"),
    ({"外周_紙pt": [[10, 20], [30, 20], [50, 60], [10, 60]], "周長_mm": "1600"}, "印の付いた頂点"),
])
def test_outline_rejects_what_the_stage_would_drop(fields, reason):
    q, _ = dimensioned_outline()
    assert reason in rejected(projected(q, "S6"), fields)


def test_old_summary_without_material_must_be_rebuilt_and_single_text_is_refused():
    q, _ = gap_question(open_outline_plan())
    old = {k: v for k, v in projected(q, "S5").items() if k != "指す材料"}
    assert "流し直して作り直して" in answer_field(old)["理由"]
    assert "流し直して作り直して" in rejected(old, {"選んだ": "独立基礎", "辺_紙pt": [[10, 39], [10, 61]]})
    assert "図の上で足りない線の両端を指す答え" in rejected(projected(q, "S5"), "独立基礎")


def test_tolerances_in_the_material_are_the_stage_constants():
    q, _, _ = grid_question("柱")
    assert q["指す材料"]["交点の許容_mm"] == s5_geometry.TOLERANCE_MM


def test_material_refusal_reason_is_shown_and_answers_are_refused():
    q, _ = gap_question(open_outline_plan())
    held = {**projected(q, "S5"), "指す材料": {"受けない理由": "この輪郭は「閉じているが四角ではない」のため、足りない線の答えを受けられません"}}
    assert answer_field(held) == {"種類": "未接続", "理由": held["指す材料"]["受けない理由"]}
    assert "閉じているが四角ではない" in rejected(held, {"選んだ": "独立基礎", "辺_紙pt": [[10, 39], [10, 61]]})
