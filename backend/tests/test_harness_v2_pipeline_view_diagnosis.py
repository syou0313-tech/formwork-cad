"""合成した段を入力し、件数、確認先、表示する理由と誤警告の有無を確認する。"""
from io import BytesIO

from reportlab.pdfgen.canvas import Canvas

from src.api.reading_v2_view import _png
from test_harness_v2_pipeline_view import BOX, building, human_question, record, run_view, stages


def view_of(tmp_path, saved):
    process, view = run_view(tmp_path, saved)
    assert process.returncode == 0, process.stderr
    return view


def test_marks_before_member_creation_and_unresolved_support(tmp_path):
    saved = stages()
    marks = [record(f"S4-mark-{i}", "伏図の符号と位置", {"符号": f"C{i}", "種類": "柱"}) for i in range(4)]
    marks[2]["値"]["対象外"] = True
    marks[3]["仮置き"] = {"行き先": "参考として残した（人の確認）"}
    saved[4].update(符号=marks, records=marks)
    wait = record("S5-wait", "支え符号の交点待ち", {"符号": "C1", "探索結果": "交点待ち"},
                  refs=["S4-mark-1"], question="Q-wait", state="不明")
    saved[5].update(records=[wait], questions=[{**human_question("Q-wait", "S5-wait"), "段": "S5"}])
    view = view_of(tmp_path, saved)
    rows = {r["符号"]: r for r in view["行"]}
    assert view["数"]["読取診断の件数"] == {"部材と結べない符号": 1, "支えの位置": 1}
    assert view["数"]["読取診断のある行"] == 2
    assert rows["C0"]["読取診断"][0]["段"] == "S4"
    assert rows["C1"]["読取診断"][0]["段"] == "S5"
    assert rows["C1"]["場所"]["bbox_紙pt"] == BOX
    assert rows["C1"]["先に答える問い"] == ["Q-wait"]
    assert not any(r["数式"]["面積"] for r in rows.values())


def test_missing_beam_support_and_heights_are_counted_once_per_row(tmp_path):
    saved = building()
    ends = record("S5-ends", "梁端と支えの照合", {
        "符号": "FG2", "両端の支え": {"始端": "S5-a", "終端": None}, "内法の長さ_mm": None,
    }, state="不明", refs=["S4-mark-2"])
    saved[5]["梁"] = [ends]
    saved[6]["梁"][1]["頼った値"].append("S5-ends")
    saved[6]["梁"][1]["値"]["両端の接続"] = ["S5-a", None]
    saved[7]["梁の高さ"][0]["状態"] = "不明"
    saved[11]["数量"][1]["不足した欄"] = ["S7 柱の高さ_mm", "S7 柱下端_階相対_mm"]
    saved[11]["数量"][1]["値"]["根拠が無い記録"] = ["欠落", "別の欠落"]
    view = view_of(tmp_path, saved)
    rows = {r["符号"]: r for r in view["行"]}
    assert rows["FG1"]["読取診断"] == []
    issues = rows["FG2"]["読取診断"]
    assert {d["項目"]: d["段"] for d in issues} == {"梁の支え": "S6", "高さ": "S7", "根拠の欠落": "S11"}
    assert all(d["理由"] and d["次の操作"] for d in issues)
    assert view["数"]["読取診断のある行"] == 1
    assert view["数"]["読取診断の件数"] == {"梁の支え": 1, "高さ": 1, "根拠の欠落": 1}
    assert view["数"]["面積"] == {"確定": 7, "仮": 7}


def test_provisional_faces_leave_one_layout_diagnosis_and_keep_quantity_provisional(tmp_path):
    saved = building()
    member = saved[6]["梁"][1]
    member["値"].update({
        "両端の支え": {"始端": "S5-a", "終端": "S5-b"}, "両端の接続": [None, None],
        "内法の長さ_mm": 5000, "柱面で切った仮の長さ_mm": 5000, "区分の配置待ち": True,
    })
    saved[11]["数量"][1]["不足した欄"] = ["S6 接続部材の記録"]
    view = view_of(tmp_path, saved)
    row = next(r for r in view["行"] if r["符号"] == "FG2")
    issue, = row["読取診断"]
    assert issue["項目"] == "梁の区分・配置" and issue["段"] == "S6"
    assert "内法を仮に算出" in issue["理由"] and "接続" in issue["次の操作"]
    assert view["数"]["読取診断の件数"] == {"梁の区分・配置": 1}
    assert view["数"]["面積"] == {"確定": 7, "仮": 7}


