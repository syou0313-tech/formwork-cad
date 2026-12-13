"""合成記録で、符号・原線・上下階・工区の突き合わせを試す。"""
import pytest

from src.services.harness_v2 import s0_intake, s8_matching


def row(number, value, *, stage="S4", state="確定", source="文字", page="P1", box=None):
    result = s0_intake.make_record(
        number, "合成記録", value, state, source, ["D16", "D73"],
        "試験の入力", page=page, bbox_mm=box,
    )
    return {**result, "段": stage}


def test_symbol_difference_uses_observations_and_keeps_all_occurrences():
    sections = [row("list-1", {"符号": "A", "断面": {}}, stage="S3"),
                row("list-2", {"符号": "A", "断面": {}}, stage="S3"),
                row("list-3", {"符号": "B", "断面": {}}, stage="S3")]
    plans = [row("plan-1", {"符号": "B"}), row("plan-2", {"符号": "C"}, state="仮"),
             row("plan-3", {"符号": "C"}), row("plan-4", {"符号": None}, state="不明")]
    result = s8_matching.compare_symbols(sections, plans)
    assert {r["値"]["符号"]: r["値"]["結果"] for r in result} == {
        "A": "リストのみ", "B": "両方", "C": "伏図のみ", None: "符号不明",
    }
    assert [r["頼った値"] for r in result] == [
        ["list-1", "list-2"], ["list-3", "plan-1"], ["plan-2", "plan-3"], ["plan-4"],
    ]
    assert result[2]["状態"] == "仮"


def test_line_destination_uses_figure_and_unordered_original_pair():
    pairs = [row("p1", {"図": "fig-1", "線の対": [1, 2]}),
             row("p2", {"図": "fig-2", "線の対": [1, 2]}),
             row("p3", {"図": "fig-1", "線の対": [3, 4]}),
             row("p4", {"図": "fig-1", "線の対": [5, 6], "線種": "破線"})]
    claims = [row("m1", {"図": "fig-1", "線の対": [2, 1],
                         "行き先": "部材", "部材の番号": "member-1"}),
              row("m2", {"図": "fig-2", "線の対": [1, 2], "行き先": "部材でない",
                         "理由": "寸法線"}),
              row("m3", {"図": "fig-1", "線の対": [3, 4], "行き先": "部材でない",
                         "理由": ""})]
    result = s8_matching.check_line_destinations(pairs, claims)
    assert [r["値"]["行き先"] for r in result["records"]] == ["部材", "部材でない", "質問", "質問"]
    assert result["records"][0]["頼った値"] == ["p1", "m1", "member-1"]
    assert result["records"][3]["値"]["線の対"] == [5, 6]
    assert all(q["入力の型"] == "I3" and "どれでもない" in q["候補"] for q in result["questions"])


def test_conflicting_or_unregistered_line_claim_is_kept_for_question():
    pair = row("p1", {"図": "f", "線の対": ["a", "b"]})
    claims = [row("claim-1", {"図": "f", "線の対": ["a", "b"], "行き先": "部材",
                              "部材の番号": "member-1"}),
              row("claim-2", {"図": "f", "線の対": ["a", "b"], "行き先": "部材でない",
                              "理由": "寸法線"}),
              row("claim-3", {"図": "f", "線の対": ["c", "d"], "行き先": "部材",
                              "部材の番号": "member-2"})]
    result = s8_matching.check_line_destinations([pair], claims)
    assert len(result["questions"]) == 2
    assert set(result["records"][0]["頼った値"]) == {"p1", "claim-1", "member-1", "claim-2"}
    assert result["records"][1]["値"]["行き先"] == "質問"


def column(number, code, floor, xy, *, state="確定"):
    return row(number, {"符号": code, "棟": "棟A", "階識別子": floor, "位置_mm": xy},
               stage="S5", state=state)


def test_columns_measure_planar_distance_in_mm_and_keep_symbol_mismatches():
    floors = row("floors", {"棟": "棟A", "下階": "L", "上階": "U"}, stage="S2")
    lower = [column("l1", "A", "L", [0, 0]), column("l2", "B", "L", [100, 0]),
             column("l3", "C", "L", [200, 0])]
    upper = [column("u1", "A", "U", [12, 16]), column("u2", "B", "U", [113, 16]),
             column("u3", "D", "U", [200, 0])]
    result = s8_matching.compare_columns(floors, [*lower, *upper])
    assert [(r["値"]["結果"], r["値"]["ずれ_mm"]) for r in result["records"]] == [
        ("一致", 20), ("位置の食い違い", pytest.approx(20.615528)), ("符号の食い違い", 0),
    ]
    assert result["records"][1]["頼った値"] == ["floors", "l2", "u2"]
    assert result["records"][1]["値"]["戻す手"] == "9-3"
    assert len(result["questions"]) == 0
    retried = s8_matching.compare_columns(floors, [*lower, *upper], reread_failed=["l2"])
    assert retried["records"][1]["問いの番号"] == retried["questions"][0]["番号"]
    assert retried["questions"][0]["候補"] == ["u2", "どれでもない"]


