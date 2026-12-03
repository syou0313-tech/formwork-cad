"""保存段の形を使う突き合わせの入口の試験。"""
import pytest

from src.services.harness_v2 import gates, pipeline, s8_matching, s8_stage
from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI


def row(number, step, target, value, state="確定", *, refs=(), page="p1", box=(0, 0, 2, 2), **extra):
    result = s8_matching.record(number, step, target, value, state, "合成の根拠", extra_refs=refs)
    return {**result, "段": "S" + step[0], "根拠の位置": {"頁": page, "bbox_mm": box}, **extra}


def run(*, base=None, lists=None, symbols=None, supports=None, shapes=None, heights=None, **kwargs):
    kwargs.setdefault("reviewer", lambda request: {"ありえない": []})
    return s8_stage.run_stage(base or {}, lists or {}, symbols or {}, supports or {}, shapes or {},
                              heights or {}, **kwargs)


def test_symbol_inventory_includes_missing_and_unreadable_symbols():
    sections = [row("d", "3-3", "断面", {"符号": "G1"}), row("extra", "3-3", "断面", {"符号": "G9"})]
    labels = [row("s", "4-1", "伏図の符号と位置", {"符号": "G1"}),
              row("extra-label", "4-1", "伏図の符号と位置", {"符号": "G2"}),
              row("unknown", "4-1", "伏図の符号と位置", {})]
    result = run(lists={"断面": sections}, symbols={"符号": labels})
    checked = result["手ごとの記録"]["8-1"]
    assert {r["値"]["結果"] for r in checked} == {"両方", "リストのみ", "伏図のみ", "符号不明"}
    assert result["gate"]["手ごとの数"]["8-1"]["漏れの検査対象"] == 5
    assert result["測定"]["不足した欄"]["S4 伏図の符号"] == 1


def test_lines_bind_real_member_and_base_dashed_pair_and_bundle_questions():
    def pair(n, a, b, target="線の対の照合保留"):
        return row(n, "4-4", target, {"図": "f1", "線の対": [a, b], "線種": "破線"})
    used, bare1, bare2 = pair("used", 1, 2, "梁のスパン"), pair("a", 3, 4), pair("b", 5, 6)
    dashed = pair("dash", 7, 8)
    beam = row("beam", "6-4", "梁の形", used["値"], refs=("used",))
    result = run(base={"破線の対": [dashed]}, symbols={"スパン": [used], "records": [bare1, bare2]},
                 shapes={"梁": [beam]})
    checks = result["手ごとの記録"]["8-2"]
    assert [r["値"]["行き先"] for r in checks].count("質問") == 3
    assert next(r for r in checks if r["状態"] == "確定")["値"]["部材の番号"] == "beam"
    group, = result["questions"]
    assert len(group["項目"]) == 3
    assert {q["対象"] for q in group["項目"]} == {"a", "b", "dash"}
    assert {r["問いの番号"] for r in checks if r["状態"] == "仮"} == {group["番号"]}
    assert result["測定"]["黙って落ちる物"] == 0
    assert result["測定"]["突き合わせが済んだ部材"] == [1, 1]


def test_existing_nested_question_and_unknown_pair_are_accounted_for():
    pair = row("pair", "4-4", "線の対の照合保留", {"図": "f", "線の対": [3, 4]},
               "不明", 問いの番号="old")
    incomplete = row("broken", "4-4", "線の対の照合保留", {"図": "f"}, "不明")
    old = {"番号": "old", "状態": "開いている", "理由": "以前の確認", "入力の型": "I3"}
    result = run(symbols={"records": [pair, incomplete],
                          "questions": [{"番号": "group", "状態": "開いている", "問いの項目": [old]}]})
    checks = result["手ごとの記録"]["8-2"]
    assert next(r for r in checks if "pair" in r["頼った値"])["問いの番号"] == "old"
    assert result["測定"]["不足した欄"]["S4 線の対の原線番号と図"] == 1
    assert result["gate"]["漏れの件数"] == 0


def shelf(number, *, route="未定", later=None):
    return row(number, "0-3", "寸法", {}, 仮置き={
        "読んだ段と手": "S0 0-3", "最初の読み": 40, "後の読み": later,
        "行き先": route,
    })


def test_shelf_conflict_and_reference_failure_keep_appendix_and_cover():
    conflicting = shelf("conflict", route="数量に使った（6-4）", later=50)
    unused, excluded = shelf("unused", route="参考として残した（別資料に同じ読みがある）"), shelf("excluded", route="関係しない（仕分けの印）")
    calls = []
    result = run(heights={"棚": [conflicting, unused, excluded]},
                 reviewer=lambda request: calls.append(request) or {"ありえない": "壊れた答え"})
    assert len(calls) == 2
    assert result["測定"]["質問の条件"]["Q12"] == {"評価": 1, "呼び出し": 2}
    assert result["参考の見直し"]["値"]["比較"] == "2/2"
    assert result["帳票の付録"]["表紙の注記"] == "参考の見直しをしていない"
    assert [r["値"]["棚の記録"] for r in result["帳票の付録"]["参考の一覧"]] == ["conflict", "unused"]
    assert any(q.get("手") == "8-2b" for q in result["questions"])
    assert result["gate"]["門"] == gates.STOP
    assert ("棚の参考が上限を超えた", 1) in result["gate"]["上流がずれる原因"]


@pytest.mark.parametrize("box, source, value, state", [
    ((0, 0, 2, 2), "線", 40, "確定"),
    ((0, 0, 2, 2), "文字", 40, "仮"),
    ((0, 0, 2, 2), "文字", 50, "仮"),
    (None, "線", 40, "不明"),
])
def test_readings_use_independent_sources_or_retain_candidates(box, source, value, state):
    first = shelf("s", route="決まりに使った（D16）")
    first["出どころ"] = "文字"
    second = row("second", "6-9b", "寸法", {}, box=box, 照合値=value, 出どころ=source,
                 根拠の種類="設計書・図面")
    result = run(shapes={"records": [second]}, heights={"棚": [first]})
    match = next(r for r in result["手ごとの記録"]["8-2c"] if "second" in r["頼った値"])
    assert match["状態"] == state
    if state == "不明":
        assert result["測定"]["不足した欄"]["S6 照合の位置・手または面の番号"] == 1
    elif value == 50:
        assert match["値"]["候補"] == {"s": 40, "second": 50}
        assert result["questions"][0]["入力の型"] == "I6"


def test_duplicate_faces_are_retained():
    edge = {"辺": [[0, 0], [10, 0]], "部材の番号": "m", "面の番号": "f", "接する物": "小口"}
    readings = [row("face1", "6-9b", "面", {}, 辺ごとの接する物=[edge]),
                row("face2", "7-4", "面", {}, 辺ごとの接する物=[edge])]
    result = run(shapes={"records": readings[:1]}, heights={"records": readings[1:]})
    duplicates = [r for r in result["手ごとの記録"]["8-2c"] if r["対象"] == "二重に拾った面"]
    assert [r["値"]["面の番号"] for r in duplicates] == ["f"]


def test_column_match_reread_and_human_fallback():
    floors = row("floors", "2-10", "上下の階", {"棟": "棟", "下階": "1F", "上階": "2F"})
    def column(n, floor, x, link):
        return row(n, "5-2", "支え", {"種類": "柱", "棟": "棟", "階識別子": floor,
                                     "位置_mm": [x, 0], "符号の札": ["C1"], "上下の照合番号": link})
    columns = [column("c1", "1F", 0, "a"), column("c2", "2F", 20, "a"),
               column("c3", "1F", 0, "b"), column("c4", "2F", 21, "b"),
               column("c5", "1F", 0, "c")]
    result = run(base={"上下の階": [floors]}, supports={"支え": columns}, reread_failed=("c5",))
    checked = result["手ごとの記録"]["8-3"]
    assert [(r["値"]["結果"], r["値"]["ずれ_mm"]) for r in checked] == [
        ("一致", 20), ("位置の食い違い", 21), ("相手が見つからない", None)]
    assert any(route["手"] == "9-3" and "c3" in route["頼った値"] for route in result["戻す手"])
    assert any(q.get("対象") == "c5" and q["入力の型"] == "I3" for q in result["questions"])


