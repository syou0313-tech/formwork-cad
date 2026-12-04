"""合成した台の符号で、幾何の種類と積算区分の証拠を別々に検査する。"""
from collections import Counter

from src.services.harness_v2 import s5_stage, s11_calculation, s11_reports, s11_stage


def pedestal(number, symbol, *, building="棟", section=None):
    job = {"棟": building, "図": "図", "床の階": "基礎", "柱の階": "1階", "頁": "p1", "頁番号": 1}
    value = {**job, "符号": symbol, "種類": "基礎の上の台", "探索結果": "一つ",
             "断面の記録": [section] if section else [], "階識別子": "基礎",
             "外周_mm": [[0, 0], [500, 0], [500, 250], [0, 250]],
             "断面_mm": [250, 500], "位置_mm": [250, 125], "接続部材の記録": []}
    return s5_stage.record(number, "交点の支え", value, "確定", "文字", "四辺で位置を照合", job)


def questions(rows, answers=None, sections=()):
    from src.services.harness_v2.s5_tag_questions import classify_pedestals
    jobs = {s5_stage._scope_key(r["値"]): r["値"] for r in rows}
    return classify_pedestals(rows, jobs, answers or {}, sections=sections)


def amount(row):
    active, _ = s11_stage._member_sources({"支え": [row]}, {}, {}, {}, {}, Counter())
    quantity, _ = s11_calculation.calculate_member(active[row["番号"]])
    return quantity


def test_unknown_pedestals_keep_position_one_question_per_symbol_and_building():
    rows = [pedestal("1", "FP7"), pedestal("2", "FP7"), pedestal("3", "FP8"),
            pedestal("4", "FP7", building="別棟")]
    rows[1].update(状態="不明", 問いの番号="先に断面")
    issues = questions(rows)
    assert len(issues) == 3
    assert all(q["問い"] == "この符号は何の部材ですか" for q in issues)
    assert rows[0]["値"]["積算の種類の問い"] == rows[1]["値"]["積算の種類の問い"]
    assert rows[1]["問いの番号"] == "先に断面"
    assert rows[0]["状態"] == "確定" and rows[0]["値"]["積算の種類"] is None
    for row in rows:
        assert row["値"]["種類"] == "基礎の上の台"
    assert len({q["番号"] for q in issues}) == 3
    assert amount(rows[0])["値"]["㎡"] is None


def test_type_answer_applies_to_one_symbol_and_never_supplies_missing_height():
    rows = [pedestal("1", "FP7"), pedestal("2", "FP7")]
    q, = questions(rows)
    answered, = questions(rows, {q["番号"]: {"選んだ": "基礎柱", "答えた人": "人"}})
    assert answered["状態"] == "閉じた"
    for row in rows:
        assert row["値"]["積算の種類"] == "基礎柱"
        assert row["値"]["積算の種類の根拠"]["問いの番号"] == q["番号"]
        qty = amount(row)
        assert qty["値"]["㎡"] is None and "高さ" in qty["理由"]
        assert s11_reports._detail(qty)["type"] == "基礎柱"
    rows[0]["値"].update({"高さ_mm": 400, "下端_階相対_mm": -400})
    qty = amount(rows[0])
    assert qty["値"]["㎡"] == 0.6 and qty["値"]["m³"] == 0.05
    assert qty["値"]["計算の根拠"] and qty["値"]["積算の種類の根拠"]["問いの番号"] == q["番号"]


def test_only_explicit_type_in_linked_confirmed_section_counts_as_evidence():
    rows = [pedestal("1", "FP7", section="リスト"), pedestal("2", "FP8", section="断面の寸法")]
    sections = [{"番号": "リスト", "状態": "確定", "値": {"符号": "FP7", "部材の種類": "基礎柱"}},
                {"番号": "断面の寸法", "状態": "確定", "値": {"符号": "FP8", "部材の種類": None}},
                {"番号": "無関係", "状態": "確定", "値": {"符号": "FP8", "部材の種類": "基礎柱"}}]
    q, = questions(rows, sections=sections)
    assert rows[0]["値"]["積算の種類"] == "基礎柱"
    assert "ER-DRW-08" in rows[0]["値"]["積算の種類の根拠"]["判断表"]
    assert rows[1]["値"]["積算の種類"] is None and q["対象"] == "FP8"


def test_invalid_kind_does_not_close_the_question_or_change_geometry():
    rows = [pedestal("1", "FP7")]
    q, = questions(rows)
    retried, = questions(rows, {q["番号"]: {"選んだ": "わからない"}})
    assert retried["状態"] == "開いている" and rows[0]["値"]["積算の種類"] is None


