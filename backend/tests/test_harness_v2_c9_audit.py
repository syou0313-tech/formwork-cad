"""検算の監査で見つかった、保存記録と検算の間の回帰試験。"""

from src.services.harness_v2 import gates, s9_checks, s9_gate
from test_harness_v2_c9_stage import EDGE, RING, SCOPE, by_check, inputs, row, run, with_reread


def drawing():
    return {"縮尺_mm_per_紙pt": 10, "図の範囲_紙pt": [0, 0, 200, 200],
            "建物の座標": {"軸": {
                "X": {"図の向き": "x", "向き": 1, "ずらし_mm": -100},
                "Y": {"図の向き": "y", "向き": -1, "ずらし_mm": 1500},
            }}}


def test_member_length_uses_verified_support_faces_and_grid_offsets():
    sources = inputs()
    beam = sources[3]["梁"][0]
    del beam["値"]["比較用の長さ_mm"]
    beam["値"].update({"内法の長さ_mm": 800, "両端の支え": {"始端": "a", "終端": "b"},
                       "支えの面_mm": {"始端": [[100, -50], [100, 50]], "終端": [[900, -50], [900, 50]]}})
    beam["頼った値"] = ["a", "b"]
    supports = [row(number, "S5", {**SCOPE, "通り": {"X": name},
                                  "位置_mm": [x, 0], "片寄り_mm": [offset, 0]})
                for number, name, x, offset in (("a", "X1", 20, 20), ("b", "X2", 980, -20))]
    sources[3]["支え"] = supports
    result = by_check(run(*sources), "9-1")["部材の長さの和"]
    assert result["値"]["差_mm"] == 0
    assert set(result["頼った値"]) == {"grid", "beam", "a", "b"}
    supports[1]["値"]["通り"]["X"] = "X3"
    assert by_check(run(*sources), "9-1")["部材の長さの和"]["値"]["差_mm"] is None


def test_open_outline_uses_two_independent_native_plan_dimensions():
    sources = inputs(outline=False)
    outline = sources[4]["records"][0]
    outline["値"].update({"閉じない辺_mm": [RING[:2], RING[1:3], RING[2:4]],
                          "外周の通り芯間の和_mm": 4000})
    for axis, points in (("X", [[0, -100], [1000, -100]]), ("Y", [[-100, 0], [-100, 1000]])):
        sources[4]["records"].append(row(axis, "S6", {**SCOPE, "軸": axis, "端_mm": points,
                                                      "寸法_mm": 1000}, step="6-1"))
    result = by_check(run(*sources), "9-2")
    assert result["面積の和"]["値"]["外形の面積_mm2"] == 1_000_000
    assert result["面積の和"]["状態"] == "仮"
    assert {"X", "Y"} <= set(result["面積の和"]["頼った値"])
    sources[4]["records"].pop()
    result = by_check(run(*sources), "9-2")
    assert result["面積の和"]["値"]["外形の面積_mm2"] is None


def gap_inputs():
    sources = inputs()
    sources[0]["図の土台"] = {"渡す図": {"図1": drawing()}}
    sources[4]["床"][0]["値"]["輪郭_mm"] = [[0, 0], [500, 0], [500, 1000], [0, 1000], [0, 0]]
    return sources


def test_area_question_crops_the_gap_in_paper_coordinates():
    sources = gap_inputs()
    result = run(*sources)
    gap = by_check(result, "9-2")["すき間"]
    question = next(q for q in result["questions"] if q["番号"] == gap["問いの番号"])
    assert question["差分の切り出し"] == {"図": "図1", "頁": "1", "bbox_紙pt": [60, 50, 110, 150]}
    total = by_check(result, "9-2")["面積の和"]
    question = next(q for q in result["questions"] if q["番号"] == total["問いの番号"])
    assert question["差分の切り出し"]["bbox_紙pt"] == [60, 50, 110, 150]
    sources[0].pop("図の土台")
    result = run(*sources)
    assert any(q.get("切り出せない理由") for q in result["questions"] if q["入力の型"] == "I2")


