from src.services.harness_v2 import gates
from src.services.harness_v2 import s3_stage as stage
from tests.test_harness_v2_s3 import page


def source(text, **values):
    return {"番号": "note", "頁": "p2", "原文": text, "範囲_紙pt": [0, 0, 90, 12], **values}


def test_default_rules_quote_original_and_keep_ai_as_a_candidate():
    trace = []

    def judge(request):
        trace.append(request)
        raw = "指示なき部分の床はS1による"
        return {
            "既定": [
                {
                    "部材": "スラブ",
                    "範囲": "",
                    "符号": "S1",
                    "断面": None,
                    "原文": raw if len(trace) == 2 else "図面にない文",
                }
            ]
        }

    sections = [
        stage.lists._record(
            "s1",
            "S1",
            {"符号": "S1", "階": None, "断面": {"厚さ": 150}, "部材の種類": "スラブ"},
            "確定",
            "リスト",
            "寸法",
            "p1",
        )
    ]
    proposals = stage.read_defaults([source("指示なき部分の床はS1による")], sections, judge=judge)
    assert [r["型"] for r in trace] == ["Q6", "Q6"]
    assert proposals["台帳"][0]["状態"] == "仮"
    assert proposals["台帳"][0]["値"]["符号"] == "S1"
    assert proposals["台帳"][0]["頼った値"] == ["note", "s1"]
    assert proposals["questions"][0]["入力の型"] == "I3"


def test_written_slab_default_and_list_conflict_create_only_one_thickness():
    sections = [
        stage.lists._record(
            "s1",
            "S1",
            {"符号": "S1", "階": None, "断面": {"厚さ": 150}, "部材の種類": "スラブ"},
            "確定",
            "リスト",
            "寸法",
            "p1",
        )
    ]
    defaults = stage.read_defaults([source("特記なきスラブは厚さ180とする。")], sections)
    subjects = [
        {"番号": "explicit", "種類": "スラブ", "符号": "S1", "床の階": "1階"},
        {"番号": "unlabelled", "種類": "スラブ", "床の階": "1階"},
    ]
    out = stage.thicknesses(subjects, sections, defaults["台帳"])
    assert out["採用"]["explicit"]["値"]["厚さ_mm"] == 150
    assert out["採用"]["unlabelled"]["値"]["厚さ_mm"] == 180
    assert out["questions"][0]["入力の型"] == "I1"


def test_wall_measured_width_is_provisional_and_neighbour_requires_same_direction_and_floor():
    targets = [
        {"番号": "w1", "種類": "壁", "床の階": "2階", "角度": 0, "線の間隔_mm": 180},
        {"番号": "w2", "種類": "壁", "床の階": "2階", "角度": 90, "隣の部材": ["w1", "guide"]},
        {"番号": "guide", "種類": "壁", "床の階": "2階", "角度": 90, "線の間隔_mm": 200},
        {"番号": "w3", "種類": "壁", "床の階": "3階", "角度": 0, "隣の部材": ["w1"]},
    ]
    out = stage.thicknesses(targets, [], [])
    assert out["採用"]["w1"]["状態"] == "仮"
    asked = {q["対象"]: q for q in out["questions"]}
    assert asked["w2"]["候補"] == [200]
    assert asked["w3"]["候補"] == []


def test_stage_checks_symbols_by_drawn_floor_and_supporting_column_floor():
    sha = "f" * 64
    raw = page([["階", "C1"], ["1F", "400×400"], ["2F", "450×450"]])
    raw_plan = page([["C1", "G1"]], ruled=False, page_number=2)
    plan = {"number": "plan", "bbox_pt": [0, 0, 500, 250]}
    truth = {"source_sha256": sha, "pages": [{"page": 1}, {"page": 2, "figures": [plan]}]}
    roles = [
        {"page": 1, "役目": "柱・梁・基礎リスト", "役目の状態": "確定", "図名": "柱リスト"},
        {
            "page": 2,
            "役目": "床伏図・梁伏図",
            "役目の状態": "確定",
            "図": [
                {
                    "number": "s1-plan",
                    "s0": "plan",
                    "役目": "床伏図・梁伏図",
                    "役目の状態": "確定",
                    "読む": True,
                    "階": ["2階"],
                    "階の状態": "確定",
                    "支える柱": ["1階の柱"],
                }
            ],
        },
    ]
    result = stage.run_stage(truth, {"pages": roles}, {}, {1: raw, 2: raw_plan})
    assert result["gate"]["伏図の符号が全部リストか既定の部材にある"] == [1, 2]
    assert result["gate"]["門"] == gates.PROVISIONAL
    column = next(row for row in result["照合"] if row["値"]["符号"] == "C1")
    assert column["値"]["柱の階"] == "1階"
    assert column["値"]["断面"] == {"幅_mm": 400, "せい_mm": 400}


