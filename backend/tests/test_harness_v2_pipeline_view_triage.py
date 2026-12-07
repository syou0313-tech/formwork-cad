"""人に先に見せる問いを絞る（L6・完成条件2）: 同じ答えの束ね、数量に効く順、親の答えに頼る子の後回し。"""
import json
from pathlib import Path

from src.services.harness_v2 import answer_loop as service
from src.services.harness_v2.pipeline_view import spread_bundled_answers
from test_harness_v2_pipeline_view import human_question, record, run_view, stages


def _mark(number, symbol, floor="基礎", **extra):
    return record(number, "伏図の符号と位置", {"符号": symbol, "種類": "基礎梁", "階識別子": floor, **extra})


def _section_question(number, target):
    q = human_question(number, target)
    q.update(手="3-2", 問い="この符号の断面を教えてください", 候補=["リストの型どおり"])
    return q


def _with_marks(marks, questions):
    saved = stages()
    saved[4].update(records=marks, 符号=marks)
    saved[3]["questions"] = questions
    return saved


def _breakdown_holds(counts):
    split = counts["絞り方"]
    assert split["今答えられる問い"] == counts["今答えられる問い"]
    assert split["今答えられる問い"] == (split["一覧の問いが受け持つ問い"] + split["後に回した問い"]
                                   + split["同じ文の上限で一覧に入れなかった問い"])


def test_same_symbol_section_questions_are_one_entry_and_keep_every_number(tmp_path):
    marks = [_mark("S4-a", "FG1"), _mark("S4-b", "FG1"), _mark("S4-c", "FG1"), _mark("S4-d", "FG2")]
    questions = [_section_question(f"Q-S3-{m['番号']}-section", m["番号"]) for m in marks]
    proc, view = run_view(tmp_path, _with_marks(marks, questions))
    assert proc.returncode == 0, proc.stderr
    listed = {q["番号"]: q for q in view["問い"]}
    assert set(listed) == {"Q-S3-S4-a-section", "Q-S3-S4-d-section"}
    first = listed["Q-S3-S4-a-section"]
    assert first["束ねた問い"] == ["Q-S3-S4-b-section", "Q-S3-S4-c-section"]
    assert "FG1" in first["束ねた理由"] and "リストの一行" in first["束ねた理由"]
    assert "束ねた問い" not in listed["Q-S3-S4-d-section"]
    assert "手" not in first and "符号" not in first and "対象" not in first
    counts = view["数"]
    assert counts["人に見せる問い"] == 2
    assert counts["今答えられる問い"] == 4  # 束ねても未回答の数は減らさない
    assert counts["絞り方"]["束"] == 1 and counts["絞り方"]["束に入れて一覧から外した問い"] == 2
    assert counts["絞り方"]["束ねた理由ごとの件数"] == {"同じ符号の断面はリストの一行で決まる": 2}
    assert counts["今答えられる問いの段・型・状態ごとの件数"] == [
        {"段": "S3", "入力の型": "I3", "状態": "開いている", "件数": 4}]
    _breakdown_holds(counts)
    # 束に入れた問いの行も、代表の問いへ案内し、未回答のまま不明に残る。
    rows = {r["符号"]: [] for r in view["行"]}
    for row in view["行"]:
        rows[row["符号"]].append(row)
        assert row["状態"] == "不明"
    assert all(r["先に答える問い"] == ["Q-S3-S4-a-section"] for r in rows["FG1"])
    assert len(rows["FG1"]) == 3
    assert set(first["答えると決まる行"]) == {r["番号"] for r in rows["FG1"]}


def test_questions_that_differ_by_place_are_not_bundled(tmp_path):
    marks = [_mark("S4-a", "FG1"), _mark("S4-b", "FG1"), _mark("S4-c", "FG1", floor="1階"),
             _mark("S4-e", "FG1"), _mark("S4-f", "FG1")]
    questions = [_section_question("Q-a", "S4-a"), _section_question("Q-c", "S4-c")]
    # 長さ（梁の端）は同じ符号でも場所ごとに違うため束ねない。
    for number in ("S4-b", "S4-e"):
        q = human_question(f"Q-{number}-end", number)
        q.update(手="6-3", 入力の型="I1", 問い="この梁の内法の長さを mm で入力してください", 候補=[])
        questions.append(q)
    # 符号の無い記録を指す問いは、同じ符号とは言えないので束ねない。
    saved = _with_marks(marks, questions)
    saved[3]["records"] = [record("S3-x", "断面", {}), record("S3-y", "断面", {})]
    saved[3]["questions"] += [_section_question("Q-x", "S3-x"), _section_question("Q-y", "S3-y")]
    # 選ぶ候補が違えば一つの答えで済むとは言えない。
    other = _section_question("Q-f", "S4-f")
    other["候補"] = ["別の型"]
    saved[3]["questions"].append(other)
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    assert len(view["問い"]) == 7 == view["数"]["人に見せる問い"]
    assert not any("束ねた問い" in q for q in view["問い"])
    assert view["数"]["絞り方"]["束"] == 0
    _breakdown_holds(view["数"])