def test_unidentified_support_stays_unknown_and_counts_fields():
    support = row("u", "5-2", "交点の支え", {"種類": None}, "不明")
    result = run(supports={"支え": [support]})
    assert result["測定"]["突き合わせが済んだ部材"] == [0, 1]
    assert result["測定"]["不足した欄"]["S5 支えの種類"] == 1
    assert result["手ごとの記録"]["8-3"][0]["状態"] == "不明"
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_zone_reassigns_missing_and_double_as_provisional():
    zone = row("S2-zone", "2-7", "案件の工区", {
        "境": [{"通り芯": "X1", "両側": ["左", "右"]}], "工区": ["左", "右"],
        "拾う工区": ["左", "右"], "境の部材": "左",
    })
    members = [row(m, "6-4", "梁の形", {"境の通り芯": "X1"}) for m in ("m", "n")]
    assignments = [row(key, "2-8", "部材の工区",
                       {"部材の番号": "m", "工区": side, "結果": "拾う"})
                   for key, side in (("a", "左"), ("b", "右"))]
    result = run(base={"records": [zone, *assignments]}, shapes={"梁": members})
    assert [r["値"]["結果"] for r in result["手ごとの記録"]["8-4"]] == ["二重", "漏れ"]
    assert [(r["値"]["部材の番号"], r["値"]["工区"], r["状態"]) for r in result["工区の仮の割当"]] == [
        ("m", "左", "仮"), ("n", "左", "仮")]
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_unknown_zone_keeps_member_without_guessing():
    member = row("m", "6-4", "梁の形", {"境の通り芯": "X1"})
    result = run(shapes={"梁": [member]})
    assert result["手ごとの記録"]["8-4"][0]["状態"] == "不明"
    assert result["工区の仮の割当"] == []
    assert result["測定"]["不足した欄"]["S2 2-7 の確定した工区の境と既定"] == 1


def test_review_returns_only_verified_reference_and_bundles_other_findings():
    ref = shelf("source", route="参考として残した（採用されなかった原図）")
    member = row("m", "6-4", "梁の形", {}, refs=("source",))
    def review(request):
        return {"ありえない": [
            {"行": "S8-shelf-source", "数字": "1", "合わない相手": "m", "理由": "数量の根拠"},
            {"行": "S8-shelf-source", "数字": "2", "合わない相手": "m", "理由": "数が違う"},
        ]}
    result = run(heights={"棚": [ref]}, shapes={"梁": [member]}, reviewer=review, reference_max_ratio=1)
    findings = [r for r in result["records"] if r["対象"] == "審査の指摘"]
    assert [r["値"]["結果"] for r in findings] == ["参考から戻す", "計算で確かめられない"]
    assert any(route["手"] == "6-4" for route in result["戻す手"])
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_gate_stops_for_independently_counted_inventory_loss(monkeypatch):
    monkeypatch.setattr(s8_matching, "compare_symbols", lambda *args: [])
    section = row("d", "3-3", "断面", {"符号": "G1"})
    result = run(lists={"断面": [section]})
    assert result["gate"]["門"] == gates.STOP
    assert result["測定"]["黙って落ちる物"] == 1
    assert result["gate"]["手ごとの数"]["8-1"]["漏れの記録"] == ["d"]
    assert result["帳票の段別測定"][-1]["門の記録"] == "S8-gate"
    assert result["questions"][-1]["入力の型"] == "I6"


def test_native_review_ledger_keeps_previous_measurement_and_reference_reason():
    with PipelineAI(MockAnswers(), None, {}) as ai:
        ask = s8_stage.question_port(ai, previous_reviews={"S7": {"門の数": {"全部": 2}}})
        result = run(heights={"棚": [shelf("source", route="参考として残した（採用先を再照合した）")]}, reviewer=ask)
        receipts = pipeline.stage_receipts(ai, result)
    shown = receipts["Q12-S8"]["資料"]["shown"]
    assert shown["前段の結果"]["S7"]["門の数"]["全部"] == 2
    reference = next(r for r in shown["表"] if r["番号"] == "S8-shelf-source")
    assert reference["参考の理由"] == "採用先を再照合した"
    assert receipts["Q12-S8"]["指示文"]["型"] == "Q12"
    assert result["測定"]["質問の条件"]["Q12"] == {"評価": 1, "呼び出し": 1}
    recorded = {r["番号"]: r for r in result["records"]}
    assert "S8-shelf-source" in recorded["S8-count-8-2b"]["頼った値"]
    assert set(result["審査"]["頼った値"]) <= recorded.keys()


def test_legacy_scope_and_manual_nonmember_route():
    section = row("d", "3-3", "断面", {"符号": "G1", "部材の種類": "大梁", "階": "1FL", "棟": "棟"})
    marks = [row(key, "4-1", "伏図の符号", {"符号": "G1", "種類": "梁", "棟": "棟", "床の階": floor})
             for key, floor in (("first", "1F"), ("other", "2F"))]
    unused = row("pair", "4-4", "梁のスパン",
                 {"図": "f1", "線の対": [1, 2], "対象外": True}, 出どころ="人")
    result = run(lists={"断面": [section]}, symbols={"符号": marks, "スパン": [unused]})
    assert [(r["値"]["結果"], r["値"]["伏図"]) for r in result["手ごとの記録"]["8-1"]] == [
        ("両方", ["first"]), ("伏図のみ", ["other"])]
    check, = result["手ごとの記録"]["8-2"]
    assert [check["値"]["行き先"], check["状態"]] == ["部材でない", "確定"]


def test_same_rails_different_intervals_do_not_share_destination():
    def pair(n, start, end):
        return row(n, "4-4", "梁のスパン", {"図": "f", "線の対": [1, 2],
                   "線の端_mm": [[[start, 0], [end, 0]], [[start, 2], [end, 2]]]})
    p1, p2 = pair("left", 0, 10), pair("right", 10, 20)
    beam = row("beam", "6-4", "梁の形", p1["値"], refs=("left",))
    result = run(symbols={"スパン": [p1, p2]}, shapes={"梁": [beam]})
    assert [r["値"]["行き先"] for r in result["手ごとの記録"]["8-2"]] == ["部材", "質問"]
    assert result["測定"]["黙って落ちる物"] == 0


def test_confirmed_levels_link_from_current_shape_and_legacy_record_ids():
    entries = {name: {"階識別子": name, "高さ_1階基準_mm": mm, "状態": "確定"}
               for name, mm in (("1FL", 0), ("2FL", 3300))}
    roots = [row(f"S2-height-A-{name}", "2-10", "階の高さ", entry) for name, entry in entries.items()]
    cols = [row(f"col-{name}", "5-2", "支え", {"種類": "柱", "棟": "A", "柱の階": name, "位置_mm": [0, 0],
                                             "符号": "C1"}) for name in entries]
    result = run(base={"高さ": {"A": {"階": entries, "階高": {"1FL→2FL": 3300}}}, "records": roots},
                 supports={"支え": cols})
    checked, = result["手ごとの記録"]["8-3"]
    assert checked["値"]["結果"] == "一致"
    pair = next(r for r in result["records"] if r["番号"] in checked["頼った値"] and r["対象"] == "照合する隣り合う階")
    assert set(pair["頼った値"]) == {r["番号"] for r in roots}


def test_base_exclusion_proof_uses_original_shelf_number():
    item = shelf("raw")
    exclusion = row("class", "2-11c", "標準図の仕分け",
                    {"読み": {"種類": "関係しない"}, "行き先": "関係しない"}, refs=("raw",))
    result = run(base={"records": [exclusion]}, heights={"棚": [item]})
    resolved, = result["棚"]
    assert resolved["値"]["行き先"] == "関係しない"
    assert "class" in resolved["頼った値"]
    assert result["参考の見直し"]["値"]["比較"] == "0/0"


