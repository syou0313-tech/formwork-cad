import pytest

from src.services.harness_v2 import gates, pipeline, s9_stage
from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI
from src.services.harness_v2.s0_intake import make_record


def row(number, stage, value, *, step=None, state="確定", page="1", refs=(), edges=()):
    result = make_record(number, number, value, state, "線", [], "合成記録",
                         page=page, bbox_mm=[0, 0, 1000, 1000], depends=refs,
                         check="通った" if state == "確定" else "未")
    return {**result, "段": stage, "手": step, "辺ごとの接する物": list(edges)}


SCOPE = {"棟": "試験", "図": "図1", "階識別子": "試験階"}
INTERVAL = {"向き": "X", "始点": "X1", "終点": "X2"}
RING = [[0, 0], [1000, 0], [1000, 1000], [0, 1000], [0, 0]]
EDGE = {"辺": [[0, 0], [1000, 0]], "接する物": "小口"}


def inputs(*, length=1000, dimensions=True, outline=True, outer_dimensions=False, regions=True, edges=(EDGE,)):
    grid = row("grid", "S2", {**SCOPE, "比較区間": INTERVAL, "値": 1000, "単位": "mm"}, step="2-4")
    dimension = row("dimension", "S4", {**SCOPE, "比較区間": INTERVAL, "寸法_mm": length})
    beam = row("beam", "S5", {**SCOPE, "比較区間": INTERVAL, "比較用の長さ_mm": 1000,
                               "辺の一覧を確認": True},
               edges=({"辺": EDGE["辺"], "接する物": "地盤"},))
    perimeter = row("outline", "S6", {**SCOPE, "輪郭_mm": RING if outline else None,
                                     "外周の寸法_mm": [1000, 1000] if outer_dimensions else None}, step="6-0")
    floor = row("floor", "S6", {**SCOPE, "輪郭_mm": RING, "辺の一覧を確認": True},
                step="6-5", edges=edges)
    counts = row("report", "S11", {"部材の番号": "floor", "小口の件数": 1})
    return [{"records": [grid]}, {}, {"records": [dimension] if dimensions else []},
            {"梁": [beam]}, {"records": [perimeter], "床": [floor] if regions else []},
            {"小口の集計": [row("beam-report", "S11", {"部材の番号": "beam", "小口の件数": 0}),
                         *([counts] if regions else [])]}, {}]


def run(*sources, **options):
    return s9_stage.run_stage(*sources, **{"reviewer": lambda _: {"ありえない": []}, **options})


def by_check(result, step):
    return {r["値"]["検査"]: r for r in result["手ごとの記録"][step]}


def test_all_three_checks_use_their_own_input_and_report_to_the_gate():
    result = run(*inputs())
    dimension = by_check(result, "9-1")
    assert dimension["寸法の和"]["頼った値"] == ["grid", "dimension"]
    assert dimension["部材の長さの和"]["頼った値"] == ["grid", "beam"]
    assert dimension["寸法の和"]["値"]["差_mm"] == 0
    assert by_check(result, "9-2")["面積の和"]["値"]["差_mm2"] == 0
    small = next(r for r in result["手ごとの記録"]["9-2b"] if r["値"]["部材の番号"] == "floor")
    assert small["値"]["小口の件数"] == small["値"]["帳票の件数"] == 1
    assert result["gate"]["門"] == gates.GO
    assert result["gate"]["手ごとの数"]["9-1"]["解消"]["比較"] == "2/2"
    assert result["gate"]["照合元を引き渡した件数"]["比較"] == "9/9"
    assert result["帳票の段別測定"][-1]["門の記録"] == "S9-gate"


