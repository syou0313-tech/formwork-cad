"""保存した段の通常のファイルから、人が見る一棟の表示を作る。"""

import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "docs/verification/harness-v2-e2e/make_view.py"
FINGERPRINT = "1a" * 32
BOX = [10.0, 20.0, 18.0, 22.0]


def stages():
    return [
        {
            "原本の指紋": FINGERPRINT,
            "通しの測定": {"段": f"S{i}", "門": "仮で進める", "決まった": i, "全部": i + 3},
            "records": [], "questions": [],
        }
        for i in range(12)
    ]


def record(number, target, value, *, state="確定", source="線", refs=(), reason="記録で確認",
           question=None, box=BOX):
    return {
        "番号": number, "段": number.split("-")[0], "対象": target, "値": value, "状態": state,
        "理由": reason, "出どころ": source, "頼った値": list(refs), "問いの番号": question,
        "根拠の位置": {"頁": "p1", "bbox_mm": [100, 200, 180, 220], "紙の上の位置": {"bbox_pt": box}},
    }


def human_question(number, target):
    return {
        "番号": number, "段": "S3", "手": "3-2", "入力の型": "I3", "対象": target,
        "対象の記録": [target], "問い": "断面を確認してください", "理由": "断面の確認待ち",
        "頁": "p1", "見せる図": {"頁": "p1", "bbox_紙pt": BOX},
        "候補": ["採る", "書き直す"], "状態": "開いている", "答え": None,
    }


def building():
    saved = stages()
    section = record("S3-section", "人が確かめた断面", {"断面": {"幅_mm": 450, "せい_mm": 700}},
                     source="人", question="Q-S3-dimension")
    saved[3]["records"].append(section)
    height = record("S7-height-2", "梁の高さ", {"下端_階相対_mm": -750, "部材": "S6-beam-2"},
                    state="仮", source="仮の値", refs=["S6-beam-2"], reason="階に対する高さの確認待ち")
    saved[7]["梁の高さ"] = [height]
    saved[7]["records"].append(height)
    for i, state in [(1, "確定"), (2, "仮")]:
        symbol, mark_id, member_id = f"FG{i}", f"S4-mark-{i}", f"S6-beam-{i}"
        box = [v + i for v in BOX]
        mark = record(mark_id, "伏図の符号と位置", {
            "符号": symbol, "種類": "基礎梁", "階識別子": "基礎", "断面の記録": section["番号"],
            "通り芯の区間": {"通り": "Y1", "から": "X1", "まで": "X2"},
        }, source="文字", refs=[section["番号"]], box=box)
        saved[4].setdefault("符号", []).append(mark)
        saved[4]["records"].append(mark)
        member = record(member_id, "梁の形", {
            "符号": symbol, "種類": "基礎梁", "階識別子": "基礎", "長さ_mm": 5000,
            "底面の扱い": "include", "断面の記録": section["番号"],
            "拾い方": [{"項目": "底面", "採った扱い": "計上する", "既定": False}],
        }, state=state, refs=[mark_id, section["番号"]], box=box)
        saved[6].setdefault("梁", []).append(member)
        saved[6]["records"].append(member)
        question_id = f"Q-S3-member-{i}"
        saved[3]["questions"].append(human_question(question_id, member_id))
        reasons = ["側面 2×5.000×0.700 = 7.00 m²", "体積 0.450×0.700×5.000 = 1.575 m³"]
        amount = record(f"S11-quantity-{i}", "部材の積算数量", {
            "部材の記録": member_id, "符号": symbol, "種類": "基礎梁", "階識別子": "基礎",
            "㎡": 7.0, "m³": 1.575, "計算の根拠": reasons,
            "積算入力の根拠": {"下端_階相対_mm": height["番号"]} if i == 2 else {},
        }, state=state, source="検算", refs=[member_id, mark_id, section["番号"]], box=box,
            question=question_id if i == 2 else None, reason="高さを確認中" if i == 2 else "計算した")
        saved[11].setdefault("数量", []).append(amount)
        saved[11]["records"].append(amount)
    for i in range(2):
        number = f"S5-outline-{i}"
        reason = "塗りの輪郭を四角と判定できない"
        candidate = record(number, "支えの形", {}, state="不明", reason=reason)
        saved[5].setdefault("支え", []).append(candidate)
        saved[5]["records"].append(candidate)
        amount = record(f"S11-outline-{i}", "部材の積算数量", {
            "部材の記録": number, "符号": number, "種類": None,
            "㎡": None, "m³": None, "計算の根拠": [],
        }, state="不明", reason="部材の種類が未確認", refs=[number])
        saved[11]["数量"].append(amount)
        saved[11]["records"].append(amount)
    group = {
        **saved[3]["questions"][0], "番号": "Q-S10-group-demo",
        "項目": list(saved[3]["questions"]), "対象の記録": ["S6-beam-1", "S6-beam-2"],
        "質問の記録": "S10-question-Q-S10-group-demo",
    }
    saved[10]["questions"] = [group]
    saved[10]["records"] = [record(group["質問の記録"], "確認", {
        "原因の段": "S3", "対象の記録": group["対象の記録"],
        "元の問いの番号": [q["番号"] for q in group["項目"]], "元の問い": group["項目"],
    }, question=group["番号"])]
    return saved