def test_open_ends_compare_complete_faces_to_independent_report_lines():
    sources = inputs(edges=(EDGE, {**EDGE, "辺": [[0, 1000], [1000, 1000]]}))
    sources[5].clear()
    report = row("printed-floor-face", "S11", {"部材の番号": "floor", "区分": "小口", "掲載行を確認": True})
    result = run(*sources, report_lines=[report])
    small = next(r for r in result["手ごとの記録"]["9-2b"] if r["値"]["部材の番号"] == "floor")
    assert small["値"]["不足の件数"] == 1
    assert "printed-floor-face" in small["頼った値"]
    sources[4]["床"][0]["値"].pop("辺の一覧を確認")
    result = run(*sources, report_lines=[report])
    small = next(r for r in result["手ごとの記録"]["9-2b"] if r["値"]["部材の番号"] == "floor")
    assert small["値"]["小口の件数"] is None


def test_saved_reread_replaces_the_actual_field_and_replays_its_dependents():
    sources = inputs(length=1200)
    dimension = with_reread(sources)
    info = dimension.pop("読み直し")
    dimension["値"]["寸法_mm"] = 1201
    sources[2]["質問の記録"] = [{
        "資料": {"qid": "Q5", "number": "Q5-origin", "drawing": "図1", "crops": info["元の切り出し"],
                 "shown": {"列の見出し": "幅"}, "checks": info["検査の値"]},
        "AI の問い": {"答え": dimension["AI の答え"]},
        "試行": [{"番号": "first", "型": "Q5"}],
        "採用した段の記録": [{"番号": "dimension"}],
    }]
    dependent = row("secondary", "S5", {"再計算した寸法_mm": None}, refs=["dimension"])
    sources[3]["records"] = [dependent]

    def replay(changed, affected):
        assert tuple(changed) == ("dimension",)
        assert tuple(affected) == ("secondary",)
        return [{**dependent, "値": {"再計算した寸法_mm": changed["dimension"]["値"]["寸法_mm"]}}]

    reader = lambda *_, **kw: ("second", dimension["AI の答え"])
    result = run(*sources, reader=reader, replay=replay)
    replaced = {r["番号"]: r for r in result["差し替えた記録"]}
    assert replaced["dimension"]["値"]["寸法_mm"] == 1200
    assert replaced["secondary"]["値"]["再計算した寸法_mm"] == 1200
    assert by_check(result, "9-1")["寸法の和"]["値"]["差_mm"] == 200
    assert run(*sources, reader=reader)["差し替えた記録"] == []
    sources[2]["質問の記録"][0]["資料"]["shown"].clear()
    assert run(*sources, reader=reader, replay=replay)["差し替えた記録"] == []


def test_human_answers_validate_and_update_only_the_addressed_item():
    sources = inputs(edges=({**EDGE, "接する物": "不明"},))
    sources[4]["床"].append(row("other-floor", "S6", {**SCOPE, "輪郭_mm": RING, "辺の一覧を確認": True},
                                edges=({**EDGE, "接する物": "不明"},)))
    output = run(*sources)
    bundle = next(q for q in output["questions"] if q["入力の型"] == "I3" and q.get("項目"))
    item = next(q for q in bundle["項目"] if q["対象"] == "floor の小口")
    output = run(*sources, answers={bundle["番号"]: {"項目": {
        item["番号"]: {"選んだ": "小口"},
    }}})
    changed, = output["差し替えた記録"]
    assert changed["番号"] == "floor"
    assert changed["辺ごとの接する物"][0]["接する物"] == "小口"
    assert next(r for r in output["手ごとの記録"]["9-2b"] if r["値"]["部材の番号"] == "floor")["確かめ"] == "通った"
    item = next(q for q in output["答えた問い"] if q["番号"] == item["番号"])
    assert item["状態"] == "閉じた"
    assert any("other-floor" in q["対象"] and q["状態"] == "開いている" for q in output["questions"])


def test_location_answer_requires_the_actual_crop_and_preserves_the_selection():
    sources = gap_inputs()
    result = run(*sources)
    gap = by_check(result, "9-2")["すき間"]
    number = gap["問いの番号"]
    output = run(*sources, answers={number: {"指す物": "点", "点_紙pt": [500, 500]}})
    assert not output["答えた問い"]
    output = run(*sources, answers={number: {"指す物": "点", "点_紙pt": [70, 70]}})
    saved, = output["答えた問い"]
    assert saved["値"]["点_mm"] == [600, 800]
    assert saved["状態"] == "直す待ち"
    assert any(r.get("問いの番号") == number for r in output["戻す手"])


