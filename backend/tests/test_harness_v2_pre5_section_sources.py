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
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="3-1 に届く前に仮のリスト頁・部分図が除外され、表候補の位置も問いも残らない",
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


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="3-1 が符号見出しの辞書一致まで要求し、罫線がそろった未確認の表を3-2へ渡さない",
)
def test_unknown_symbol_header_preserves_grid_and_asks_about_the_table():
    result = run([["照合欄", "B×D"], ["G28", "420×520"], ["G29", "430×530"]])

    assert any(row["番号"].endswith("-grid") for row in result["records"])
    assert not any(row["状態"] == "確定" for row in result["sections"])
    assert any(q["手"] == "3-2" and q["止める範囲"] == "この表" for q in result["questions"])


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="同じ頁で別の表を読めると、升目を作れなかった既知の床の表を報告しない",
)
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


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="受付が線の図と別に保持した表の塊をリスト段の候補に引き継がない",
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
        block["number"] in row["頼った値"]
        and row["根拠の位置"].get("bbox_紙pt") == block["bbox_pt"]
        for row in result["records"]
    )


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="同じ梁符号の複数の階のB×Dを階なしの断面1件にまとめる",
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


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="通り芯名つきの位置見出しを両端と認識できず、3-3 の端部と中央の照合へ渡さない",
)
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


@pytest.mark.xfail(
    strict=True,
    raises=(AssertionError, KeyError),
    reason="伏図側の丸の中心のキーが受付と異なり、丸内の文字と位置を部材照合から除けない",
)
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
