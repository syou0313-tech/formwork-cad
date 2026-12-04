"""符号の段の設計上の各手を、原寸と紙面を分けた合成の図で確かめる。"""
from threading import Barrier

from src.services.harness_v2 import gates, s0_intake as s0, s4_geometry as geom, s4_stage as stage


def mark(text, x=25, y=50, direction="h"):
    return {"text": text, "dir": direction, "bbox": [x - 3, y - 1, x + 3, y + 1]}


def line(x, y, u, v):
    return (x, y, u, v, 0.2, False, "black")


def span(name, x0, x1, y0, y1, *, leaders=()):
    return {"番号": name, "向き": (1.0, 0.0), "範囲": (x0, x1), "両側": (y0, y1),
            "幅_mm": y1 - y0, "線の番号": {name}, "引出線": set(leaders),
            "通り芯の区間": {"X": ["X1", "X2"], "Y": ["Y1"]},
            "線の端_mm": (((x0, y0), (x1, y0)), ((x0, y1), (x1, y1)))}


def test_4_0_foundation_precedes_parallel_floors_and_each_floor_obeys_category_gate():
    events = []
    parallel = Barrier(2)

    def read(job, part):
        floor = job["床の階"]
        events.append((floor, part))
        if part == "柱":
            assert events[0] == ("基礎", "基礎")
            parallel.wait(timeout=4)
        return {"状態": "待ち" if floor == "1階" and part == "梁" else "済"}

    done = stage.run_floors([{"床の階": f} for f in ("2階", "基礎", "1階")], read,
                           continuation=lambda *args: {"状態": "済"}, category_review=lambda *args: {"状態": "済"})
    assert [r["区分"] for r in done[1]["区分別"]] == ["柱", "梁"]
    assert [r["区分"] for r in done[2]["区分別"]] == list(stage.CATEGORIES)


def test_4_1_keeps_brackets_original_and_building_angle():
    rows = stage.read_word(mark("Ｂ７（－１００）", direction="v"), {"B7": "梁"})
    assert rows == [{"符号": "B7", "原文の符号": "B7", "種類": "梁", "原文": "Ｂ７（－１００）",
                     "括弧の文字": ["-100"], "bbox_紙pt": [22, 49, 28, 51], "紙面の文字の向き": "v"}]


def test_4_2_leader_wins_then_width_then_bay_and_distance():
    letter = {"番号": "word", "位置_mm": [20, 26], "文字の向き_deg": 0}
    a = span("a", 0, 40, 20, 30, leaders=["word"])
    b = span("b", 0, 40, 24, 28)
    assert stage.match_symbol(letter, [a, b], [4], width_tolerance=1)[0] == [a]
    a["引出線"].clear()
    assert stage.match_symbol(letter, [a, b], [4], width_tolerance=1)[0] == [b]
    b = span("b", 41, 80, 20, 30)
    choice, = stage.match_symbol(letter, [a, b], [10], width_tolerance=1)[0]
    assert choice["つないだ対"] == ["a", "b"] and choice["内法の確認待ち"]


def test_4_3_q7_retries_shape_and_accepts_only_shown_beam_choices():
    a, b = span("a", 0, 40, 20, 30), span("b", 0, 40, 25, 45)
    requests = []

    def judge(request):
        requests.append(request)
        if len(requests) == 1:
            return {"答え": "C"}
        return {"梁である候補": ["A"], "根拠": "引出線", "答え": "A"}

    letter = {"番号": "word", "符号": "G1", "頁番号": 1, "bbox_紙pt": [20, 23, 30, 28]}
    result, attempts = stage.ask_q7(judge, letter, [a, b], [10], 1, lambda p: p)
    assert result == a and len(attempts) == 2
    assert [r["色"] for r in requests[0]["重ねる線"]] == ["赤", "青"]
    result, attempts = stage.ask_q7(lambda _: {"梁である候補": ["C"], "根拠": "この線", "答え": "C"},
                                    letter, [a, b], [10], 1, lambda p: p)
    assert result is None and [r["型"] for r in attempts] == ["Q7", "Q7"]


