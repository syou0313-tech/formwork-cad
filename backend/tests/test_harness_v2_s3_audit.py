"""リスト段の監査で見つかった経路の回帰試験。"""
from src.services.harness_v2 import gates, s1_page_roles as roles, s3_stage as stage
from src.services.harness_v2 import s3_lists as lists
from tests.test_harness_v2_s3 import page


def plan_row(*, reopened=False):
    return {
        "page": 2, "使う": not reopened, "役目": "床伏図・梁伏図",
        "図": [{"number": "role", "s0": "plan", "役目": "床伏図・梁伏図",
               "役目の状態": "確定", "読む": True, "階": ["2階"],
               "階の状態": "確定", "支える柱": ["1階の柱"],
               "数量用に復帰": reopened}],
    }


def test_reopened_figure_and_unregistered_symbol_reach_gate():
    plan = {"number": "plan", "bbox_pt": [0, 0, 500, 250]}
    data = {"source_sha256": "f" * 64, "pages": [{"page": 2, "figures": [plan]}]}
    roles_input = {"pages": [plan_row(reopened=True)]}
    raw = page([["C1", "ZZ99"]], ruled=False, page_number=2)
    assert roles.foundation_inputs(roles_input["pages"])["figures"]["plan"]["読む"]
    result = stage.run_stage(data, roles_input, {}, {2: raw})
    assert result["gate"]["伏図の符号が全部リストか既定の部材にある"] == [0, 2]
    assert any(r["値"]["符号"] == "ZZ99" and r["状態"] == "不明" for r in result["照合"])


def test_ruled_and_unruled_tables_on_same_page():
    raw = page([["符号", "B×D"], ["G1", "300×500"], ["G2", "350×500"]])
    other = page([["符号", "B×D"], ["G4", "400×500"], ["G5", "450×500"]], ruled=False)
    raw.words.extend({**w, "bbox": [n + (200 if i % 2 == 0 else 0)
                                    for i, n in enumerate(w["bbox"])]} for w in other.words)
    assert [t.method for t in lists.find_tables(raw)] == ["線", "文字"]


def make_section(number, building, width, **value):
    return lists._record(number, "C1", {"符号": "C1", "階": "1階", "棟": building,
                        "部材の種類": "柱", "断面": {"幅": width, "せい": width}, **value},
                         "確定", "リスト", "断面", "p1")


def test_different_buildings_have_distinct_sections():
    a, b = make_section("a", "棟甲", 400), make_section("b", "棟乙", 600)
    rows = lists._deduplicate([a, b], [], [])
    assert rows == [a, b]
    assert stage._section_hits({"柱の階": "1階", "棟": "棟乙"}, rows, "C1", "柱") == [b]


def test_explicit_end_length_is_held_until_clear_span_and_middle_agree():
    end, middle = {"幅": 300, "せい": 700}, {"幅": 300, "せい": 500}
    assert lists.beam_parts(end, middle, detail_end_mm=1200)["確認が要る"]
    assert lists.beam_parts(end, middle, detail_end_mm=1200, clear_span_mm=5000)["中央の長さ"] == 2600
    assert lists.beam_parts(end, middle, detail_end_mm=1200, clear_span_mm=5000,
                            middle_mm=2400)["確かめ"] == "通らない"


def test_thickness_override_checks_scale_and_preserves_conflicting_sources():
    section = make_section("s", None, 150, 符号="S1", 階=None, 部材の種類="スラブ",
                           断面={"厚さ": 150})
    default = stage.read_defaults([{"番号": "n", "原文": "特記なきスラブは厚さ180とする。",
                                    "頁": "p1"}], [section])["台帳"]
    subject = {"番号": "slab", "符号": "S1", "種類": "スラブ", "床の階": "1階"}
    before = stage.thicknesses([subject], [section], default)
    q = before["questions"][0]["番号"]
    after = stage.thicknesses([subject], [section], default,
                             answers={q: {"寸法_mm": 15000}})
    assert after["questions"][0]["状態"] == "開いている"
    assert set(after["採用"]["slab"]["頼った値"]) >= {"s", default[0]["番号"]}


def test_gate_facts_check_missing_and_conflicting_dimensions_and_keep_numbers_for_report():
    a, b = make_section("a", None, 400), make_section("b", None, 600)
    c = make_section("c", None, 450, 符号="C2", 断面={"幅": 450})
    assert len(stage._facts([a, b, c])) >= 2
    gate_record = lists._record("S3-gate", "出口の門", {"測定": [1, 2], "審査": "未測定"},
                                "仮", "検算", "件数", "建物", depends=["S2-gate"])
    assert gates.internal_report([gate_record])[0]["測定"] == {"測定": [1, 2], "審査": "未測定"}


def test_conflicting_linked_scale_evidence_keeps_both_drawings(monkeypatch):
    from src.services.harness_v2 import s2_spacing
    monkeypatch.setattr(s2_spacing, "_member_spans", lambda fig: {("part", 1): fig["length"]})
    base = {"number": "base", "length": 30, "deferred": {"組": "Q-scale"}}
    peers = [{"number": name, "length": n, "state": "確定", "mm_per_pt": 1}
             for name, n in (("a", 300), ("b", 350))]
    conflicts = []
    assert s2_spacing.linked_scale_pairs(base, peers, conflicts=conflicts) == []
    assert conflicts[0]["読み"] == [{"図": "a", "寸法_mm": 300}, {"図": "b", "寸法_mm": 350}]