def test_base_cannot_exclude_a_shelf_group_by_checking_one_of_its_words():
    item = shelf("raw")
    item["仮置き"]["最初の読み"] = {"文字の数": 2}
    proof = row("class", "2-11c", "標準図の仕分け", {"行き先": "関係しない"}, refs=("raw",))
    result = run(base={"records": [proof]}, heights={"棚": [item]})
    checked, = result["棚"]
    assert checked["値"]["行き先"] == "後回し"
    assert result["参考の見直し"]["値"]["対象件数"] == 1


def test_review_rechecks_a_numeric_disagreement_with_source():
    floors = row("floors", "2-10", "上下の階", {"棟": "棟", "下階": "1F", "上階": "2F"})
    columns = [row(n, "5-2", "柱", {"種類": "柱", "棟": "棟", "階識別子": floor, "位置_mm": [x, 0],
                                    "符号": "C1", "上下の照合番号": "a"})
               for n, floor, x in (("lower", "1F", 0), ("upper", "2F", 30))]
    def reviewer(request):
        fact = next(f for f in request["検算"] if f["何"] == "上下の柱の許容差_mm")
        return {"ありえない": [
            {"行": fact["行"], "数字": fact["数字"], "合わない相手": fact["合わない相手"], "理由": "差が大きい"},
            {"行": fact["行"], "数字": "90", "合わない相手": fact["合わない相手"], "理由": "数が違う"},
        ]}
    result = run(base={"上下の階": [floors]}, supports={"支え": columns}, reviewer=reviewer)
    reviews = [r for r in result["records"] if r["対象"] == "審査の指摘"]
    assert [r["値"]["結果"] for r in reviews] == ["数で確かめた食い違い", "計算で確かめられない"]
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_held_source_rows_expand_pairs_and_keep_unidentified_partners():
    held = row("S4-plan-1F-excluded-line-10", "4-4", "線の対の探索保留",
               {"原線": 10, "候補": {"候補": [{"相手": 11}, {"相手": 12}]}}, "不明")
    reverse = row("S4-plan-1F-excluded-line-11", "4-4", "線の対の探索保留",
                  {"原線": 11, "候補": {"候補": [{"相手": 10}]}}, "不明")
    unidentified = row("unidentified", "4-4", "線の対の探索保留",
                       {"図": "plan", "原線": 20, "候補": {"候補": []}}, "不明")
    result = run(base={"図の土台": {"渡す図": {"plan": {}}}},
                 symbols={"records": [held, reverse, unidentified]})
    checked = result["手ごとの記録"]["8-2"]
    assert len(checked) == 3
    assert {frozenset(r["値"]["線の対"] or ()) for r in checked} == {
        frozenset((10, 11)), frozenset((10, 12)), frozenset()}
    assert all(r["値"]["行き先"] == "質問" for r in checked)
    assert all(r["値"]["図"] == "plan" for r in checked)
    assert checked[-1]["値"]["原線"] == [20]
    assert result["gate"]["手ごとの数"]["8-2"]["漏れの検査対象"] == 3
    assert not result["gate"]["漏れの件数"]


def test_unhashable_and_blank_symbols_are_counted_with_original_numbers():
    good = row("section", "3-3", "断面", {"符号": "G1"})
    bad = row("broken-section", "3-3", "断面", {"符号": ["G1"]})
    blank = row("blank", "4-1", "伏図の符号", {"符号": " "})
    broken = row("broken-mark", "4-1", "伏図の符号", {"符号": {"候補": "G2"}})
    found = row("mark", "4-1", "伏図の符号", {"符号": "G1", "種類": "梁"})
    result = run(lists={"断面": [bad, good]}, symbols={"符号": [blank, broken, found]})
    checks = result["手ごとの記録"]["8-1"]
    assert {r["頼った値"][0] for r in checks if r["値"]["結果"] == "符号不明"} == {
        "broken-section", "blank", "broken-mark"}
    assert any(r["値"]["結果"] == "両方" for r in checks)
    assert result["測定"]["不足した欄"]["S4 伏図の符号"] == 2


def test_column_does_not_promote_unconfirmed_fields_from_support():
    floors = row("floors", "2-10", "上下の階", {"棟": "棟", "下階": "1F", "上階": "2F"})
    support = row("support", "5-2", "支え", {"種類": "柱", "棟": "棟", "柱の階": "1F",
                                             "符号": "C1", "位置_mm": [0, 0]}, "仮")
    shape = row("shape", "6-3", "柱の形", {"上下の照合番号": "same"}, refs=("support",))
    upper = row("upper", "5-2", "支え", {"種類": "柱", "棟": "棟", "柱の階": "2F",
                                         "符号": "C1", "位置_mm": [0, 0], "上下の照合番号": "same"})
    result = run(base={"上下の階": [floors]}, supports={"支え": [support, upper]}, shapes={"支え": [shape]})
    check = next(r for r in result["手ごとの記録"]["8-3"] if "support" in r["頼った値"])
    assert check["状態"] != "確定"
    assert {"support", "shape"} <= set(check["頼った値"])
    assert check["値"]["柱の欄の根拠"]["support"]["位置_mm"] == {"記録": "support", "状態": "仮"}
    assert check["値"]["柱の欄の根拠"]["support"]["上下の照合番号"] == {"記録": "shape", "状態": "確定"}


def test_native_review_keeps_reference_instructions_candidates_and_cause_counts():
    source = shelf("source", route="参考として残した（採用されなかった原図）")
    member = row("member", "6-4", "梁の形", {}, refs=("source",))
    caution = "数量か決まりに効く物を部材か手の番号つきで挙げてください。"
    with PipelineAI(MockAnswers(), None, {}) as ai:
        ask = s8_stage.question_port(ai, reference_instruction=caution)
        result = run(heights={"棚": [source]}, shapes={"梁": [member]}, reviewer=ask)
        receipt = pipeline.stage_receipts(ai, result)["Q12-S8"]["資料"]
    shown = receipt["shown"]
    assert shown["参考の見直しの指示"] == caution
    assert {"理由": "棚の参考が上限を超えた", "件数": 1} in shown["門の数"]["上流がずれる原因"]
    reference = next(r for r in shown["表"] if r["番号"] == "S8-shelf-source")
    assert reference["棚の記録"] == "source"
    assert reference["効く候補"] == [{"番号": "member", "手": "6-4"}]


def test_reference_with_independent_member_evidence_is_handed_back_and_ranked():
    source = shelf("source", route="参考として残した（採用されなかった原図）")
    original = {**source, "値": {"図": "draw", "幅_mm": 40}, "仮置き": {
        **source["仮置き"], "最初の読み": {"図": "draw", "幅_mm": 40}}}
    member = row("member", "6-4", "梁の形", {"図": "draw", "幅_mm": 40, "影響面積_m2": 1.25})
    def review(request):
        return {"ありえない": [{"行": "S8-shelf-source", "数字": "1",
                              "合わない相手": "member", "理由": "部材の幅の根拠"}]}
    result = run(heights={"棚": [original]}, shapes={"梁": [member]}, reviewer=review, reference_max_ratio=1)
    finding = next(r for r in result["records"] if r["対象"] == "審査の指摘")
    assert finding["値"]["結果"] == "参考から戻す"
    back = next(r for r in result["戻す手"] if r["根拠の記録"] == finding["番号"])
    assert back["棚の記録"] == "source"
    assert back["反映の状態"] == "戻し待ち"
    assert {"member", "S8-member-member"} <= set(back["流し直す記録"])
    assert finding["値"]["検算"]["影響面積_m2"] == 1.25