def test_9_1_missing_comparable_text_does_not_use_the_grid_text_as_a_second_read():
    sources = inputs(dimensions=False)
    sources[0]["records"][0]["値"]["寸法の数字"] = [1000]
    output = run(*sources)
    dimension = by_check(output, "9-1")["寸法の和"]
    assert dimension["状態"] == "不明"
    assert dimension["値"]["読んだ長さの和_mm"] is None
    assert output["測定"]["質問の条件"]["Q11"] == {"評価": 3, "呼び出し": 0}
    assert output["測定"]["読み直しの候補"] == 1
    assert output["測定"]["不足した欄"]["S4 同じ区間の寸法_mm"] == 1


def test_9_1_does_not_use_clear_span_when_member_and_grid_endpoints_differ():
    sources = inputs()
    member = sources[3]["梁"][0]
    member["値"].pop("比較用の長さ_mm")
    member["値"]["内法の長さ_mm"] = 800
    result = run(*sources)
    check = by_check(result, "9-1")["部材の長さの和"]
    assert check["値"]["差_mm"] is None
    assert check["頼った値"] == ["grid", "beam"]
    assert result["測定"]["不足した欄"]["S5 同じ区間の比較用の長さ_mm"] == 1


def test_9_1_is_independent_by_building_floor_and_figure():
    sources = inputs()
    sources[2]["records"][0]["値"]["階識別子"] = "別の階"
    results = run(*sources)["手ごとの記録"]["9-1"]
    assert len(results) == 4
    assert all(r["値"]["差_mm"] is None for r in results if r["値"]["検査"] == "寸法の和")


@pytest.mark.parametrize("outer", [True, False])
def test_9_2_unclosed_outline_has_a_provisional_area_or_a_location_question(outer):
    output = run(*inputs(outline=False, outer_dimensions=outer))
    checks = by_check(output, "9-2")
    assert checks["外形の閉じ"]["状態"] == "不明"
    assert checks["面積の和"]["状態"] == ("仮" if outer else "不明")
    assert checks["面積の和"]["値"]["差_mm2"] == (0 if outer else None)
    assert any(q["入力の型"] == "I2" for q in output["questions"])
    assert output["gate"]["門"] == gates.PROVISIONAL


def test_9_2_after_reread_still_finds_gap_and_requests_location():
    sources = inputs(regions=False)
    sources[4]["床"] = [row("floor", "S6", {**SCOPE, "輪郭_mm": [
        [0, 0], [500, 0], [500, 1000], [0, 1000], [0, 0],
    ]}, step="6-5")]
    output = run(*sources)
    gap = by_check(output, "9-2")["すき間"]
    assert gap["値"]["差_mm2"] == 500_000
    q = next(q for q in output["questions"] if q["番号"] == gap["問いの番号"])
    assert q["入力の型"] == "I2"
    assert q["範囲_mm"] == [500.0, 0.0, 1000.0, 1000.0]


def test_9_2b_unknown_contacts_and_unmeasured_report_are_not_zero():
    sources = inputs(edges=({"辺": EDGE["辺"], "接する物": "不明"},))
    sources[5].clear()
    output = run(*sources)
    check = next(r for r in output["手ごとの記録"]["9-2b"] if r["値"]["部材の番号"] == "floor")
    assert check["状態"] == "不明"
    assert check["値"]["小口の件数"] is None
    assert check["値"]["帳票の件数"] is None
    assert check["値"]["不明の辺"] == [{"辺": EDGE["辺"], "接する物": "不明"}]
    assert check["問いの番号"] in {q["番号"] for q in output["questions"]}


def with_reread(sources):
    dimension = sources[2]["records"][0]
    dimension["AI の答え"] = {"幅": 1200, "せい": 500, "見えた文字": "1200×500", "根拠": "最初"}
    dimension["読み直し"] = {"型": "Q5", "照会": "first", "元の切り出し": [{"page": 1, "box_pt": [10, 10, 20, 20]}],
                             "見せる値": {}, "検査の値": {"plan_mm": {"幅": 1200, "せい": 500}},
                             "値の欄": {"寸法_mm": "幅"}}
    return dimension