def test_gate_does_not_treat_an_empty_denominator_as_complete_or_a_missing_value_as_a_mismatch():
    result = stage.exit_gate([], [], [], {})
    assert result["決まった割合"] == 0
    assert result["門"] == gates.PROVISIONAL
    bad = stage.exit_gate([], [], [{"状態": "手拾い"}], {})
    assert bad["門"] == gates.STOP
    assert bad["管理の問い"]["入力の型"] == "I6"


def test_review_asks_for_confirmation_if_unable_to_verify_the_point():
    def reviewer(request):
        assert request["表"] and request["門の数"] and "検算" in request
        return {
            "ありえない": [{"行": "r", "数字": "500", "合わない相手": "寸法", "理由": "幅が違う"}]
        }

    result = stage.review_stage(
        reviewer, [{"番号": "r", "値": {"幅_mm": 500}}], {"測定": [1, 2]}, []
    )
    assert result["questions"][0]["入力の型"] == "I6"
    assert not result["上流がずれる原因"]


def test_review_cannot_answer_and_links_the_failure_to_i6():
    result = stage.review_stage(lambda _: {"失敗": "審査の資料が足りない"}, [], {}, [])
    [question] = result["questions"]
    assert question["入力の型"] == "I6" and question["状態"] == "開いている"
    assert result["records"][0]["問いの番号"] == question["番号"]
    assert result["状態"] == "不明"
    assert not result["上流がずれる原因"]


def test_reader_uses_one_retry_for_shape_and_applies_only_verified_cell_value():
    raw = page([["符号", "B×D"], ["G1", ""]])
    truth = {"source_sha256": "t" * 64, "pages": [{"page": 1}]}
    rows = [{"page": 1, "役目": "柱・梁・基礎リスト", "役目の状態": "確定", "図名": "梁リスト"}]
    sequence = iter([{}, {"幅": 300, "せい": 500, "見えた文字": "300×500", "根拠": "升目"}])
    result = stage.run_stage(
        truth,
        {"pages": rows},
        {},
        {1: raw},
        reader=lambda request: next(sequence),
        plan_observations=[
            {"番号": "plan1", "符号": "G1", "種類": "梁", "幅_mm": 300, "床の階": "2階"}
        ],
    )
    assert result["gate"]["AI に聞いた回数"] == 2
    assert result["断面"][0]["値"]["断面"] == {"幅_mm": 300, "せい_mm": 500}
    assert result["断面"][0]["状態"] == "仮"
    verified = next(row for row in result["records"] if row.get("寸法ごとの確かめ"))
    assert verified["寸法ごとの確かめ"] == {"幅": "通った", "せい": "未"}
    assert "plan1" in verified["頼った値"]


def test_section_answer_is_replayed_and_links_only_its_own_symbol():
    raw = page([["符号", "B×D"], ["G1", ""], ["G2", "400×600"]])
    truth = {"source_sha256": "a" * 64, "pages": [{"page": 1}]}
    roles = {
        "pages": [
            {"page": 1, "役目": "柱・梁・基礎リスト", "役目の状態": "確定", "図名": "梁リスト"}
        ]
    }
    seen = [{"番号": "place1", "符号": "G1", "種類": "梁", "床の階": "1階"}]
    before = stage.run_stage(truth, roles, {}, {1: raw}, plan_observations=seen)
    q = next(q for q in before["questions"] if q["対象"] == "place1")
    fixed = stage.run_stage(
        truth, roles, {}, {1: raw}, plan_observations=seen, answers={q["番号"]: {"文字": "300×500"}}
    )
    assert fixed["gate"]["伏図の符号が全部リストか既定の部材にある"] == [1, 1]
    assert fixed["照合"][0]["値"]["断面"] == {"幅_mm": 300, "せい_mm": 500}
    assert fixed["照合"][0]["出どころ"] == "人"
    assert next(r for r in fixed["断面"] if r["値"]["符号"] == "G2")["値"]["断面"]["幅_mm"] == 400