def test_answer_to_one_line_in_bundle_keeps_the_other_and_preserves_evidence():
    first, second = [row(n, "4-4", "線の対の照合保留", {"図": "f", "線の対": pair, "棟": "a", "階識別子": "1F"})
                     for n, pair in (("first", [1, 2]), ("second", [3, 4]))]
    beam = row("beam", "6-4", "梁の形", first["値"])
    other = row("other-beam", "6-4", "梁の形", first["値"])
    kwargs = {"symbols": {"records": [first, second]}, "shapes": {"梁": [beam, other]}}
    group, = run(**kwargs)["questions"]
    item = group["項目"][0]["番号"]
    answer = {"選んだ": "部材", "部材の番号": "beam", "答えた人": "確認者", "時刻": "2026-12-02T00:00:00Z"}
    result = run(**kwargs, answers={group["番号"]: {"項目": {item: answer}}})
    lines = result["手ごとの記録"]["8-2"]
    assert [(r["値"]["行き先"], r["状態"]) for r in lines] == [("部材", "確定"), ("質問", "仮")]
    assert lines[0]["差し替え"]["前の値"]["行き先"] == "質問"
    assert lines[0]["差し替え"]["前の状態"] == "仮"
    assert lines[0]["差し替え"]["答えた人"] == "確認者"
    assert "beam" in lines[0]["頼った値"]
    assert result["測定"]["人への問い"] == 1
    update, = result["人の答えで差し替えた記録"]
    assert update["記録"] == lines[0]["番号"]
    assert "S8-member-beam" in update["流し直す記録"]
    assert lines[1]["番号"] not in update["流し直す記録"]
    assert result["人の答え"][item]["部材の番号"] == "beam"


def test_evidence_index_follows_transitive_upstream_links_and_reports_a_gap():
    root = row("root", "0-3", "元の文字", {})
    source = row("mark", "4-1", "伏図の符号", {"符号": "G1"}, refs=("root", "missing"))
    result = run(symbols={"符号": [source]}, prior_records=[root])
    index = result["根拠の索引"]
    assert index["記録"]["mark"]["頼った値"] == ["root", "missing"]
    assert index["記録"]["root"]["段"] == "S0"
    assert index["見つからない記録"]["missing"] == ["mark"]
    assert index["記録"]["Q12-S8"]["手"] == "8-5"
    assert set(index["見つからない記録"]) == {"missing"}


def test_stage_review_uses_saved_rows_and_preserves_numbered_check_origins():
    source = row("wall", "6-6", "壁の形", {"厚さ_mm": 150})
    save = {"gate": {"門": gates.PROVISIONAL, "後で詰める": [{"理由": "仮の部材", "件数": 1}]},
            "審査に渡した表": {"表": [{"番号": "wall", "厚さ_mm": 150}], "検算": [
                {"行": "wall", "何": "厚さ_mm", "数字": "150", "合わない相手": "160", "頼った値": ["wall"]}]}}
    previous = s8_stage.review_context(save, "S6")
    assert previous["表"] == [{"番号": "wall", "厚さ_mm": 150}]
    assert previous["検算"][0]["頼った値"] == ["wall"]
    assert previous["門の数"]["後で詰める"] == [{"理由": "仮の部材", "件数": 1}]
    with PipelineAI(MockAnswers(), None, {}) as ai:
        ask = s8_stage.question_port(ai, previous_reviews={"S6": previous})
        result = run(shapes={"壁": [source]}, reviewer=ask)
        shown = pipeline.stage_receipts(ai, result)["Q12-S8"]["資料"]["shown"]
    assert shown["前段の結果"]["S6"] == previous
    assert any(r.get("部材の番号") == "wall" and "wall" in r.get("頼った値", ()) for r in shown["表"])


def test_stage_differentiates_missing_ledgers_and_explicitly_empty_ledgers():
    result = run()
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["gate"]["未接続の台帳"]
    assert result["gate"]["部材の突き合わせ"]["対象件数"] == 0
    assert result["gate"]["部材の突き合わせ"]["台帳"] == "未接続"
    verified_empty = run(base={"部材の工区": {}}, lists={"断面": []},
                         symbols={"符号": [], "線の対": []}, supports={"支え": []},
                         shapes={"壁": []}, heights={"棚": []})
    assert verified_empty["gate"]["門"] == gates.GO
    assert not verified_empty["gate"]["未接続の台帳"]


def test_stage_exports_effective_boundary_allocations():
    zone = row("S2-zone", "2-7", "案件の工区", {
        "境": [{"通り芯": "X1", "両側": ["左", "右"]}], "工区": ["左", "右"],
        "拾う工区": ["右"], "境の部材": "左",
    })
    member = row("m", "6-4", "梁の形", {"境の通り芯": "X1"})
    wrong = row("wrong", "2-8", "部材の工区", {"部材の番号": "m", "工区": "右", "結果": "拾う"})
    result = run(base={"records": [zone, wrong]}, shapes={"梁": [member]})
    assignment, = result["工区の仮の割当"]
    assert assignment["値"]["差し替える割当"] == ["wrong"]
    assert assignment["値"]["結果"] == "外す"
    assert result["境の部材の有効な工区の割当"] == []


def test_column_reread_receipt_returns_to_the_column_check():
    floors = row("floors", "2-10", "上下の階", {"棟": "棟", "下階": "1F", "上階": "2F"})
    columns = [row(n, "5-2", "柱", {"種類": "柱", "棟": "棟", "階識別子": floor, "位置_mm": [x, 0],
                                    "符号": "C1", "上下の照合番号": "a"})
               for n, floor, x in (("lower", "1F", 0), ("upper", "2F", 30))]
    kwargs = {"base": {"上下の階": [floors]}, "supports": {"支え": columns}}
    first, = run(**kwargs)["手ごとの記録"]["8-3"]
    found = first["番号"]
    failed = row("read", "9-3", "再読", {"結果": "人に聞く"}, "不明", refs=("upper", found))
    needs_person = run(**kwargs, reread_result={"records": [failed]})
    remaining, = needs_person["手ごとの記録"]["8-3"]
    assert remaining["問いの番号"]
    assert "read" in remaining["頼った値"]
    confirmed = {**failed, "状態": "確定", "確かめ": "通った",
                 "値": {"結果": "一致", "差し替える記録": "upper"}}
    prior = columns[1]
    replacement = {**prior, "値": {**prior["値"], "位置_mm": [20, 0]}, "出どころ": "AI:Q11",
                   "差し替え": {"前の値": prior["値"], "時刻": "2026-12-02T00:00:00Z"}}
    settled = run(**kwargs, reread_result={"records": [confirmed], "差し替えた記録": [replacement]})
    result, = settled["手ごとの記録"]["8-3"]
    assert result["状態"] == "確定"
    assert result["値"]["ずれ_mm"] == 20
    assert "read" in result["頼った値"]
    assert settled["根拠の索引"]["記録"]["read"]["段"] == "S9"
    assert columns[1]["値"]["位置_mm"] == [30, 0]


def test_registered_pipeline_persists_q12_receipt_inventory_and_appendix(monkeypatch, tmp_path):
    import hashlib

    pdf = tmp_path / "synthetic.pdf"
    pdf.write_bytes(b"synthetic")
    fingerprint = hashlib.sha256(b"synthetic").hexdigest()
    monkeypatch.setattr(pipeline.s0, "load_truth", lambda _: {"source_sha256": fingerprint, "pages": []})
    def fail_raw(*_):
        pytest.fail("突き合わせは保存記録から流れる")
    monkeypatch.setattr(pipeline, "_raw_pages", fail_raw)
    out = tmp_path / "records"
    out.mkdir()
    for stage in ("S0", "S1", "S2", "S3", "S4", "S5", "S6", "S7"):
        pipeline.save_json(out / f"{stage}.json", {
            "records": [shelf("unused", route="参考として残した（出典確認済み）")] if stage == "S0" else [],
            "questions": [], "gate": gates.outcome({}, {}), "原本の指紋": fingerprint,
        })
    assert "S8" in pipeline.STAGES
    measured = pipeline.run_stage("S8", pdf, tmp_path / "intake", out)
    result = pipeline.read_json(out / "S8.json")
    assert measured["内訳"]["Q12"]["試行"] == 1
    assert measured["突き合わせの測定"]["黙って落ちる物"] == 0
    assert measured["突き合わせの測定"]["黙って落ちる物の対象"] >= 1
    assert result["根拠の索引"]["原本の指紋"] == fingerprint
    assert result["帳票の段別測定"][-1]["門の記録"] == "S8-gate"
    assert result["帳票の付録"]["参考の一覧"][0]["値"]["棚の記録"] == "unused"


