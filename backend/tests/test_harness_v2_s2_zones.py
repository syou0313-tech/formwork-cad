"""読取のハーネス v2 の S2 の 2-6〜2-9 工区（板 T-V2-S2・決定 30・D7 D29 D4 D9 D54 D59）。実際の AI は呼ばない
（判断する役は試験の中の関数）。図は test_harness_v2_s2 の作り方で 2-1〜2-5 を通してから渡す。"""
import pytest

from src.services.harness_v2 import s2_overlay as ov
from src.services.harness_v2 import s8_handoff
from src.services.harness_v2 import s2_zones as zn
from tests.test_harness_v2_s2 import plan, text
from tests.test_harness_v2_s2_overlay import item

SPLIT = {"境": [{"通り芯": "X2", "両側": ["1工区", "2工区"]}], "根拠": "工区図の赤線"}


def building():
    """X1〜X3（0・2000・4000 mm）を 2 枚の伏図でつなぐ。a は X1〜X2、b は X2〜X3 の図"""
    a = item(plan(x_names=("X1", "X2"), xs=(50, 70), decided=True, scale=100, number="S0-t-p1-f1"))
    b = item(plan(x_names=("X2", "X3"), xs=(50, 70), decided=True, scale=100, number="S0-t-p2-f1"), "テスト#p2")
    return ov.overlay([a, b])


def note_page(lines, page=5, number="S0-t-p5-f1"):
    texts = [text(t, 100, 20 + 5 * i) for i, t in enumerate(lines)]
    return {"page": page, "figures": [{"number": number, "kind": "notes", "data": {"texts": texts}}]}


class Judge:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, request):
        self.calls.append(request)
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def decided(overlaid, judge=None, sources=None, **answer):
    found = zn.zone_candidates(sources if sources is not None else [{"番号": "p9-zone-plan", "種類": "工区図", "頁": "p9",
                                                                     "見せる": "頁", "文字": ["1工区", "2工区"]}],
                               overlaid, judge)
    q = zn.confirm_question(found)
    return found, q, zn.answer_zone(q, {"選んだ": 0, **answer}, found["台帳"])


def test_sources_are_zone_plan_pages_and_paragraphs_around_the_word_in_notes():
    pages = [note_page(["一般事項", "施工計画", "工区割りを行うこと", "養生", "試験", "その他"]),
             {"page": 9, "figures": [{"number": "S0-t-p9-f1", "data": {"texts": [text("1工区", 50, 50), text("XA7", 60, 60)]}}]},
             {"page": 1, "figures": [{"number": "S0-t-p1-f1", "data": {"texts": [text("1階伏図", 50, 50)]}}]}]
    got = zn.zone_sources(pages, [{"page": 9, "役目": "工区図"}, {"page": 1, "役目": "床伏図・梁伏図"}])
    assert [s["種類"] for s in got] == ["注記", "工区図"]
    # 段落は「工区」の行と前後 2 行（最初と最後の行は入らない）
    assert got[0]["文字"] == ["一般事項", "施工計画", "工区割りを行うこと", "養生", "試験"]
    assert got[1]["文字"] == ["1工区", "XA7"] and got[1]["頁"] == "p9"


def test_note_paragraph_takes_lines_from_the_same_column_only():
    left = [text(t, 50, 20 + 5 * i, h=2.0) for i, t in enumerate(["注1", "工区割りを行う", "注3"])]
    right = [text(t, 200, 20 + 5 * i, h=2.0) for i, t in enumerate(["別の段1", "別の段2", "別の段3"])]
    page = {"page": 5, "figures": [{"number": "S0-t-p5-f1", "data": {"texts": left + right}}]}
    assert zn.zone_sources([page])[0]["文字"] == ["注1", "工区割りを行う", "注3"]


def test_no_zone_plan_nor_note_puts_one_whole_zone_as_the_candidate_and_asks_with_i3():
    overlaid = building()
    found = zn.zone_candidates([], overlaid)
    assert len(found["候補"]) == 1 and found["候補"][0]["境"] == [] and found["候補"][0]["工区"] == [zn.WHOLE]
    assert "工区図も工区の注記も無い" in found["候補"][0]["理由"]
    q = zn.confirm_question(found)
    assert q["手"] == "2-7" and q["入力の型"] == "I3" and q["問い"].startswith("工区は 1 つ（全体）でよさそう")
    assert q["候補"][-1] == zn.NONE_OF_THESE and q["状態"] == "開いている"
    got = zn.answer_zone(q, {"選んだ": 0}, found["台帳"])
    assert got["結果"] == "決まった" and got["工区"]["拾う工区"] == [zn.WHOLE] and got["工区"]["出どころ"] == "人"
    assert got["record"]["状態"] == "確定" and got["record"]["出どころ"] == "人" and "D7" in got["record"]["決まり"]
    ranges = zn.figure_ranges(overlaid, got["工区"])
    assert ranges["summary"]["範囲内"] == 2 and ranges["summary"]["範囲外"] == 0


