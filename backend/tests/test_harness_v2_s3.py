"""試験用の座標だけで、リストを読む 5 手を確かめる。"""

import copy
import json

import pytest

from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2 import s3_lists as s3


def page(rows, ruled=True, page_number=1):
    raw = s0.PageRaw(page=page_number, size=(500, 300))
    xs = [10 + 60 * i for i in range(len(rows[0]) + 1)]
    ys = [10 + 30 * i for i in range(len(rows) + 1)]
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            if value:
                x, y = xs[c] + 12, ys[r] + 10
                raw.words.append({"text": value, "bbox": [x, y, x + 12, y + 7]})
    if ruled:
        raw.segments.extend((x, ys[0], x, ys[-1], 0.1, False, "black") for x in xs)
        raw.segments.extend((xs[0], y, xs[-1], y, 0.1, False, "black") for y in ys)
    return raw


def run(rows, kind="梁リスト", **kwargs):
    truth = {"source_sha256": "fixture", "pages": [{"page": 1, "size_pt": [500, 300]}]}
    roles = [
        {"page": 1, "図番": "S-TEST", "図名": kind, "役目": "柱・梁・基礎リスト", "使う": True}
    ]
    return s3.run_lists(truth, roles, {1: page(rows)}, **kwargs)


# 3-1
def test_ruled_grid_keeps_empty_cells_and_two_tables_separate():
    raw = page([["符号", "幅×せい"], ["G1", ""], ["G2", "300×600"]])
    raw.words += [
        {
            "text": w["text"],
            "bbox": [v + (200 if i % 2 == 0 else 0) for i, v in enumerate(w["bbox"])],
        }
        for w in raw.words
    ]
    raw.segments += [(x + 200, y, u + 200, v, *rest) for x, y, u, v, *rest in raw.segments]
    tables = s3.find_tables(raw)
    assert [(t.method, t.rows, t.columns, len(t.cells)) for t in tables] == [("線", 3, 2, 6)] * 2
    assert [t.cells[3].text for t in tables] == ["", ""]
    assert tables[0].cells[3].bbox_pt == (70, 40, 130, 70)


def test_incomplete_outer_rule_uses_aligned_text_and_unaligned_page_asks():
    raw = page([["符号", "幅×せい"], ["G1", "300×600"], ["G2", "400×700"]])
    raw.segments.pop()
    assert [(t.method, t.rows, t.columns) for t in s3.find_tables(raw)] == [("文字", 3, 2)]
    result = run([["注記", "備考"], ["説明", ""]])
    question = result["questions"][0]
    assert question["入力の型"] == "I2" and question["止める範囲"] == "この頁"
    assert result["pages"][0]["tables"] == 0


def test_merged_header_does_not_copy_text_into_physical_cell_count():
    raw = page([["符号", "G1", ""], ["断面", "端部", "中央"], ["B×D", "300×700", "300×500"]])
    raw.segments[2] = (130, 40, 130, 100, 0.1, False, "black")
    (table,) = s3.find_tables(raw)
    assert len(table.cells) == table.rows * table.columns
    assert table.at(0, 1).bbox_pt == (70, 10, 190, 40)
    assert table.at(0, 1) is table.at(0, 2)
    assert sum(c.text == "G1" for c in table.cells) == 1


# 3-2
@pytest.mark.parametrize(
    ("title", "rows", "expected"),
    [
        (
            "梁リスト",
            [["部材符号", "梁幅", "梁せい"], ["G1", "300", "500"]],
            {"幅": 300, "せい": 500},
        ),
        ("柱リスト", [["符号", "2F"], ["C1", "450×450"]], {"幅": 450, "せい": 450}),
        ("スラブリスト", [["符号", "厚さ"], ["S1", "160"]], {"厚さ": 160}),
        ("壁リスト", [["符号", "W1"], ["壁厚", "200"]], {"厚さ": 200}),
    ],
)
def test_named_dimensions_in_both_table_orientations(title, rows, expected):
    result = run(rows, title)
    (item,) = result["sections"]
    assert item["値"]["断面"] == expected and item["状態"] == "確定"
    assert item["根拠の位置"]["頁"] == "S-TEST"
    assert item["根拠の位置"]["bbox_mm"] is None
    assert item["根拠の位置"]["bbox_紙pt"]
    assert item["頼った値"] and not result["questions"]