def test_support_candidates_alone_do_not_imply_a_measured_face_or_confirmed_connection():
    from src.services.harness_v2.reading_diagnosis import shape_issues

    raw = {"対象": "梁の形", "状態": "仮"}
    value = {"両端の支え": {"始端": "a", "終端": "b"}, "両端の接続": ["a", None], "区分の配置待ち": True}
    assert shape_issues(raw, value) == ["梁の接続"]
    assert shape_issues(raw, {**value, "両端の支え": {"始端": "a", "終端": "a"}}) == ["梁の支え"]
    assert not shape_issues(raw, {**value, "両端の接続": ["a", "b"]})
    connected = {**value, "両端の接続": ["a", "b"], "接続の根拠": "原線と両端の面が一致"}
    assert shape_issues(raw, connected) == ["梁の配置"]


def test_normal_marks_support_and_bare_contours_have_no_diagnosis(tmp_path):
    saved = building()
    saved[6]["梁"][1]["値"]["両端の接続"] = ["S5-a", "S5-b"]
    view = view_of(tmp_path, saved)
    assert view["数"]["読取診断の件数"] == {}
    assert view["数"]["読取診断のある行"] == 0
    assert len(view["行"]) == 2 and len(view["数"]["行にしなかった記録"]) == 1


def test_unlisted_mark_unrouted_label_and_handoff_gaps(tmp_path):
    saved = stages()
    mark = record("S4-mark", "伏図の符号と位置", {"符号": "F1", "種類": "独立基礎"}, question="Q-hidden")
    saved[4]["records"] = [mark]
    pair = {"図": "p1", "線の対": [1, 2], "行き先": "質問", "行き先の候補": {}}
    saved[8]["records"] = [
        record("S8-plain", "線の対の行き先", pair, state="仮"),
        record("S8-linked", "線の対の行き先", {**pair, "符号": "B1"}, question="Q-line", state="仮"),
        record("S8-out", "線の対の行き先", {**pair, "行き先": "部材でない", "符号": "B2"}),
        record("S8-lost", "確定値の根拠の欠落", {"元の記録": "proof"}),
        record("S8-shelf", "棚の行き先", {"棚の記録": "shelf", "行き先": "後回し",
                                       "行き先の内訳": "行き先が決まらない"}, state="仮"),
    ]
    saved[8]["questions"] = [{**human_question("Q-line", "S8-linked"), "段": "S8"}]
    saved[8]["gate"] = {"手ごとの数": {"8-1": {"漏れの記録": ["a", "a", "S8-plain", "S8-out"]}}}
    saved[9]["gate"] = {"漏れの記録": ["b", "b"]}
    view = view_of(tmp_path, saved)
    assert view["行"] == [] and view["数"]["読取診断の件数"] == {}
    issues = view["数"]["行のない読取診断"]
    assert {(d["項目"], d["段"], d.get("問いの番号")): d["件数"] for d in issues} == {
        ("部材と結べない符号", "S4", None): 1, ("行き先不明", "S8", "Q-line"): 1,
        ("行き先不明", "S8", None): 1, ("未処理", "S8", None): 1,
        ("未処理", "S9", None): 1, ("根拠の欠落", "S8", None): 1,
    }
    assert [q["番号"] for q in view["問い"]] == ["Q-line"]
    unlisted_mark = next(d for d in issues if d["項目"] == "部材と結べない符号")
    assert unlisted_mark["対応箇所の例"] == [{"頁": 1, "符号": "F1"}]
    assert all("対応箇所の例" not in d for d in issues if d.get("問いの番号"))