def test_4_4_splits_at_column_faces_and_keeps_physical_line_identity():
    edges = [line(0, 45, 100, 45), line(0, 55, 100, 55)]
    ready_grids = {"X": {"X1": 0, "X2": 50, "X3": 100}, "Y": {"Y1": 50, "Y2": 100}}
    spans = geom.find_spans(edges, ready_grids, [{"bbox_mm": [48, 42, 52, 58], "番号": "柱"}])
    assert [(s["範囲"], s["幅_mm"]) for s in spans] == [((0, 48), 10), ((52, 100), 10)]
    assert spans[0]["線の番号"] == spans[1]["線の番号"]
    assert spans[0]["通り芯の区間"]["X"] == ["X1", "X2"]
    found = stage.inferred_span(spans[1], [(spans[0], "G1", "s1")], [], [])
    assert (found["符号"], found["出どころ"]) == ("G1", "隣から")


def test_4_4_width_competition_and_note_fallback_stay_visible():
    beam = span("unlabelled", 0, 40, 20, 30)
    note = {"符号": None, "幅_mm": 10, "番号": "note"}
    assert stage.inferred_span(beam, [], [], [note])["出どころ"] == "注記から"
    choices = [{"符号": code, "幅_mm": 10, "向き": (1, 0), "番号": code} for code in ("G1", "G2")]
    found = stage.inferred_span(beam, [], choices, [note])
    assert found["符号"] is None and found["候補"] == ["G1", "G2"]


def test_4_5_record_and_4_gate_require_one_interval_and_complete_hand_pick_proof():
    observation = stage.record("w", "符号", {"符号": "G1", "通り芯の区間": {}},
                               "仮", "文字", "区間待ち", "p1", box=[0, 1, 3, 4])
    assert set(s0.RECORD_KEYS) <= observation.keys()
    assert observation["根拠の位置"]["bbox_mm"] is None
    ok = {**observation, "状態": "確定",
          "値": {"符号": "G1", "通り芯の区間": {"X": ["X1", "X2"], "Y": ["Y1"]}}}
    result, facts = stage.exit_gate([ok, observation], [], [], {})
    assert result[stage.EXIT] == [1, 2] and result["門"] == gates.PROVISIONAL
    result, facts = stage.exit_gate([ok], [], [{"状態": "手拾い"}], {})
    assert result["門"] == gates.STOP and facts


def fixture(*, ready=True):
    raw = s0.PageRaw(page=1, size=(120, 110), words=[mark("G1(-50)")],
                     segments=[line(0, 45, 100, 45), line(0, 55, 100, 55)])
    truth = {"source_sha256": "a" * 64, "pages": [
        {"page": 1, "figures": [{"number": "plan", "bbox_pt": [0, 0, 119, 109]}]}
    ]}
    floor = {"床の階": "1階", "支える柱": "基礎"}
    roles = {"pages": [{"page": 1, "役目": "床伏図・梁伏図", "図番": "S-TEST",
                        "図": [{"number": "p1-role", "s0": "plan", "役目": "床伏図・梁伏図",
                               "役目の状態": "確定", "読む": True, "階": ["1階"], "階の状態": "確定",
                               "支える柱": ["基礎の柱"]}]}]}
    handoff = {"建物の座標": {"軸": {a: {"図の向き": a.lower(), "向き": 1, "ずらし_mm": 0}
                                     for a in "XY"}},
               "階の対応": [floor], "役目": "床伏図・梁伏図", "縮尺_mm_per_紙pt": 1,
               "通り芯_mm": {"X": {"X1": 0, "X2": 100}, "Y": {"Y1": 50, "Y2": 100}}}
    base = {"図の土台": {"図": {"plan": {"状態": "確定" if ready else "不明", "問い": "Q-s2"}},
                        "渡す図": {"plan": handoff} if ready else {}}}
    lists_result = {"断面": [{"番号": "list", "状態": "確定", "値": {
        "符号": "G1", "部材の種類": "梁", "階": None, "断面": {"幅_mm": 10, "せい_mm": 25}}}]}
    return truth, roles, base, lists_result, {1: raw}


