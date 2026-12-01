"""断面表の取りこぼしと欄の混同を、架空の図面で確かめる。"""

import pytest

from src.services.harness_v2 import s3_lists as lists
from src.services.harness_v2 import s3_stage as stage
from tests.test_harness_v2_s3 import page, run


@pytest.mark.parametrize(
    ("page_role", "figures"),
    [
        ("柱・梁・基礎リスト", []),
        (
            "床伏図・梁伏図",
            [
                {
                    "number": "draft-list",
                    "bbox_pt": [10, 10, 190, 100],
                    "図名": "小梁リスト",
                    "役目": "柱・梁・基礎リスト",
                    "役目の状態": "仮",
                    "読む": False,
                    "答え待ち": "Q-S1-fixture-p1-untitled",
                }
            ],
        ),
    ],
    ids=["provisional-list-page", "provisional-list-inside-plan"],
)
def test_provisional_list_keeps_local_evidence_without_certifying_sections(page_role, figures):
    raw = page([["符号", "梁幅", "梁せい"], ["B28", "420", "520"], ["B29", "430", "530"]])
    truth = {"source_sha256": "fixture", "pages": [{"page": 1}]}
    roles = [
        {
            "page": 1,
            "役目": page_role,
            "役目の状態": "仮",
            "図名": "小梁リスト" if not figures else "床伏図",
            "図": figures,
            "使う": True,
        }
    ]

    result = lists.run_lists(truth, roles, {1: raw})

    assert not any(row["状態"] == "確定" for row in result["sections"])
    assert any(
        row["根拠の位置"].get("bbox_紙pt") == [10, 10, 190, 100]
        and row.get("問いの番号")
        for row in result["records"]
    )


def test_unknown_symbol_header_preserves_grid_and_asks_about_the_table():
    result = run([["照合欄", "B×D"], ["G28", "420×520"], ["G29", "430×530"]])

    assert any(row["番号"].endswith("-grid") for row in result["records"])
    assert not any(row["状態"] == "確定" for row in result["sections"])
    assert any(q["手"] == "3-2" and q["止める範囲"] == "この表" for q in result["questions"])


def test_readable_list_does_not_hide_a_second_list_that_failed():
    raw = page([["符号", "B×D"], ["G28", "420×520"], ["G29", "430×530"]])
    slab = page([["照合欄", "断面寸法"], ["S28", "160"], ["S29", "180"]])
    offset = 220
    for word in slab.words:
        x, y, right, bottom = word["bbox"]
        raw.words.append({**word, "bbox": [x + offset, y, right + offset, bottom]})
    for x, y, right, bottom, *style in slab.segments:
        raw.segments.append((x + offset, y, right + offset, bottom, *style))
    figures = [
        {
            "number": number,
            "bbox_pt": bounds,
            "図名": title,
            "役目": "柱・梁・基礎リスト",
            "役目の状態": "確定",
            "読む": True,
        }
        for number, bounds, title in (
            ("beam", [10, 10, 130, 100], "梁リスト"),
            ("slab", [230, 10, 350, 100], "スラブリスト"),
        )
    ]
    truth = {"source_sha256": "fixture", "pages": [{"page": 1}]}
    roles = [{"page": 1, "役目": "柱・梁・基礎リスト", "役目の状態": "仮", "図": figures}]

    result = lists.run_lists(truth, roles, {1: raw})

    assert {row["値"]["符号"] for row in result["sections"] if row["状態"] == "確定"} == {
        "G28",
        "G29",
    }
    assert any(
        row["根拠の位置"].get("bbox_紙pt") == figures[1]["bbox_pt"]
        and row.get("問いの番号")
        for row in result["records"]
    )


def test_table_block_inside_a_detail_page_keeps_its_intake_record():
    raw = page([["符号", "B×D"], ["G28", "420×520"], ["G29", "430×530"]])
    block = {
        "number": "S0-fixture-p1-b1",
        "bbox_pt": [10, 10, 130, 100],
        "kind": "schedule",
        "block_kind": "表の罫線だけ",
    }
    truth = {"source_sha256": "fixture", "pages": [{"page": 1, "blocks": [block]}]}
    roles = [{"page": 1, "役目": "詳細図", "役目の状態": "確定", "使う": True}]

    result = lists.run_lists(truth, roles, {1: raw})

    assert any(
        f"{block['number']}-split" in row["頼った値"]
        and row["根拠の位置"].get("bbox_紙pt") == block["bbox_pt"]
        for row in result["records"]
    )