def run_view(tmp_path, saved):
    source = tmp_path / "入力"
    source.mkdir()
    dest = tmp_path / "出力"
    dest.mkdir()
    for i, stage in enumerate(saved):
        if stage is not None:
            (source / f"S{i}.json").write_text(json.dumps(stage, ensure_ascii=False), encoding="utf-8")
    proc = subprocess.run([sys.executable, str(CLI), str(source), "--out", str(dest), "--commit", "deb0123"],
                          capture_output=True, text=True, check=False)
    path = dest / "表示用のまとめ.json"
    return proc, json.loads(path.read_bytes()) if path.exists() else None


def test_member_evidence_and_answer_groups(tmp_path):
    proc, view = run_view(tmp_path, building())
    assert proc.returncode == 0, proc.stderr
    assert view["原本の指紋"] == FINGERPRINT
    assert len(view["進み"]) == 12
    assert view["進み"][7] == {"段": "S7", "門": "仮で進める", "決まった": 7, "全部": 10}
    counts = view["数"]
    assert counts["区分ごとの行"] == {"基礎梁": 2}
    assert counts["状態ごとの行"] == {"確定": 1, "仮": 1, "不明": 0, "手拾い": 0}
    assert counts["面積"] == {"確定": 7, "仮": 7}
    assert counts["行にしなかった記録"] == [{"理由": "塗りの輪郭を四角と判定できない", "件数": 2}]
    assert counts["開いている問い"] == len(view["問い"]) == 1
    assert counts["今答えられる問い"] == counts["束ねる前の開いている問い"] == 2
    assert counts["多すぎる"] is None
    question, = view["問い"]
    assert question["入力の型"] == "I3"
    assert question["段"] == "S3"
    assert question["答え"] is None
    assert set(question["答えると決まる行"]) == {r["番号"] for r in view["行"]}
    rows = {row["符号"]: row for row in view["行"]}
    assert set(rows) == {"FG1", "FG2"}
    row = rows["FG2"]
    assert row["状態"] == "仮" and row["決まらない理由"]
    assert row["先に答える問い"] == [question["番号"]]
    assert row["場所"]["bbox_紙pt"] == [v + 2 for v in BOX]
    assert row["場所"]["通り芯の区間"] == {"通り": "Y1", "から": "X1", "まで": "X2"}
    by_value = {(r["値"], r["記録の番号"]): r for r in row["読んだ値"] if r["値"] is not None}
    assert by_value[450, "S3-section"]["出どころ"] == "人の答え"
    assert by_value[450, "S3-section"]["根拠の位置"]["bbox_紙pt"] == BOX
    assert by_value[-750, "S7-height-2"]["出どころ"] == "仮の値"
    assert row["数式"]["面積"]["値"] == 7
    assert "2×5.000×0.700" in row["数式"]["面積"]["式"]
    assert row["数式"]["体積"]["値"] == 1.575
    assert "0.450×0.700×5.000" in row["数式"]["体積"]["式"]
    assert "2×5.000×0.700" not in row["数式"]["体積"]["式"]
    assert {"項目": "底面", "採った扱い": "計上する", "既定": False} in row["拾い方"]