def test_q4_boundary_on_a_ledger_grid_is_a_candidate_not_a_decision_until_a_person_confirms():
    overlaid = building()
    judge = Judge(SPLIT)
    found = zn.zone_candidates([{"番号": "p9-zone-plan", "種類": "工区図", "頁": "p9", "見せる": "頁", "文字": []}],
                               overlaid, judge)
    first = found["候補"][0]
    assert first["境"][0]["通り芯"] == "X2" and first["境"][0]["軸"] == "X" and first["境"][0]["位置_mm"] == 2000.0
    assert first["工区"] == ["1工区", "2工区"] and first["出どころ"] == "AI:Q4"
    assert found["候補"][-1]["境"] == []   # 人が否んだ時の受け皿
    # 選択肢は通り芯の台帳の名前（Q4.json の choices）
    assert judge.calls[0]["型"] == "Q4" and "X3" in judge.calls[0]["選択肢"] and judge.calls[0]["役"] == "判断する役"
    rec = found["records"][0]
    assert rec["状態"] == "仮" and rec["出どころ"] == "AI:Q4" and rec["AI の答え"] == SPLIT and "D7" in rec["決まり"]
    q = zn.confirm_question(found)
    assert q["問い"].startswith("工区は X2 で分かれていそう。合っている？")
    assert [s["欄"] for s in q["同じ画面の問い"]] == ["拾う工区", "境の部材"]


def test_broken_q4_shape_is_asked_again_once_then_used():
    judge = Judge({"境": "X2"}, SPLIT)
    found = zn.zone_candidates([{"番号": "n1", "種類": "注記", "頁": "p5", "見せる": "段落", "文字": ["工区"]}],
                               building(), judge)
    assert len(judge.calls) == 2 and judge.calls[1]["試行"] == 2
    assert found["候補"][0]["境"][0]["通り芯"] == "X2"
    assert [t["形"] for t in found["ai"][0]["試行"]][1] == "通った"


def test_q4_grid_not_in_the_ledger_is_reread_once_with_q11_then_falls_back_to_one_whole_zone():
    judge = Judge({"境": [{"通り芯": "XA7", "両側": ["1工区", "2工区"]}], "根拠": "赤線"})
    found = zn.zone_candidates([{"番号": "n1", "種類": "注記", "頁": "p5", "見せる": "段落", "文字": ["工区"]}],
                               building(), judge)
    assert [c["型"] for c in judge.calls] == ["Q4", "Q11"] and judge.calls[1]["元の型"] == "Q4"
    assert [c["境"] for c in found["候補"]] == [[]]   # after.json の通らない時: 全体を候補にして人に確かめる
    rec = found["records"][0]
    assert rec["確かめ"] == "通らない" and rec["状態"] == "不明" and "台帳に無い" in rec["理由"]


def test_q4_not_written_answer_is_recorded_and_whole_is_the_candidate():
    found = zn.zone_candidates([{"番号": "n1", "種類": "注記", "頁": "p5", "見せる": "段落", "文字": ["打込み工区ごと"]}],
                               building(), Judge({"境": "書かれていない", "根拠": "施工の注意だけ"}))
    assert [c["境"] for c in found["候補"]] == [[]] and found["records"][0]["値"]["結果"] == "書かれていない"


def test_without_a_judge_the_note_is_unread_not_written_off():
    found = zn.zone_candidates([{"番号": "n1", "種類": "注記", "頁": "p5", "見せる": "段落", "文字": ["工区"]}], building())
    rec = found["records"][0]
    assert rec["値"]["結果"] == "呼んでいない" and "未読" in rec["理由"] and rec["状態"] == "不明"
    assert found["summary"]["AI に聞かなかった資料"] == 1 and "未読" in found["候補"][0]["理由"]


def test_off_grid_boundary_is_kept_and_mentioned_in_the_person_question():
    found = zn.zone_candidates([{"番号": "n1", "種類": "注記", "頁": "p5", "見せる": "段落", "文字": ["工区"]}], building(),
                               Judge({"境": [{"通り芯": "通り芯に無い", "両側": ["A", "B"]}], "根拠": "斜めの線"}))
    assert found["summary"]["通り芯に無い境"] == 1 and [c["境"] for c in found["候補"]] == [[]]
    assert "通り芯の上に無い境が 1 件" in zn.confirm_question(found)["問い"]