def test_unmapped_header_and_conflicting_duplicate_ask_instead_of_guessing():
    result = run([["符号", "その他"], ["G1", "300×500"]])
    assert result["sections"][0]["状態"] == "不明"
    assert "I3" in [q.get("入力の型") for q in result["questions"]]
    duplicate = run([["符号", "B×D"], ["G1", "300×500"], ["G1", "300×700"]])
    assert duplicate["pages"][0]["sections"] == [0, 1]
    assert duplicate["sections"][0]["状態"] == "不明"


# 3-3
def test_beam_equal_cross_sections_ignore_rebar_and_haunch():
    result = run(
        [["符号", "端部", "中央", "配筋", "ハンチ"], ["G1", "300×500", "300×500", "4-D25", "150"]]
    )
    assert result["sections"][0]["値"]["断面"] == {"幅": 300, "せい": 500}
    assert result["sections"][0]["値"]["区分"] == "共通"
    assert any((r.get("仮置き") or {}).get("行き先") == "未定" for r in result["records"])


def test_beam_lengths_explicit_default_and_missing_clear_span():
    end, middle = {"幅": 300, "せい": 700}, {"幅": 300, "せい": 500}
    assert s3.beam_parts(end, middle, clear_span_mm=4000, end_mm=500)["中央の長さ"] == 3000
    assert (
        s3.beam_parts(end, middle, clear_span_mm=4000, detail_end_mm=600)["長さの出どころ"]
        == "詳細図"
    )
    fallback = s3.beam_parts(end, middle, clear_span_mm=4000)
    assert fallback["端部の長さ"] == 1000 and fallback["状態"] == "仮" and fallback["確認が要る"]
    missing = s3.beam_parts(end, middle)
    assert missing["端部の長さ"] is None and missing["状態"] == "仮"
    assert s3.beam_parts(end, middle, clear_span_mm=4000, end_mm=2001)["確かめ"] == "通らない"
    assert s3.beam_parts(end, middle, clear_span_mm=4000, end_mm=500, detail_end_mm=600)[
        "確認が要る"
    ]
    result = run(
        [
            ["符号", "端部", "中央", "端部長さ", "内法長さ"],
            ["G1", "300×700", "300×500", "500", "4000"],
        ]
    )
    assert result["sections"][0]["値"]["中央の長さ"] == 3000


# 3-4
def test_column_floor_rows_suffix_and_missing_floor():
    result = run(
        [["階", "C1", "C2-2F"], ["2F", "500×500", "600×600"], ["", "450×450", ""]], "柱リスト"
    )
    keys = {(r["値"]["符号"], r["値"]["階"]): r["状態"] for r in result["sections"]}
    assert keys == {("C1", "2階"): "確定", ("C2", "2階"): "確定", ("C1", None): "不明"}
    assert any(q.get("入力の型") == "I3" and q["手"] == "3-4" for q in result["questions"])


def test_column_floor_contradiction_and_known_missing_floor_are_preserved():
    result = run([["符号", "2F", "3F"], ["C1-3F", "500×500", ""]], "柱リスト")
    keys = {r["値"]["階"]: r["状態"] for r in result["sections"]}
    assert keys == {"2階": "不明", "3階": "不明"}
    assert any(q["手"] == "3-4" and q.get("入力の型") == "I3" for q in result["questions"])


