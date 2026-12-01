"""壁の高さ、接続、開口についての監査指摘 15・16・20・21。"""

import pytest
from shapely.geometry import MultiPolygon, Polygon

from src.services.harness_v2 import s6_geometry as geometry, s6_stage as stage
from test_harness_v2_s6 import ring


JOB = {"棟": "試験棟", "図": "plan", "床の階": "1階", "頁": "P1", "頁番号": 1}
GROSS = "両面の外形の面積_mm2"
NET = "開口控除後の両面の面積_mm2"
WALL_RING = ring(0, 0, 3000, 200)
RAILS = [[(0, 0), (3000, 0)], [(0, 200), (3000, 200)]]
PAPER = [11, 12, 15, 16]


def height_book(*floors):
    return {"高さ": {"試験棟": {"階": {
        level: {"状態": state, "高さ_1階基準_mm": elevation}
        for level, state, elevation in floors
    }}}}


def upper(number, floor, x0, x1, *, beam=False, state="確定"):
    dimensions = {"断面": {"せい_mm": 500}, "天端の床からの高さ_mm": 0} if beam else {"厚さ_mm": 200}
    return {"番号": number, "状態": state,
            "値": {"棟": "試験棟", "階識別子": floor, "外周_mm": ring(x0, -50, x1, 250), **dimensions}}


def wall_seed():
    return {"番号": "wall", "状態": "確定",
            "値": {**JOB, "階識別子": "1FL", "線の端_mm": RAILS},
            "根拠の位置": {"紙の上の位置": {"bbox_pt": PAPER}}}


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘15: 未確定の直上階を飛び越す")
def test_15_does_not_use_third_floor_above_an_unresolved_second_floor():
    base = height_book(("1FL", "確定", 0), ("2FL", "不明", None), ("3FL", "確定", 6400))
    third = upper("third-floor", "3FL", 0, 3000)
    height = stage._height_for_wall(wall_seed(), [], [third], base)
    assert height.get("上端_mm") is None
    row, questions = stage._wall(wall_seed(), {**JOB, "土台": True}, [], [], [], height, {})
    height_question = [q for q in questions if q["手"] == "6-7"]
    assert len(height_question) == 1
    assert height_question[0]["状態"] == "開いている"
    assert row["値"].get(GROSS) is None
    assert "third-floor" not in row["頼った値"]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘15: 一部にしか接しない梁を壁全長に適用する")
def test_15_measures_beam_and_slab_heights_over_their_own_wall_intervals():
    base = height_book(("1FL", "確定", 0), ("2FL", "確定", 3200))
    beam = upper("beam", "2FL", 0, 1000, beam=True)
    slab = upper("slab", "2FL", 0, 3000)
    height = stage._height_for_wall(wall_seed(), [beam], [slab], base)
    row, _ = stage._wall(wall_seed(), {**JOB, "土台": True}, [], [], [], height, {})
    assert row["値"].get(GROSS) == 17_400_000  # 2 × (1000 × 2700 + 2000 × 3000)
    assert {"beam", "slab"} <= set(row["頼った値"])


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘15: 未確定の梁を無視して床下で高さを確定する")
def test_15_keeps_height_pending_where_a_provisional_beam_overlaps():
    base = height_book(("1FL", "確定", 0), ("2FL", "確定", 3200))
    beam = upper("pending-beam", "2FL", 0, 1000, beam=True, state="仮")
    slab = upper("slab", "2FL", 0, 3000)
    height = stage._height_for_wall(wall_seed(), [beam], [slab], base)
    row, questions = stage._wall(wall_seed(), {**JOB, "土台": True}, [], [], [], height, {})
    assert row["値"].get(GROSS) is None
    assert "pending-beam" in row["頼った値"]
    assert any(q["手"] == "6-7" and q["状態"] == "開いている" for q in questions)


def exposed_ends(edges):
    return {
        tuple(sorted(tuple(point) for point in edge["辺"]))
        for edge in edges if edge["接する物"] == "小口"
    }


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘16: 独立壁の長辺にも小口が付く")
def test_16_marks_only_two_short_ends_of_a_free_wall():
    measured = geometry.wall_faces(Polygon(WALL_RING), 3000, 2500, [], 0, "beam", True)
    assert exposed_ends(measured["辺ごとの接する物"]) == {
        ((0, 0), (0, 200)), ((3000, 0), (3000, 200)),
    }


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘16: 片端が柱の壁で反対の露出端が残らない")
def test_16_keeps_the_single_free_end_when_the_other_end_touches_a_column():
    column = Polygon(ring(3000, -100, 3400, 350))
    measured = geometry.wall_faces(Polygon(WALL_RING), 3000, 2500, [("column", column)], 0, "beam")
    edges = measured["辺ごとの接する物"]
    assert exposed_ends(edges) == {((0, 0), (0, 200))}
    assert measured["柱・梁側の控除候補"][0] == {
        "部材": "column", "接続面積_mm2": 500_000, "引く": False,
    }


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘16: 同じ相手への離れた接点を合算して控除する")
def test_16_applies_one_square_metre_limit_to_each_connected_contact():
    partner = MultiPolygon([Polygon(ring(0, -100, 250, 0)), Polygon(ring(750, -100, 1000, 0))])
    measured = geometry.wall_faces(Polygon(WALL_RING), 3000, 2500, [("column", partner)], 0)
    assert [(item["部材"], item["接続面積_mm2"], item["引く"])
            for item in measured["柱・梁側の控除候補"]] == [
        ("column", 625_000, False), ("column", 625_000, False),
    ]


