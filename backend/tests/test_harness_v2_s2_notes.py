from src.services.harness_v2 import s2_notes as notes


def test_q15_checks_list_and_sends_hidden_pair_to_line_audit():
    calls = []

    def judge(request):
        calls.append(request)
        return {"意味": notes.HIDDEN, "2本線": True, "近くの符号": "B5", "根拠": "破線と横の符号"}

    source = {"番号": "pair", "頁": "p1", "種類": "破線", "2本線": True,
              "文字": ["B5"], "理由": "梁符号がリストに無い", "線": [1, 2]}
    result = notes.read_legend([], [source], set(), judge)
    assert calls[0]["型"] == "Q15"
    assert result["候補"][0]["状態"] == "仮"
    assert result["候補"][0]["リストにある"] is False
    assert result["棚"][0]["仮置き"]["使う段の手"] == "8-2"
    assert result["records"][-1]["AI の答え"]["近くの符号"] == "B5"


def test_legend_uses_confirmed_meaning_row_and_not_the_default():
    result = notes.read_legend(
        [{"番号": "sample", "頁": "p1", "種類": "破線", "文字": ["掘削の線"]}],
        [], set(), meanings=[{"種類": "凡例", "言い回し": "掘削の線", "意味": "掘削境", "状態": "確定"}],
    )
    assert result["台帳"]["破線"]["意味"] == "掘削境"
    assert "一点鎖線" not in result["台帳"]


def test_q13_retries_shape_rereads_literal_and_dimension_conflict():
    calls = []
    source = {"番号": "note", "頁": "p1", "原文": "特記の梁天端は120 mm下げる",
              "照合寸法_mm": [120]}

    def judge(request):
        calls.append(request["型"])
        if len(calls) == 1:
            return {}
        return {"決まり": [{"種類": "高さの既定",
                            "中身": {"対象": "梁", "値": "120" if len(calls) == 3 else "100", "単位": "mm"},
                            "範囲": "特記の梁", "原文": source["原文"], "読み方の候補": []}]}

    result = notes.read_notes([source], [], judge)
    assert calls == ["Q13", "Q13", "Q11"]
    assert result["候補"][0]["状態"] == "仮"
    assert result["候補"][0]["意味"]["中身"]["値"] == "120"
    assert result["questions"][0]["入力の型"] == "I3"
    assert result["records"][0]["AI の答え"]["決まり"][0]["原文"] == source["原文"]


def test_standard_dimensions_are_written_values_and_unread_note_is_retained():
    standard = [{"番号": "std-1", "頁": "p2", "原文": "150", "棚": "shelf",
                 "寸法の文字_mm": 150, "適用の根拠": "ハンチの幅"}, {"番号": "std-2", "頁": "p2", "原文": "定着長さ", "棚": "shelf"}]
    result = notes.read_notes([{"番号": "note", "頁": "p1", "原文": "特殊な納まり"}], standard)
    assert result["S3"][0]["設計寸法_mm"] == 150
    assert result["標準図"][1]["行き先"] == "関係しない"
    assert result["questions"][0]["入力の型"] == "I3"
    assert result["標準図"][0]["行き先"] == "S3"


def test_standard_sources_match_shelf_without_using_line_length():
    drawing = {"number": "f", "棚": "source", "数量に使う": False,
               "data": {"texts": [{"text": "150", "bbox_mm": [0, 0, 4, 2], "dir": "h"}]}}
    shelf = {"番号": "source", "仮置き": {"使う段の手": "2-11c", "最初の読み": {"数": ["150"]}}}
    result = notes.collect_notes([{"page": 1, "figures": [drawing]}], {}, [shelf])
    assert result["standards"][0]["寸法の文字_mm"] is None
    assert result["standards"][0]["最初の読み"] == "150"
    assert result["standards"][0]["出どころが別か"] is False


def test_legend_normalises_sentence_around_the_sample_label():
    read = notes.read_legend(
        [{"番号": "sample", "頁": "p4", "種類": "塗りつぶし", "文字": ["印は、", "RC壁を示す。"]}],
        [], set(),
    )
    assert read["台帳"]["塗りつぶし"]["意味"] == "鉄筋コンクリート壁"


def test_note_words_are_reassembled_without_mixing_adjacent_columns():
    drawing = {"number": "f", "kind": "注記", "data": {"texts": [
        {"text": "特記なき", "bbox_mm": [1, 1, 5, 3], "dir": "h"},
        {"text": "梁天端は", "bbox_mm": [6, 1, 11, 3], "dir": "h"},
        {"text": "床の天端とする。", "bbox_mm": [1, 4, 12, 6], "dir": "h"},
        {"text": "別の注記とする。", "bbox_mm": [40, 1, 52, 3], "dir": "h"},
    ]}}
    result = notes.collect_notes([{"page": 1, "figures": [drawing]}], {}, [])
    assert {r["原文"] for r in result["annotations"]} == {
        "特記なき 梁天端は 床の天端とする。", "別の注記とする。"
    }
    assert "特記なき" not in {r["原文"] for r in result["annotations"]}


def test_note_cannot_supply_an_unwritten_numeric_value():
    source = {"原文": "床天端は 120 mm 下げる"}
    answer = {"決まり": [{"種類": "高さの既定", "原文": source["原文"],
                       "中身": {"対象": "床", "値": "12", "単位": "mm"}}]}
    assert notes._note_check(source, answer) == "値または単位が寸法と合わない"
    answer["決まり"][0]["中身"]["値"] = "120"
    assert notes._note_check(source, answer) is None



