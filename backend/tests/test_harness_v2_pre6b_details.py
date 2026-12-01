"""階段、小物、地盤面についての監査指摘 22〜24。"""

import base64
from io import BytesIO

import pytest
from PIL import Image
from shapely.geometry import Polygon

from src.services.harness_v2 import s0_intake, s6_stage as stage
from test_harness_v2_s4 import fixture, line, mark
from test_harness_v2_s6 import edges, ring


def test_22_accepts_a_complete_dimension_note_as_a_control():
    raw = s0_intake.PageRaw(page=2, size=(200, 180),
                            words=[mark("ST1 10段 踏面280 蹴上180 階段幅1000", 50, 30)])
    roles = {"pages": [{"page": 2, "図名": "階段詳細図", "図番": "D1"}]}
    (item,) = stage._read_stair_details({2: raw}, roles, "test")["ST1"]
    assert [item[key] for key in ("段数", "踏面_mm", "蹴上_mm", "幅_mm")] == [10, 280, 180, 1000]
    assert item["詳細の記録"] == "S0-test-p2-raw"


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘22: 詳細の符号と別の文字片にある寸法を結べない")
def test_22_reads_separate_dimension_labels_from_the_same_stair_detail():
    raw = s0_intake.PageRaw(page=2, size=(340, 240), words=[
        mark("ST1", 50, 30), mark("段数10", 45, 50), mark("踏面280", 55, 65),
        mark("蹴上180", 55, 80), mark("階段幅1000", 55, 95),
        mark("ST2", 220, 30), mark("段数8", 215, 50), mark("踏面250", 225, 65),
        mark("蹴上190", 225, 80), mark("階段幅900", 225, 95),
    ], segments=[
        *(line(*a, *b) for a, b in edges(ring(10, 10, 130, 130))),
        *(line(*a, *b) for a, b in edges(ring(170, 10, 310, 130))),
    ])
    roles = {"pages": [{"page": 2, "図名": "階段詳細図", "図番": "D1"}]}
    candidates = stage._read_stair_details({2: raw}, roles, "test")
    assert {key: len(items) for key, items in candidates.items()} == {"ST1": 1, "ST2": 1}
    for key, expected in (("ST1", [10, 280, 180, 1000]), ("ST2", [8, 250, 190, 900])):
        (item,) = candidates[key]
        assert [item[name] for name in ("段数", "踏面_mm", "蹴上_mm", "幅_mm")] == expected
        assert item["詳細の記録"] == "S0-test-p2-raw"


def plan_job(*, floor="1階", words=(), segments=()):
    _, _, base, _, _ = fixture()
    handoff = base["図の土台"]["渡す図"]["plan"]
    handoff["通り芯_mm"] = {"X": {"X1": 0, "X2": 4000}, "Y": {"Y1": 0, "Y2": 2000}}
    return {"番号": "plan-job", "図": "plan", "頁": "P1", "頁番号": 1,
            "床の階": floor, "棟": "試験棟", "土台": handoff,
            "原文": list(words), "線": list(enumerate(segments)), "頼った値": ["plan-raw"]}


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘22: 平面の段線を数えず、段数の書き込みを探す")
def test_22_counts_actual_stair_treads_when_the_detail_is_missing():
    segments = [
        line(0, 0, 2800, 0), line(0, 1000, 2800, 1000),
        *(line(280 * step, 0, 280 * step, 1000) for step in range(1, 11)),
        line(140, 1200, 140, 1500),  # A parallel mark outside the stair.
    ]
    job = plan_job(words=[mark("階段 ST1", 1400, 500)], segments=segments)
    base = {"高さ": {"試験棟": {"階高": {"1FL→2FL": 1800}}}}
    (stair,) = stage._misc_observations(job, [], None, {}, base)
    assert stair.get("平面の段線の数") == 10
    assert stair["幅_mm"] == 1000 and stair["平面の長さ_mm"] == 2800
    (row,), questions = stage._misc_rows(job, [stair], None, {}, tolerance=20)
    assert row["状態"] == "仮" and len(questions) == 1
    assert row["値"]["段数"] == 10 and row["値"]["蹴上_mm"] == 180
    assert row["値"]["面積_mm2"]["踏面"] == 2_800_000
    assert row["値"]["面積_mm2"]["蹴上"] == 1_800_000


def small_part_inputs(*, with_detail=False, label="庇 E1"):
    truth, roles, base, lists, raw = fixture()
    handoff = base["図の土台"]["渡す図"]["plan"]
    handoff["縮尺_mm_per_紙pt"] = 10
    handoff["通り芯_mm"] = {"X": {"X1": 0, "X2": 1100}, "Y": {"Y1": 500, "Y2": 1000}}
    # Within the plan, the 100 pt edge runs along the wall. The 15 pt dimension is projection.
    raw[1].words = [mark(label, 55, 70)]
    raw[1].segments = [line(*a, *b) for a, b in edges(ring(5, 60, 105, 75))]
    if with_detail:
        truth["pages"].append({"page": 2, "figures": [{"number": "detail", "bbox_pt": [0, 0, 200, 180]}]})
        roles["pages"].append({"page": 2, "図番": "D2", "図名": "庇詳細図"})
        raw[2] = s0_intake.PageRaw(
            page=2, size=(200, 180),
            words=[mark("庇 E1 断面", 50, 40), mark("側面 型枠 300", 34, 70),
                   mark("上面 型枠なし", 90, 12)],
            segments=[line(*a, *b) for a, b in edges(ring(40, 20, 100, 50))],
        )
    return truth, roles, base, lists, {}, {}, raw


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘23: 小物の伏図外形と詳細の断面を通常入口で結ばない")
def test_23_joins_the_plan_length_to_the_detail_section_for_a_known_part():
    result = stage.run_stage(*small_part_inputs(with_detail=True))
    rows = [row for row in result["records"] if row["手"] == "6-9a"]
    assert len(rows) == 1
    (row,) = rows
    assert row["状態"] == "確定"
    assert row["値"]["長さ_mm"] == 1000
    assert row["値"]["面積_mm2"]["側面"] == 300_000  # 300 mm × 1000 mm
    assert "S0-aaaaaaaaaaaa-p2-raw" in row["頼った値"]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘23: 種類が読めない外形を候補として残さない")