def test_evidence_preserves_manual_takeoff_and_stops_on_incomplete_proof():
    manual = row("manual", "6-9a", "小物の形", {}, "手拾い")
    result = run(shapes={"records": [manual]})
    assert result["測定"]["手拾い"] == 1
    assert result["gate"]["門"] == gates.STOP
    assert any(number == "manual" for number in result["gate"]["原因の記録"])
    assert "手拾いの証明" in str(result["gate"]["上流がずれる原因"])


def test_review_return_rechecks_with_the_actual_shape_hand_and_measures_reference_again():
    from src.services.harness_v2 import s6_stage

    dimensions = {"図": "draw", "棟": "A", "床の階": "2階", "符号": "G1", "幅_mm": 40}
    original = shelf("source", route="参考として残した（採用されなかった原図）")
    original.update({"値": dimensions, "仮置き": {**original["仮置き"], "最初の読み": dimensions}})
    member = row("member", "6-4", "梁の形", dimensions, page="p2", refs=("source",))

    def review(_):
        return {"ありえない": [{"行": "S8-shelf-source", "数字": "1",
                              "合わない相手": "member", "理由": "部材の幅の根拠"}]}

    result = run(heights={"棚": [original]}, shapes={"梁": [member]}, reviewer=review,
                 reapply_reference=s6_stage.reapply_shelf)
    assert result["参考の見直し"]["値"]["比較"] == "0/1"
    assert result["棚"][0]["値"]["数量の使用先"] == [{"手": "6-4", "部材の番号": "member"}]
    assert result["帳票の付録"]["参考の一覧"] == []
    route = next(r for r in result["戻す手"] if r.get("棚の記録") == "source")
    assert route["反映の状態"] == "照合済み"
    assert "S8-member-member" in route["流し直す記録"]


def test_saved_foundation_role_number_resolves_to_its_original_split_record():
    original = row("S1-deadbeef-p2-f1-split", "1-3", "図の分け方", {})
    foundation = row("foundation", "2-12", "図の土台", {}, "仮", refs=("S1-deadbeef-p2-f1",))
    result = run(symbols={"符号": [row("label", "4-1", "伏図の符号", {"符号": "G1"}, refs=("foundation",))]},
                 prior_records=[original, foundation])
    index = result["根拠の索引"]
    assert index["記録"]["S1-deadbeef-p2-f1"]["頼った値"] == [original["番号"]]
    assert original["番号"] in index["記録"]
    assert index["見つからない記録"] == {}


def test_saved_shape_member_inventory_includes_stairs_and_small_parts():
    stair = row("stair", "6-9", "階段の形", {"種類": "階段"})
    part = row("part", "6-9a", "小物の形", {"種類": "庇"})
    gap = row("gap", "6-5", "床の輪郭待ち", {}, "仮")
    result = run(shapes={"records": [stair, part, gap], "床": [gap]})
    assert result["測定"]["突き合わせが済んだ部材"][1] == 2
    assert {r["値"]["部材の番号"] for r in result["部材の突き合わせ"]} == {"stair", "part"}


def test_saved_s6_comparison_passes_real_use_from_producer_to_s8():
    from src.services.harness_v2 import s6_stage

    dimensions = {"図": "draw", "棟": "A", "床の階": "2階", "符号": "G1", "幅_mm": 300}
    original = shelf("source")
    original["仮置き"].update({"最初の読み": dimensions, "使う段の手": "6-4"})
    member = row("member", "6-4", "梁の形", dimensions, page="p2")
    candidate = row("candidate", "6-4", "梁の形", dimensions, "仮", page="p2")
    carried = s6_stage._compare_shelves([original], [member], [], {})
    assert carried[0]["仮置き"]["使用先の記録"] == ["member"]
    assert "source" in member["頼った値"]

    result = run(shapes={"梁": [member], "棚": carried}, heights={"棚": [original]})
    checked, = result["棚"]
    assert checked["値"]["数量の使用先"] == [{"手": "6-4", "部材の番号": "member"}]
    assert result["根拠の索引"]["記録"]["member"]["頼った値"] == ["source"]
    assert result["測定"]["棚の内訳"]["利用済みの件数"] == 1
    assert result["測定"]["黙って落ちる物"] == 0

    unconfirmed = s6_stage._compare_shelves([original], [candidate], [], {})
    result = run(shapes={"梁": [candidate], "棚": unconfirmed})
    assert result["棚"][0]["値"]["行き先"] == "後回し"
    assert "source" not in candidate["頼った値"]


def test_s3_shelf_follows_only_a_located_cell_used_by_the_section_and_actual_member():
    original = shelf("source")
    nearby = shelf("nearby")
    cell = row("cell", "3-1", "表の升目", "300", page="p2")
    section = row("section", "3-2", "梁の断面", {"符号": "G1"}, refs=("cell",))
    positioned = row("proof", "3-5", "棚と初回の読みの照合",
                     {"棚": "source", "位置の合う升目": ["cell"]}, refs=("source", "cell"))
    vague = row("vague", "3-5", "棚と初回の読みの照合",
                {"棚": "nearby", "位置の合う升目": []}, refs=("nearby", "cell"))
    member = row("member", "6-4", "梁の形", {"断面の記録": "section"}, refs=("section",))
    other = row("other", "6-4", "梁の形", {"断面の候補": ["section"]}, refs=("section",))
    result = run(lists={"棚": [original, nearby], "断面": [section], "records": [cell, positioned, vague]},
                 shapes={"梁": [member, other]})
    used, held = result["棚"]
    assert used["値"]["数量の使用先"] == [{"手": "6-4", "部材の番号": "member"}]
    assert set(used["頼った値"]) >= {"source", "proof", "cell", "section", "member"}
    assert held["値"]["行き先"] == "後回し"
    assert result["測定"]["棚の内訳"]["保留の件数"] == 1


def test_partial_use_keeps_the_rest_of_the_same_shelf_record_on_hold():
    original = shelf("source")
    original["仮置き"]["最初の読み"] = {"文字の数": 2}
    cell = row("cell", "3-1", "升目の文字", "300")
    section = row("section", "3-2", "梁の断面", {"符号": "G1"}, refs=("cell",))
    proof = row("proof", "3-5", "棚と初回の読みの照合",
                {"棚": "source", "位置の合う升目": ["cell"], "位置の合う文字": {"cell": 0}},
                refs=("source", "cell"))
    member = row("member", "6-4", "梁の形", {"断面の記録": "section"}, refs=("section",))
    result = run(lists={"棚": [original], "断面": [section], "records": [cell, proof]}, shapes={"梁": [member]})
    value = result["棚"][0]["値"]
    assert value["行き先"] == "後回し"
    assert value["確認した利用先"] == [{"手": "6-4", "部材の番号": "member"}]
    assert value["未確認の文字数"] == 1
    assert "数量の使用先" not in value


def test_confirmed_s5_rejection_of_shelf_dimension_does_not_reopen_the_question():
    from src.services.harness_v2 import s5_stage

    original = shelf("source")
    scope = {"図": "draw", "通り": {"X": "X1", "Y": "Y1"}}
    original["仮置き"].update({"使う段の手": "5-3", "最初の読み": {**scope, "断面_mm": [300, 300]}})
    support = row("support", "5-3", "交点の支え", {**scope, "断面_mm": [350, 350]}, page="p2", refs=("raw",))
    answer = {"選んだ": "support", "確認した値": {"断面_mm": [350, 350]},
              "根拠の記録": "raw", "根拠の位置": support["根拠の位置"]}
    carried, proofs, questions = s5_stage._shelves([original], [support], [], {"Q-source-check-S5": answer})
    assert questions[0]["状態"] == "閉じた"
    result = run(supports={"支え": [support], "棚": carried, "records": proofs, "questions": questions})
    checked, = result["棚"]
    assert checked["値"]["行き先"] == "参考として残した"
    assert checked["値"]["参考の理由"] == "人が原図の支えを確かめ、棚の値を採らなかった"
    assert checked["値"]["確認の問い"] == "Q-source-check-S5"
    assert "support" in checked["頼った値"]
    assert not any(q.get("手") == "8-2b" for q in result["questions"])