def test_unlisted_location_examples_preserve_total_and_skip_conflicting_or_missing_locations(tmp_path):
    saved = stages()
    raw = [record(f"S4-mark-{i}", "伏図の符号と位置", {"符号": f"C{i}"}) for i in range(12)]
    duplicate = record("S4-repeat", "伏図の符号と位置", {"符号": "C0"})
    missing = record("S4-missing", "伏図の符号と位置", {"符号": "N1"})
    missing["根拠の位置"]["頁"] = None
    first = record("S4-clash", "伏図の符号と位置", {"符号": "N2"})
    second = {**first, "根拠の位置": {**first["根拠の位置"], "頁": "p2"}}
    saved[4]["records"] = [missing, first, second, duplicate, *raw]
    view = view_of(tmp_path, saved)

    item, = view["数"]["行のない読取診断"]
    assert item["件数"] == 15
    assert item["対応箇所の例"] == [{"頁": 1, "符号": f"C{i}"} for i in range(8)]


def test_removed_or_replaced_marks_and_resolved_shelves_are_not_issues(tmp_path):
    saved = stages()
    saved[4]["records"] = [
        record("S4-old", "伏図の符号と位置", {"符号": "F1"}),
        {**record("S4-first", "伏図の符号と位置", {"符号": "C1"}), "差し替え先": "S4-new"},
    ]
    saved[8]["records"] = [
        record("S8-shelf", "棚の行き先", {"棚の記録": "shelf", "行き先": "参考として残した"}),
        record("S8-line", "線の対の行き先", {"行き先": "部材", "部材の番号": "a"}),
    ]
    saved[10]["除いた記録"] = ["S4-old"]
    view = view_of(tmp_path, saved)
    assert view["数"]["行のない読取診断"] == []
    assert view["数"]["読取診断のある行"] == 0


def test_upstream_grid_only_when_open_with_padded_line_location(tmp_path):
    saved = stages()
    options = ["使う（名前を入力する）", "使わない"]
    line = [20, 30, 20, 300]
    for state in ("未回答", "回答済み", "確認済み", "質問なし"):
        rid, qid = f"S2-{state}", f"Q-{state}"
        saved[2]["records"].append(record(rid, "通り芯か確かめる線", {"端_紙pt": [[20, 30], [20, 300]]},
                                          state="確定" if state == "確認済み" else "不明", question=qid))
        if state != "質問なし":
            saved[2]["questions"].append({
                "番号": qid, "段": "S2", "手": "2-1", "入力の型": "I3", "対象": "図1", "記録": rid,
                "問い": "この線を通り芯に使いますか", "理由": "端の丸がない", "候補": options, "頁": "p1",
                "範囲_紙pt": line, "状態": "開いている", "答え": None})
    saved[10]["答えで閉じた問い"] = ["Q-回答済み"]
    view = view_of(tmp_path, saved)
    diagnosis, = view["数"]["行のない読取診断"]
    assert diagnosis["項目"] == "通り芯の確認" and diagnosis["段"] == "S2" and diagnosis["件数"] == 1
    assert diagnosis["問いの番号"] == "Q-未回答"
    crop = next(q["見せる図"] for q in view["問い"] if q["番号"] == "Q-未回答")
    assert crop["頁"] == 1 and crop["印"] == [[19, 30, 21, 300]]
    assert crop["範囲_紙pt"][0] < 20 < crop["範囲_紙pt"][2]
    pdf_bytes = BytesIO()
    canvas = Canvas(pdf_bytes, pagesize=(400, 400))
    canvas.line(20, 370, 20, 100)
    canvas.save()
    png, _ = _png(pdf_bytes.getvalue(), "questions", {"見せる図": crop})
    assert png.startswith(b"\x89PNG")


def test_grid_count_keeps_unlisted_and_routes_waiting_to_open_scale(tmp_path):
    saved = stages()
    scale = record("S0-scale", "縮尺", {}, state="不明", question="Q-scale")
    saved[0].update(records=[scale], questions=[
        {**human_question("Q-scale", "S0-scale"), "段": "S0", "手": "0-5", "問い": "縮尺はどれですか"}])
    for i in range(23):
        rid, qid = f"S2-grid-{i}", f"Q-grid-{i}"
        saved[2]["records"].append(record(rid, "通り芯か確かめる線", {}, state="不明", question=qid,
                                          refs=["S0-scale"] if i == 22 else []))
        saved[2]["questions"].append({**human_question(qid, rid), "段": "S2", "手": "2-1",
                                      "問い": "この線を通り芯に使いますか", "候補": ["使う（名前を入力する）", "使わない"]})
    view = view_of(tmp_path, saved)
    visible = {q["番号"] for q in view["問い"]}
    assert len(visible) == 21 and "Q-scale" in visible
    items = [d for d in view["数"]["行のない読取診断"] if d["項目"] == "通り芯の確認"]
    assert sum(d["件数"] for d in items) == 23
    assert sum(d["件数"] for d in items if not d.get("問いの番号")) == 2
    assert {d["問いの番号"] for d in items if "問いの番号" in d} == visible