def test_local_legend_must_name_the_whole_symbol_and_the_member_type():
    from src.services.harness_v2.s5_tag_questions import classify_pedestals
    rows = [pedestal("1", "FP7"), pedestal("2", "FP77")]
    job = {**rows[0]["値"], "頼った値": ["頁の原線"], "原文": [
        {"text": "FP77：基礎柱", "bbox": [10, 20, 30, 40]}]}
    issues = classify_pedestals(rows, {s5_stage._scope_key(job): job}, {})
    assert [q["対象"] for q in issues] == ["FP7"]
    assert rows[1]["値"]["積算の種類"] == "基礎柱"
    assert rows[1]["値"]["積算の種類の根拠"]["注記"][0]["bbox_紙pt"] == [10, 20, 30, 40]


def test_type_question_uses_canonical_paper_box():
    row = pedestal("support", "FP7")
    box = [11, 22, 33, 44]
    row["根拠の位置"] = {"頁": "p1", "紙の上の位置": {"bbox_pt": box}}
    q, = questions([row])
    assert q["見せる図"]["bbox_紙pt"] == box


def test_selected_fractional_ring_uses_its_edges_and_centre_but_rejects_conflicting_values():
    from src.services.harness_v2 import s5_geometry

    row = pedestal("support", "FP7")
    x, y, w, h = 254.3, -1000.27, 447.17, 299.6559
    ring = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    shape = s5_geometry.rectangle(ring)
    value = row["値"]
    value.update(shape, 位置_mm=list(shape["芯_mm"]), 探索結果="人が位置を選択",
                 高さ_mm=400, 下端_階相対_mm=-400)
    q, = questions([row])
    questions([row], {q["番号"]: {"選んだ": "基礎柱"}})
    assert amount(row)["値"]["㎡"] == 0.60
    # 一覧の誤差が許容幅より小さくても、記録済みの幾何と食い違う実寸には置き換えない。
    value["断面_mm"] = [shape["断面_mm"][0] + 0.1, shape["断面_mm"][1]]
    assert amount(row)["値"]["㎡"] is None
    value["断面_mm"] = shape["断面_mm"]
    value["位置_mm"][0] += 0.1
    assert amount(row)["値"]["m³"] is None


def test_rotated_or_unlocated_pedestal_is_not_calculated_from_its_bounding_box_or_grid():
    row = pedestal("support", "FP7")
    value = row["値"]
    value.update(高さ_mm=400, 下端_階相対_mm=-400, 外周_mm=[[0, 100], [100, 0], [500, 400], [400, 500]])
    q, = questions([row])
    questions([row], {q["番号"]: {"選んだ": "基礎柱"}})
    assert amount(row)["値"]["㎡"] is None
    row.update(状態="不明", 理由="寸法に合う四角が複数")
    value.update(探索結果="複数", 交点={"位置_mm": [0, 0]}, 外周_mm=None, 位置_mm=None)
    qty = amount(row)
    assert qty["状態"] == "不明" and qty["値"]["㎡"] is None and qty["値"]["m³"] is None


def test_pedestal_and_pending_symbol_remain_separate_rows_in_both_report_editions(tmp_path):
    from openpyxl import load_workbook
    from src.services.harness_v2 import gates, pipeline_s11

    first, pending = [pedestal(str(i), f"FP{i}") for i in (10, 11)]
    q, = questions([first])
    questions([first], {q["番号"]: {"選んだ": "基礎柱"}})
    first["値"].update(高さ_mm=400, 下端_階相対_mm=-400)
    questions([pending])
    models = s11_reports.format_reports([amount(first), amount(pending)], [first, pending])
    models["社内向け"].update(段ごとの門の数=[], 質問と答え=[], 参考=[])
    folder = tmp_path / "S11-帳票"
    manifest = s11_stage._write_reports(models, folder)
    measured = {"門": gates.PROVISIONAL, "計算と帳票の測定": {
        "帳票のファイル": manifest, "帳票の発行行": 2, "測定": {"仮": 0}}}
    check = pipeline_s11.inspect_reports(tmp_path, measured)
    assert check["合計の照合"] == {"㎡": "一致", "m³": "一致"}
    for files in manifest.values():
        book = load_workbook(folder / files["Excel"], read_only=True, data_only=True)
        try:
            details = {r[0]: r for r in book["Details"].values}
            assert details["FP10"][1:5] == ("基礎柱", "基礎", 0.6, 0.05)
            assert details["FP11"][1:5] == ("基礎の上の台", "基礎", None, None)
        finally:
            book.close()