def test_review_answer_is_saved_with_a_reason_but_does_not_prove_arithmetic():
    sources = inputs()

    def reviewer(_):
        return {"ありえない": [{"行": "不明", "数字": "1", "合わない相手": "不明", "理由": "試験"}]}

    number = "Q-S9-review-1"
    result = run(*sources, reviewer=reviewer, answers={number: {"選んだ": "このままでよい", "理由": "根拠を確認"}})
    saved, = result["答えた問い"]
    assert saved["状態"] == "閉じた"
    assert saved["値"]["理由"] == "根拠を確認"
    assert result["手ごとの記録"]["9-4"][0]["値"]["結果"] == "計算で確かめられない"


def test_review_receives_previous_numbered_results_and_never_their_images():
    sources = inputs()
    sources[1]["records"] = [row("old-result", "S3", {"幅_mm": 300, "画像_png": "data:image/png;sample"})]
    requests = []

    def reviewer(request):
        requests.append(request)
        return {"ありえない": []}

    run(*sources, reviewer=reviewer)
    request, = requests
    assert request["前段の結果"]["S3"]["表"][0]["番号"] == "old-result"
    assert request["前段の結果"]["S3"]["表"][0]["数値"]["幅_mm"] == 300
    assert "画像" not in str(request["前段の結果"]["S3"])
    assert any(r["番号"] == "old-result" for r in request["表"])


def test_review_recomputes_numbers_and_requires_recorded_evidence_for_previous_stop():
    sources = inputs(length=1200)
    sources[-1]["gate"] = {"門": gates.STOP}

    def reviewer(request):
        fact = next(f for f in request["検算"] if f.get("何") == "寸法の和")
        return {"ありえない": [{"行": fact["行"], "数字": "1200.00", "合わない相手": "grid", "理由": "試験"}]}

    output = run(*sources, reviewer=reviewer)
    assert output["gate"]["門"] == gates.STOP
    assert output["gate"]["原因の記録"] == ["S9-review-1"]
    assert {"grid", "dimension"} <= set(output["手ごとの記録"]["9-4"][0]["頼った値"])
    output = run(*sources)
    assert output["gate"]["門"] == gates.PROVISIONAL
    assert not output["gate"]["上流がずれる原因"]
    assert any(q["入力の型"] == "I6" for q in output["questions"])


def test_gate_reports_the_unrouted_record_even_at_the_pass_ratio():
    checks = [s9_checks.make_check(str(i), "9-1", "寸法", {}, "確定", "合う", check="通った")
              for i in range(19)]
    checks.append(s9_checks.make_check("unrouted", "9-1", "寸法", {}, "不明", "不足"))
    review = {"summary": row("review", "S9", {}), "records": [], "questions": []}
    result = s9_gate.exit_gate("検算", checks, review=review)["値"]
    assert result["解消した件数"]["割合"] == 0.95
    assert result["問いへ未接続"] == ["unrouted"]
    assert result["門"] == gates.PROVISIONAL
    assert ("未解消の検算が人への問いにつながっていない", 1) in result["後で詰める"]


def test_marked_dimension_keeps_transformed_building_box_and_paper_box():
    sources = inputs(dimensions=False)
    mark = {"line": [0, 30, 100, 30], "value": 1000, "寸法文字の範囲_紙pt": [33, 24, 46, 29]}
    actual = row("図1-actual", "S2", {"印を付けた寸法線": [mark]})
    sources[0]["records"].append(actual)
    sources[0]["図の土台"] = {"渡す図": {"図1": {**drawing(), "印を付けた寸法線": [mark]}}}
    marked = next(r for r in run(*sources)["records"] if r["対象"] == "伏図の寸法線")
    assert marked["根拠の位置"]["bbox_mm"] == [230, 1210, 360, 1260]
    assert marked["根拠の位置"]["紙の上の位置"]["bbox_pt"] == [33, 24, 46, 29]