def test_23_keeps_an_unclassified_outline_with_a_bounded_question():
    result = stage.run_stage(*small_part_inputs(label="E1"))
    rows = [row for row in result["records"] if row["手"] == "6-9a"]
    assert len(rows) == 1
    (row,) = rows
    assert row["状態"] in ("仮", "不明") and row["値"].get("面積_mm2") is None
    assert row["根拠の位置"]["bbox_mm"] == [50, 600, 1050, 750]
    questions = [q for q in result["questions"] if q["番号"] == row["問いの番号"]]
    assert len(questions) == 1 and questions[0]["入力の型"] in ("I2", "I3")
    assert questions[0]["見せる図"]["bbox_紙pt"]


def png_crop(_page, _box):
    buffer = BytesIO()
    Image.new("RGB", (12, 8), "white").save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘23: 手拾い証明の経路に実際の資料と不足値を残さない")
def test_23_records_the_sources_and_missing_value_for_each_attempted_route():
    result = stage.run_stage(*small_part_inputs(), crop_image=png_crop)
    (row,) = [row for row in result["records"] if row["手"] == "6-9a"]
    assert row["状態"] == "手拾い"
    proof = row["手拾いの証明"]
    assert proof["場所"]["図番"] == "S-TEST"
    assert [attempt["道"] for attempt in proof["試した道"]] == ["通常", "代替", "最後"]
    usual, alternative, last = proof["試した道"]
    assert usual.get("資料") and "断面" in str(usual["足りない物"])
    assert alternative.get("資料") and "長さ" not in str(alternative["足りない物"])
    assert last.get("資料") and proof["問いと答え"]["番号"] == row["問いの番号"]


def base_shape(*, contacts=()):
    return stage.make_record("foundation", "6-10", "支えの形",
                             {"種類": "独立基礎", "外周_mm": ring(900, 400, 1900, 1400)},
                             "確定", "線", "基礎の合成外形",
                             {"頁": "P1", "床の階": "基礎"}, paper=[90, 40, 190, 140], edges=contacts)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘24: 外周未定の時に全ての側面を地盤接触と仮定する")
def test_24_does_not_assume_ground_contact_on_every_side_without_an_outline():
    job = plan_job(floor="基礎")
    observations = stage._misc_observations(job, [base_shape()], None, {}, {})
    ground_sides = [item for item in observations if item.get("面") == "側面" and item.get("接する物") == "地盤"]
    assert len(ground_sides) == 0
    rows, questions = stage._misc_rows(job, observations, None, {}, tolerance=20)
    assert not any(row["値"].get("型枠あり") is True for row in rows)
    assert any(q["入力の型"] == "I3" for q in questions)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘24: 捨てコンクリートとの底面接触・地山打ちの注記を面に引き継がない")
def test_24_uses_blinding_at_the_bottom_and_the_earth_cast_note_only_at_its_side():
    job = plan_job(floor="基礎", words=[mark("地山打ち", 1400, 290)],
                   segments=[line(1400, 300, 1400, 400)])
    bottom = [{"面": "底面", "辺": [a, b], "接する物": "捨てコンクリート"}
              for a, b in edges(ring(900, 400, 1900, 1400))]
    side = {"面": "側面", "辺": [(900, 400), (1900, 400)], "接する物": "地盤"}
    shape = base_shape(contacts=[*bottom, side])
    outer = Polygon(ring(900, 400, 3000, 1700))
    observations = stage._misc_observations(job, [shape], outer, {}, {})
    rows, _ = stage._misc_rows(job, observations, None, {}, tolerance=20)
    bottom_rows = [row for row in rows if row["値"]["面"] == "底面"]
    assert len(bottom_rows) == 1
    assert bottom_rows[0]["値"]["型枠あり"] is False
    assert bottom_rows[0]["値"]["出どころ"] == "基準の既定"
    note_rows = [row for row in rows if row["値"].get("出どころ") == "注記"]
    assert len(note_rows) == 1
    assert note_rows[0]["値"]["注記"] == "地山打ち"
    assert note_rows[0]["値"]["型枠あり"] is False
    assert "foundation" in note_rows[0]["頼った値"]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘24: 外周に一部分だけ接する辺の全長を採る")
def test_24_does_not_extend_an_exterior_question_across_an_entire_partially_exterior_edge():
    job = plan_job(floor="基礎")
    outer = Polygon([(700, 400), (1300, 400), (1300, 250), (3000, 250),
                     (3000, 1700), (700, 1700)])
    observations = stage._misc_observations(job, [base_shape()], outer, {}, {})
    horizontal = [e["辺"] for item in observations for e in item.get("辺ごとの接する物", ())
                  if all(p[1] == 400 for p in e["辺"])]
    assert horizontal
    assert max(p[0] for edge in horizontal for p in edge) <= 1320  # 1300 plus the 20 mm tolerance