def test_s2_shelf_line_keeps_the_actual_shape_that_uses_both_original_lines():
    observed = {"図": "draw", "線の対": [3, 4]}
    original = row("shelf-pair", "2-11", "破線の 2 本線", observed, "仮", 仮置き={
        "読んだ段と手": "S2 2-11", "最初の読み": observed, "使う段の手": "8-2", "行き先": "未定",
    })
    span = row("span", "4-4", "梁のスパン", observed)
    beam = row("beam", "6-4", "梁の形", observed, refs=("span",))

    output = run(base={"records": [original]}, symbols={"スパン": [span]}, shapes={"梁": [beam]})
    checked, = output["棚"]
    assert checked["値"]["数量の使用先"] == [{"手": "6-4", "部材の番号": "beam"}]
    assert {"span", "beam", "shelf-pair"} <= set(checked["頼った値"])

    beam["状態"] = "仮"
    unresolved = run(base={"records": [original]}, symbols={"スパン": [span]}, shapes={"梁": [beam]})
    assert unresolved["棚"][0]["値"]["行き先"] == "後回し"


@pytest.mark.parametrize(
    "number, step, decision",
    [("figure-shelf-2-4b", "2-4b", {"比べ": "合う（根拠が 2 つ）"}),
     ("figure-note-2-11c", "2-11c", {"行き先": "決まり", "読み": {"種類": "注記"}})],
)
def test_saved_foundation_shelf_proof_keeps_hand_even_before_explicit_hand_field(number, step, decision):
    item = shelf("source")
    proof = row(number, step, "棚を確認した根拠", decision, refs=("source",))
    del proof["手"]
    result = run(base={"records": [proof]}, prior_records=[item])
    (used,) = result["棚"]
    assert used["値"]["決まりの使用先"] == [{"手": step, "記録番号": number}]
    assert result["根拠の索引"]["記録"][number]["手"] == step


def test_proven_manual_pick_counts_at_the_gate_once():
    manual = row("manual", "6-5", "手拾い", {}, "手拾い",
                 手拾いの証明={key: "記入済み" for key in s8_stage.s0_intake.HAND_PICK_PROOF})
    result = run(shapes={"records": [manual], "手拾い": [manual]}, max_open=0)
    assert result["gate"]["手拾い"] == 1
    assert result["gate"]["開いた件数"] == 1
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_unresolved_confirmed_evidence_is_a_stop():
    mark = row("mark", "4-1", "伏図の符号と位置", {"符号": "G1"}, refs=("missing-source",))
    result = run(symbols={"符号": [mark]})
    assert result["gate"]["門"] == gates.STOP
    assert "missing-source" in result["gate"]["原因の記録"]


def test_unresolved_shelf_is_reviewable_reference_but_remains_provisional():
    calls = []
    result = run(heights={"棚": [shelf("undecided")]},
                 reviewer=lambda request: calls.append(request) or {"ありえない": []})
    held, = result["棚"]
    assert held["状態"] == "仮"
    assert held["値"]["保留の理由"]
    assert result["参考の見直し"]["値"]["比較"] == "1/1"
    assert calls[0]["参考の一覧"][0]["番号"] == held["番号"]
    assert ("保留を含む参考の見直し対象が上限を超えた", 1) in result["gate"]["後で詰める"]
    assert result["帳票の付録"]["参考の一覧"][0]["値"]["棚の記録"] == "undecided"
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_line_answer_must_match_original_figure_and_building():
    pair = row("pair", "4-4", "線の対の照合保留",
               {"図": "f", "棟": "a", "階識別子": "F1", "線の対": [1, 2]})
    other = row("other", "6-4", "梁の形", {"図": "other", "棟": "b", "階識別子": "F1"})
    kwargs = {"symbols": {"records": [pair]}, "shapes": {"梁": [other]}}
    inquiry = run(**kwargs)["questions"][0]
    result = run(**kwargs, answers={inquiry["番号"]: {"選んだ": "部材", "部材の番号": "other"}})
    assert result["手ごとの記録"]["8-2"][0]["状態"] == "仮"
    assert result["questions"][0]["状態"] == "開いている"


def test_boundary_member_can_be_found_from_confirmed_world_location():
    zone = row("S2-zone", "2-7", "案件の工区", {
        "状態": "確定", "境": [{"通り芯": "X1", "軸": "X", "位置_mm": 500, "両側": ["左", "右"]}],
        "工区": ["左", "右"], "拾う工区": ["左", "右"], "境の部材": "左",
    })
    member = row("pillar", "5-2", "支え", {"種類": "柱", "位置_mm": [500, 200]})
    result = run(base={"records": [zone]}, supports={"支え": [member]})
    check, = result["手ごとの記録"]["8-4"]
    assert check["値"]["結果"] == "漏れ"
    assert check["値"]["部材の番号"] == "pillar"
    assert len(result["境の部材の有効な工区の割当"]) == 1


def test_review_recomputes_a_confirmed_number_from_previous_floor_records():
    floor = row("floor", "6-5", "床の範囲", {"外周_mm": [[0, 0], [20, 0], [20, 10], [0, 10]]})
    area = row("area", "6-5", "床の面積の検算", {"区画の面積_mm2": 100}, refs=("floor",))
    def review(request):
        assert next(r for r in request["表"] if r["番号"] == "area")["値"] == {"区画の面積_mm2": 100}
        return {"ありえない": [{"行": "area", "数字": "100", "合わない相手": "床の区画の面積", "理由": "和が違う"}]}
    result = run(shapes={"床": [floor], "records": [area, floor]}, reviewer=review)
    assert result["gate"]["門"] == gates.STOP
    assert any(route["段"] == "S6" and route["手"] == "6-5" for route in result["戻す手"])


def test_review_can_reapply_previously_unused_reference_at_its_original_shape():
    from src.services.harness_v2 import s6_stage

    values = {"図": "draw", "棟": "A", "床の階": "2階", "符号": "G1", "幅_mm": 40}
    original = shelf("reference", route="参考として残した（別の資料で読んだ）")
    original.update({"値": values, "仮置き": {**original["仮置き"], "最初の読み": values}})
    member = row("member", "6-4", "梁の形", values, page="p2")
    def review(request):
        return {"ありえない": [{"行": "S8-shelf-reference", "数字": "1",
                                "合わない相手": "member", "理由": "幅の別根拠"}]}
    result = run(heights={"棚": [original]}, shapes={"梁": [member]}, reviewer=review,
                 reapply_reference=s6_stage.reapply_shelf)
    assert result["棚"][0]["値"]["数量の使用先"] == [{"手": "6-4", "部材の番号": "member"}]
    returned, = result["棚を再照合した部材"]
    assert returned["頼った値"] == ["reference"]
    assert "S8-member-member" in result["戻す手"][0]["流し直す記録"]
    assert result["戻す手"][0]["影響"] == s8_stage.s8_shelves.UNMEASURED_IMPACT


def test_native_review_preserves_previous_rows_even_without_a_saved_review():
    prior = row("numeric", "6-5", "床の面積の検算", {"区画の面積_mm2": 120})
    with PipelineAI(MockAnswers(), None, {}) as ai:
        result = run(shapes={"records": [prior]}, reviewer=s8_stage.question_port(ai))
        receipt, = pipeline.stage_receipts(ai, result).values()
    previous = receipt["資料"]["shown"]["前段の結果"]["S6"]
    assert next(r for r in previous["表"] if r["番号"] == "numeric")["値"] == {"区画の面積_mm2": 120}


def test_reviewed_column_choice_rechecks_the_selected_pair_and_leaves_other_column_open():
    floors = row("levels", "2-10", "上下の階", {"棟": "A", "下階": "1F", "上階": "2F"})
    members = [row(n, "5-2", "支え", {"種類": "柱", "棟": "A", "階識別子": floor,
                                     "位置_mm": [x, 0], "符号": "C1", "通り": {"X": "X1", "Y": "Y1"}})
               for n, floor, x in (("lower", "1F", 0), ("upper-1", "2F", 5), ("upper-2", "2F", 10))]
    kwargs = {"base": {"上下の階": [floors]}, "supports": {"支え": members},
              "reread_failed": {"lower", "upper-2"}}
    inquiry = next(q for q in s8_stage._question_items([run(**kwargs)]) if q.get("対象") == "lower")
    revised = run(**kwargs, answers={inquiry["番号"]: {"選んだ": "upper-1"}})
    checked, = [r for r in revised["手ごとの記録"]["8-3"] if r["状態"] == "確定"]
    assert checked["値"]["柱"] == ["lower", "upper-1"]
    assert checked["値"]["ずれ_mm"] == 5
    assert checked["差し替え"]["前の状態"] == "仮"
    assert any(q["番号"] == inquiry["番号"] and q["状態"] == "閉じた"
               for q in s8_stage._question_items([revised]))
    assert any("upper-2" in r["値"]["柱"] and r["状態"] == "仮" for r in revised["手ごとの記録"]["8-3"])