def test_confirmed_line_selection_accepts_only_a_line_in_the_crop():
    sources = gap_inputs()
    first = run(*sources)
    number = by_check(first, "9-2")["すき間"]["問いの番号"]
    valid = {"指す物": "線", "線_紙pt": [[60, 60], [60, 70]]}
    invalid = {**valid, "線_紙pt": [[61, 60], [61, 70]]}
    assert not run(*sources, answers={number: invalid})["答えた問い"]
    result = run(*sources, answers={number: valid})
    assert result["答えた問い"][0]["値"]["線_mm"] == [[500, 900], [500, 800]]


def test_prior_review_claim_uses_both_cited_records():
    sources = inputs()
    observed = row("observed", "S3", {"幅_mm": 420}, refs=["reference"])
    reference = row("reference", "S3", {"幅_mm": 400})
    fact = {"行": "observed", "何": "幅", "合わない相手": "reference", "数字": "420",
            "計算値": 420, "照合値": 400, "許容差": 0, "頼った値": ["reference"]}
    sources[1] = {"records": [observed, reference], "審査に渡した表": {"検算": [fact]}}
    point = {**{k: fact[k] for k in ("行", "数字", "合わない相手")}, "理由": "試験"}
    review = lambda _: {"ありえない": [point]}
    result = run(*sources, reviewer=review)
    assert result["gate"]["門"] == gates.STOP
    assert result["戻す手"][-1]["段"] == "S3"
    reference["値"]["幅_mm"] = 420
    result = run(*sources, reviewer=review)
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["手ごとの記録"]["9-4"][0]["値"]["結果"] == "計算で確かめられない"


def test_location_can_replay_an_upstream_correction_and_close_when_the_gap_is_gone():
    sources = gap_inputs()
    result = run(*sources)
    number = by_check(result, "9-2")["すき間"]["問いの番号"]

    def apply_location(question, selection, original):
        assert question["番号"] == number
        assert selection["点_mm"] == [600, 800]
        floor = original["floor"]
        return [{**floor, "値": {**floor["値"], "輪郭_mm": RING}}]

    result = run(*sources, answers={number: {"指す物": "点", "点_紙pt": [70, 70]}},
                 apply_location=apply_location)
    assert result["答えた問い"][0]["状態"] == "閉じた"
    assert result["差し替えた記録"][0]["番号"] == "floor"
    assert by_check(result, "9-2")["面積の和"]["値"]["差_mm2"] == 0
    assert by_check(result, "9-2").get("すき間") is None


def test_positive_open_end_count_requires_a_checked_listing():
    sources = inputs(edges=(EDGE, {**EDGE, "辺": [[0, 1000], [1000, 1000]]}))
    sources[5].clear()
    report = row("printed-floor-face", "S11", {"部材の番号": "floor", "区分": "小口"})
    result = run(*sources, report_lines=[report])
    small = next(r for r in result["手ごとの記録"]["9-2b"] if r["値"]["部材の番号"] == "floor")
    assert small["値"]["帳票の件数"] is None


def test_native_dimension_compares_printed_text_with_the_measured_line():
    sources = inputs(dimensions=False)
    grid = sources[0]["records"][0]
    grid["値"].update({"寸法の数字": [1000], "線の間隔_mm": 1000})
    result = by_check(run(*sources), "9-1")["寸法の和"]
    assert result["値"]["差_mm"] == 0
    grid["値"]["線の間隔_mm"] = 970
    grid.update({"状態": "不明", "確かめ": "通らない", "出どころ": "線+文字"})
    grid["値"]["値"] = None
    output = by_check(run(*sources), "9-1")
    result = output["寸法の和"]
    assert abs(result["値"]["差_mm"]) == 30
    assert result["状態"] == "仮"
    assert output["部材の長さの和"]["値"]["通り芯間_mm"] is None


