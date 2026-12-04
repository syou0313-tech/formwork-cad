import pytest

from src.services.harness_v2 import s0_intake, s7_heights as heights
from src.services.harness_v2.question_payload import Crop, prompts


def record(number, value, *, state="確定", page="図-1", stage="S6"):
    row = s0_intake.make_record(number, number, value, state, "文字", ["D16"], "合成した根拠",
                                page=page, bbox_mm=[0, 0, 100, 100])
    return {**row, "段": stage}


@pytest.fixture
def levels():
    return {
        name: record(f"基準-{name}", {"高さ_1階基準_mm": value}, stage="S2")
        for name, value in {"1FL": 0, "2FL": 3200, "GL": -450, "KBM": -2100, "SL": 2340}.items()
    }


@pytest.fixture
def member():
    return record("梁-1", {"階識別子": "2FL", "符号": "梁-A", "種類": "梁"})


@pytest.fixture
def section():
    return record("断面-1", {"断面": {"幅": 320, "せい": 620}}, stage="S3")


@pytest.mark.parametrize(("label", "base", "expected"), [
    ("▽ ＦＬ−１２０", None, 3080),
    ("設計GL＋150", None, -300),
    ("1FL±0", None, 0),
    ("▽+1,250 mm", "KBM", -850),
    ("SL-20.5", None, 2319.5),
    ("▽", None, None),
    ("▽-120", None, None),
    ("GL±120", None, None),
    ("GL+1,2", None, None),
    ("GL-1.2m", None, None),
    ("3FL+50", None, None),
])
def test_height_notation_uses_only_known_datums(levels, label, base, expected):
    assert heights.height_in_mm(label, levels, floor="2階", marker_base=base) == expected


def test_member_ends_keep_absolute_and_floor_relative_heights(levels, member, section):
    mark = record("記号-1", {"天端": "▽2FL-100", "下端": "2FL-720"})
    row, question = heights.member_height(member, section, mark, levels)
    assert question is None
    assert row["状態"] == "確定" and row["確かめ"] == "通った"
    assert row["値"]["天端_1階基準_mm"] == 3100
    assert row["値"]["下端_1階基準_mm"] == 2480
    assert row["値"]["天端の床からの高さ_mm"] == -100
    assert row["値"]["下端の床からの高さ_mm"] == -720
    assert row["値"]["階識別子"] == "2FL"
    assert row["頼った値"] == ["梁-1", "断面-1", "記号-1", "基準-2FL"]
    assert s0_intake.complete_record(row)[1] == []


def test_one_end_can_use_list_depth_without_hiding_source(levels, member, section):
    mark = record("記号-1", {"下端": "2FL-620"})
    row, question = heights.member_height(member, section, mark, levels)
    assert question is None
    assert row["値"]["天端_1階基準_mm"] == 3200
    assert row["値"]["せいの出し方"] == "リストから補った"


def test_missing_datum_returns_to_s2_then_asks_for_height(levels, member, section):
    mark = record("記号-1", {"天端": "3FL-100", "下端": "2FL-720"})
    row, question = heights.member_height(member, section, mark, levels)
    assert question is None and row["値"]["戻す手"] == "2-10b"
    row, question = heights.member_height(member, section, mark, levels, basis_exhausted=True)
    assert row["状態"] == "不明" and row["値"]["天端_1階基準_mm"] is None
    assert question["入力の型"] == "I1" and row["問いの番号"] == question["番号"]


def test_depth_mismatch_retains_numbers_but_is_not_confirmed(levels, member, section):
    mark = record("記号-1", {"天端": "2FL", "下端": "2FL-720"})
    row, _ = heights.member_height(member, section, mark, levels)
    assert row["状態"] == "仮" and row["確かめ"] == "通らない"
    assert row["値"]["せい_mm"] == 720 and row["値"]["リストのせい_mm"] == 620


def test_column_height_uses_upper_list_without_waiting_for_geometry(levels, section):
    column = record("柱-1", {"階識別子": "1FL", "種類": "柱"})
    row, question = heights.column_height(column, levels["1FL"], levels["2FL"], section)
    assert question is None
    assert row["状態"] == "確定" and row["値"]["柱の高さ_mm"] == 2580
    assert row["頼った値"] == ["柱-1", "基準-1FL", "基準-2FL", "断面-1"]


def test_column_uses_largest_applicable_beam_provisionally_and_groups_questions(levels):
    small = record("小さい上の梁", {"断面": {"せい_mm": 400}}, stage="S3")
    large = record("大きい上の梁", {"断面": {"せい_mm": 700}}, stage="S3")
    rows, questions = zip(*(heights.column_height(
        record(f"柱-{i}", {"階識別子": "1FL", "種類": "柱"}), levels["1FL"], levels["2FL"], None,
        alternatives=[small, large],
    ) for i in range(2)))
    assert all(row["状態"] == "仮" and row["値"]["柱の高さ_mm"] == 2500 for row in rows)
    assert all({"小さい上の梁", "大きい上の梁"} <= set(row["頼った値"]) for row in rows)
    grouped, = heights.group_questions(questions)
    assert grouped["対象の記録"] == ["柱-0", "柱-1"]
    assert grouped["入力の型"] == "I1"
    assert {row["問いの番号"] for row in rows} == {grouped["番号"]}