def test_9_3_uses_a_changed_crop_then_only_rechecks_the_dependent_comparison():
    sources = inputs(length=1200)
    dimension = with_reread(sources)
    seen = []

    def reader(request, *, different_from):
        seen.append(request)
        assert different_from == ("first",)
        assert request["見せる資料"][0]["box_pt"] != [10, 10, 20, 20]
        assert dimension["AI の答え"] not in request.values()
        return "second", {**dimension["AI の答え"], "根拠": "別の切り出し"}

    output = run(*sources, reader=reader)
    assert len(seen) == 1
    reread, = output["手ごとの記録"]["9-3"]
    assert reread["状態"] == "確定"
    assert reread["差し替え"]["前の値"]["寸法_mm"] == 1200
    assert output["差し替えた記録"][0]["番号"] == "dimension"
    checked = by_check(output, "9-1")
    assert checked["寸法の和"]["番号"] in output["流し直した検算"]
    assert checked["部材の長さの和"]["番号"] not in output["流し直した検算"]
    assert checked["寸法の和"]["値"]["差_mm"] == 200
    assert dimension["出どころ"] == "線"
    assert output["測定"]["質問の条件"]["Q11"] == {"評価": 3, "呼び出し": 1}


def test_9_3_disagreement_and_an_upstream_route_are_recorded_without_adoption():
    sources = inputs(length=1200)
    dimension = with_reread(sources)
    finding = row("columns", "S8", {"戻す手": "9-3"}, step="8-3", state="仮", refs=["column"])
    sources[-1].update({"records": [finding], "戻す手": [
        {"手": "9-3", "根拠の記録": "columns", "頼った値": ["column"]},
    ]})
    output = run(*sources, reader=lambda request, **_: (
        "second", {**dimension["AI の答え"], "幅": 1210, "見えた文字": "1210×500"},
    ))
    assert output["差し替えた記録"] == []
    assert {r["理由"] for r in output["手ごとの記録"]["9-3"]} == {
        "元の答えと読み直しの値が食い違う", "元の読む型または判断する型が無い",
    }
    assert output["測定"]["質問の条件"]["Q11"] == {"評価": 4, "呼び出し": 1}
    assert any(q["入力の型"] == "I3" for q in output["questions"])


def test_9_4_verifies_numeric_claims_and_routes_unsupported_claims():
    sources = inputs(length=1200)

    def reviewer(request):
        assert request["門の数"]["解消した件数"]["対象件数"] > 0
        fact = next(f for f in request["検算"] if f.get("何") == "寸法の和")
        return {"ありえない": [
            {**{k: fact[k] for k in ("行", "数字", "合わない相手")}, "理由": "合成"},
            {"行": fact["行"], "数字": "999", "合わない相手": fact["合わない相手"], "理由": "合成"},
        ]}

    output = run(*sources, reviewer=reviewer)
    assert [r["値"]["結果"] for r in output["手ごとの記録"]["9-4"]] == [
        "食い違う", "計算で確かめられない",
    ]
    assert any(q["入力の型"] == "I6" for q in output["questions"])
    assert output["測定"]["質問の条件"]["Q12"] == {"評価": 1, "呼び出し": 1}
    assert output["gate"]["門"] == gates.STOP
    assert output["gate"]["原因の記録"] == ["S9-review-1"]


def test_questions_bundle_by_page_and_reason_preserving_each_item():
    sources = inputs(dimensions=False)
    sources[0]["records"].append(row("upstream-grid", "S2", {**SCOPE, "比較区間": INTERVAL,
                                                           "値": 1000, "単位": "mm"}, step="2-4"))
    output = run(*sources)
    bundle = next(q for q in output["questions"] if len(q.get("項目", ())) == 2)
    assert bundle["頁"] == "1"
    assert len({item["番号"] for item in bundle["項目"]}) == 2
    assert all(item["差し替える記録"] for item in bundle["項目"])
    assert output["gate"]["問いへ未接続"] == []