def test_beam_compares_to_unbroken_grid_spans_only():
    sources = inputs(dimensions=False)
    first = sources[0]["records"][0]
    first["値"]["値"] = 500
    last = row("grid2", "S2", {**SCOPE, "比較区間": {"向き": "X", "始点": "X2", "終点": "X3"},
                               "値": 500, "単位": "mm"}, step="2-4")
    sources[0]["records"].append(last)
    beam = sources[3]["梁"][0]
    beam["値"]["比較区間"] = {"向き": "X", "始点": "X1", "終点": "X3"}
    checks = lambda: [r for r in run(*sources)["手ごとの記録"]["9-1"]
                      if r["値"]["検査"] == "部材の長さの和" and "beam" in r["頼った値"]]
    assert len(checks()) == 1 and checks()[0]["値"]["差_mm"] == 0
    sources[0]["records"].pop()
    assert checks()[0]["値"]["差_mm"] is None


def test_answered_dimension_stays_open_if_recalculated_difference_remains():
    sources = inputs(length=1200)
    dimension = with_reread(sources)
    reader = lambda *_, **kw: ("second", {**dimension["AI の答え"], "幅": 1210, "見えた文字": "1210×500"})
    first = run(*sources, reader=reader)
    question = next(q for q in first["questions"] if q.get("読み直した元記録") == dimension["番号"])
    value = question["候補"][0]
    output = run(*sources, reader=reader, answers={question["番号"]: {"選んだ": value}})
    assert by_check(output, "9-1")["寸法の和"]["値"]["差_mm"] == 200
    applied = next(q for q in output["答えた問い"] if q["番号"] == question["番号"])
    assert applied["状態"] == "直す待ち"
    assert not output["gate"]["問いへ未接続"]


def test_prior_width_is_not_verified_by_an_unrelated_count():
    sources = inputs()
    observed = row("observed", "S3", {"幅_mm": 420})
    reference = row("reference", "S3", {"件数": 400})
    fact = {"行": "observed", "何": "幅", "合わない相手": "reference", "数字": "420",
            "計算値": 420, "照合値": 400, "許容差": 0, "頼った値": ["reference"]}
    sources[1] = {"records": [observed, reference], "審査に渡した表": {"検算": [fact]}}
    point = {**{k: fact[k] for k in ("行", "数字", "合わない相手")}, "理由": "試験"}
    output = run(*sources, reviewer=lambda _: {"ありえない": [point]})
    assert output["手ごとの記録"]["9-4"][0]["値"]["結果"] == "計算で確かめられない"


def test_normal_verification_entry_recalculates_reading_dependents(monkeypatch, tmp_path):
    from src.services.harness_v2 import pipeline

    sources = inputs(length=1200)
    dimension = with_reread(sources)
    dimension["値"]["寸法_mm"] = 1201
    dependent = row("related", "S5", {"確認寸法_mm": 1201}, refs=["dimension"])
    unrelated = row("unrelated", "S5", {"確認寸法_mm": 800})
    sources[3]["records"] = [dependent, unrelated]
    before = {name: {"records": [], **part} for name, part in zip(pipeline.STAGES, [{}, {}, *sources])}
    received = []

    class Port:
        def read(self, *args, **kwargs):
            return "second", dimension["AI の答え"]

        def __call__(self, _):
            return {"ありえない": []}

    def saved_stage(stage, history, saved, submitted, **_):
        received.append(stage)
        width = history["S4"]["records"][0]["値"]["寸法_mm"]
        return {"records": [{**dependent, "値": {"確認寸法_mm": width}}, {**unrelated, "値": {"確認寸法_mm": 0}}]}

    monkeypatch.setattr(pipeline.s9, "question_port", lambda _: Port())
    monkeypatch.setattr(pipeline, "_saved_stage_execution", saved_stage, raising=False)
    result = pipeline._execute("S9", {}, b"", None, None, before, None, {}, None, tmp_path)
    assert received == ["S5"]
    revised = {r["番号"]: r for r in result["差し替えた記録"]}
    assert set(revised) == {"related", "dimension"}
    assert revised["related"]["値"]["確認寸法_mm"] == 1200
    assert by_check(result, "9-1")["寸法の和"]["値"]["差_mm"] == 200