def test_full_route_passes_physical_units_and_shelves_outside_reading():
    result = stage.run_stage(*fixture())
    assert result["gate"][stage.EXIT] == [1, 1]
    mark_row, = result["符号"]
    beam, = result["スパン"]
    assert mark_row["値"]["通り芯の区間"] == {"X": ["X1", "X2"], "Y": ["Y1"]}
    assert "list" in mark_row["頼った値"]
    assert beam["値"]["内法の長さ_mm"] == 100
    assert mark_row["根拠の位置"]["頁"] == "S-TEST"
    assert result["棚"][0]["仮置き"]["最初の読み"]["括弧の文字"] == ["-50"]
    assert result["帳票の段別測定"][0]["測定"][stage.EXIT] == [1, 1]


def test_missing_foundation_holds_location_without_losing_the_written_symbol():
    result = stage.run_stage(*fixture(ready=False))
    mark_row, = result["符号"]
    assert result["gate"][stage.EXIT] == [0, 1]
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert mark_row["問いの番号"] == "Q-s2" and mark_row["値"]["位置_mm"] is None
    assert not result["スパン"]


def test_inconsistent_confirmed_foundation_stops_on_gate():
    args = fixture()
    args[2]["図の土台"]["渡す図"]["plan"]["階の対応"] = [{"床の階": "8階", "支える柱": "7階"}]
    result = stage.run_stage(*args)
    assert result["gate"]["門"] == gates.STOP
    assert result["gate"]["管理の問い"]["入力の型"] == "I6"
    assert result["gate"]["上流がずれる原因"][0][1] == 1


def test_review_unverified_claim_creates_typed_question_without_changing_values():
    def reviewer(request):
        assert request["型"] == "Q12" and request["門の数"][stage.EXIT] == [1, 1]
        return {"ありえない": [{"行": "symbol", "数字": "1", "理由": "再確認", "合わない相手": "図面"}]}

    result = stage.run_stage(*fixture(), reviewer=reviewer)
    assert result["gate"][stage.EXIT] == [1, 1]
    assert result["gate"]["AI に聞いた回数"] == 1
    assert result["questions"][0]["入力の型"] == "I6"
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_4_0_continues_after_an_open_review_and_stops_on_confirmed_upstream_error():
    def run(review_gate):
        return stage.run_floors(
            [{"床の階": "1階"}],
            lambda *_: {"状態": "済"},
            continuation=lambda *_: {"状態": "済"},
            category_review=lambda *_: {"状態": "待ち", "questions": [
                {"入力の型": "I6", "状態": "開いている"}
            ], **review_gate},
        )[0]["区分別"]

    provisional = run(gates.outcome({}, {"審査の確認待ち": 1}))
    assert [row["区分"] for row in provisional] == ["柱", "梁", "床", "壁", "階段", "その他"]
    assert provisional[0]["状態"] == "仮"
    assert provisional[0]["区分の審査"]["questions"][0]["状態"] == "開いている"
    blocked = run(gates.outcome({"断面が食い違う": 1}, {}))
    assert [row["区分"] for row in blocked] == ["柱"]
    assert blocked[0]["状態"] == "待ち"