# 3-5
def test_q5_per_cell_has_contract_and_checks_answers_without_running_a_reader():
    result = run([["符号", "B×D"], ["G1", ""], ["G2", "文字が不明"]])
    first, second = [q for q in result["questions"] if q.get("型") == "Q5"]
    assert first["番号"] != second["番号"]
    assert set(first["答えの型"]) == {"幅", "せい", "見えた文字", "根拠"}
    assert first["見せる図"]["bbox_pt"] == [70, 40, 130, 70]
    assert "G1" in first["問い"] and "B×D" in first["問い"]
    answer = {"幅": 300, "せい": 500, "見えた文字": "300×500", "根拠": "升目の文字"}
    with pytest.raises(ValueError):
        s3.accept_q5(first, {**answer, "幅": True})
    ok = s3.accept_q5(first, answer, plan_mm={"幅": 320, "せい": 500})
    assert ok["record"]["状態"] == "確定" and ok["question"]["状態"] == "閉じた"
    assert ok["record"]["AI の答え"] == answer and first["状態"] == "開いている"
    assert s3.accept_q5(first, answer)["record"]["状態"] == "仮"
    mismatch = s3.accept_q5(first, answer, plan_mm={"幅": 321})
    assert mismatch["record"]["値"]["幅"] == 300 and mismatch["review"]["入力の型"] == "I6"
    unknown = {**answer, "幅": None, "せい": None}
    assert s3.accept_q5(first, unknown, plan_mm={"幅": 320})["record"]["値"] == {
        "幅": 320,
        "せい": None,
    }
    assert s3.accept_q5(first, unknown)["record"]["状態"] == "不明"
    assert ok["recheck"] == {"符号": "G1", "続き": ["3-4", "3-6"]}


def test_read_only_upstream_and_skips_old_versions_without_losing_selected_page():
    raw = page([["符号", "B×D"], ["G1", "300×500"]])
    truth = {"source_sha256": "fixture", "pages": [{"page": 1}, {"page": 2}, {"page": 3}]}
    roles = [
        {"page": n, "図番": f"S-{n}", "役目": "柱・梁・基礎リスト", "使う": n != 2}
        for n in (1, 2, 3)
    ]
    before = copy.deepcopy((truth, roles, raw))
    result = s3.run_lists(truth, roles, {1: raw})
    assert [(p["drawing"], p["tables"]) for p in result["pages"]] == [("S-1", 1), ("S-3", 0)]
    assert (truth, roles, raw) == before
    json.dumps(result, ensure_ascii=False)


def test_column_suffix_can_recover_a_dimension_under_an_unreadable_floor():
    result = run([["符号", "不明"], ["C1-2F", "500×500"]], "柱リスト")
    (entry,) = result["sections"]
    assert entry["値"]["階"] == "2階" and entry["状態"] == "確定"


def test_merged_cell_requests_one_q5_for_all_affected_symbols():
    result = run([["符号", "B×D"], ["G1, G2", ""]])
    (q,) = result["questions"]
    assert q["型"] == "Q5" and q["符号"] == ["G1", "G2"]
    assert {r["問いの番号"] for r in result["sections"]} == {q["番号"]}
    answer = {"幅": 300, "せい": 500, "見えた文字": "300×500", "根拠": "寸法欄"}
    accepted = s3.accept_q5(q, answer)
    assert accepted["recheck"]["符号"] == ["G1", "G2"]


def test_separate_end_sections_with_unknown_clear_span_stay_provisional():
    result = run([["符号", "端部", "中央", "端部長さ"], ["G1", "300×700", "300×500", "500"]])
    (section,) = result["sections"]
    assert section["状態"] == "仮"
    assert section["値"]["端部の長さ"] == 500 and section["値"]["中央の長さ"] is None
    assert section["確かめ"] == "未"


def test_nonlist_page_keeps_a_local_list_provisional_until_its_role_is_confirmed():
    raw = page([["符号", "幅×せい"], ["G1", "300×500"]])
    truth = {"source_sha256": "fixture", "pages": [{"page": 1}]}
    roles = [
        {
            "page": 1,
            "図番": "S-TEST",
            "役目": "詳細図",
            "使う": True,
            "図": [
                {
                    "役目": "柱・梁・基礎リスト",
                    "読む": False,
                    "答え待ち": "Q1",
                    "bbox_pt": [0, 0, 400, 200],
                }
            ],
        }
    ]
    held = s3.run_lists(truth, roles, {1: raw})
    assert held["pages"][0]["tables"] == 1
    assert [section["状態"] for section in held["sections"]] == ["仮"]
    assert held["sections"][0]["問いの番号"] == "Q1"
    roles[0]["図"][0].update({"読む": True, "答え待ち": None})
    confirmed = s3.run_lists(truth, roles, {1: raw})
    assert confirmed["pages"][0]["tables"] == 1
    assert [section["状態"] for section in confirmed["sections"]] == ["確定"]


