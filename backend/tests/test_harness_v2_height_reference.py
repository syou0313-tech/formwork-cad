"""参考の高さを審査から元の手へ戻す。第7段の合成図と既存の計算を使う。"""

import pytest

from src.services.harness_v2 import pipeline
from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI
from test_harness_v2_c7_stage import beam, levels, row, section, s7_stage
from test_harness_v2_c8_stage import shelf


@pytest.mark.parametrize(("offset", "expect"), [(-50, "照合済み"), (-70, "戻し待ち")])
def test_reference_goes_back_to_the_beam_height_calculation(monkeypatch, tmp_path, offset, expect):
    b = beam(図="plan", 高さ記号の記録="mark")
    b["段"] = "S6"
    b["手"] = "6-4"
    mark = row("mark", 天端="2FL-50", 下端="2FL-650")
    other = {**beam("other", 図="other", 高さ記号の記録="mark"), "段": "S6", "手": "6-4"}
    saved = {stage: {"records": [], "questions": []} for stage in pipeline.STAGES[:8]}
    saved["S2"].update(levels())
    saved["S3"].update({"断面": [section()]})
    saved["S6"].update({"梁": [b, other], "records": [b, other, mark]})
    before = s7_stage.run_stage(saved["S2"], saved["S3"], saved["S5"], saved["S6"])
    height = before["梁の高さ"][0]
    first = {"図": "plan", "括弧の文字": [str(offset)]}
    original = shelf("saved-height", route="参考として残した（梁端で再照合する）")
    original.update({"値": first, "頼った値": [b["番号"]], "仮置き": {**original["仮置き"], "最初の読み": first}})
    # 審査に渡る前の段は使ったことを証明できず、参考として記録している。
    height["頼った値"] = [*height["頼った値"], original["番号"]]
    saved["S7"].update({**before, "棚": [original]})
    calls = []

    def review(request):
        fact = next(f for f in request["検算"] if f.get("合わない相手") == height["番号"])
        return {"ありえない": [{**{k: fact[k] for k in ("行", "数字", "合わない相手")}, "理由": "天端の参考"}]}

    def run_saved(stage, history, _, answers, **options):
        assert stage == "S7"
        calls.append(stage)
        return s7_stage.run_stage(history["S2"], history["S3"], history["S5"], history["S6"], answers=answers)

    monkeypatch.setattr(pipeline.s8, "question_port", lambda *_, **__: review)
    monkeypatch.setattr(pipeline, "_saved_stage_execution", run_saved)
    with PipelineAI(MockAnswers(), None, {}) as ai:
        result = pipeline._execute("S8", {"source_sha256": "fixture"}, b"", None, None, saved, ai, {}, None, tmp_path)
    route, = [r for r in result["戻す手"] if r.get("棚の記録") == original["番号"]]
    assert calls == ["S7"]
    assert route["反映の状態"] == expect
    if expect == "照合済み":
        destination, = result["棚"][0]["値"]["数量の使用先"]
        assert destination["記録番号"] == height["番号"]
        assert destination["部材の番号"] == b["番号"]
        assert route["手"] == "7-1"
        assert other["番号"] not in route["流し直す記録"]
    else:
        assert not result["棚を再照合した部材"]
        assert result["帳票の付録"]["参考の一覧"]


@pytest.mark.parametrize(("page", "amount", "floor_name", "adopt"), [
    ("p3", 2700, "2階", True), ("p2", 2700, "2階", False),
    ("p3", 2650, "2階", False), ("p3", 2700, "1階", False),
])
def test_column_height_reference_requires_an_independent_matching_dimension(page, amount, floor_name, adopt):
    from src.services.harness_v2 import s7_sources

    bounds = [10, 20, 40, 60]
    measured = {"番号": "height", "手": "7-3", "値": {"図": "plan", "床の階": "2階", "柱の高さ_mm": 2700},
                "根拠の位置": {"頁": "p2", "bbox_mm": bounds}}
    original = {"番号": "original", "根拠の位置": {"頁": page, "bbox_mm": bounds},
                "仮置き": {"最初の読み": {"図": "plan", "床の階": floor_name, "柱の高さ_mm": amount}}}
    result = s7_sources.compare_height_reference(original, measured)
    assert (result is not None) is adopt
    if adopt:
        assert result["仮置き"]["使用先の記録"] == ["height"]
        assert result["仮置き"]["後の読み"]["柱の高さ_mm"] == 2700