@pytest.mark.parametrize("count,length", [(201, 10), (1, 2_100_000)])
def test_overflow_preserves_all_questions_and_attributes_counts(tmp_path, count, length):
    saved = stages()
    for i in range(count):
        q = human_question(f"Q-S3-{i}", f"S3-section-{i}")
        q["問い"] = f"{i} " + "a" * length
        saved[3]["questions"].append(q)
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0  # まとめを作れたら成功。多すぎる印は結果の欄で返す
    assert json.loads(proc.stdout.splitlines()[-1])["問いが多すぎる"] is True
    assert len(view["問い"]) == view["数"]["開いている問い"] == count
    assert max(len(q["問いの文"]) for q in view["問い"]) >= length
    assert view["数"]["多すぎる"]["段ごとの件数"]["S3"]["問い"] == count


@pytest.mark.parametrize("problem", ["別の棟", "記録の欠落"])
def test_wrong_building_or_missing_stage_fails(tmp_path, problem):
    saved = stages()
    if problem == "別の棟":
        saved[8]["原本の指紋"] = "bb" * 32
    else:
        saved[9] = None
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode != 0
    assert view is None


def test_report_group_requires_one_quantity_per_member(tmp_path):
    saved = building()
    saved[3]["questions"] = []
    saved[10]["questions"] = []
    saved[10]["records"] = []
    items = []
    for quantity in saved[11]["数量"][:2]:
        target = quantity["値"]["部材の記録"]
        q = {
            **human_question("Q-" + target, target), "段": "S11", "入力の型": "I7",
            "問い": "手拾いした数量と計算式を入力してください", "理由": "手拾いの確認",
        }
        quantity["問いの番号"] = q["番号"]
        items.append(q)
    saved[11]["questions"] = [{
        **items[0], "番号": "Q-S11-group-page", "対象": "同じ頁と理由の確認",
        "項目": items, "件数": len(items),
    }]
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    assert view["数"]["開いている問い"] == 2
    linked = [q["答えると決まる行"] for q in view["問い"]]
    assert all(len(numbers) == 1 for numbers in linked)
    assert {numbers[0] for numbers in linked} == {row["番号"] for row in view["行"]}


def test_adopted_reading_and_accepted_answer_take_precedence(tmp_path):
    saved = building()
    saved[3]["questions"] = [human_question("Q-S3-edited", "S3-section")]
    corrected = record("S3-section", "人が確かめた断面", {"断面": {"幅_mm": 465}},
                       source="人", question="Q-S3-edited", box=[3, 4, 6, 8])
    saved[10]["値の記録"] = [corrected]
    saved[10]["questions"] = []
    saved[10]["答えで閉じた問い"] = ["Q-S3-edited"]
    saved[10]["人の答え"] = {"Q-S3-edited": {"幅_mm": 465}}
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0
    assert view["問い"] == []
    assert view["数"]["束ねる前の開いている問い"] == 0
    for row in view["行"]:
        width, = [v for v in row["読んだ値"] if v["名前"] == "幅"]
        assert (width["値"], width["出どころ"], width["根拠の位置"]["bbox_紙pt"]) == (465, "人の答え", [3, 4, 6, 8])
        assert row["先に答える問い"] == []


def test_known_handling_kept_without_formula_or_default_guess(tmp_path):
    saved = building()
    amount = saved[11]["数量"][0]["値"]
    amount["計算の根拠"] = ["側面 2×5.000×0.700 = 7.00 m²"]
    saved[6]["梁"][0]["値"].update({"拾い方": [], "底面の扱い": "計上する"})
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0
    row = next(r for r in view["行"] if r["符号"] == "FG1")
    assert row["数式"]["体積"] is None
    assert any("1.575" in r for r in row["決まらない理由"])
    assert row["拾い方"] == []
    assert any("既定かどうか" in r and "計上する" in r for r in row["決まらない理由"])