def test_transposed_beam_table_keeps_each_floor_and_its_dimension_cell():
    result = run(
        [
            ["符号", "G28"],
            ["位置", "全断面"],
            ["4階", ""],
            ["B×D", "420×520"],
            ["3階", ""],
            ["B×D", "620×720"],
        ]
    )

    rows = {row["値"]["階"]: row for row in result["sections"]}
    assert set(rows) == {"3階", "4階"}
    assert rows["4階"]["値"]["断面"] == {"幅": 420, "せい": 520}
    assert rows["3階"]["値"]["断面"] == {"幅": 620, "せい": 720}
    assert all(row["状態"] == "確定" for row in rows.values())
    assert {"S3-fixture-p1-t1-r3c1", "S3-fixture-p1-t1-r4c2"} <= set(rows["4階"]["頼った値"])
    assert {"S3-fixture-p1-t1-r5c1", "S3-fixture-p1-t1-r6c2"} <= set(rows["3階"]["頼った値"])


def test_beam_end_headings_with_grid_names_keep_the_real_section_change():
    result = run(
        [
            ["符号", "X1端側", "中央", "X2端側", "端部長さ", "内法長さ"],
            ["G28", "420×720", "420×520", "420×720", "600", "4800"],
        ]
    )

    assert len(result["sections"]) == 1
    row = result["sections"][0]
    assert row["値"].get("端部") == {"幅": 420, "せい": 720}
    assert row["値"].get("中央") == {"幅": 420, "せい": 520}
    assert row["値"]["中央の長さ"] == 3600
    assert row["状態"] == "確定"


def test_different_dimensions_in_the_same_explicit_slot_remain_unresolved():
    result = run([["符号", "B×D"], ["G28", "420×520"], ["G28", "420×720"]])

    [row] = result["sections"]
    assert row["状態"] == "不明"
    assert any(q["番号"] == row["問いの番号"] and q["状態"] == "開いている" for q in result["questions"])
    assert {f"S3-fixture-p1-t1-r{i}c2" for i in (2, 3)} <= set(row["頼った値"])


def test_grid_mark_matches_by_source_position_without_hiding_another_word():
    raw = page([["XA28", "XA28", "B28"]], ruled=False)
    figure = {
        "number": "plan",
        "bbox_pt": [0, 0, 500, 250],
        "通り芯の根拠": {
            "丸の候補": [
                {"文字": "XA28", "範囲_紙pt": [16, 15, 64, 33], "中心_紙pt": [40, 24], "語数": 1}
            ],
        },
    }
    truth = {"source_sha256": "fixture", "pages": [{"page": 1, "figures": [figure]}]}
    roles = {
        "pages": [
            {
                "page": 1,
                "役目": "床伏図・梁伏図",
                "役目の状態": "確定",
                "図": [
                    {
                        "number": "plan-role",
                        "s0": "plan",
                        "役目": "床伏図・梁伏図",
                        "役目の状態": "確定",
                        "読む": True,
                        "階": ["2階"],
                        "階の状態": "確定",
                        "支える柱": ["1階の柱"],
                    }
                ],
            }
        ]
    }

    observations, _ = stage._plan_records(truth, roles, {}, {1: raw}, {})

    assert [(row["符号"], row["原文の位置"]) for row in observations] == [
        ("XA28", 1),
        ("B28", 2),
    ]


def test_same_symbol_with_different_letter_case_links_to_the_unit_on_its_floor():
    result = run([["符号", "階", "B×D"], ["cB28", "4階", "420×520"], ["CB28", "3階", "620×720"]])
    subject = {"符号": "cb28", "種類": "小梁", "床の階": "3階"}
    [row] = stage._section_hits(subject, result["sections"], subject["符号"], subject["種類"])
    assert row["値"]["断面"] == {"幅": 620, "せい": 720}
    assert stage._section_hits({**subject, "床の階": "5階"}, result["sections"], "CB28", "小梁") == []


def test_different_left_and_right_ends_keep_both_dimensions_and_require_review():
    result = run([
        ["符号", "X1端", "中央", "X2端", "端部長さ", "内法長さ"],
        ["G28", "420×720", "420×520", "520×820", "600", "4800"],
    ])
    [row] = result["sections"]
    assert row["状態"] == "不明"
    assert row["値"]["位置ごとの断面"] == {
        "X1端": {"幅": 420, "せい": 720}, "中央": {"幅": 420, "せい": 520},
        "X2端": {"幅": 520, "せい": 820},
    }
    assert any(q["番号"] == row["問いの番号"] for q in result["questions"])


def test_provisional_source_does_not_bury_a_confirmed_section_elsewhere():
    confirmed = run([["符号", "B×D"], ["G28", "420×520"]])["sections"][0]
    held = {**confirmed, "番号": "held-row", "状態": "仮", "表の役目の確認待ち": "Q-role",
            "値": {**confirmed["値"], "断面": {"幅": 900, "せい": 900}}}
    questions = []
    assert lists._deduplicate([held, confirmed], [], questions) == [confirmed]
    assert not questions


