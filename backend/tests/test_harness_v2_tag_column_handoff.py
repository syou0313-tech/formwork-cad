"""位置が未確認の柱符号を支えの通常入口から帳票まで引き継ぐ。"""
from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI
from test_harness_v2_support_tags import link
from test_harness_v2_tag_support_stage import inputs
from src.services.harness_v2 import s3_lists, s5_stage, s6_stage, s7_stage, s8_stage, s9_stage, s10_stage, s11_stage


def test_unlocated_columns_reach_quantity_rows_with_original_reason_and_no_amount():
    truth, roles, base, lists, symbols, raw = inputs()
    raw[1].segments = []
    first = link("C71", (1000, 2500), kind="柱", state="不明")
    second = link("C72", (5000, 2500), kind="柱", section={"幅_mm": 350, "せい_mm": 400})
    for mark in (first, second):
        mark["値"]["柱の階"] = None
    lists["照合"] = [
        s3_lists._record(mark["番号"], "伏図の符号とリストの照合", mark["値"], mark["状態"],
                         mark["出どころ"], "合成の柱符号", "p1", bbox=mark["値"]["bbox_紙pt"],
                         depends=mark["頼った値"], question=mark["問いの番号"])
        for mark in (first, second)
    ]
    lists["records"] = lists["照合"]
    symbols["スパン"] = []
    supports = s5_stage.run_stage(truth, roles, base, lists, symbols, raw)
    seeds = {row["値"]["符号"]: row for row in supports["支え"]}
    assert {r["値"]["探索結果"] for r in seeds.values()} == {"断面の問いが先", "見つからない"}
    shapes = s6_stage.run_stage(truth, roles, base, lists, symbols, supports, raw)
    heights = s7_stage.run_stage(base, lists, supports, shapes, symbol_result=symbols)
    matches = s8_stage.run_stage(base, lists, symbols, supports, shapes, heights)
    checks = s9_stage.run_stage(base, lists, symbols, supports, shapes, heights, matches)
    questions = s10_stage.run_stage(base, lists, symbols, supports, shapes, heights, matches, checks)
    with PipelineAI(MockAnswers(), None, {}) as ai:
        reports = s11_stage.run_stage(supports, shapes, heights, matches, checks, questions,
                                      reviewer=s11_stage.question_port(ai))

    by_mark = {r["値"]["符号"]: r for r in shapes["支え"]}
    for code, seed in seeds.items():
        shape = by_mark[code]
        assert shape["状態"] == "不明" and shape["問いの番号"] == seed["問いの番号"]
        assert shape["理由"] == seed["理由"]
        assert shape["値"]["位置_mm"] is None and shape["値"]["外周_mm"] is None
        amount, = [r for r in reports["数量"] if r["値"]["符号"] == code]
        assert amount["状態"] == "不明"
        assert amount["値"]["㎡"] is None and amount["値"]["m³"] is None