def test_only_resolved_geometry_can_stand_in_for_a_missing_symbol(tmp_path):
    saved = stages()
    for i, value in enumerate(({"種類": "独立基礎", "外周_mm": [[0, 0], [3, 0], [3, 3], [0, 3]]},
                               {"種類": "独立基礎", "外周_mm": None})):
        shape = record(f"S6-base-{i}", "基礎の形", value, state="不明", reason="外周を確認中")
        saved[6].setdefault("基礎", []).append(shape)
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0
    assert view["数"]["区分ごとの行"] == {"独立基礎": 1}
    assert view["数"]["行にしなかった記録"] == [{"理由": "外周を確認中", "件数": 1}]


def test_explicit_provisional_input_never_adds_to_confirmed_area(tmp_path):
    saved = building()
    saved[11]["数量"][1]["状態"] = "確定"
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0
    assert view["数"]["面積"] == {"確定": 7, "仮": 7}
    row = next(r for r in view["行"] if r["符号"] == "FG2")
    assert row["状態"] == "仮"
    assert any("仮" in text for text in row["決まらない理由"])


def test_numeric_page_and_crop_show_context_around_the_symbol(tmp_path):
    saved = stages()
    q = human_question("Q-S4-small", "S4-mark")
    q.update({"頁": "図A", "範囲_紙pt": BOX,
              "見せる図": {"頁": "図A", "頁番号": 3, "bbox_紙pt": BOX}})
    saved[4]["questions"].append(q)
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0
    crop = view["問い"][0]["見せる図"]
    assert crop["頁"] == 3
    assert crop["印"] == [BOX]
    assert crop["範囲_紙pt"][0] < BOX[0]
    assert crop["範囲_紙pt"][2] > BOX[2]


def test_span_uses_tag_id_and_copied_dimensions_keep_original_source(tmp_path):
    saved = building()
    beam = saved[6]["梁"][0]
    beam["値"].update({"符号の札": "S4-mark-1", "断面": {"幅_mm": 450, "せい_mm": 700}})
    beam["頼った値"] = ["S4-span-1", "S3-section"]
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0
    rows = [r for r in view["行"] if r["符号"] == "FG1"]
    assert len(rows) == 1
    assert [r["出どころ"] for r in rows[0]["読んだ値"] if r["名前"] == "幅"] == ["人の答え"]


def test_referred_question_replaces_previous_input_and_keeps_affected_row(tmp_path):
    saved = building()
    first = saved[3]["questions"][0]
    saved[3]["questions"] = [first]
    saved[10]["questions"] = [{
        "番号": "Q-S10-management", "段": "S10", "宛て": "管理", "入力の型": "I6", "状態": "開いている",
        "問い": "入力を確認してください", "理由": "再確認", "対象の記録": [],
        "元の回答の問い": first["番号"], "元の問いの番号": [first["番号"]], "元の問い": first,
    }]
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0
    q, = view["問い"]
    first_row = next(r for r in view["行"] if r["符号"] == "FG1")
    assert q["番号"] == first_row["先に答える問い"][0] == "Q-S10-management"
    assert q["答えると決まる行"] == [first_row["番号"]]
    # 管理者宛ての問いは宛てを残す（画面の保存で利用者が閉じないため）。
    assert q["宛て"] == "管理"


def test_section_keeps_end_and_middle_dimensions_and_length_source(tmp_path):
    saved = building()
    s = saved[3]["records"][0]
    s.update(出どころ="リスト", 状態="仮")
    s["値"]["断面"] = {"区分": "端部・中央", "端部": {"幅_mm": 400}, "中央": {"幅_mm": 350},
                      "端部の長さ_mm": 1100, "長さの出どころ": "詳細図"}
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0
    vals = {r["名前"]: r for r in view["行"][0]["読んだ値"]}
    assert (vals["端部の幅"]["値"], vals["中央の幅"]["値"]) == (400, 350)
    assert vals["端部の長さ"]["出どころ"] == "詳細図"