def test_4_gate_records_i6_when_reviewer_cannot_answer():
    result = stage.run_stage(*fixture(), reviewer=lambda _: {"失敗": "審査の資料が足りない"})
    [question] = result["questions"]
    assert question["入力の型"] == "I6" and question["状態"] == "開いている"
    review = next(row for row in result["records"] if row["番号"] == "S4-review")
    assert review["問いの番号"] == question["番号"]
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_4_gate_keeps_an_open_category_review_in_the_saved_questions():
    def review(job, part, result):
        if part == "柱":
            question = gates.review_failure_question("区分の審査", "S4", "4-0", part, "資料不足")
            return {"状態": "待ち", "questions": [question]}
        return {}

    result = stage.run_stage(
        *fixture(), continuation=lambda *_: {"状態": "済"}, category_review=review,
        reviewer=lambda _: {"ありえない": []},
    )
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert ["区分の審査の確認待ち", 1] in [list(row) for row in result["gate"]["後で詰める"]]
    [question] = result["questions"]
    assert question["番号"] == "区分の審査-human" and question["状態"] == "開いている"

def test_4_0_does_not_start_next_category_until_continuation_and_review_have_passed():
    events = []

    def read(job, part):
        events.append(("読取", part))
        return {"状態": "済"}

    def following(job, part, result):
        events.append(("配置・形・高さ", part))
        return {"状態": "仮"}

    def review(job, part, result):
        events.append(("区分の審査", part))
        return gates.outcome({"断面が食い違う": 1}, {}) if part == "梁" else {}

    stage.run_floors([{"床の階": "1階"}], read, continuation=following, category_review=review)
    assert events == [(step, part) for part in ("柱", "梁") for step in ("読取", "配置・形・高さ", "区分の審査")]


def test_q7_image_renders_both_candidate_pairs():
    import io
    from PIL import Image
    from src.services.harness_v2.ai_roles import q7_image

    overlay = [{"色": "赤", "線_紙pt": [[[4, 10], [28, 10]], [[4, 14], [28, 14]]]},
               {"色": "青", "線_紙pt": [[[4, 20], [28, 20]], [[4, 24], [28, 24]]]}]
    source = Image.new("RGB", (32, 32), "white")
    result = Image.open(io.BytesIO(q7_image(source, (32, 32), [2, 4, 30, 28], overlay)))
    assert result.getpixel((10, 6)) == (255, 0, 0)
    assert result.getpixel((10, 16)) == (0, 0, 255)


def test_matching_symbol_in_a_different_floor_does_not_spend_shelf_evidence():
    candidate = stage.record("only-upper", "符号", {"符号": "G1", "棟": "棟甲", "床の階": "2階",
                             "図": "upper"}, "確定", "文字", "確定した上階", "p2")
    saved = s0.shelf_record("remembered", "符号", {"符号": ["G1"], "棟": "棟甲", "床の階": "1階"},
                            "S2 2-5", "4-2", "先読み", "符号の根拠", "p1", [1, 1, 2, 2], [])
    updated, _, questions = stage._compare_shelves([saved], [candidate])
    assert questions and updated[0]["仮置き"]["行き先"].startswith("後回し")


def test_no_unlabelled_beam_is_confirmed_only_by_wall_width():
    args = fixture()
    raw = args[-1][1]
    raw.size = (120, 310)
    args[0]["pages"][0]["figures"][0]["bbox_pt"] = [0, 0, 119, 309]
    args[2]["図の土台"]["渡す図"]["plan"]["通り芯_mm"]["Y"]["Y3"] = 260
    args[3]["断面"].append({"番号": "wall", "状態": "確定",
                           "値": {"符号": "W1", "部材の種類": "壁", "断面": {"厚さ_mm": 10}, "階": None}})
    raw.words.append(mark("W1", y=260))
    raw.segments.extend((line(0, 255, 100, 255), line(0, 265, 100, 265)))
    out = stage.run_stage(*args)
    assert not any(r["値"].get("符号") == "G1" and r["値"]["線の端_mm"][0][0][1] >= 250
                   for r in out["スパン"])
    assert any(r["値"]["符号"] == "W1" and r["状態"] == "確定" for r in out["符号"])


def test_unoriented_list_entries_prevent_width_only_decisions():
    beam = span("part", 0, 40, 20, 30)
    options = [{"符号": "G1", "幅_mm": 10, "向き": (1, 0), "番号": "list1"},
               {"符号": "G2", "幅_mm": 10, "向き": None, "番号": "list2"}]
    result = stage.inferred_span(beam, [], options, [])
    assert result["符号"] is None and result["候補"] == ["G1", "G2"]