def measured_wall(number="wall", *, state="確定", job=JOB):
    return stage.make_record(
        number, "6-7", "壁の形", {"長さ_mm": 3000, "下端_mm": 0, "上端_mm": 2500,
        "高さ_mm": 2500, GROSS: 15_000_000, "外周_mm": WALL_RING, "線の端_mm": RAILS},
        state, "線", "壁の合成線", job, paper=PAPER,
    )


def opening_mark(**updates):
    return {"記号": "AW1", "壁": "wall", "図の情報": JOB, "位置_mm": (600, 100),
            "bbox_紙pt": PAPER, "壁の端からの距離_mm": 100, "床からの開口下端_mm": 500, **updates}


def measure_openings(walls, marks):
    ledger = [stage.make_record(
        "joinery", "6-8a", "建具の台帳", {"記号": "AW1", "種類": "窓", "幅_mm": 1000, "高さ_mm": 600},
        "確定", "リスト", "合成建具表の内法", JOB, paper=PAPER,
    )]
    rows, questions = stage._wall_openings(ledger, marks, walls, opening_limit_mm2=500_000)
    stage._net_openings(walls, rows, "壁", GROSS, NET)
    return rows, questions


def test_20_deducts_one_verified_opening_on_both_faces():
    wall = measured_wall()
    rows, questions = measure_openings([wall], [opening_mark()])
    assert not questions
    assert rows[0]["値"]["控除する面積_mm2"] == 1_200_000
    assert len(rows[0]["辺ごとの接する物"]) == 4
    assert wall["値"][NET] == 13_800_000


@pytest.mark.parametrize("case", ["provisional wall", "symbol only", "beyond the end", "above the top"])
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘20: 壁の確度と開口の内法位置を確認せずに控除する")
def test_20_holds_unverified_or_outside_opening(case):
    wall = measured_wall(state="仮" if case == "provisional wall" else "確定")
    mark = opening_mark(**{
        "provisional wall": {}, "symbol only": {"壁の端からの距離_mm": None},
        "beyond the end": {"壁の端からの距離_mm": 2500},
        "above the top": {"床からの開口下端_mm": 2200},
    }[case])
    (row,), questions = measure_openings([wall], [mark])
    assert row["状態"] == "仮"
    assert row["値"]["控除する面積_mm2"] in (None, 0)
    assert wall["値"].get(NET) is None
    assert any(q["番号"] == row["問いの番号"] for q in questions)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘20: 開口同士の重複を検出しない")
def test_20_does_not_double_deduct_two_overlapping_openings():
    wall = measured_wall()
    rows, questions = measure_openings([wall], [opening_mark(), opening_mark(壁の端からの距離_mm=700)])
    assert sum(r["状態"] == "確定" for r in rows) == 0
    assert all(r["値"]["控除する面積_mm2"] in (None, 0) for r in rows)
    assert wall["値"].get(NET) is None  # 2 × 1.2㎡ は壁の外形 15㎡ 未満でも重複
    assert {r["問いの番号"] for r in rows} <= {q["番号"] for q in questions}


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="指摘21: 割り当て先なしの開口が候補壁を仮に戻さない")
def test_21_propagates_an_unassigned_opening_only_to_the_candidate_walls():
    candidates = [measured_wall(), measured_wall("wall-b")]
    other_floor = measured_wall("other", job={**JOB, "図": "other-plan", "床の階": "2階"})
    (opening,), questions = measure_openings([*candidates, other_floor], [opening_mark(壁=None)])
    assert opening["値"]["仮の扱い"] == "壁から抜かない"
    assert any(q["番号"] == opening["問いの番号"] for q in questions)
    for wall in candidates:
        assert wall["状態"] == "仮"
        assert wall["値"].get(NET) is None
        assert opening["番号"] in wall["値"]["開口の記録"]
    assert other_floor["状態"] == "確定"
    assert other_floor["値"][NET] == 15_000_000