@pytest.mark.parametrize("upstream_closed", [False, True])
def test_only_unblocked_questions_are_listed(tmp_path, upstream_closed):
    saved = building()
    section = saved[3]["records"][0]
    parent_id = "Q-S3-section"
    section["問いの番号"] = parent_id
    saved[3]["questions"] = [human_question(parent_id, section["番号"])]
    saved[10]["questions"] = []
    saved[10]["records"] = []
    if upstream_closed:
        saved[10]["答えで閉じた問い"] = [parent_id]
        saved[10]["人の答え"] = {parent_id: {"幅_mm": 450}}

    # 数量 → 梁 → 札 → 断面。複数の部材で同じ回答を待つ。
    downstream = []
    for i, quantity in enumerate(saved[11]["数量"][:2]):
        member = saved[6]["梁"][i]
        member["値"].pop("断面の記録")
        member["頼った値"] = [saved[4]["符号"][i]["番号"]]
        quantity["頼った値"] = [member["番号"]]
        qid = "Q-" + quantity["番号"]
        quantity["問いの番号"] = qid
        downstream.append(qid)
        saved[11]["questions"].append({
            **human_question(qid, quantity["番号"]), "段": "S11",
            "問い": "手拾いした数量と計算式を入力してください",
        })

    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    counts = view["数"]
    listed = {q["番号"] for q in view["問い"]}
    assert listed == (set(downstream) if upstream_closed else {parent_id})
    assert counts["今答えられる問い"] == len(listed)
    assert counts["上流の答え待ち"] == (0 if upstream_closed else 2)
    assert counts["答え待ちの段ごとの件数"].get("S11", 0) == counts["上流の答え待ち"]
    assert counts["待っている上流の問いの番号ごとの上位"].get(parent_id, 0) == counts["上流の答え待ち"]
    assert counts["人に聞く物ではない候補"] == 0
    assert counts["束ねる前の開いている問い"] == counts["今答えられる問い"] + counts["上流の答え待ち"]
    assert all(set(r["先に答える問い"]) <= listed for r in view["行"])
    assert {qid for row in view["行"] for qid in row["先に答える問い"]} == listed


def test_only_unnamed_untyped_line_candidates_are_hidden(tmp_path):
    saved = stages()
    reason = "符号の札・両端の柱面・隣のスパンの根拠がない"
    for i, identity in enumerate(({}, {"符号": "B1"}, {"種類": "大梁"})):
        number = f"S4-span-{i}"
        value = {"符号": None, "線の対": [100, 101], "候補の札": [], "先に確かめる問い": [], **identity}
        saved[4]["records"].append(record(number, "線の対の照合保留", value, state="不明",
                                          reason=reason, question=f"Q-{number}"))
        saved[4]["questions"].append({**human_question(f"Q-{number}", number), "段": "S4",
                                      "手": "4-4", "問い": "この線に付く符号を確かめてください"})
    # 同じ段・手・問いの文でも、対象記録のない問いは表示する。
    missing = {**saved[4]["questions"][0], "番号": "Q-missing",
               "対象": "missing", "対象の記録": ["missing"]}
    saved[4]["questions"].append(missing)
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    assert {q["番号"] for q in view["問い"]} == {"Q-S4-span-1", "Q-S4-span-2", "Q-missing"}
    counts = view["数"]
    assert counts["今答えられる問い"] == 3
    assert counts["上流の答え待ち"] == 0
    assert counts["人に聞く物ではない候補"] == 1
    assert sum(counts["候補の理由ごとの件数"].values()) == 1
    assert all(counts["候補の理由ごとの件数"])
    assert counts["判定できなかった問い"] == counts["判定できなかった段ごとの件数"]["S4"] == 1
    assert counts["束ねる前の開いている問い"] == 4


def test_hidden_questions_do_not_trigger_size_or_count_limit(tmp_path):
    saved = stages()
    for i in range(201):
        rid, qid = f"S4-span-{i}", f"Q-S4-span-{i}"
        saved[4]["records"].append(record(
            rid, "線の対の照合保留", {"線の対": [i, i + 1], "符号": None, "候補の札": []},
            state="不明", question=qid, reason="符号の札・両端の柱面・隣のスパンの根拠がない"))
        saved[4]["questions"].append({
            **human_question(qid, rid), "段": "S4", "手": "4-4",
            "問い": "この線に付く符号を確かめてください", "理由": "a" * 12000})
    saved[3]["questions"].append(human_question("Q-visible", "unlinked"))
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    assert [q["番号"] for q in view["問い"]] == ["Q-visible"]
    assert view["数"]["人に聞く物ではない候補"] == 201
    assert view["数"]["束ねる前の開いている問い"] == 202
    assert view["数"]["多すぎる"] is None