def test_confirmed_duplicate_zone_assignments_are_proven_upstream():
    zone = row("S2-zone", "2-7", "案件の工区", {
        "状態": "確定", "境": [{"通り芯": "X1", "軸": "X", "位置_mm": 500, "両側": ["左", "右"]}],
        "工区": ["左", "右"], "拾う工区": ["左", "右"], "境の部材": "左",
    })
    member = row("pillar", "5-2", "支え", {"種類": "柱", "位置_mm": [500, 200]})
    assignments = [row(f"assignment-{side}", "2-8", "工区の割当",
                       {"部材の番号": "pillar", "工区": side, "結果": "拾う", "境の上": True})
                   for side in ("左", "右")]
    def review(request):
        facts = [f for f in request["検算"] if f.get("何") == "境の部材を拾う回数"]
        return {"ありえない": [{**{k: f[k] for k in ("行", "数字", "合わない相手")}, "理由": "二重"} for f in facts]}
    output = run(base={"records": [zone, *assignments]}, supports={"支え": [member]}, reviewer=review)
    assert output["gate"]["門"] == gates.STOP
    assert next(r for r in output["records"] if r["対象"] == "審査の指摘")["値"]["上流がずれる"] is True
    assignments[1]["状態"] = "仮"
    output = run(base={"records": [zone, *assignments]}, supports={"支え": [member]}, reviewer=review)
    assert output["gate"]["門"] != gates.STOP


def test_search_holds_the_same_ink_separately_for_each_floor():
    from src.services.harness_v2.s8_stage import _held_lines

    records = [
        row(f"S4-plan-{floor}-excluded-line-1", "4-1", "線の対の探索保留",
            {"棟": "A", "図": "plan", "床の階": floor, "原線": 1, "候補": {"候補": [{"相手": 2}]}},
            state="不明")
        for floor in ("1階", "2階")
    ]
    holds = _held_lines(records, {})
    assert len(holds) == 2
    assert {(item["値"]["棟"], item["値"]["図"], item["値"]["床の階"]) for item in holds} == {
        ("A", "plan", "1階"), ("A", "plan", "2階"),
    }


def test_floor_edge_hands_off_each_sides_actual_face_position():
    from src.services.harness_v2.s7_floors import floor_edge
    from src.services.harness_v2.s8_shelves import _face_locations, _contact_edge

    left = row("left", "6-5", "床の範囲", {})
    right = row("right", "6-5", "床の範囲", {})
    for floor, y in ((left, 0), (right, 200)):
        floor["辺ごとの接する物"] = [{"辺": [[0, y], [1000, y]], "面の番号": f"{floor['番号']}-face"}]
    raw = row("shared", "7-4", "梁を挟む床区画の辺", {
        "辺": [[0, 100], [1000, 100]], "接する物": "beam",
        "区画側の辺_mm": {"left": [[0, 0], [1000, 0]], "right": [[0, 200], [1000, 200]]},
    })
    height = [row(f"{f['番号']}-height", "7-2", "区画の床の高さ", {"区画": f["番号"]}) for f in (left, right)]
    edge, _ = floor_edge(raw, *height)
    matches = [match for contact in edge["辺ごとの接する物"] for match in _face_locations(
        edge, contact, _contact_edge(contact), [(left, ("left",)), (right, ("right",))], {},
    )]
    assert matches == [("left", "left-face", ("left",)), ("right", "right-face", ("right",))]


def test_review_rechecks_a_confirmed_rule_in_the_original_note_hand():
    from src.services.harness_v2 import s2_notes

    text = "型枠の注記"
    original = shelf("note-shelf", route="参考として残した（別の資料で読んだ）")
    original["仮置き"]["最初の読み"] = {"原文": text, "図": "plan"}
    rule = row("note", "2-11b", "注記の決まり", {
        "原文": text, "意味": [{"種類": "型枠の扱い", "原文": text}],
        "採用した面": {"図": "plan", "面の番号": "face", "部材の符号": "G1"},
    })
    def review(request):
        fact = next(f for f in request["検算"] if f.get("合わない相手") == "note")
        return {"ありえない": [{**{k: fact[k] for k in ("行", "数字", "合わない相手")}, "理由": "決まりに効く"}]}

    result = run(base={"棚": [original], "records": [rule]}, reviewer=review, reapply_reference=s2_notes.reapply_shelf)
    classified, = result["棚"]
    assert classified["値"]["行き先"] == "決まりに使った"
    assert classified["値"]["決まりの使用先"] == [{"手": "2-11b", "記録番号": "note"}]


def test_scoped_search_answer_updates_the_dependent_member_check():
    scope = {"図": "plan", "棟": "A", "床の階": "1階"}
    held = row("S4-plan-1階-excluded-line-1", "4-1", "線の対の探索保留",
               {**scope, "原線": 1, "候補": {"候補": [{"相手": 2}]}}, state="不明")
    seed = row("seed", "5-4", "梁の元記録", {**scope, "線の対": [1, 2]})
    beam = row("beam", "6-4", "梁の形", scope, refs=["seed"])
    inputs = {"symbols": {"records": [held]}, "supports": {"梁": [seed]}, "shapes": {"梁": [beam]}}
    current = run(**inputs)
    finding = current["手ごとの記録"]["8-2"][0]
    assert finding["状態"] == "仮"
    closed = run(**inputs, answers={finding["問いの番号"]: {"選んだ": "部材", "部材の番号": "beam"}})
    fresh = closed["手ごとの記録"]["8-2"][0]
    assert fresh["状態"] == "確定"
    member, = closed["部材の突き合わせ"]
    assert fresh["番号"] in member["値"]["照合の記録"]


@pytest.mark.parametrize("state", ["確定", "仮"])
def test_reference_recheck_reaches_questions_with_the_original_rule_and_refreshed_dependency(monkeypatch, tmp_path, state):
    from src.services.harness_v2 import s6_stage
    from test_harness_v2_pre6a_shapes import shape_job

    text = "B1の天端を120 mm下げる"
    job = shape_job()
    job["土台"]["縮尺_mm_per_紙pt"] = 1
    rails = [[(100, 200), (1100, 200)], [(100, 400), (1100, 400)]]
    original = shelf("note-shelf", route="参考として残した（別の資料で読んだ）")
    original["仮置き"]["最初の読み"] = {"原文": text, "図": "plan"}
    rule = row("note", "2-11b", "注記の決まり", {
        "原文": text, "意味": [{"種類": "高さの既定", "原文": text,
                                "中身": {"対象": "B1", "値": "120", "単位": "mm"}}],
        "採用した面": {"図": "plan", "面の番号": "face", "部材の符号": "B1",
                      "面の線_紙pt": [(100, 200), (100, 400)]},
    })
    affected = row("effect", "6-4", "梁の形", {"幅_mm": 100, "図": "plan", "符号": "B1"})
    untouched = row("other", "6-4", "梁の形", {"幅_mm": 800, "図": "other", "符号": "B1"})
    saved = {stage: {"records": [], "questions": []} for stage in pipeline.STAGES[:-1]}
    saved["S2"].update({"棚": [original], "records": [rule]})
    saved["S6"].update({"records": [affected, untouched], "梁": [affected, untouched]})
    calls = []

    def review(request):
        fact = next(f for f in request["検算"] if f.get("合わない相手") == "note")
        return {"ありえない": [{**{k: fact[k] for k in ("行", "数字", "合わない相手")}, "理由": "決まりに効く"}]}

    def saved_stage(stage, history, previous, answers, **_):
        calls.append(stage)
        assert history["S2"]["records"][0]["頼った値"] == ["note-shelf"]
        notes = history["S2"]["注記"]["台帳"]
        update = s6_stage._beam_end_notes(notes, job, {"符号": "B1"}, rails)
        assert set(update) == {"始端"}
        assert not s6_stage._beam_end_notes(notes, {**job, "図": "other"}, {"符号": "B1"}, rails)
        refreshed = {**affected, "値": {**affected["値"], "梁端の補正": update}, "頼った値": ["note"],
                     "状態": state, "確かめ": "通った" if state == "確定" else "未"}
        return {"records": [refreshed, {**untouched, "値": {"幅_mm": 0}}]}

    monkeypatch.setattr(pipeline.s8, "question_port", lambda *_, **__: review)
    monkeypatch.setattr(pipeline, "_saved_stage_execution", saved_stage)
    with PipelineAI(MockAnswers(), None, {}) as ai:
        saved["S8"] = pipeline._execute("S8", {"source_sha256": "x"}, b"", None, None, saved, ai, {}, None, tmp_path)
        result = pipeline._execute("S10", {}, b"", None, None, saved, ai, {}, None, tmp_path)
    assert calls == ["S6"]
    book = {r["番号"]: r for r in result["値の記録"]}
    assert book["note"]["頼った値"] == ["note-shelf"]
    assert book["effect"]["値"]["梁端の補正"]["始端"]["補正_mm"] == -120
    assert book["effect"]["状態"] == state
    assert book["effect"]["差し替え"]["前の値"] == affected["値"]
    assert book["other"]["値"] == untouched["値"]