def test_columns_do_not_guess_ambiguous_or_unmeasured_positions():
    floors = row("floors", {"棟": "棟A", "下階": "L", "上階": "U"}, stage="S2")
    columns = [column("l1", "A", "L", [0, 0]), column("u1", "A", "U", [0, 0]),
               column("u2", "A", "U", [1, 0]), column("l2", "B", "L", None),
               column("u3", "C", "U", [100, 100])]
    result = s8_matching.compare_columns(floors, columns, reread_failed=["l1", "l2"])
    assert all(r["状態"] != "確定" for r in result["records"])
    assert any(r["値"]["結果"] == "相手が複数" for r in result["records"])
    assert any(r["値"]["結果"] == "位置または符号不明" for r in result["records"])
    assert all(q["入力の型"] == "I3" for q in result["questions"])


def test_boundary_counts_duplicate_missing_and_outside_with_s2_choice():
    zone = row("S2-zone", {"境": [{"通り芯": "X", "両側": ["甲", "乙"]}],
                          "工区": ["甲", "乙"], "拾う工区": ["甲", "乙"], "境の部材": "乙"},
               stage="S2", source="人")
    members = [row(f"m{i}", {"境の通り芯": "X"}, stage="S7") for i in range(3)]
    assignments = [row("a1", {"部材の番号": "m0", "工区": "甲", "結果": "拾う"}),
                   row("a2", {"部材の番号": "m0", "工区": "乙", "結果": "拾う"}),
                   row("a3", {"部材の番号": "m2", "工区": "乙", "結果": "拾う"})]
    result = s8_matching.check_zone_boundary(members, assignments, zone)
    assert [r["値"]["結果"] for r in result] == ["二重", "漏れ", "一致"]
    assert result[0]["値"]["入れ直す工区"] == "乙"
    assert result[0]["状態"] == "仮"
    assert result[0]["頼った値"] == ["m0", "a1", "a2", "S2-zone"]
    one_zone = {**zone, "値": {**zone["値"], "拾う工区": ["甲"]}}
    excluded = s8_matching.check_zone_boundary(members[1:2], [], one_zone)[0]
    assert (excluded["値"]["結果"], excluded["状態"]) == ("範囲外", "確定")
    waiting = s8_matching.check_zone_boundary(members[1:2], [], {**zone, "状態": "仮"})[0]
    assert waiting["状態"] == "不明"
    assert waiting["値"]["入れ直す工区"] is None


@pytest.mark.parametrize(("picked", "effective"), [(["甲", "乙"], ["乙"]), (["甲"], [])])
def test_zone_reconciliation_recounts_only_the_effective_assignments(picked, effective):
    zone = row("S2-zone", {"境": [{"通り芯": "X", "両側": ["甲", "乙"]}],
                          "工区": ["甲", "乙"], "拾う工区": picked, "境の部材": "乙"}, stage="S2")
    member = row("m", {"境の通り芯": "X"}, stage="S6")
    old = [row(f"a-{side}", {"部材の番号": "m", "工区": side, "結果": "拾う"}) for side in ("甲", "乙")]

    result = s8_matching.reconcile_zone_boundary([member], old, zone)

    check, = result["records"]
    assert check["値"]["結果"] == "二重"
    assert check["値"]["実際に拾った工区"] == ["甲", "乙"]
    assert check["値"]["入れ直した後の工区"] == effective
    assert check["値"]["入れ直した後の件数"] == len(effective)
    replacement, = result["工区の仮の割当"]
    assert replacement["値"]["差し替える割当"] == ["a-甲", "a-乙"]
    assert replacement["値"]["結果"] == ("拾う" if effective else "外す")
    assert replacement["状態"] == "仮"
    assert [r["値"]["工区"] for r in result["有効な工区の割当"]] == effective
    assert all(r["値"]["結果"] == "拾う" for r in old)