def test_missing_explicit_end_cell_cannot_inherit_a_common_dimension():
    result = run([["符号", "B×D", "端部", "中央"], ["G1", "300×500", "", "300×500"]])
    assert result["sections"][0]["状態"] == "不明"
    assert result["pages"][0]["unread_cells"] == 1


def test_common_dimensions_in_two_fields_must_agree():
    result = run([["符号", "B×D", "共通"], ["G1", "300×500", "400×600"]])
    assert result["sections"][0]["状態"] == "不明"
    assert result["questions"][0]["手"] == "3-2"


def test_explicit_floor_cell_applies_to_other_cells_in_the_symbol_row():
    result = run(
        [["符号", "階", "B×D"], ["C1", "2F", "500×600"], ["C1", "3F", "400×500"]], "柱リスト"
    )
    assert [(r["値"]["階"], r["状態"]) for r in result["sections"]] == [
        ("2階", "確定"),
        ("3階", "確定"),
    ]
    assert not result["questions"]


def test_unread_symbol_next_to_a_dimension_is_counted_and_asked():
    result = run([["符号", "B×D"], ["G1", "300×500"], ["G2?", "400×600"]])
    assert result["pages"][0]["unread_cells"] == 1
    assert result["questions"][0]["手"] == "3-2"
    assert result["questions"][0]["見せる図"]["bbox_pt"] == [10, 70, 70, 100]


def test_foundation_beams_use_section_changes():
    result = run(
        [
            ["符号", "B×D", "端部", "中央", "端部長さ", "内法長さ"],
            ["FG1", "300×500", "300×700", "300×500", "500", "4000"],
        ],
        "基礎梁リスト",
    )
    assert result["sections"][0]["値"]["中央の長さ"] == 3000


def test_unresolved_table_is_kept_when_another_table_on_the_page_succeeds():
    raw = page([["符号", "B×D"], ["G1", "300×500"]])
    extra = page([["符号", ""], ["", ""]])
    extra.segments.pop()
    raw.segments += [(x + 200, y, u + 200, v, *args) for x, y, u, v, *args in extra.segments]
    raw.words += [
        {
            "text": w["text"],
            "bbox": [v + (200 if i % 2 == 0 else 0) for i, v in enumerate(w["bbox"])],
        }
        for w in extra.words
    ]
    truth = {"source_sha256": "fixture", "pages": [{"page": 1}]}
    roles = [
        {
            "page": 1,
            "図番": "S-TEST",
            "図名": "梁リスト",
            "役目": "柱・梁・基礎リスト",
            "使う": True,
        }
    ]
    result = s3.run_lists(truth, roles, {1: raw})
    assert result["pages"][0]["tables"] == 1 and result["pages"][0]["unresolved_tables"] == 1
    assert result["questions"][0]["手"] == "3-1"
    grid = next(r for r in result["records"] if r["対象"] == "表の升目" and r["状態"] == "確定")
    assert grid["頼った値"] == ["S0-fixture-p1-raw", "S1-fixture-p1-role"]


def test_q5_with_shared_cell_does_not_confirm_all_symbols_from_one_plan_measurement():
    result = run([["符号", "B×D"], ["G1, G2", ""]])
    (q,) = result["questions"]
    answer = {"幅": 300, "せい": 500, "見えた文字": "300×500", "根拠": "寸法欄"}
    assert s3.accept_q5(q, answer, plan_mm={"幅": 300})["record"]["状態"] == "仮"


def test_multilevel_headings_read_section_dimensions_and_preserve_rebar():
    result = run(
        [
            ["符号", "端部", "端部", "中央"],
            ["", "B×D", "配筋", "B×D"],
            ["G1", "300×500", "4-D25", "300×500"],
        ]
    )
    (record,) = result["sections"]
    assert record["状態"] == "確定" and record["値"]["断面"] == {"幅": 300, "せい": 500}
    assert any((r.get("仮置き") or {}).get("最初の読み") == "4-D25" for r in result["records"])
    assert not result["questions"]