def test_raw_missing_edge_answer_closes_its_region_in_normal_check_entry(monkeypatch, tmp_path):
    from src.services.harness_v2 import pipeline, s6_stage
    from shapely.geometry import Polygon
    from test_harness_v2_pre6a_shapes import floor_sections, shape_job
    from test_harness_v2_s6 import edges, ring
    from test_harness_v2_s4 import line

    job = shape_job()
    job.update({"棟": "試験", "図": "図1", "床の階": "試験階"})
    boundary = ring(100, 100, 1100, 1100)
    segments = edges(boundary)
    job["線"] = [(i, line(*a, *b)) for i, (a, b) in enumerate(segments)]
    floors = lambda answers: s6_stage._floor_rows(
        job, Polygon(boundary), segments[:-1], [{"符号": "SL1", "位置_mm": (500, 400)}],
        [], [], floor_sections(), [], answers,
    )
    sources = inputs()
    sources[0]["図の土台"] = {"渡す図": {"図1": {**job["土台"], "図の範囲_紙pt": job["図の範囲_紙pt"]}}}
    sources[4]["records"][0]["値"]["輪郭_mm"] = [list(p) for p in [*boundary, boundary[0]]]
    sources[4]["床"], sources[4]["questions"] = floors({})
    sources[4]["records"].extend(sources[4]["床"])
    floor_source = sources[4]["床"][0]["番号"]
    height = row("dependent-height", "S7", {"床面積_mm2": None}, refs=[floor_source])
    unrelated = row("unrelated-height", "S7", {"床面積_mm2": 50})
    sources[5]["records"] = [height, unrelated]
    before = {name: {"records": [], **part} for name, part in zip(pipeline.STAGES, [{}, {}, *sources])}

    class Port:
        read = None

        def __call__(self, _):
            return {"ありえない": []}

    def saved_stage(stage, history, saved, submitted, **_):
        if stage == "S7":
            assert next(r for r in history["S6"]["records"] if r["番号"] == floor_source)["状態"] == "確定"
            return {"records": [{**height, "値": {"床面積_mm2": 1_000_000}},
                                {**unrelated, "値": {"床面積_mm2": None}}]}
        assert stage == "S6"
        revised, questions = floors(submitted)
        return {**saved, "床": revised, "records": [sources[4]["records"][0], *revised], "questions": questions}

    monkeypatch.setattr(pipeline.s9, "question_port", lambda _: Port())
    monkeypatch.setattr(pipeline, "_saved_stage_execution", saved_stage)
    first = pipeline._execute("S9", {}, b"", None, None, before, None, {}, None, tmp_path)
    q = next(q for q in first["questions"] if q.get("原線で閉じる候補"))
    selected = [list(p) for p in segments[-1]]
    revised = pipeline._execute("S9", {}, b"", None, None, before, None,
                                {q["番号"]: {"指す物": "線", "線_紙pt": selected}}, None, tmp_path)
    assert any(item["番号"] == q["番号"] and item["状態"] == "閉じた" for item in revised["答えた問い"]), (q, revised["答えた問い"])
    assert by_check(revised, "9-2")["面積の和"]["値"]["差_mm2"] == 0
    assert all(r["値"]["検査"] != "閉じ" for r in revised["手ごとの記録"]["9-2"])
    replacements = {r["番号"]: r for r in revised["差し替えた記録"]}
    assert replacements["dependent-height"]["値"]["床面積_mm2"] == 1_000_000
    assert "unrelated-height" not in replacements


def test_reread_reexecutes_same_stage_when_native_hand_reproduces_the_corrected_value():
    from src.services.harness_v2 import pipeline_replay

    origin = row("dimension", "S4", {"寸法_mm": 1000})
    correction = {**origin, "値": {"寸法_mm": 1200}}
    link = row("span", "S4", {"寸法_mm": 1000}, refs=["dimension"])
    stages = {"S4": {"records": [origin, link]}}

    def native(stage, history, saved, _):
        assert stage == "S4" and not history
        value = saved["records"][0]["値"]
        return {"records": [{**origin, "値": value}, {**link, "値": value}]}

    assert pipeline_replay.reread_dependents(stages, {"dimension": correction}, ["span"], native) == [
        {**link, "値": {"寸法_mm": 1200}}
    ]
    assert pipeline_replay.reread_dependents(stages, {"dimension": correction}, ["span"],
                                            lambda *_: stages["S4"]) is None