def test_answers_that_do_not_fit_are_returned_for_retyping_not_silently_dropped():
    overlaid = building()
    found = zn.zone_candidates([{"番号": "n1", "種類": "注記", "頁": "p5", "見せる": "段落", "文字": []}], overlaid,
                               Judge(SPLIT))
    q = zn.confirm_question(found)
    book = found["台帳"]
    assert zn.answer_zone(q, {"選んだ": 9}, book)["結果"] == "打ち直し"
    # 境のある候補は、境の部材を入れる工区を決めないと決まらない（D29）
    assert zn.answer_zone(q, {"選んだ": 0, "拾う工区": ["1工区"]}, book)["結果"] == "打ち直し"
    assert zn.answer_zone(q, {"選んだ": 0, "拾う工区": ["3工区"], "境の部材": "1工区"}, book)["結果"] == "打ち直し"
    bad = {"選んだ": zn.NONE_OF_THESE, "境": [{"通り芯": "X9", "両側": ["A", "B"]}], "拾う工区": ["A"], "境の部材": "A"}
    assert zn.answer_zone(q, bad, book)["結果"] == "打ち直し"
    typed = {"選んだ": zn.NONE_OF_THESE, "境": [{"通り芯": "X3", "両側": ["A", "B"]}], "拾う工区": ["A"], "境の部材": "B"}
    got = zn.answer_zone(q, typed, book)
    assert got["結果"] == "決まった" and got["工区"]["境"][0]["位置_mm"] == 4000.0 and got["工区"]["出どころ"] == "人"


def test_members_on_the_boundary_go_to_the_one_chosen_zone_others_by_side_crossing_is_both():
    overlaid = building()
    _, _, got = decided(overlaid, Judge(SPLIT), 拾う工区=["1工区"], 境の部材="1工区")
    zone = got["工区"]
    members = [{"番号": "C1", "種類": "柱", "点": [[2000, 0]]},             # 境 X2 の上の柱
               {"番号": "W1", "種類": "壁", "点": [[2005, 0], [1995, 3000]]},  # 境に沿う壁（20 mm 以内）
               {"番号": "G1", "種類": "梁", "点": [[0, 0], [2000, 0]]},       # 端が境に届く梁は 1工区
               {"番号": "G2", "種類": "梁", "点": [[2000, 3000], [4000, 3000]]},  # 2工区（拾う工区の外）
               {"番号": "G3", "種類": "梁", "点": [[1000, 0], [3000, 0]]},     # 境をまたぐ
               {"番号": "G4", "種類": "梁", "点": [[None, 0], [3000, 0]]}]     # 位置が決まらない
    res = zn.assign_members(members, zone)
    m = res["members"]
    assert m["C1"]["結果"] == "拾う" and m["C1"]["工区"] == "1工区" and m["C1"]["境の上"]
    assert m["W1"]["境の上"] and m["W1"]["工区"] == "1工区"
    assert m["G1"]["結果"] == "拾う" and not m["G1"].get("境の上")
    assert m["G2"]["結果"] == "外す" and m["G2"]["工区"] == "2工区"
    assert m["G3"]["結果"] == "両方の候補" and m["G3"]["工区"] == ["1工区", "2工区"]
    assert m["G4"]["結果"] == "止めて聞く" and res["questions"][0]["入力の型"] == "I3"
    rec = next(r for r in res["records"] if r["番号"] == "S2-C1-zone")
    assert "D29" in rec["決まり"] and rec["状態"] == "確定"
    assert rec["値"]["部材の番号"] == "C1" and rec["値"]["境の通り芯"] == "X2"
    assert res["summary"]["境の上"] == 2 and res["summary"]["両方の候補"] == 1


def test_boundary_member_without_a_default_zone_stops_and_asks():
    zone = {"状態": "確定", "境": [{"通り芯": "X2", "軸": "X", "位置_mm": 2000.0, "両側": ["A", "B"]}], "工区": ["A", "B"],
            "拾う工区": ["A"], "境の部材": None}
    res = zn.assign_members([{"番号": "C1", "種類": "柱", "点": [[2000, 0]]}], zone)
    assert res["members"]["C1"]["結果"] == "止めて聞く" and res["questions"][0]["手"] == "2-8"


def test_before_the_person_confirms_members_and_figures_wait_for_the_zone():
    overlaid = building()
    res = zn.assign_members([{"番号": "C1", "種類": "柱", "点": [[0, 0]]}], None)
    assert res["members"]["C1"]["結果"] == "工区待ち" and res["members"]["C1"]["問い"] == zn.CONFIRM_NUMBER
    ranges = zn.figure_ranges(overlaid, None)
    assert ranges["summary"]["工区待ち"] == 2