def test_exit_does_not_erase_a_confirmed_upstream_stop():
    sources = inputs()
    sources[-1]["gate"] = {"門": gates.STOP, "上流がずれる原因": [["確定値の誤り", 1]],
                           "原因の記録": ["mismatch"]}
    sources[-1]["records"] = [
        row("S8-gate", "S8", sources[-1]["gate"], refs=["mismatch"]),
        row("mismatch", "S8", {"差_mm": 50}),
    ]
    output = run(*sources)
    assert output["gate"]["門"] == gates.STOP
    management = next(q for q in output["questions"] if q["種類"] == "門")
    assert management["入力の型"] == "I6"
    assert output["gate"]["原因の記録"] == ["S9-S8-upstream"]


def test_review_is_sent_through_the_shared_ledger_with_numbers_and_no_image():
    with PipelineAI(MockAnswers(), None, {}) as ai:
        ask = s9_stage.question_port(ai, previous_reviews={"S8": {"門の数": {"全部": 1}}})
        output = run(*inputs(), reviewer=ask)
        receipts = pipeline.stage_receipts(ai, output)
    receipt, = receipts.values()
    assert receipt["資料"]["crops"] == []
    assert receipt["資料"]["shown"]["前段の結果"]["S8"]["門の数"]["全部"] == 1
    assert receipt["資料"]["shown"]["検算"]
    assert receipt["資料"]["step"] == "9-4"
    assert [r["番号"] for r in receipt["採用した段の記録"]] == ["S9-review"]


def test_native_6_5_area_includes_the_footprint_removed_when_dividing_floors():
    sources = inputs()
    floor = sources[4]["床"][0]
    floor["対象"] = "床の範囲"
    floor["値"]["輪郭_mm"] = [[0, 0], [500, 0], [500, 1000], [0, 1000], [0, 0]]
    sources[4]["梁"] = [row("occupied", "S6", {**SCOPE, "外周_mm": [
        [500, 0], [1000, 0], [1000, 1000], [500, 1000],
    ]}, step="6-1")]
    output = run(*sources)
    area = by_check(output, "9-2")
    assert "すき間" not in area
    assert area["面積の和"]["値"]["差_mm2"] == 0
    assert "occupied" in area["面積の和"]["頼った値"]


def test_real_layout_grid_marks_accept_only_the_same_endpoints_in_the_same_figure():
    sources = inputs(dimensions=False)
    drawing = "図1"
    grids = [
        row(drawing + f"-grid-X-{i}", "S2", {"名前": label, "位置": i * 1000, "単位": "実寸 mm"})
        for i, label in enumerate(("X1", "X2"))
    ]
    span = row(drawing + "-span-X-1", "S2", {"値": 1000, "単位": "mm"}, refs=[g["番号"] for g in grids])
    mark = {"line": [0, 30, 100, 30], "value": 1000, "寸法文字の範囲_紙pt": [33, 24, 46, 29]}
    original = row(drawing + "-actual-2-4b", "S2", {"印を付けた寸法線": [mark]})
    sources[0] = {"records": [*grids, span, original], "図の土台": {"渡す図": {drawing: {
        "階の対応": [{"床の階": SCOPE["階識別子"]}], "縮尺_mm_per_紙pt": 10,
        "印を付けた寸法線": [mark, {**mark, "line": [25, 30, 350, 30]}],
    }}}}
    result = run(*sources)
    reads = [r for r in result["手ごとの記録"]["9-1"] if r["値"]["検査"] == "寸法の和"]
    assert sorted(r["確かめ"] for r in reads) == ["未", "通った"]
    assert result["測定"]["不足した欄"]["S2 印を付けた寸法線と通り芯の両端の対応"] == 1
    assert result["gate"]["照合元を引き渡した件数"]["割合"] == 1