def test_shared_rail_overlap_is_not_independent_beam_evidence():
    a = span("a", 0, 50, 0, 10)
    b = span("b", 25, 75, 10, 20)
    c = span("c", 50, 100, 0, 10)
    a["線の番号"], b["線の番号"], c["線の番号"] = {3, 4}, {4, 5}, {3, 4}
    assert stage._share_face(a, b)
    assert not stage._share_face(a, c)


def test_cut_keeps_closed_column_outer_faces_when_rails_cross_it():
    strokes = [line(0, 46, 100, 46), line(0, 54, 100, 54),
               line(46, 40, 54, 40), line(54, 40, 54, 60),
               line(54, 60, 46, 60), line(46, 60, 46, 40)]
    columns = [{"番号": "column", "位置_mm": (50, 50), "断面": {"幅_mm": 8, "せい_mm": 20}}]
    proof, = geom.column_faces(strokes, columns, tolerance=1)
    assert (proof["番号"], proof["bbox_mm"]) == ("column", (46, 40, 54, 60))
    assert [face["原線"] for face in proof["面の根拠"]] == [[2], [3], [4], [5]]


def test_conflicting_unlabelled_default_sections_are_held():
    beam = span("part", 0, 40, 20, 30)
    defaults = [{"符号": None, "幅_mm": 10, "番号": f"note-{n}",
                 "断面": {"幅_mm": 10, "せい_mm": n}} for n in (180, 220)]
    picked = stage.inferred_span(beam, [], [], defaults)
    assert picked["符号"] is None and picked["出どころ"] is None
    assert {r["断面"]["せい_mm"] for r in picked["断面の候補"]} == {180, 220}


def test_wrong_human_answer_shape_stays_open():
    q = stage.question("span", "4-4", {}, "符号を選ぶ", "競合", options=["G1"])
    assert stage._human_symbol(q, {q["番号"]: {"選んだ": ["G1"]}}, {"G1"}) is None
    assert q["状態"] == "開いている" and "受けなかった答え" in q


def test_waiting_foundation_holds_its_dependent_floor_and_allows_other_floors():
    reported = stage.run_floors([{"床の階": floor} for floor in ("基礎", "1階", "2階")],
                               lambda _, part: {"状態": "待ち" if part == "基礎" else "済"},
                               continuation=lambda *args: {"状態": "済"}, category_review=lambda *args: {"状態": "済"})
    assert reported[1]["待ち"] and not reported[1]["区分別"]
    assert reported[2]["区分別"][-1]["区分"] == "その他"


def test_manual_quantity_requires_evidence_and_stays_manual():
    import base64
    import io

    from PIL import Image

    args = fixture()
    raw = args[-1][1]
    raw.words.clear()
    before = stage.run_stage(*args)
    q = next(q for q in before["questions"] if q["手"] == "4-4")
    quantity_question = q["番号"] + "-manual"
    answers = {q["番号"]: {"選んだ": "手拾いにする"},
               quantity_question: {"数量": 2, "単位": "本", "根拠": {"図番": "S-TEST", "計算式": "1 + 1"}}}
    png = io.BytesIO()
    Image.new("RGB", (10, 10)).save(png, format="PNG")
    result = stage.run_stage(*args, answers=answers, crop_image=lambda *_: base64.b64encode(png.getvalue()).decode())
    picked, = result["スパン"]
    assert picked["状態"] == "手拾い" and picked["値"]["数量"] == 2
    assert set(picked["手拾いの証明"]) == set(s0.HAND_PICK_PROOF)
    assert next(q for q in result["questions"] if q["番号"] == quantity_question)["状態"] == "閉じた"