def test_column_preserves_missing_storey_and_impossible_height(levels, section):
    column = record("柱-1", {"階識別子": "1FL"})
    row, question = heights.column_height(column, levels["1FL"], None, section)
    assert row["値"]["柱の高さ_mm"] is None
    assert "階高_mm" in question["受ける形"]
    lower = record("下階", {"高さ_1階基準_mm": 3000})
    row, question = heights.column_height(column, lower, levels["2FL"], section)
    assert row["値"]["柱の高さ_mm"] is None and row["確かめ"] == "通らない"
    assert question is not None


def test_q10_verifies_literal_and_uses_fallback_only_after_reread(levels, member, section):
    crop = Crop(1, (10, 20, 50, 60), ((12, 22, 36, 45),))
    question = heights.section_request(member, section, crops=(crop,), literal={"天端": "▽2FL"})
    assert question.qid == "Q10" and "梁-A" in prompts(question)[1]
    good = {"天端": "▽2FL", "下端": "2FL-620", "せい": None, "根拠": "高さ記号"}
    result = heights.accept_section(question, good, member, section, levels)
    assert result["次"] is None and result["記録"]["状態"] == "確定"
    assert result["記録"]["AI の答え"] == good
    assert result["記録"]["出どころ"] == "AI:Q10"

    misspelled = {**good, "天端": "2FL"}
    assert heights.accept_section(question, misspelled, member, section, levels)["次"].qid == "Q10"
    inconsistent = {**good, "下端": "2FL-800"}
    reread = heights.accept_section(question, inconsistent, member, section, levels)["次"]
    assert reread.qid == "Q11" and reread.previous == inconsistent
    default = record("既定の天端", {"高さ_1階基準_mm": 3190}, state="仮", stage="S2")
    result = heights.accept_section(reread, inconsistent, member, section, levels,
                                    default_top=default)
    row = result["記録"]
    assert result["次"] is None and result["問い"]["入力の型"] == "I1"
    assert row["状態"] == "仮" and row["値"]["下端_1階基準_mm"] == 2570
    assert "既定の天端" in row["頼った値"] and row["AI の答え"] == inconsistent


def test_q10_depth_alone_cannot_confirm_ends(levels, section, member):
    request = heights.section_request(member, section, crops=())
    depth_only = {"天端": None, "下端": None, "せい": 620, "根拠": "縦の寸法"}
    result = heights.accept_section(request, depth_only, member, section, levels)
    assert result["次"] is None and result["記録"]["状態"] == "仮"
    assert result["記録"]["値"]["天端_1階基準_mm"] is None
    assert result["記録"]["値"]["せい_mm"] == 620


def test_decimal_offsets_match_exact_list_depth(levels, section, member):
    mark = record("記号-1", {"天端": "2FL-0.1", "下端": "2FL-620.1"})
    row, _ = heights.member_height(member, section, mark, levels)
    assert row["状態"] == "確定"
    assert row["値"]["天端の床からの高さ_mm"] == -0.1


def test_q10_failed_shape_and_reread_keep_source_and_attempts(levels, member, section):
    request = heights.section_request(member, section, crops=())
    first = heights.accept_section(request, {"せい": 620}, member, section, levels)
    inconsistent = {"天端": "2FL", "下端": "2FL-720", "せい": None, "根拠": "断面"}
    second = heights.accept_section(first["次"], inconsistent, member, section, levels,
                                    retried_shape=True, attempts=first["試行"])
    third = heights.accept_section(second["次"], inconsistent, member, section, levels,
                                   attempts=second["試行"])
    row = third["記録"]
    assert row["出どころ"] == "AI:Q11"
    assert [item["型"] for item in row["AI の試行"]] == ["Q10", "Q10", "Q11"]
    assert all(item["指示文の版"] and "問いの文" in item["見せた資料"] for item in row["AI の試行"])


def test_beam_without_mark_or_datum_gives_provisional_list_depth_only(member, section):
    row, _ = heights.member_height(member, section, None, {})
    assert row["状態"] == "仮" and row["確かめ"] == "未"
    assert row["値"]["せい_mm"] == 620 and row["値"]["せいの出し方"] == "リストのせい（高さの記号は未照合）"
    assert row["値"]["天端_1階基準_mm"] is None and row["値"]["下端_1階基準_mm"] is None
    assert row["値"]["戻す手"] == "2-10b" and "高さの基準" in row["理由"]


def test_beam_without_mark_or_list_depth_stays_unknown(member):
    row, _ = heights.member_height(member, record("断面-2", {"断面": {"幅": 320}}, stage="S3"), None, {})
    assert row["状態"] == "不明" and row["値"]["せい_mm"] is None