def test_9_3_saved_receipt_uses_the_existing_ledger_with_original_role_and_new_crop():
    from PIL import Image
    import json

    sources = inputs(length=1200)
    dimension = with_reread(sources)
    info = dimension.pop("読み直し")
    original = {"qid": "Q5", "number": "Q5-origin", "drawing": "試験図",
                "crops": info["元の切り出し"], "shown": {"符号": "B1", "列の見出し": "幅"},
                "checks": info["検査の値"], "literal": {}}
    sources[2]["質問の記録"] = [{
        "資料": original, "AI の問い": {"答え": dimension["AI の答え"]},
        "試行": [{"番号": "first", "型": "Q5"}], "採用した段の記録": [{"番号": "dimension"}],
    }]
    seen = []

    async def transport(question, attempt, image, system, user, **kwargs):
        seen.append((question, image, user))
        answer = {**dimension["AI の答え"], "根拠": "別の根拠"}
        return {"success": True, "raw_response": json.dumps(answer, ensure_ascii=False), **answer}

    with PipelineAI(transport, lambda _: Image.new("RGB", (100, 100), "white"), {1: (100, 100)}) as ai:
        ask = s9_stage.question_port(ai)
        output = run(*sources, reader=ask.read)
        receipt, = pipeline.stage_receipts(ai, output).values()
    question, image, prompt = seen[0]
    assert question.qid == "Q11" and question.base == "Q5"
    assert question.reread_crops != question.crops
    assert image and "最初" not in prompt and "不一致" not in prompt
    assert receipt["試行"][0]["型"] == "Q11"
    assert output["手ごとの記録"]["9-3"][0]["状態"] == "確定"
    assert output["測定"]["質問の条件"]["Q11"] == {"評価": 3, "呼び出し": 1}


def test_missing_review_keeps_numeric_checks_and_opens_i6_after_one_retry():
    seen = []
    output = run(*inputs(), reviewer=lambda request: seen.append(request["試行"]))
    assert seen == [1, 2]
    assert output["審査"]["状態"] == "不明"
    assert output["帳票の段別測定"][-1]["測定"]["審査"] == "不明"
    assert output["測定"]["検算が通った"] == [5, 5]
    assert output["測定"]["質問の条件"]["Q12"] == {"評価": 1, "呼び出し": 2}
    assert output["gate"]["門"] == gates.PROVISIONAL
    assert any(q["入力の型"] == "I6" and q["状態"] == "開いている" for q in output["questions"])


def test_missing_entire_member_inventory_cannot_look_like_checked_zero():
    output = run({}, {}, {}, {}, {}, {}, {})
    assert output["gate"]["門"] == gates.PROVISIONAL
    assert output["測定"]["不足した欄"]["S5〜S8 小口を確かめる部材の台帳"] == 1
    check = by_check(output, "9-2b")["小口の件数"]
    assert check["状態"] == "不明"
    assert check["問いの番号"] in {q["番号"] for q in output["questions"]}


def test_normal_saved_stage_requests_review_and_preserves_manual_pick(tmp_path, monkeypatch):
    from hashlib import sha256
    from src.services.harness_v2.s0_intake import HAND_PICK_PROOF

    raw = b"synthetic"
    pdf = tmp_path / "drawing.pdf"
    pdf.write_bytes(raw)
    digest = sha256(raw).hexdigest()
    out = tmp_path / "saved"
    out.mkdir()
    manual = row("used-by-hand", "S6", {}, step="6-5", state="手拾い")
    manual["手拾いの証明"] = {key: "合成の根拠" for key in HAND_PICK_PROOF}
    synthetic = inputs()
    synthetic[4]["records"].append(manual)
    synthetic[-1]["手拾いの記録"] = [manual]
    for number, source in enumerate([{}, {}, *synthetic]):
        pipeline.save_json(out / f"S{number}.json", {
            "questions": [], "records": [], "原本の指紋": digest,
            "gate": gates.outcome({}, {}), **source,
        })
    truth = tmp_path / "intake.json"
    monkeypatch.setattr(pipeline.s0, "load_truth", lambda _: {"source_sha256": digest, "pages": []})
    measurement = pipeline.run_stage("S9", pdf, truth, out)
    result = pipeline.read_json(out / "S9.json")
    assert measurement["検算の測定"]["手拾い"] == 1
    assert len(result["手拾いの記録"]) == 1
    assert result["gate"]["手拾い"] == 1
    assert result["質問の記録"][0]["資料"]["qid"] == "Q12"