def _quantities(saved, areas):
    """面積が違う仮の数量の行を、それぞれ一つの問いに結ぶ。"""
    for i, area in enumerate(areas):
        symbol, mark_id, member_id = f"G{i}", f"S4-m{i}", f"S6-b{i}"
        mark = _mark(mark_id, symbol)
        saved[4].setdefault("符号", []).append(mark)
        saved[4]["records"].append(mark)
        member = record(member_id, "梁の形", {"符号": symbol, "種類": "基礎梁", "階識別子": "基礎", "長さ_mm": 5000},
                        state="仮", refs=[mark_id])
        saved[6].setdefault("梁", []).append(member)
        saved[6]["records"].append(member)
        qid = f"Q-S6-{i}-end"
        q = human_question(qid, member_id)
        q.update(段="S6", 手="6-3", 入力の型="I1", 問い="この梁の端を確かめてください", 候補=[])
        saved[6]["questions"].append(q)
        amount = record(f"S11-q{i}", "部材の積算数量", {
            "部材の記録": member_id, "符号": symbol, "種類": "基礎梁", "階識別子": "基礎", "㎡": area, "m³": 1.0,
            "計算の根拠": [f"側面 2×5.000×{area / 10:.3f} = {area} m²", "体積 1×1×1 = 1.0 m³"],
        }, state="仮", source="検算", refs=[member_id, mark_id], question=qid, reason="端を確認中")
        saved[11].setdefault("数量", []).append(amount)
        saved[11]["records"].append(amount)


def test_questions_are_ordered_by_the_provisional_area_they_hold(tmp_path):
    saved = stages()
    _quantities(saved, [3.0, 12.5, 7.0])
    # 行に結ばない問いは、行を止めている問いの後ろ。
    saved[3]["records"] = [record("S3-free", "断面", {})]
    saved[3]["questions"] = [_section_question("Q-S3-free", "S3-free")]
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    order = [q["番号"] for q in view["問い"]]
    assert order == ["Q-S6-1-end", "Q-S6-2-end", "Q-S6-0-end", "Q-S3-free"]
    effect = view["問い"][0]["数量に効く"]
    assert effect == {"確定を止めている行": 1, "仮の面積_㎡": 12.5, "後に回した問い": 0, "先に答える": True}
    assert view["問い"][-1]["数量に効く"]["先に答える"] is False
    assert view["数"]["先に答える問いの件数"] == 3
    assert view["数"]["人に見せる問い"] == 4
    assert view["数"]["状態ごとの行"]["仮"] == 3  # 並べ替えで行の状態は変えない
    _breakdown_holds(view["数"])


def _follow(saved, parent, children):
    """第10段が親の問いに「後ろの問いの候補」を並べた記録。"""
    copy = next(q for q in saved[3]["questions"] if q["番号"] == parent)
    saved[10]["questions"].append({**copy, "後ろの問いの候補": children})


def test_child_question_waits_behind_its_parent_and_rows_point_to_the_parent(tmp_path):
    saved = stages()
    saved[3]["records"] = [record("S3-p", "断面", {}), record("S3-c", "断面", {}), record("S3-g", "断面", {})]
    mark = _mark("S4-mark", "FG7")
    saved[4].update(records=[mark], 符号=[mark])
    parent = _section_question("Q-parent", "S3-p")
    child = _section_question("Q-child", "S4-mark")
    grandchild = _section_question("Q-grandchild", "S3-g")
    for q in (child, grandchild):
        q["手"] = "3-9"  # 束ねない手
    saved[3]["questions"] = [parent, child, grandchild]
    _follow(saved, "Q-parent", ["Q-child"])
    _follow(saved, "Q-child", ["Q-grandchild"])
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    assert [q["番号"] for q in view["問い"]] == ["Q-parent"]
    assert view["問い"][0]["数量に効く"]["後に回した問い"] == 1
    split = view["数"]["絞り方"]
    assert split["後に回した問い"] == 2
    assert list(split["後に回した理由ごとの件数"].values()) == [2]
    row, = view["行"]
    assert row["先に答える問い"] == ["Q-parent"] and row["状態"] == "不明"
    _breakdown_holds(view["数"])


def test_questions_that_follow_each_other_are_both_kept(tmp_path):
    saved = stages()
    saved[3]["records"] = [record("S3-p", "断面", {}), record("S3-c", "断面", {})]
    saved[3]["questions"] = [_section_question("Q-one", "S3-p"), _section_question("Q-two", "S3-c")]
    _follow(saved, "Q-one", ["Q-two"])
    _follow(saved, "Q-two", ["Q-one"])
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    assert {q["番号"] for q in view["問い"]} == {"Q-one", "Q-two"}
    assert view["数"]["絞り方"]["後に回した問い"] == 0


def test_answer_to_the_bundle_is_spread_to_every_number():
    summary = {"問い": [{"番号": "Q-a", "束ねた問い": ["Q-b", "Q-c"]}, {"番号": "Q-d"}]}
    answers = {"Q-a": {"選んだ": "450×900"}, "Q-c": {"選んだ": "別"}, "Q-d": {"選んだ": "x"}}
    spread, conflicts = spread_bundled_answers(summary, answers)
    assert answers["Q-b"] == {"選んだ": "450×900"} and answers["Q-c"] == {"選んだ": "別"}
    assert spread == [{"番号": "Q-b", "代表の問い": "Q-a"}]
    assert conflicts and conflicts[0]["番号"] == "Q-c"