def test_handoff_retains_uncertain_thickness_and_all_stage_measurements():
    args = fixture()
    args[3]["帳票の段別測定"] = [
        {"段": "S2", "門の記録": "S2-gate", "測定": {"門": "仮で進める"}, "根拠": ["grid"]},
        {"段": "S3", "門の記録": "S3-gate", "測定": {"門": "仮で進める"}, "根拠": ["list"]},
    ]
    regions = [{"番号": "unmarked-floor", "種類": "スラブ", "床の階": "1階",
                "図": "plan", "頁": "S-TEST", "bbox_mm": [0, 0, 100, 80]}]
    result = stage.run_stage(*args, shapes=regions)
    assert result["厚さ"]["unmarked-floor"]["状態"] == "不明"
    assert any(q["対象"] == "unmarked-floor" and q["入力の型"] == "I1" for q in result["questions"])
    assert [r["段"] for r in result["帳票の段別測定"]] == ["S2", "S3", "S4"]


def test_audit_keeps_observations_when_floor_is_unresolved():
    args = fixture()
    args[1]["pages"][0]["図"][0].update({"階": [], "階の状態": "不明"})
    result = stage.run_stage(*args)
    row, = result["符号"]
    assert row["状態"] == "仮"
    assert row["値"]["階識別子"] is None and row["値"]["位置_mm"] is None
    assert result["gate"][stage.EXIT] == [0, 1]


def test_audit_short_wide_beam_not_filtered_and_rejected_pairs_are_counted():
    rails = [line(0, 0, 700, 0), line(0, 800, 700, 800), line(0, 3900, 700, 3900)]
    excluded = {}
    got = geom.find_spans(rails, {}, rejected=excluded)
    assert len(got) == 1 and got[0]["幅_mm"] == 800
    assert excluded[1]["件数"] == 1 and excluded[1]["幅_mm"] == 3100


def test_audit_two_unlabelled_spans_sharing_one_line_require_confirmation():
    candidates = [span("a", 0, 100, 20, 30), span("b", 0, 100, 30, 40)]
    candidates[0].update({"線の番号": {0, 1}, "支えの記録": ["left", "right"]})
    candidates[1].update({"線の番号": {1, 2}, "支えの記録": ["left", "right"]})
    job = {"番号": "p", "図": "p", "棟": None, "床の階": "1階", "柱の階": "基礎", "頁": "p1",
           "線": [(i, ()) for i in range(3)], "紙面に戻す": lambda p: p, "頼った値": []}
    rows, questions = stage._pieces(job, candidates, [], [], [], [], {})
    assert len(questions) == 2 and {r["状態"] for r in rows} == {"仮"}
    assert [r["値"]["競合するスパン"] for r in rows] == [["b"], ["a"]]


def test_audit_recomputes_a_confirmed_spans_lengths_from_its_own_lines():
    row = stage.record("broken", "梁のスパン", {
        "線の端_mm": [[(0, 0), (100, 0)], [(0, 10), (100, 10)]],
        "幅_mm": 10, "内法の長さ_mm": 180,
    }, "確定", "線", "線を結んだ", "p1", depends=["raw"])
    gate, facts = stage.exit_gate([], [], [row], {})
    assert gate["門"] == gates.STOP
    assert facts[0]["数字"] == "180" and facts[0]["頼った値"] == ["raw"]


def test_audit_propagates_along_adjacent_spans_without_crossing_conflicting_labels():
    rail = [line(0, 45, 100, 45), line(0, 55, 100, 55)]
    pillars = [{"番号": f"support-{x}", "bbox_mm": [x - 1, 40, x + 1, 60]} for x in (20, 40, 60, 80)]
    spans = geom.find_spans(rail, {}, pillars)
    assert len(spans) == 5
    matched, _ = stage._adjacent_matches({"番号": "p"}, spans, [(spans[0], "G1", "a"), (spans[-1], "G2", "b")])
    assert matched[spans[1]["番号"]]["符号"] == "G1"
    assert matched[spans[3]["番号"]]["符号"] == "G2"
    assert spans[2]["番号"] not in matched