def test_zone_reconciliation_adds_only_missing_assignments_and_returns_unknown_defaults():
    zone = row("S2-zone", {"境": [{"通り芯": "X", "両側": ["甲", "乙"]}],
                          "工区": ["甲", "乙"], "拾う工区": ["乙"], "境の部材": "乙"}, stage="S2")
    members = [row(number, {"境の通り芯": "X"}, stage="S6") for number in ("has", "missing", "wrong")]
    assigned = row("active", {"部材の番号": "has", "工区": "乙", "結果": "拾う"})
    wrong = row("wrong-assignment", {"部材の番号": "wrong", "工区": "甲", "結果": "拾う"})

    result = s8_matching.reconcile_zone_boundary(members, [assigned, wrong], zone)

    assert [r["値"]["結果"] for r in result["records"]] == ["一致", "漏れ", "拾う工区の食い違い"]
    assert [r["値"]["差し替える割当"] for r in result["工区の仮の割当"]] == [[], ["wrong-assignment"]]
    assert assigned == result["有効な工区の割当"][0]
    assert [r["値"]["入れ直した後の件数"] for r in result["records"]] == [1, 1, 1]

    unknown = s8_matching.reconcile_zone_boundary(members, [assigned, wrong], {**zone, "状態": "仮"})

    assert unknown["工区の仮の割当"] == []
    assert unknown["有効な工区の割当"] == []
    assert unknown["確認待ちの工区の割当"] == [assigned, wrong]
    assert all(r["値"]["戻す手"] == "2-7" for r in unknown["records"])
    assert all(r["値"]["入れ直した後の件数"] is None for r in unknown["records"])


def test_line_pair_keeps_distinct_spans_along_same_original_lines():
    def value(interval):
        return {"図": "fig", "線の対": [0, 1], "線の区間": interval}

    pairs = [row("p1", value("一")), row("p2", value("二"))]
    claims = [row("c1", {**value("一"), "行き先": "部材", "部材の番号": "m1"})]
    result = s8_matching.check_line_destinations(pairs, claims)
    assert [r["値"]["行き先"] for r in result["records"]] == ["部材", "質問"]
    assert result["records"][1]["値"]["線の区間"] == "二"


def test_columns_accept_support_symbols_and_confirmed_section_links():
    floors = row("floors", {"棟": "棟A", "下階": "L", "上階": "U"}, stage="S2")
    section = row("section", {"符号": "C"}, stage="S3")
    supports = [
        row("lower", {"符号の札": ["C"], "種類": "柱", "棟": "棟A", "階識別子": "L",
                      "通り": {"X": "A", "Y": "B"}, "位置_mm": [0, 0]}, stage="S5"),
        row("upper", {"符号の札": [], "種類": "柱", "棟": "棟A", "階識別子": "U",
                      "通り": {"X": "A", "Y": "B"}, "位置_mm": [0, 2],
                      "断面の記録": ["section"]}, stage="S5"),
    ]
    result = s8_matching.compare_columns(floors, supports, sections=[section])
    assert len(result["records"]) == 1
    assert result["records"][0]["値"]["符号"] == ["C", "C"]
    assert result["records"][0]["値"]["結果"] == "一致"
    assert "section" in result["records"][0]["頼った値"]


def test_line_choices_keep_order_and_validate_against_the_original_sources(monkeypatch):
    from src.services.harness_v2 import s8_stage

    def source(pair, **changes):
        return {"値": {"図": "P1", "棟": "A", "床の階": "1F", "線の対": pair,
                      "線の区間": "X1-X2", **changes}}

    related = {
        "z": {"first": source([2, 1]), "again": source([1, 2])},
        "other": {"building": source([1, 2], 棟="B"), "floor": source([1, 2], 床の階="2F")},
        "a": {"shape": source([1, 2], 階識別子="1FL")},
        "removed": {"old": source([1, 2])},
        "interval": {"short": source([1, 2], 線の区間="X1-X3")},
        "invalid": {"empty": source([])},
    }
    related.update({str(i): {"line": source([i, i + 1])} for i in range(10, 80)})
    members = {key: {"番号": "M" + key} for key in related if key != "removed"}
    aliases = {row["番号"]: (key, "梁") for key, row in members.items()}
    pairs = [[1, 2], [2, 1], [], *[[i, i + 1] for i in range(10, 80)]]
    records = [dict(source(pair), 問いの番号=str(i), 状態="仮", 頼った値=[]) for i, pair in enumerate(pairs)]
    questions = [{"番号": str(i), "受ける形": {}} for i in range(len(records))]
    expected = [[members[k]["番号"] for k, group in related.items()
                 if k in members and any(s8_stage._same_line_source(line, s) for s in group.values())]
                for line in records]
    assert expected[:3] == [["Mz", "Ma"], ["Mz", "Ma"], []]
    answers = {"0": {"選んだ": "部材", "部材の番号": "Ma"}, "1": {"選んだ": "部材", "部材の番号": "Mother"}}
    count = 0
    original = s8_matching._line_key

    def counted(item):
        nonlocal count
        count += 1
        return original(item)

    monkeypatch.setattr(s8_matching, "_line_key", counted)
    s8_stage._apply_line_answers({"records": records, "questions": questions}, answers, members, aliases, related)
    assert [q["部材の候補"] for q in questions] == expected
    assert records[0]["値"]["部材の番号"] == "Ma" and records[0]["状態"] == "確定"
    assert "受けなかった答え" in questions[1] and records[1]["状態"] == "仮"
    assert count < 6 * (len(records) + len(members))