def test_text_only_reread_sends_only_independent_material_and_checks_original():
    from src.services.harness_v2.question_payload import Question, prompts

    base = Question("Q16", "q", "階の照会", "図", shown={"図名": "同じ図名", "前後の図と高さの根拠": "old-text"},
                    reread_shown={"図名": "同じ図名", "別の範囲の文字": "second-text"},
                    literal={"言い回し": "同じ図名"})
    _, sent = prompts(base.for_reread({"階": "2階"}))
    assert "同じ図名" in sent
    assert "second-text" in sent
    assert "old-text" not in sent


def test_area_output_stays_in_square_millimeters():
    outline = next(r for r in run(*inputs())["手ごとの記録"]["9-2"] if r["値"]["検査"] == "面積の和")
    assert outline["値"]["外形の面積_mm2"] == 1_000_000
    assert outline["値"]["差_mm2"] == 0
    assert "外形の面積_m2" not in outline["値"]


def test_matching_reuses_only_same_source_and_same_version_reread(tmp_path):
    old_matching = {"records": [], "questions": [], "原本の指紋": "source"}
    previous = {"上流の版": pipeline.stage_versions({"S8": old_matching}),
                "原本の指紋": "source", "records": [
                    row("reread", "S9", {"結果": "人に聞く"}, step="9-3"),
                    row("other", "S9", {}, step="9-1"),
                ], "差し替えた記録": []}
    pipeline.save_json(tmp_path / "S9.json", previous)
    returned = pipeline._saved_matching_reread(tmp_path, old_matching, "source")
    assert [r["番号"] for r in returned["records"]] == ["reread"]
    assert pipeline._saved_matching_reread(tmp_path, old_matching, "different") is None
    assert pipeline._saved_matching_reread(tmp_path, {**old_matching, "records": [previous["records"][0]]},
                                           "source") is None


def _all_questions(output):
    from src.services.harness_v2 import s8_stage
    return {q["番号"]: q for q in s8_stage._question_items([{"questions": output["questions"]}])}


def test_saved_answer_off_the_current_candidates_is_kept_open_with_the_reason():
    sources = inputs(edges=({"辺": EDGE["辺"], "接する物": "不明"},))
    first = run(*sources)
    check = next(r for r in first["手ごとの記録"]["9-2b"] if r["値"]["部材の番号"] == "floor")
    number = check["問いの番号"]
    asked = _all_questions(first)[number]
    assert asked["選べる辺"] and "受けなかった答え" not in asked
    # 流し直しで候補が変わり、前に保存した答えが今の候補に無い。
    again = run(*inputs(edges=({"辺": EDGE["辺"], "接する物": "不明"},)),
                answers={number: {"選んだ": "前の候補（今は無い）"}})
    kept = _all_questions(again)[number]
    assert kept["状態"] != "閉じた"
    assert "前の候補（今は無い）" in kept["受けなかった答え"] and "候補が変わった" in kept["受けなかった答え"]
    # 今の候補の答えは受けて、理由は残らない。
    taken = run(*inputs(edges=({"辺": EDGE["辺"], "接する物": "不明"},)),
                answers={number: {"選んだ": "小口", "辺": EDGE["辺"]}})
    assert "受けなかった答え" not in _all_questions(taken).get(number, {})