def test_matching_first_read_is_retained_without_counting_it_as_independent():
    raw = page([["符号", "B×D"], ["G1", "300×500"]])
    truth = {"source_sha256": "s" * 64, "pages": [{"page": 1}]}
    roles = {"pages": [{"page": 1, "役目": "柱・梁・基礎リスト", "図名": "梁リスト"}]}
    first = stage.s0.shelf_record(
        "old",
        "文字",
        {"文字": [{"文字": "300×500"}]},
        "S0",
        "",
        "再読",
        "図面の字",
        "document#p1",
        [10, 10, 130, 70],
        [],
    )
    out = stage.run_stage(truth, roles, {}, {1: raw}, shelves=[first])
    read = next(r for r in out["records"] if r["対象"] == "棚と初回の読みの照合")
    assert "old" in read["頼った値"] and read["値"]["一致した文字の数"] == 1
    assert read["値"]["出どころが別か"] is False


def test_note_inside_one_plan_does_not_change_another_plans_thickness():
    scoped = source("特記なきスラブは厚さ180とする。", 図="f1", 適用図="f1")
    rules = stage.read_defaults([scoped], [])["台帳"]
    subjects = [{"番号": n, "種類": "スラブ", "図": n, "床の階": "1階"} for n in ["f1", "f2"]]
    thickness = stage.thicknesses(subjects, [], rules)["採用"]
    assert thickness["f1"]["値"]["厚さ_mm"] == 180
    assert thickness["f2"]["値"]["厚さ_mm"] is None


def test_plan_width_requires_an_unambiguous_pair_of_lines():
    raw = stage.s0.PageRaw(1, (400, 400))
    raw.segments.extend(
        [(25, 40, 100, 40, 0.25, False, "#000"), (25, 50, 100, 50, 0.25, False, "#000")]
    )
    word = {"text": "G1", "bbox": [59, 43, 65, 47]}
    assert stage._measured_width(raw, [0, 0, 150, 100], word, 25) == (250, [0, 1])
    raw.segments.append((25, 55, 100, 55, 0.25, False, "#000"))
    assert stage._measured_width(raw, [0, 0, 150, 100], word, 25) is None


def test_written_detail_end_length_reaches_a_list_with_different_sections():
    raw = page([["符号", "端部", "中央"], ["G1", "300×700", "300×500"]])
    detail = page([["G1 端部長さ=1200 mm"]], ruled=False, page_number=2)
    fig = {"number": "S0-detail-p2-f1", "bbox_pt": [0, 0, 400, 200]}
    truth = {"source_sha256": "d" * 64, "pages": [{"page": 1}, {"page": 2, "figures": [fig]}]}
    roles = {
        "pages": [
            {"page": 1, "役目": "柱・梁・基礎リスト", "図名": "梁リスト"},
            {
                "page": 2,
                "役目": "詳細図",
                "図": [
                    {
                        "number": "detail",
                        "s0": fig["number"],
                        "役目": "詳細図",
                        "役目の状態": "確定",
                        "読む": True,
                    },
                ],
            },
        ]
    }
    result = stage.run_stage(
        truth, roles, {}, {1: raw, 2: detail}, beam_details={"G1": {"内法長さ": 5000}}
    )
    row = result["断面"][0]
    assert row["値"]["端部の長さ_mm"] == 1200 and row["値"]["中央の長さ_mm"] == 2600
    proof = next(r for r in result["records"] if r["対象"] == "詳細図の端部長さ")
    assert proof["番号"] in row["頼った値"]


def test_superseded_note_and_unassigned_plan_figure_are_handled_separately():
    old = source("特記なきスラブは厚さ180とする。", 頁="p1")
    truth = {
        "source_sha256": "j" * 64,
        "pages": [{"page": 1}, {"page": 2, "figures": [{"number": "p2-f1"}]}],
    }
    roles = {
        "pages": [
            {"page": 1, "使う": False, "役目": "特記仕様"},
            {"page": 2, "役目": "床伏図・梁伏図", "役目の状態": "確定"},
        ]
    }
    result = stage.run_stage(truth, roles, {"注記の原文": [old]}, {})
    assert not result["既定の部材"]
    assert ("伏図の役目・階の確かめ待ち", 1) in result["gate"]["後で詰める"]