def test_answer_loop_saves_the_spread_answers(tmp_path):
    summary = {"問い": [{"番号": "Q-S7-foot-aa", "段": "S7", "問いの文": "F2（独立基礎）の厚さ",
                        "入力の型": "I1", "候補": [], "状態": "開いている",
                        "束ねた問い": ["Q-S7-foot-bb"]}], "行": []}
    report = service.run_answer_loop(Path("p.pdf"), tmp_path / "A", summary, {"Q-S7-foot-aa": "450"},
                                     run_command=lambda command: 0, scripts=Path("s"),
                                     heavy_lock=Path("lock"), through="S7")
    assert report["終了値"] == 0, report
    saved = json.loads((tmp_path / "A-人の答え.json").read_text(encoding="utf-8"))
    assert saved["Q-S7-foot-bb"] == saved["Q-S7-foot-aa"] == {"対象": "F2", "単位": "mm", "厚さ_mm": 450}
    assert report["束に配った答え"] == [{"番号": "Q-S7-foot-bb", "代表の問い": "Q-S7-foot-aa"}]


def _list_rows(rows):
    """断面リストの行（s3_lists の形: 階・適用図・部材の種類）を同じリスト頁に置き、行ごとに断面の問いを出す。"""
    saved = stages()
    records = [record(number, "リストの断面", {"符号": "G1", "部材の種類": "大梁", **value})
               for number, value in rows]
    saved[3]["records"] = records
    saved[3]["questions"] = [_section_question(f"Q-{r['番号']}", r["番号"]) for r in records]
    return saved


def _listed(tmp_path, saved):
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    _breakdown_holds(view["数"])
    return view


def test_list_rows_on_other_floors_are_not_bundled(tmp_path):
    view = _listed(tmp_path, _list_rows([("S3-g1-3f", {"階": "3階"}), ("S3-g1-2f", {"階": "2階"})]))
    assert len(view["問い"]) == 2 and view["数"]["絞り方"]["束"] == 0


def test_list_rows_for_other_drawings_are_not_bundled(tmp_path):
    view = _listed(tmp_path, _list_rows([("S3-a", {"階": "3階", "適用図": "A棟"}),
                                         ("S3-b", {"階": "3階", "適用図": "B棟"})]))
    assert len(view["問い"]) == 2 and view["数"]["絞り方"]["束"] == 0


def test_records_without_a_floor_are_not_bundled(tmp_path):
    view = _listed(tmp_path, _list_rows([("S3-x", {}), ("S3-y", {})]))
    assert len(view["問い"]) == 2 and view["数"]["絞り方"]["束"] == 0
    # 符号の欄だけで記録を指さない問いも、階が分からないので束ねない。
    saved = stages()
    for i in range(2):
        q = _section_question(f"Q-symbol-{i}", f"G1-{i}")
        q.update(符号=["G1"], 対象の記録=[])
        saved[3]["questions"].append(q)
    (tmp_path / "symbol").mkdir()
    view = _listed(tmp_path / "symbol", saved)
    assert len(view["問い"]) == 2 and view["数"]["絞り方"]["束"] == 0


def test_candidates_in_another_order_are_not_bundled(tmp_path):
    saved = _list_rows([("S3-a", {"階": "3階"}), ("S3-b", {"階": "3階"})])
    saved[3]["questions"][0]["候補"] = ["採る", "書き直す"]
    saved[3]["questions"][1]["候補"] = ["書き直す", "採る"]
    view = _listed(tmp_path, saved)
    assert len(view["問い"]) == 2 and view["数"]["絞り方"]["束"] == 0


def test_key_is_symbol_building_drawing_and_floor_as_recorded_in_decisions(tmp_path):
    """decisions.tsv の約束（符号・棟・図・階がすべて同じ時だけ束ねる）と実際の鍵が合う。"""
    same = {"階": "3階", "棟": "A", "適用図": "伏図1"}
    view = _listed(tmp_path, _list_rows([("S3-a", same), ("S3-b", same)]))
    assert len(view["問い"]) == 1 and view["問い"][0]["束ねた問い"] == ["Q-S3-b"]
    for i, (field, other) in enumerate((("棟", "B"), ("適用図", "伏図2"), ("階", "2階"), ("符号", "G2"))):
        folder = tmp_path / f"differ-{i}"
        folder.mkdir()
        saved = _list_rows([("S3-a", same), ("S3-b", {**same, field: other})])
        view = _listed(folder, saved)
        assert len(view["問い"]) == 2, field
    # 頁が違う（図の欄が無く頁で見分ける）時も束ねない。
    folder = tmp_path / "page"
    folder.mkdir()
    saved = _list_rows([("S3-a", same), ("S3-b", same)])
    saved[3]["records"][1]["根拠の位置"]["頁"] = "p2"
    assert len(_listed(folder, saved)["問い"]) == 2