def test_diagonal_hidden_parallel_lines_are_passed_to_the_line_audit():
    figure = {"number": "f", "data": {"lines": [[1, 1, 20, 20, .13, True, "#000"],
                                               [1, 3, 20, 22, .13, True, "#000"]]}}
    _, observations = notes.collect_lines([{"figure": figure, "page": "p1"}])
    read = notes.read_legend([], observations, set())
    assert len(read["棚"]) == 1 and read["棚"][0]["仮置き"]["使う段の手"] == "8-2"


def test_a_pair_of_fragmented_dashes_is_observed_once_with_all_original_strokes():
    from src.services.harness_v2 import s0_intake as s0

    raw = s0.PageRaw(page=1, size=(100, 100))
    for y in (20, 24):
        raw.segments.extend((x, y, x + 2, y, 0.2, False, "#000") for x in range(10, 34, 3))
    figure = {"number": "test-p1-f1", "state": "確定", "mm_per_pt": 20, "data": s0.to_actual(raw, None, 20)}
    _, observations = notes.collect_lines([{"figure": figure, "page": "p1"}])

    (pair,) = observations
    assert pair["2本線"] and pair["種類"] == "破線"
    assert sorted(pair["線"]) == list(range(16))
    assert pair["線の端点_紙pt"] == [[(10, 20), (33, 20)], [(10, 24), (33, 24)]]


def test_audit_01_single_leader_face_is_verified_and_persists_with_the_answer():
    from src.services.harness_v2.s2_foundation import _apply_meaning_answers

    face = {"面の番号": "plan-face-1", "図": "plan", "部材の符号": "G1",
            "面の線_紙pt": [[10, 20], [20, 20]], "引出線_紙pt": [[[15, 10], [15, 20]]]}
    source = {"番号": "note", "頁": "p1", "原文": "G1の天端を120 mm下げる",
              "図": "note-box", "所属する図": "plan", "照合寸法_mm": [120],
              "適用の候補": [face]}

    def answer(code):
        return {"決まり": [{"種類": "高さの既定", "中身": {"対象": code, "値": "120", "単位": "mm"},
                         "範囲": code, "原文": source["原文"], "読み方の候補": []}]}

    mismatch = notes.read_notes([source], [], lambda _: answer("G2"))
    assert not mismatch["候補"]

    output = notes.read_notes([source], [], lambda _: answer("G1"))
    question, = output["questions"]
    assert question["図"] == ["plan"]
    assert question["適用の候補"] == [face]
    _apply_meaning_answers(output, {question["番号"]: {"選んだ": notes.ACCEPT_MEANING}})
    record, = output["records"]
    assert record["値"]["採用した面の番号"] == "plan-face-1"
    assert output["確定した辞書"][0]["採用した面の番号"] == "plan-face-1"


def test_audit_unlabeled_note_needs_a_face_specific_scope():
    face = {"面の番号": "face", "図": "plan", "部材の符号": "G1",
            "面の線_紙pt": [[10, 20], [20, 20]]}
    source = {"番号": "note-generic", "頁": "p1", "原文": "天端を120 mm下げる", "図": "plan",
              "照合寸法_mm": [120], "適用の候補": [face]}
    answer = {"決まり": [{"種類": "高さの既定", "中身": {"対象": "天端", "値": "120", "単位": "mm"},
                           "範囲": "この頁", "原文": source["原文"], "読み方の候補": []}]}
    assert notes._note_check(source, answer) == "注記の対象が引出線の指す面と合わない"


def test_audit_face_rule_is_used_only_at_the_original_edge():
    from shapely.geometry import LineString
    from src.services.harness_v2.s6_stage import _confirmed_ground_note

    face = {"面の番号": "f1", "図": "plan", "部材の符号": "G1", "面の線_紙pt": [[0, 0], [20, 0]]}
    note = {"状態": "確定", "種類": "注記", "言い回し": "G1は地山打ち", "採用した面": face,
            "適用図": ["plan"], "根拠の記録": "note-1"}
    job = {"図": "plan"}
    transfer = lambda p: (p[0] * 10, p[1] * 10)
    assert _confirmed_ground_note([note], job, {"符号": "G1"}, LineString([(50, 0), (150, 0)]), transfer)["記録"] == "note-1"
    assert _confirmed_ground_note([note], job, {"符号": "G1"}, LineString([(50, 10), (150, 10)]), transfer) is None
    assert _confirmed_ground_note([note], job, {"符号": "G2"}, LineString([(50, 0), (150, 0)]), transfer) is None


def test_standard_text_of_a_block_attached_to_a_figure_depends_on_the_page_split_record():
    """S0 は図の分け方を頁ごとに 1 件（<頁>-split）で保存する。役目の記録が無い図に付いた塊の文字も、
    S0 が保存した記録まで根拠をたどれる（図ごとの <図>-split は保存されない）。"""
    figure = {"number": "S0-test-p22-f13", "数量に使う": False, "data": {"texts": []}}
    block = {"number": "S0-test-p22-b15", "attached_to": "S0-test-p22-f13",
             "data": {"texts": [{"text": "150", "bbox_mm": [0, 0, 4, 2], "dir": "h"}]}}
    result = notes.collect_notes([{"page": 22, "figures": [figure], "blocks": [block]}], {}, [])
    depends = [row["頼った値"] for row in result["standards"] if row["図"] == "S0-test-p22-b15"]
    assert depends == [["S0-test-p22-split"]]
