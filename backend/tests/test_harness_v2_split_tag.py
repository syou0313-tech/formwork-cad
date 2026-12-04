"""斜めの札の文字が取り出しで割れた時、符号の文字に続きをつなぐ（水平・垂直の符号は変えない）。"""
from src.services.harness_v2 import s0_intake, s3_lists, s3_stage, s4_stage


def _word(text, box, direction="h", size=None):
    return {"text": text, "bbox": list(box), "dir": direction, "size": size or (box[3] - box[1])}


def _read(words):
    raw = s0_intake.PageRaw(page=1, size=(100, 100))
    raw.words = words
    fig = {"number": "plan", "bbox_pt": [0, 10, 100, 90], "data": {"grid_marks": []}}
    truth = {"source_sha256": "fixture", "pages": [{"page": 1, "figures": [fig]}]}
    floors = [{"床の階": "2階", "支える柱": "1階"}]
    role = {"読む": True, "役目": "床伏図・梁伏図", "階の対応": floors, "記録番号": "role"}
    placement = {**role, "縮尺_mm_per_紙pt": 10, "通り芯_mm": {"X": {"YA28": 200, "YA29": 400}, "Y": {"XA28": 500, "XA29": 600}},
                 "建物の座標": {"軸": {axis: {"向き": 1, "ずらし_mm": 0, "図の向き": axis.lower()}
                                      for axis in ("X", "Y")}}}
    base = {"図の役目": {"plan": role}, "図の土台": {"渡す図": {"plan": placement}}}
    roles = {"pages": [{"page": 1, "役目": role["役目"]}]}
    observations, _ = s3_stage._plan_records(truth, roles, base, {1: raw}, {})
    jobs, _, _, _ = s4_stage._plans(truth, roles, base, {1: raw}, {})
    return observations, jobs[0]["図別"][0]["字"]


# 実際の図で割れていた斜め（約 36 度）の札と同じ並び: 前の文字の終わりと次の文字の始まりが接している。
SLANT = [("FG1", (56.7, 39.2, 58.7, 41.4)), ("2B", (58.7, 40.7, 60.1, 42.4))]


def test_slanted_tag_split_by_extraction_is_joined_with_angle_and_evidence():
    words = [_word("B1", (10, 30, 12, 32)), *(_word(t, b) for t, b in SLANT), _word("C2", (80, 60, 82, 62))]
    observations, marks = _read(words)
    row = next(r for r in observations if r["原文の位置"] == 1)
    assert (row["符号"], row["原文"]) == ("FG12B", "FG12B")
    assert 30 < row["文字の向き"] < 42
    assert row["割れた文字をつないだ"]["つないだ文字の番号"] == ["word-2", "word-3"]
    assert "-word-2-FG12B-" in row["番号"]
    assert [r["原文の位置"] for r in observations] == [0, 1, 3]  # 続きの切れ端は別の符号にならない・番号はずれない
    mark = next(m for m in marks if m["符号"] == "FG12B")
    assert 30 < mark["文字の向き_deg"] < 42 and mark["番号"].endswith("-word-2-FG12B")
    assert mark["割れた文字をつないだ"]["つないだ文字の番号"] == ["word-2", "word-3"]


def test_horizontal_and_vertical_tags_are_never_joined():
    horizontal = [_word("FG1", (50, 40, 52, 42)), _word("2B", (52, 40, 53.4, 41.7))]
    vertical = [_word("FG1", (50, 40, 51.7, 43), "v"), _word("2B", (50, 43, 51.7, 44.4), "v")]
    for words in (horizontal, vertical):
        observations, marks = _read(words)
        assert [r["符号"] for r in observations] == ["FG1"]
        assert "割れた文字をつないだ" not in observations[0] and "切れ端の疑い" not in observations[0]
        assert [m["符号"] for m in marks] == ["FG1"]


def test_stacked_label_lines_are_not_mistaken_for_a_slanted_tag():
    words = [_word("FG1", (50, 40, 52, 42)), _word("(400x720)", (50, 42.2, 56, 43.9))]
    observations, _ = _read(words)
    assert [r["符号"] for r in observations] == ["FG1"]
    assert "切れ端の疑い" not in observations[0]


def test_unjudgeable_neighbour_is_flagged_not_confirmed():
    small = [("FG1", (56.7, 39.2, 58.7, 41.4)), ("2B", (58.7, 40.9, 59.2, 41.5))]  # 大きさが合わない
    observations, marks = _read([_word(t, b) for t, b in small])
    [row] = observations
    assert row["符号"] == "FG1" and "割れた文字をつないだ" not in row
    assert "大きさ" in row["切れ端の疑い"]
    [mark] = marks
    assert mark["文字の向き_deg"] is None and mark["切れ端の疑い"]


def test_two_symbols_side_by_side_on_a_slant_are_not_merged():
    words = [_word("FG1", (56.7, 39.2, 58.7, 41.4)), _word("FG2", (58.7, 40.7, 60.9, 42.9))]
    observations, _ = _read(words)
    assert all("割れた文字をつないだ" not in r for r in observations)
    assert all(r.get("切れ端の疑い") for r in observations[:1])


def test_split_tag_tails_on_own_words_keeps_word_order():
    words = [_word(t, b) for t, b in SLANT]
    joined, unclear, tails = s3_lists.split_tag_tails(words)
    assert list(joined) == [0] and tails == {1} and not unclear
    assert [w["text"] for w in words] == ["FG1", "2B"]