def test_line_answer_from_questions_stage_repeats_the_dependent_check(monkeypatch, tmp_path):
    scope = {"図": "plan", "棟": "A", "床の階": "1階"}
    held = row("S4-plan-1階-excluded-line-1", "4-1", "線の対の探索保留",
               {**scope, "原線": 1, "候補": {"候補": [{"相手": 2}]}}, state="不明")
    seed = row("seed", "5-4", "梁の元記録", {**scope, "線の対": [1, 2]})
    beam = row("beam", "6-4", "梁の形", scope, refs=["seed"])
    inputs = {"symbols": {"records": [held]}, "supports": {"梁": [seed]}, "shapes": {"梁": [beam]}}
    matching = run(**inputs)
    finding = matching["手ごとの記録"]["8-2"][0]
    number = finding["問いの番号"]
    check = row("line-check", "9-1", "照合済みの原線の対", {"組数": None}, refs=[finding["番号"]], state="仮")
    separate = row("separate-check", "9-1", "別の線の対", {"組数": 2})
    by_stage = {"S4": [held], "S5": [seed], "S6": [beam], "S9": [check, separate]}
    saved = {stage: {"records": by_stage.get(stage, []), "questions": [], "gate": {"門": gates.PROVISIONAL}}
             for stage in pipeline.STAGES[:-1]}
    saved["S8"] = matching
    calls = []

    def run_saved(stage, history, previous, answers, **_):
        calls.append(stage)
        if stage == "S8":
            return run(**inputs, answers=answers)
        assert stage == "S9"
        updated = next(r for r in history["S8"]["records"] if r["番号"] == finding["番号"])
        assert updated["状態"] == "確定"
        return {"records": [{**check, "値": {"組数": 1}, "状態": "確定", "確かめ": "通った"},
                            {**separate, "値": {"組数": 0}}], "questions": []}

    monkeypatch.setattr(pipeline, "_saved_stage_execution", run_saved)
    with PipelineAI(MockAnswers(), None, {}) as ai:
        result = pipeline._execute("S10", {}, b"", None, None, saved, ai,
                                   {number: {"選んだ": "部材", "部材の番号": "beam"}}, None, tmp_path)
    assert calls == ["S8", "S9"], [
        (r["番号"], r["理由"], r["値"].get("足りない記録")) for r in result["手ごとの記録"]["10-2"]
    ]
    assert number in result["答えで閉じた問い"]
    values = {r["番号"]: r["値"] for r in result["値の記録"]}
    assert values["line-check"]["組数"] == 1 and values["separate-check"]["組数"] == 2


@pytest.mark.parametrize(("distance", "expected"), [(10., "合う"), (20., "合う"), (21., "食い違う")])
def test_saved_column_comparison_checks_the_distance_limit(distance, expected):
    lower = row("lower", "5-2", "柱", {"位置_mm": [0, 0], "符号": "C1"})
    upper = row("upper", "5-2", "柱", {"位置_mm": [distance, 0], "符号": "C1"})
    comparison = row("compare", "8-3", "柱",
                     {"柱": ["lower", "upper"], "許容差_mm": 20},
                     refs=("lower", "upper"))
    checked = s8_stage.recheck_saved_comparison(
        {"行": "compare", "数字": str(distance), "合わない相手": "20"},
        comparison, {"lower": lower, "upper": upper},
    )
    assert checked["結果"] == expected


def test_manual_comparisons_carry_each_original_proof_into_stage_nine():
    from src.services.harness_v2 import s9_stage

    originals = []
    for index in range(11):
        number = f"manual-{index}"
        proof = {"場所": {"頁": number}, "手": "6-9", "試した道": ["図の照合", "差し替え"],
                 "問いと答え": f"{number}の確認で手拾いを選択"}
        originals.append(row(number, "6-9", "寸法", {}, "手拾い", page=number, 手拾いの証明=proof))
    shapes = {"records": originals}
    matched = run(shapes=shapes)
    result = s9_stage.run_stage({}, {}, {}, {}, shapes, {}, matched,
                                reviewer=lambda request: {"ありえない": []})
    manual = result["手拾いの記録"]
    comparisons = [item for item in manual if item["手"] == "8-2c"]
    assert len(manual) == 22 and len(comparisons) == 11
    proofs = {item["番号"]: item["手拾いの証明"] for item in originals}
    assert {item["頼った値"][0]: item["手拾いの証明"] for item in comparisons} == proofs
    assert result["gate"]["門"] != gates.STOP


def test_manual_comparisons_at_one_location_do_not_borrow_another_readings_proof():
    proof = {"場所": "図の位置", "手": "6-9", "試した道": ["図の照合"], "問いと答え": "問い1の回答"}
    good = row("proven", "6-9", "寸法", {}, "手拾い", 手拾いの証明=proof)
    incomplete = row("missing", "6-9", "寸法", {}, "手拾い", 手拾いの証明={**proof, "場所": None})
    result = run(shapes={"records": [good, incomplete]})
    comparisons = {tuple(item["頼った値"]): item for item in result["records"] if item["手"] == "8-2c"}
    assert comparisons["proven",]["手拾いの証明"] == proof
    uncertain = comparisons["missing",]
    assert uncertain["状態"] == "不明"
    assert uncertain["手拾いの証明"] == incomplete["手拾いの証明"]
    inquiry = next(q for q in result["questions"] if q["番号"] == uncertain["問いの番号"])
    assert inquiry["状態"] == "開いている"
    assert result["gate"]["門"] == gates.STOP


def test_comparison_preserves_a_pending_original_question_without_counting_a_second_manual_value():
    original_question = "Q-manual-measurement"
    proof = {"場所": {"図番": "p1"}, "手": "6-9", "試した道": ["通常", "代替", "最後"],
             "問いと答え": {"番号": original_question, "答え": None}}
    source = row("manual", "6-9", "階段の形", {}, "手拾い", 手拾いの証明=proof, 問いの番号=original_question)
    pending = {"番号": original_question, "段": "S6", "手": "6-9", "状態": "開いている", "入力の型": "I7"}
    result = run(shapes={"records": [source], "questions": [pending]})
    compared, = result["手ごとの記録"]["8-2c"]
    assert compared["状態"] == "仮"
    assert compared["問いの番号"] == original_question
    assert compared["手拾いの証明"] == proof
    assert compared["頼った値"] == ["manual"]
    assert result["手拾いの記録"] == [source] and result["測定"]["見つからない根拠の番号"] == 0