def test_pair_inventory_and_destination_must_both_identify_only_anonymous_lines(tmp_path):
    saved = stages()
    cases = ("匿名", "行き先候補あり", "探索の符号あり", "行き先の種類あり", "対が不明", "更新先が欠落", "探索元が欠落")
    for i, case in enumerate(cases):
        pair_id, destination_id, qid = f"S8-pair-{i}", f"S8-line-{i}", f"Q-S8-line-{i}"
        pair = {"線の対": [1, 2], "原線": [1, 2], "図": "p1"}
        destination = {**pair, "行き先": "質問", "行き先の候補": {}, "問い": qid}
        if case == "行き先候補あり":
            destination["行き先の候補"] = {"候補1": {"行き先": "部材", "部材の番号": "部材1"}}
        elif case == "探索の符号あり":
            pair["符号"] = "B7"
        elif case == "行き先の種類あり":
            destination["種類"] = "大梁"
        elif case == "対が不明":
            pair["線の対"] = destination["線の対"] = None
        saved[8]["records"].extend((
            record(pair_id, "探索を保留した対", pair, state="不明"),
            record(destination_id, "線の対の行き先", destination, refs=[pair_id], question=qid, state="仮"),
        ))
        q = {**human_question(qid, pair_id), "段": "S8", "手": "8-2",
             "問い": "この線の対の行き先を確かめてください", "頼った値": [pair_id]}
        if case == "探索元が欠落":
            saved[8]["records"].pop(-2)
            q["対象の記録"] = [destination_id]
        if case == "更新先が欠落":
            q["差し替える記録"] = ["S8-missing"]
        saved[8]["questions"].append(q)

    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    assert {q["番号"] for q in view["問い"]} == {f"Q-S8-line-{i}" for i in range(1, len(cases))}
    assert view["数"]["人に聞く物ではない候補"] == 1
    assert view["数"]["束ねる前の開いている問い"] == len(cases)


@pytest.mark.parametrize("order", [("確認待ち", "今", "回答済み"), ("回答済み", "今", "確認待ち")])
def test_same_scope_classifies_each_target_and_ignores_only_closed_item(tmp_path, order):
    saved = stages()
    section_id, parent = "S3-section", "Q-S3-section"
    saved[3]["records"].append(record(section_id, "断面", {}, question=parent))
    saved[3]["questions"].append(human_question(parent, section_id))
    for name in order:
        rid, qid = "S4-" + name, "Q-S4-" + name
        saved[4]["records"].append(record(
            rid, "伏図の符号と位置", {"符号": "B1"}, question=qid,
            refs=[section_id] if name == "確認待ち" else []))
        saved[4]["questions"].append({
            **human_question(qid, rid), "段": "S4", "まとめる範囲": ["同じ図", "B1"]})
    saved[10]["答えで閉じた問い"] = ["Q-S4-回答済み"]
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    assert {q["番号"] for q in view["問い"]} == {parent, "Q-S4-今"}
    counts = view["数"]
    assert counts["束ねる前の開いている問い"] == 3
    assert counts["今答えられる問い"] == 2
    assert counts["上流の答え待ち"] == counts["待っている上流の問いの番号ごとの上位"][parent] == 1


def test_shared_question_evidence_is_not_a_dependency_of_its_target(tmp_path):
    saved = stages()
    evidence = record("S3-section", "断面", {"幅_mm": 350}, question="Q-S3-section")
    saved[3]["records"].append(evidence)
    for stage in (3, 8):
        target = evidence["番号"] if stage == 3 else "S8-independent-check"
        qid = "Q-" + target
        if stage == 8:
            saved[8]["records"].append(record(target, "符号の過不足", {"符号": "B2"}, question=qid))
        saved[stage]["questions"].append({**human_question(qid, target), "段": f"S{stage}",
                                           "頼った値": [evidence["番号"]]})
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    assert {q["番号"] for q in view["問い"]} == {"Q-S3-section", "Q-S8-independent-check"}
    assert view["数"]["上流の答え待ち"] == 0