def test_manager_response_waits_until_blocking_condition_is_remeasured():
    old = gates.outcome({"縮尺": 1}, {})
    old["管理の問い"] = gates.management_question("q", "S3", "測定", old)
    answer = {"q": {"選んだ": "直す", "理由": "縮尺を補正"}}
    assert gates.accept_management(old, old, answer)["状態"] == "直す待ち"
    new = gates.outcome({}, {"問い": 1})
    assert gates.accept_management(new, old, answer)["状態"] == "閉じた"
    assert gates.accept_management(new, old, answer)["流し直す原因"] == [("縮尺", 1)]


def test_notes_link_marked_dimension_next_to_annotation():
    from src.services.harness_v2 import s2_notes
    note = {"text": "スラブの厚さ", "bbox": [10, 30, 40, 38]}
    nearby = {"text_bbox": [45, 30, 50, 38], "value": 150, "ends": [[15, 40], [60, 40]]}
    remote = {"text_bbox": [45, 95, 50, 102], "value": 999, "ends": [[15, 100], [60, 100]]}
    assert s2_notes.related_note_dimensions(note, [nearby, remote]) == [nearby]


def test_thickness_handoff_uses_same_floor_neighbours_from_geometry():
    shapes = [
        {"番号": "a", "種類": "壁", "床の階": "1階", "棟": "棟甲",
         "bbox_mm": [0, 0, 1000, 150], "角度": 0, "線の間隔_mm": 150},
        {"番号": "b", "種類": "壁", "床の階": "1階", "棟": "棟甲",
         "bbox_mm": [1000, 0, 2000, 150], "角度": 0},
    ]
    result = stage.thickness_handoff(shapes, [], [])
    assert result["採用"]["a"]["状態"] == "仮"
    assert next(q for q in result["questions"] if q["対象"] == "b")["候補"] == [150]


def test_scale_dependency_is_the_scale_used_for_reconstruction():
    from src.services.harness_v2 import s2_grid
    assert s2_grid.scale_record({"number": "f", "縮尺の記録": "f-scale-2-4b"}) == "f-scale-2-4b"
    assert s2_grid.scale_record({"number": "f"}) == "f-scale"


def test_unusual_default_becomes_reusable_after_person_confirms():
    note = {"番号": "n", "頁": "p1", "原文": "通常のスラブは厚さ150。"}
    choice = {"部材": "スラブ", "範囲": "", "符号": None, "断面": "厚さ150", "原文": note["原文"]}
    first = stage.read_defaults([note], [], judge=lambda _: {"既定": [choice]})
    q = first["questions"][0]["番号"]
    confirmed = stage.read_defaults([note], [], judge=lambda _: {"既定": [choice]},
                                    answers={q: {"選んだ": "この読みでよい"}})
    learned = confirmed["意味の辞書"]
    assert learned[0]["状態"] == "確定"
    assert stage.read_defaults([note], [], meanings=learned)["台帳"][0]["状態"] == "確定"
    assert not stage._applies({"階": ["2階"], "範囲": "2階の南側のみ"}, {"床の階": "2階"})


def test_q5_conflict_reread_does_not_promote_the_rejected_value():
    raw = page([["符号", "B×D"], ["G1", ""]])
    truth = {"source_sha256": "t" * 64, "pages": [{"page": 1}]}
    answer = {"幅": 360, "せい": 500, "見えた文字": "360×500", "根拠": "升目"}
    calls = []

    def reader(request):
        calls.append(request)
        return answer

    result = stage.run_stage(truth, {"pages": [{"page": 1, "役目": "柱・梁・基礎リスト",
                                                "図名": "梁リスト"}]}, {}, {1: raw}, reader=reader,
                             plan_observations=[{"番号": "plan", "符号": "G1",
                                                 "種類": "梁", "幅_mm": 300}])
    assert [request["型"] for request in calls] == ["Q5", "Q11"]
    assert calls[1]["見せる図"]["bbox_pt"] != calls[0]["見せる図"]["bbox_pt"]
    proof = next(r for r in result["records"] if r.get("寸法ごとの確かめ"))
    assert proof["値"] == {"幅_mm": 300, "せい_mm": None} and proof["状態"] == "仮"
    assert proof["AI の答え"] == answer and "plan" in proof["頼った値"]


def test_shelf_disagreement_by_position_keeps_both_versions():
    raw = page([["符号", "B×D"], ["G1", "300×500"]])
    result = lists.run_lists({"source_sha256": "x", "pages": [{"page": 1}]},
                             [{"page": 1, "役目": "柱・梁・基礎リスト"}], {1: raw})
    saved = stage.s0.shelf_record("old", "文字",
                                   {"文字": [{"文字": "400×500", "bbox_pt": raw.words[-1]["bbox"]}]},
                                   "S0 0-3", "3-5", "表の先読み", "表の先読み", "p1",
                                   [0, 0, 200, 120], [])
    records, questions, updated = stage._compare_shelves([saved], result["records"])
    assert questions and records[0]["値"]["競合"][0]["後の読み"] == "300×500"
    assert updated["old"]["仮置き"]["最初の読み"] == saved["仮置き"]["最初の読み"]


def test_audit_thickness_without_a_positioned_independent_measurement_cannot_be_confirmed():
    shape = {"番号": "s", "種類": "スラブ", "床の階": "1階", "頁": "p1"}
    out = stage.thicknesses([shape], [], [], answers={
        "Q-s-thickness": {"寸法_mm": 15000, "単位": "mm", "根拠": "確認済み"},
    })
    assert out["採用"]["s"]["状態"] == "不明"
    assert out["questions"][0]["状態"] == "開いている"
