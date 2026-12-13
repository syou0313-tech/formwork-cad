"""同じ文の件数、記録順の抽出と部材の問いへのリンクを通して確かめる。"""
from test_harness_v2_pipeline_view import building, human_question, record, run_view, stages


def test_limit_by_stage_and_text_uses_linked_then_original_record_order(tmp_path):
    saved = stages()
    mark = record("S4-mark", "伏図の符号と位置", {"符号": "B1", "種類": "大梁"})
    saved[4].update({"records": [mark], "符号": [mark]})
    saved[3]["records"] = [record("S3-section", "断面", {})]
    # 番号順とは逆。最後の1件だけ行に結び付く。元の全件は200件・2 MBの両方を超える。
    items = []
    for i in reversed(range(202)):
        q = human_question(f"Q-S3-{i:03d}", mark["番号"] if i == 0 else "S3-section")
        q["理由"] = "a" * 12000
        items.append(q)
    saved[3]["questions"] = items.copy()
    # 後段に複製があっても、最初に読んだ問いどうしの順序を保つ。
    saved[8]["questions"] = [items[0]]
    for i in range(2):
        rid = f"S4-other-{i}"
        saved[4]["records"].append(record(rid, "確認", {}))
        saved[4]["questions"].append({**human_question(f"Q-{rid}", rid), "段": "S4"})
    saved[3]["questions"].append({**human_question("Q-S3-another", "S3-section"), "問い": "別の問い"})
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    counts = view["数"]
    assert counts["束ねる前の開いている問い"] == counts["今答えられる問い"] == counts["開いている問い"] == 205
    assert counts["今答えられる段ごとの件数"] == {"S3": 203, "S4": 2}
    assert counts["判定できなかった問い"] == counts["上流の答え待ち"] == counts["人に聞く物ではない候補"] == 0
    assert counts["多すぎる"] is None
    assert counts["問いの文ごとの件数"] == [
        {"段": "S3", "問いの文": items[0]["問い"], "件数": 202, "一覧に入れた件数": 20},
        {"段": "S4", "問いの文": items[0]["問い"], "件数": 2, "一覧に入れた件数": 2},
        {"段": "S3", "問いの文": "別の問い", "件数": 1, "一覧に入れた件数": 1},
    ]
    selected = [q["番号"] for q in view["問い"] if q["段"] == "S3" and q["問いの文"] == items[0]["問い"]]
    linked = items[-1]["番号"]
    assert view["行"][0]["先に答える問い"] == [linked]
    assert selected == [linked, *(q["番号"] for q in items[:19])]


def test_all_required_row_links_survive_group_limit(tmp_path):
    saved = stages()
    mark = record("S4-mark", "伏図の符号と位置", {"符号": "B1", "種類": "大梁"})
    saved[4].update({"records": [mark], "符号": [mark]})
    saved[3]["records"] = [record("S3-section", "断面", {})]
    qs = [human_question(f"Q-S3-{i}", "S3-section" if i < 5 else "S4-mark") for i in range(27)]
    for q in qs:
        q["手"] = "3-9"  # 同じ記録への同じ問いでも束ねない手で、上限を越える行の案内を確かめる。
    saved[3]["questions"] = qs
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    row, = view["行"]
    assert set(row["先に答える問い"]) == {q["番号"] for q in qs[5:]} == {q["番号"] for q in view["問い"]}
    assert all(q["答えると決まる行"] == [row["番号"]] for q in view["問い"])
    assert view["数"]["問いの文ごとの件数"] == [
        {"段": "S3", "問いの文": qs[0]["問い"], "件数": 27, "一覧に入れた件数": 22}]


def test_unknown_review_reference_has_a_reason_instead_of_a_link(tmp_path):
    saved = stages()
    qid = "Q-S4-synthetic-review-1"
    mark = record("S4-mark", "伏図の符号と位置", {"符号": "B1", "種類": "大梁"}, question=qid)
    saved[4].update({"records": [mark], "符号": [mark]})
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    row, = view["行"]
    assert row["先に答える問い"] == view["問い"] == []
    assert any(qid in reason for reason in row["決まらない理由"])


def test_shared_answer_keeps_individual_ready_count(tmp_path):
    proc, view = run_view(tmp_path, building())
    assert proc.returncode == 0, proc.stderr
    assert view["問い"][0]["受け持つ問いの件数"] == view["数"]["絞り方"]["一覧の問いが受け持つ問い"] == 2
    assert view["数"]["問いの文ごとの件数"] == [
        {"段": "S3", "問いの文": "断面を確認してください", "件数": 2, "一覧に入れた件数": 1}]


def test_review_group_uses_the_recorded_item_for_each_member(tmp_path):
    saved = stages()
    parent = "Q-S4-review-items"
    items = [dict(human_question(f"Q-item-{i}", "確認"), 段="S4") for i in range(2)]
    marks = [record(f"S4-mark-{i}", "伏図の符号と位置", {"符号": f"G{i}", "種類": "大梁"},
                    question=parent) for i in range(3)]
    marks[0]["項目の問いの番号"] = items[0]["番号"]
    marks[0]["値"]["先に確かめる問い"] = [parent]
    items[1]["対象の記録"] = [marks[1]["番号"]]
    saved[4].update(符号=marks, records=marks, questions=[{"番号": parent, "項目": items}])
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    first, second, unresolved = view["行"]
    assert first["先に答える問い"] == [items[0]["番号"]]
    assert second["先に答える問い"] == [items[1]["番号"]]
    assert all(parent not in reason for row in (first, second) for reason in row["決まらない理由"])
    assert unresolved["先に答える問い"] == []
    assert any(parent in reason and "項目" in reason for reason in unresolved["決まらない理由"])