def test_dimension_in_explicit_floor_column_without_floor_is_not_common():
    result = run([["符号", "階", "B×D"], ["G28", "4階", "420×520"], ["G28", "", "620×720"]])
    rows = {r["値"]["階"]: r for r in result["sections"]}
    assert rows["4階"]["状態"] == "確定"
    assert rows[None]["状態"] == "不明"
    assert rows[None]["値"]["断面"] == {"幅": 620, "せい": 720}
    subject = {"符号": "G28", "種類": "梁", "床の階": "3階"}
    section, _ = stage._link_symbol(subject, result["sections"], [])
    assert section is None or section["状態"] == "不明"


def test_shared_middle_and_end_heading_reuses_the_same_dimension_cell():
    result = run([
        ["符号", "G28", "G28"],
        ["位置", "外端・中央", "連続端"],
        ["B×D", "420×520", "420×720"],
    ])
    [row] = result["sections"]
    assert row["状態"] == "不明"
    assert row["理由"] == "両端の断面が異なる"
    assert row["値"]["位置ごとの断面"] == {
        "外端": {"幅": 420, "せい": 520}, "中央": {"幅": 420, "せい": 520},
        "連続端": {"幅": 420, "せい": 720},
    }
    assert {"S3-fixture-p1-t1-r3c2", "S3-fixture-p1-t1-r3c3"} <= set(row["頼った値"])


def test_slab_thickness_heading_is_read_as_thickness():
    result = run([["符号", "スラブ厚"], ["S28", "160"]], "スラブリスト")
    [row] = result["sections"]
    assert row["状態"] == "確定"
    assert row["値"]["断面"] == {"厚さ": 160}


def test_steel_member_section_retains_source_without_certifying_concrete_dimensions():
    result = run([["符号", "B×D"], ["SB28", "420×520"]], "鉄骨大梁リスト")
    [row] = result["sections"]
    assert row["値"]["部材の種類"] == "鉄骨"
    assert row["状態"] == "不明"
    assert row["値"]["断面"] is None
    assert "S3-fixture-p1-t1-r2c2" in row["頼った値"]


def test_round_member_label_needs_grid_name_evidence_to_be_excluded():
    raw = page([["B28", "B28"]], ruled=False)
    fig = {"通り芯の根拠": {"丸の候補": [
        {"文字": "B28", "範囲_紙pt": [16, 15, 64, 33]},
    ]}}
    assert stage.grid_label_sources(fig, None, raw.words) == {}
    found = stage.grid_label_sources(fig, {"通り芯_mm": {"X": {"B28": 1000}}}, raw.words)
    assert list(found) == [0]


def test_saved_grid_mark_with_two_names_excludes_only_the_letters_inside():
    raw = page([["XA28", "YA28", "XA28"]], ruled=False)
    fig = {"data": {"grid_marks": [
        {"文字": "XA28YA28", "範囲_紙pt": [16, 15, 105, 33]},
    ]}}
    assert set(stage.grid_label_sources(fig, None, raw.words)) == {0, 1}


def test_human_dimension_correction_preserves_unconfirmed_table_role():
    truth = {"source_sha256": "fixture", "pages": [{"page": 1}]}
    roles = [{"page": 1, "役目": "柱・梁・基礎リスト", "役目の状態": "仮", "図名": "梁リスト"}]
    raw = page([["符号", "断面"], ["G28", "判読不能"]])
    result = lists.run_lists(truth, roles, {1: raw})
    [row] = result["sections"]
    dimension_question = row["問いの番号"]
    stage._take_table_answers(result, {dimension_question: {"文字": "420×520"}})
    assert row["状態"] == "仮"
    assert row["値"]["断面"] == {"幅": 420, "せい": 520}
    assert row["問いの番号"] == row["表の役目の確認待ち"]
    assert dimension_question != row["問いの番号"]


def test_older_revision_is_not_read_even_when_intake_has_a_table_block():
    truth = {"source_sha256": "fixture", "pages": [{
        "page": 1, "blocks": [{
            "number": "old-block", "bbox_pt": [10, 10, 130, 70], "block_kind": "表の罫線だけ",
        }],
    }]}
    roles = [{"page": 1, "役目": "柱・梁・基礎リスト", "使う": False}]
    raw = page([["符号", "B×D"], ["G28", "420×520"]])
    result = lists.run_lists(truth, roles, {1: raw})
    assert result == {"pages": [], "records": [], "sections": [], "questions": []}