def test_row_links_to_answerable_upstream_question_without_direct_row_link(tmp_path):
    saved = stages()
    level_id, mark_id = "S2-level", "S4-mark"
    parent, child = "Q-S2-level", "Q-S4-mark"
    saved[2]["records"] = [record(level_id, "床の階", {}, question=parent)]
    saved[2]["questions"] = [{**human_question(parent, level_id), "段": "S2"}]
    mark = record(mark_id, "伏図の符号と位置", {"符号": "B1", "種類": "大梁"},
                  refs=[level_id], question=child)
    saved[4].update({"records": [mark], "符号": [mark],
                     "questions": [{**human_question(child, mark_id), "段": "S4"}]})
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    row, = view["行"]
    upstream, = view["問い"]
    assert view["数"]["上流の答え待ち"] == 1
    assert row["先に答える問い"] == [parent]
    assert upstream["番号"] == parent
    assert upstream["答えると決まる行"] == [row["番号"]]


def test_independent_questions_on_same_record_do_not_wait_for_each_other(tmp_path):
    saved = stages()
    record_id = "S3-section"
    width, depth = "Q-S3-width", "Q-S3-depth"
    saved[3]["records"].append(record(record_id, "断面", {}, question=width))
    saved[3]["questions"] = [
        {**human_question(width, record_id), "問い": "幅を確認してください"},
        {**human_question(depth, record_id), "問い": "せいを確認してください"},
    ]
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    assert {q["番号"] for q in view["問い"]} == {width, depth}
    assert view["数"]["上流の答え待ち"] == 0
    assert view["数"]["今答えられる問い"] == 2


def test_management_review_can_depend_on_a_stage_ten_record(tmp_path):
    saved = stages()
    upstream = record("S9-check", "小口の検算", {}, question="Q-S9-check")
    saved[9]["records"] = [upstream]
    saved[9]["questions"] = [{**human_question("Q-S9-check", "S9-check"), "段": "S9"}]
    review = record("S10-review-1", "検算の指摘", {}, refs=["S9-check"], question="Q-review")
    saved[10]["records"] = [review]
    saved[10]["questions"] = [{**human_question("Q-review", "S10-review-1"), "段": "S10"}]
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0
    assert [q["番号"] for q in view["問い"]] == ["Q-S9-check"]
    assert view["数"]["答え待ちの段ごとの件数"] == {"S10": 1}


def test_missing_recorded_reply_is_not_a_negative_ai_judgment(tmp_path):
    saved = building()
    # 確定した札は判定が終わっている。再生できなかった仮の札だけに理由を出す。
    saved[4]["符号"][1]["状態"] = "仮"
    saved[11]["数量"][1]["不足した欄"] = ["S7 柱の高さ_mm", "S7 柱下端_階相対_mm"]
    saved[4]["質問の記録"] = [{
        "指示文": {"型": "Q7"}, "AI の問い": {"答え": None},
        "試行": [{"成功": False, "理由": "同じ資料に対する録った答えが無い", "再生不一致": "画像",
                "原文": "非表示の回答本文"}],
        "採用した段の記録": [{"番号": "S4-mark-1"}, {"番号": "S4-mark-2"}],
    }]
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0
    assert view["数"]["部材ごとの未確認項目の件数"] == {"高さ": 1}
    assert view["数"]["AI判定の内訳"]["S4"] == {"再生画像の不一致": 1}
    rows = {row["符号"]: row for row in view["行"]}
    assert not any("再生画像" in why for why in rows["FG1"]["決まらない理由"])
    reasons = rows["FG2"]["決まらない理由"]
    assert sum("再生画像の不一致" in why for why in reasons) == 1
    assert "非表示の回答本文" not in json.dumps(view, ensure_ascii=False)