def test_figure_only_in_the_other_zone_is_marked_out_of_range_and_unplaced_figures_are_kept():
    overlaid = building()
    _, _, got = decided(overlaid, Judge(SPLIT), 拾う工区=["1工区"], 境の部材="1工区")
    spans = {"S0-t-p1-f1-place": [0, 1990], "S0-t-p2-f1-place": [2030, 5000]}
    for row in overlaid["records"]:
        if row["番号"] in spans:
            row["値"]["描画の範囲_mm"] = {"X": spans[row["番号"]]}
    ranges = zn.figure_ranges(overlaid, got["工区"])
    assert ranges["figures"]["S0-t-p1-f1"]["結果"] == "範囲内"
    out = ranges["figures"]["S0-t-p2-f1"]
    assert out["結果"] == "範囲外" and out["印"].startswith("範囲外") and out["工区"] == ["2工区"]
    assert ranges["summary"]["範囲外の印"] == 1
    rec = next(r for r in ranges["records"] if r["番号"] == "S0-t-p2-f1-zone")
    assert rec["状態"] == "確定" and "D4" in rec["決まり"]
    # 位置の決まっていない図は外さない（分からない）
    overlaid["figures"]["S0-t-p3-f1"] = {"結果": "縮尺待ち"}
    again = zn.figure_ranges(overlaid, got["工区"])
    assert again["figures"]["S0-t-p3-f1"]["結果"] == "分からない"



def test_zone_scope_keeps_overhang_on_the_picked_side():
    overlaid = building()
    _, _, got = decided(overlaid, Judge(SPLIT), 拾う工区=["1工区"], 境の部材="1工区")
    placement = next(row for row in overlaid["records"] if row["番号"] == "S0-t-p2-f1-place")
    placement["値"]["描画の範囲_mm"] = {"X": [1900, 5000]}
    assert zn.figure_ranges(overlaid, got["工区"])["figures"]["S0-t-p2-f1"]["結果"] == "範囲内"


@pytest.mark.parametrize("separate_zones", [False, True])
def test_whole_scope_uses_confirmed_zone_record_without_placement(separate_zones):
    overlaid = building()
    found = zn.zone_candidates([], overlaid)
    answer = {"選んだ": 0}
    if separate_zones:
        answer = {"選んだ": zn.NONE_OF_THESE, "境": [{"通り芯": zn.NOT_ON_GRID, "軸": "X", "位置_mm": 2000,
                   "両側": ["東", "西"]}], "拾う工区": ["東", "西"], "境の部材": "東"}
    confirmed = zn.answer_zone(zn.confirm_question(found), answer, found["台帳"])
    ranges = zn.figure_ranges({"figures": {"unplaced": {"結果": "保留"}}, "records": []}, confirmed["工区"])
    scope, = ranges["records"]

    assert scope["状態"] == "確定" and scope["値"]["結果"] == "範囲内"
    assert scope["頼った値"] == [confirmed["record"]["番号"]]
    assert s8_handoff.evidence_index([scope], {"S2-zone": confirmed["record"]})["見つからない記録"] == {}


def test_selected_scope_waits_when_only_the_in_memory_coordinates_remain():
    overlaid = building()
    _, _, confirmed = decided(overlaid, Judge(SPLIT), 拾う工区=["1工区"], 境の部材="1工区")
    number = "S0-t-p2-f1"
    overlaid["figures"][number]["描画の範囲_mm"] = {"X": [2030, 5000]}
    overlaid["records"] = [row for row in overlaid["records"] if row["番号"] != f"{number}-place"]
    ranges = zn.figure_ranges(overlaid, confirmed["工区"])
    scope = next(row for row in ranges["records"] if row["番号"] == f"{number}-zone")

    assert scope["状態"] == "不明" and scope["値"]["結果"] == "分からない"
    assert scope["頼った値"] == [confirmed["record"]["番号"]]
    assert "印" not in ranges["figures"][number]


def test_non_grid_zone_boundary_accepts_a_measured_building_coordinate():
    proposal = zn.zone_candidates([], building())
    q = zn.confirm_question(proposal)
    answer = {"選んだ": zn.NONE_OF_THESE, "境": [{"通り芯": zn.NOT_ON_GRID, "軸": "X", "位置_mm": 1600,
                                                      "両側": ["東", "西"]}], "拾う工区": ["東"], "境の部材": "東"}
    result = zn.answer_zone(q, answer, proposal["台帳"])
    assert result["結果"] == "決まった"
    assert zn.zones_of_point(result["工区"], (1500, 0)) == ["東"]