def test_confirmed_list_page_uses_closed_table_even_if_figure_split_needs_confirmation():
    raw = page([["符号", "B×D"], ["G28", "420×520"]])
    truth = {"source_sha256": "fixture", "pages": [{"page": 1}]}
    roles = [{
        "page": 1, "役目": "柱・梁・基礎リスト", "役目の状態": "確定", "図名": "梁リスト",
        "図": [{
            "number": "figure", "役目": "柱・梁・基礎リスト", "役目の状態": "確定",
            "bbox_pt": [0, 0, 180, 100], "読む": False, "答え待ち": "Q-split",
        }],
    }]
    [row] = lists.run_lists(truth, roles, {1: raw})["sections"]
    assert row["状態"] == "確定"
    assert row["値"]["断面"] == {"幅": 420, "せい": 520}


def test_position_column_is_scoped_to_its_row_and_floor():
    result = run([
        ["符号", "階", "位置", "B×D", "端部長さ", "内法長さ"],
        ["G28", "4階", "端部", "420×720", "600", "4800"],
        ["G28", "4階", "中央", "420×520", "", ""],
        ["G28", "3階", "共通", "620×720", "", ""],
    ])
    rows = {r["値"]["階"]: r for r in result["sections"]}
    assert rows["4階"]["値"]["端部"] == {"幅": 420, "せい": 720}
    assert rows["4階"]["値"]["中央"] == {"幅": 420, "せい": 520}
    assert rows["4階"]["値"]["中央の長さ"] == 3600
    assert rows["3階"]["値"]["断面"] == {"幅": 620, "せい": 720}


def test_cell_answer_is_attached_to_named_end_without_overwriting_the_other_end():
    matrix = [
        ["符号", "X1端", "中央", "X2端"],
        ["G28", "", "420×520", "520×820"],
    ]
    result = run(matrix)
    raw = page(matrix)
    stage.answer_cells(result, {1: raw}, [], lambda _: {
        "幅": 420, "せい": 720, "見えた文字": "420×720", "根拠": "升目",
    })
    [row] = result["sections"]
    assert row["状態"] != "確定"
    assert row["値"]["位置ごとの断面"]["X1端"] == {"幅": 420, "せい": 720}
    assert row["値"]["位置ごとの断面"]["X2端"] == {"幅": 520, "せい": 820}


def test_provisional_list_page_accepts_the_existing_page_role_answer():
    from tests.test_harness_v2_s1 import _run, block, members

    role_number = "Q-S1-abcdef123456-p1-role"
    words = {1: block(name="梁リスト") + members()}
    initial = _run(words=words)
    assert initial["pages"][0]["役目の状態"] == "仮"
    confirmed = _run({role_number: {"選んだ": "柱・梁・基礎リスト"}}, words=words)
    assert confirmed["pages"][0]["役目の状態"] == "確定"
    assert any(q["番号"] == role_number and q["状態"] == "閉じた" for q in confirmed["questions"])


def test_cross_section_diagram_row_does_not_compete_with_the_dimension_row():
    result = run([
        ["符号", "G28", "G28"],
        ["位置", "端部", "中央"],
        ["断面", "D B", "不明"],
        ["B×D", "420×520", "420×520"],
    ])
    [row] = result["sections"]
    assert row["状態"] == "確定"
    assert row["値"]["断面"] == {"幅": 420, "せい": 520}
    assert not any(q.get("型") == "Q5" for q in result["questions"])


def test_symbol_only_source_keeps_its_record_without_creating_a_dimension_conflict():
    draft = run([["符号", "B×D"], ["G28", "420×520"]])["sections"][0]
    draft.update({"番号": "draft", "状態": "仮", "表の役目の確認待ち": "Q-role"})
    reference = {**draft, "番号": "reference", "状態": "不明",
                 "値": {**draft["値"], "断面": None}}
    questions = []
    assert lists._deduplicate([reference, draft], [], questions) == [draft]
    assert questions == []


def test_page_wide_table_does_not_get_the_scope_of_a_fragment_at_its_centre():
    raw = page([["符号", "B×D"], ["G28", "420×520"], ["G29", "520×720"]])
    truth = {"source_sha256": "fixture", "pages": [{"page": 1}]}
    roles = [{
        "page": 1, "役目": "柱・梁・基礎リスト", "役目の状態": "確定", "図名": "梁リスト",
        "図": [{
            "number": "detail-fragment", "役目": "柱・梁・基礎リスト", "役目の状態": "仮",
            "bbox_pt": [50, 40, 83, 72], "棟": "他の棟", "答え待ち": "Q-fragment",
        }],
    }]
    result = lists.run_lists(truth, roles, {1: raw})
    assert len(result["sections"]) == 2
    assert all("棟" not in row["値"] for row in result["sections"])
    [table] = [r for r in result["records"] if r["対象"] == "表の升目" and r["値"]]
    assert "detail-fragment-split" not in table["頼った値"]