def test_support_search_results_survive_as_grid_supports(tmp_path):
    saved = stages()
    expected = {"複数": "支えの位置", "見つからない": "支えの位置", "断面の問いが先": "断面",
                "符号が競合": "支えの符号の競合", "一つ": None, "人が位置を選択": None}
    for index, (result, issue) in enumerate(expected.items()):
        data = {"符号": f"C{index}", "種類": "柱"}
        mark = record(f"S4-mark-{index}", "伏図の符号と位置", data)
        support = record(f"S5-support-{index}", "交点の支え", {**data, "探索結果": result},
                         state="不明" if issue else "確定", refs=[mark["番号"]])
        amount = record(f"S11-quantity-{index}", "部材の積算数量", {**data, "部材の記録": support["番号"]}, state="不明")
        for stage, field, raw in ((4, "符号", mark), (5, "支え", support), (11, "数量", amount)):
            saved[stage].setdefault(field, []).append(raw)
            saved[stage]["records"].append(raw)
    view = view_of(tmp_path, saved)
    assert view["数"]["読取診断のある行"] == 4
    assert view["数"]["行のない読取診断"] == []
    assert {r["符号"]: [(d["段"], d["項目"]) for d in r["読取診断"]] for r in view["行"]} == {
        f"C{i}": [("S5", issue)] if issue else [] for i, issue in enumerate(expected.values())}


def test_intake_and_page_roles_keep_only_current_actionable_pages(tmp_path):
    saved = stages()
    saved[0]["gate"] = {"行き先の無い図": ["unrouted", "waiting", "resolved", "outside"],
                        "印の無い画像の頁": [1], "印の無い画像の部分": [1],
                        "取り出せない頁": [2, 3], "問いの無い取り出せない頁": [2]}
    saved[1]["gate"] = {"行き先の無い頁": [4, 4]}
    saved[1]["pages"] = [
        {"page": 4, "使う": True, "役目": None},
        {"page": 5, "使う": True, "役目": None},
        {"page": 6, "使う": False, "役目": None},
        {"page": 7, "使う": False, "役目": None, "版の保留": True},
        {"page": 8, "使う": True, "役目": "型枠に関係しない"},
        {"page": 9, "使う": True, "役目": None, "図名の問い": "name"},
        {"page": 10, "使う": True, "役目": None},
        {"page": 11, "使う": True, "役目": "伏図", "図": [{"s0": "unrouted", "読む": True, "縮尺の状態": "不明"}]},
        {"page": 12, "使う": True, "役目": "伏図", "図": [
            {"s0": "resolved", "読む": True, "縮尺の状態": "確定"},
            {"s0": "waiting", "読む": False, "答え待ち": "later"},
            {"s0": "outside", "読む": False, "役目": "型枠に関係しない"}]},
    ]
    saved[1]["questions"] = [
        {**human_question(f"role-{i}", "頁"), "段": "S1", "頁": i, "種類": "頁の役目", "問い": "どの図ですか"}
        for i in range(5, 11)]
    saved[10]["答えで閉じた問い"] = ["role-10"]
    view = view_of(tmp_path, saved)
    assert not view["行"]
    assert [(d["段"], d["項目"], d["件数"], d.get("対応箇所の例"), d.get("問いの番号"))
            for d in view["数"]["行のない読取診断"]] == [
        ("S0", "画像の扱い", 1, [{"頁": 1}], None),
        ("S0", "頁の取り出し", 1, [{"頁": 2}], None),
        ("S1", "頁の行き先", 1, [{"頁": 4}], None),
        ("S1", "頁の役目", 1, None, "role-5"),
        ("S0", "図の縮尺の行き先", 1, [{"頁": 11}], None)]
