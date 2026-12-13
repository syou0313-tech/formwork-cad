"""S11 の手ごとの記録・保存された前段・審査の往復を確かめる。"""

import json
import subprocess
from collections import Counter

import openpyxl
import pytest

from src.services.harness_v2 import gates, s0_intake, s11_calculation, s11_stage
from src.services.harness_v2.pipeline import stage_receipts
from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI


def row(number, value, *, stage="S6", state="確定", page="TEST-01", target="支えの形"):
    return {
        **s0_intake.make_record(
            number,
            target,
            value,
            state,
            "線",
            ["D16"],
            "合成の根拠",
            page=page,
            bbox_mm=[0, 0, 400, 600],
            depends=["plan-1"],
        ),
        "段": stage,
    }


def member(number="column-1", **changes):
    return row(
        number,
        {
            "種類": "柱",
            "符号": "C1",
            "階識別子": "1",
            "位置_mm": [0, 0],
            "断面_mm": [400, 600],
            "下端_階相対_mm": 0,
            "高さ_mm": 3000,
            "接続部材の記録": [],
            **changes,
        },
    )


def manual(number="manual", *, proof=True):
    source = row(number, {"種類": "その他", "手拾い": {}}, state="手拾い", target="手拾い")
    source["問いの番号"] = f"Q-{number}"
    source["手拾いの証明"] = {
        "場所": {"図番": "TEST-01", "通り": "X1/Y1", "切り出し": {"画像の参照": "crop-1"}},
        "手": "6-9",
        "試した道": [{"道": n, "理由": "根拠が足りない"} for n in ("通常", "代替", "最後")],
        "問いと答え": {"問いの番号": f"Q-{number}", "答え": "手拾いを指定"} if proof else {},
    }
    return source


def run(
    *members,
    current=None,
    heights=(),
    matches=(),
    shape_records=(),
    check=None,
    previous=None,
    provider=None,
    **options,
):
    with PipelineAI(provider or MockAnswers(), None, {}) as ai:
        result = s11_stage.run_stage(
            {},
            {"支え": members, "records": shape_records},
            {"柱の高さ": heights},
            {"部材の突き合わせ": matches},
            check or {},
            {**(previous or {}), "値の記録": list(current if current is not None else members)},
            reviewer=s11_stage.question_port(ai),
            **options,
        )
        return result, stage_receipts(ai, result)


def test_11_1_uses_latest_value_and_keeps_independent_amount_and_trace():
    old, new = member(), member(高さ_mm=2500)
    new["差し替え"] = {"前": old["値"], "時刻": "2026-01-01T00:00:00Z"}
    replaced = {**old, "番号": "column-before", "差し替え先": new["番号"]}
    result, _ = run(old, current=[replaced, new])
    assert len(result["数量"]) == 1
    quantity = result["数量"][0]
    assert quantity["値"]["㎡"] == 5.0 and quantity["値"]["m³"] == 0.6
    assert quantity["値"]["単位変換"]["変換後_m"]["高さ"] == 2.5
    assert quantity["頼った値"] == ["column-1", "plan-1"]
    assert quantity["根拠の位置"]["頁"] == "TEST-01"
    assert result["gate"]["測定"]["部材別の数量"] == (1, 1)


def test_11_1_uses_linked_height_and_does_not_upgrade_a_provisional_match():
    column = member(高さ_mm=None, 下端_階相対_mm=None)
    height = row(
        "height-1",
        {"部材": "column-1", "柱の高さ_mm": 3000, "下端の床からの高さ_mm": 0, "階識別子": "1"},
        stage="S7",
    )
    match = row("match-1", {"部材の番号": "column-1"}, stage="S8", state="仮")
    result, _ = run(column, heights=[height], matches=[match])
    quantity = result["数量"][0]
    assert quantity["状態"] == "仮" and quantity["値"]["㎡"] == 6.0
    assert {"height-1", "match-1"} <= set(quantity["頼った値"])


def test_11_1_missing_geometry_and_unsupported_types_group_only_by_known_page():
    columns = [member(f"c-{i}", 接続部材の記録=None) for i in range(4)]
    columns[2]["根拠の位置"]["頁"] = "TEST-02"
    columns[3]["根拠の位置"]["頁"] = None
    result, _ = run(*columns, member("beam", 種類="梁"))
    assert Counter(q["状態"] for q in result["数量"]) == {"不明": 5}
    assert all(q["値"]["㎡"] is None and q["値"]["m³"] is None for q in result["数量"])
    assert result["測定"]["不足した欄"]["S6 接続部材の記録"] == 4
    assert result["測定"]["不足した欄"]["S6 図番"] == 1
    assert result["測定"]["束ねる前の人への問い"] == 5
    questions = [q for q in result["questions"] if q["入力の型"] == "I7"]
    assert len(questions) == 4
    assert {q["対象"] for q in questions[0]["項目"]} == {"c-0", "c-1"}
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_11_1b_manual_answer_checks_figure_and_arithmetic_and_closes_original_question():
    source = manual()
    answer = {"数量": 2.5, "単位": "㎡", "根拠": {"図番": "TEST-01", "計算式": "1.25 * 2"}}
    wrong = {**answer, "数量": 9}
    result, _ = run(source, answers={"Q-manual": wrong})
    assert result["数量"][0]["値"]["㎡"] is None
    assert "Q-manual" not in result["人の答え"]
    accepted, _ = run(source, answers={"Q-manual": answer}, now="2026-01-01T00:00:00Z")
    assert accepted["数量"][0]["値"]["㎡"] == 2.5
    assert accepted["数量"][0]["値"]["m³"] is None
    assert accepted["答えで閉じた問い"] == ["Q-manual"]
    replaced = accepted["数量"][0]["差し替え"]
    assert replaced["前の値"]["手拾い"] == {}
    assert replaced["時刻"] == "2026-01-01T00:00:00Z"
    replayed, _ = run(
        source, answers={"Q-manual": answer}, previous_result=accepted, now="2026-01-02T00:00:00Z"
    )
    assert replayed["数量"][0]["差し替え"] == replaced
    assert accepted["帳票"]["提出用"]["手拾い"][0]["番号"] == "manual"


def test_11_1b_missing_proof_prevents_report_even_if_member_is_not_in_candidate_list():
    picked = manual(proof=False)
    result, _ = run(member(), current=[member(), dict(picked, 段="S0", 値={})])
    assert result["gate"]["門"] == gates.STOP
    assert result["gate"]["測定"]["手拾いの証明"] == (0, 1)
    assert result["手拾い"]["不足"] == {"manual": ["問いと答え"]}
    assert result["帳票"] is None and result["帳票のファイル"] == {}
    assert any(q.get("宛て") == "管理" for q in result["questions"])


def s6_hand_pick_and_question():
    picked = manual(proof=False)
    picked["手"] = "6-9"
    proof = picked["手拾いの証明"]
    proof["試した道"][1] = {"道": "代替", "資料": ["plan-1"], "足りない物": ["長さ", "断面"]}
    proof["問いと答え"] = {"番号": picked["問いの番号"], "答え": None}
    question = {"番号": picked["問いの番号"], "状態": "開いている", "入力の型": "I7",
                "対象の記録": [picked["番号"]]}
    return picked, question


def test_11_1b_restores_s6_routes_and_keeps_pending_s10_question_without_issuing_reports(tmp_path):
    original, question = s6_hand_pick_and_question()
    transferred = {**original, "手拾いの証明": {
        k: v for k, v in original["手拾いの証明"].items() if k != "試した道"
    }}
    assert s11_calculation.missing_proof_fields(original) == ["問いと答え"]
    result, _ = run(
        member(), current=[member(), transferred], shape_records=[original],
        previous={"questions": [question]}, out=tmp_path,
    )
    assert result["手拾い"]["不足"] == {"manual": ["問いと答え"]}
    checked = result["手拾い"]["照合"]["manual"]
    assert checked["元の記録"] == original["番号"]
    assert checked["試した道"] == original["手拾いの証明"]["試した道"]
    assert checked["問いの番号"] == question["番号"] and checked["答え"] is None
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["gate"]["帳票の単位別の一致"] == {"㎡": None, "m³": None}
    assert result["gate"]["帳票の保留"]["管理の確認"] == "Q-S11-gate"
    assert result["gate"]["帳票の保留"]["未回答の問い"] == {"manual": "Q-manual"}
    assert result["帳票"] is None and not list(tmp_path.glob("S11-*"))


@pytest.mark.parametrize("fault", ["missing-route", "wrong-target", "missing-question"])
def test_11_gate_stops_when_evidence_missing_or_question_does_not_trace_to_record(fault):
    picked, question = s6_hand_pick_and_question()
    if fault == "missing-route":
        picked["手拾いの証明"]["試した道"].pop()
    if fault == "wrong-target":
        question["対象の記録"] = ["another-member"]
    result, _ = run(
        member(), current=[member(), picked], shape_records=[picked],
        previous={"questions": [] if fault == "missing-question" else [question]},
    )
    assert result["gate"]["門"] == gates.STOP
    assert result["gate"]["管理の問い"]["番号"] == "Q-S11-gate"
    assert result["帳票のファイル"] == {}


@pytest.mark.parametrize("receipt_target", ["manual", "another-member"])
def test_11_1b_uses_only_confirmed_answer_for_original_s6_record(tmp_path, receipt_target):
    picked, question = s6_hand_pick_and_question()
    answer = {"数量": 2.5, "単位": "㎡", "根拠": {"図番": "TEST-01", "計算式": "1.25 * 2"}}
    number = question["番号"]
    receipt = {
        "答え": answer, "元の問いの番号": [number], "閉じた問い": [number],
        "差し替えた値": {receipt_target: picked}, "計画の記録": "S10-answer",
    }
    result, _ = run(
        member(), current=[member(), picked], shape_records=[picked], out=tmp_path,
        previous={"人の答え": {number: answer}, "答えの記録": {number: receipt}},
    )
    if receipt_target != picked["番号"]:
        assert result["gate"]["門"] == gates.STOP
        assert result["帳票のファイル"] == {}
        return
    assert result["手拾い"]["照合"]["manual"]["答え"] == answer
    assert result["手拾い"]["照合"]["manual"]["回答の記録"] == "S10-answer"
    assert result["手拾い"]["不足"] == {}
    assert result["gate"]["測定"]["手拾いの証明"] == (1, 1)
    assert result["gate"]["帳票の単位別の一致"] == {"㎡": True, "m³": True}
    assert all(view["合計"] == {"㎡": 8.5, "m³": 0.72} for view in result["帳票"].values())
    assert len(list(tmp_path.glob("S11-*"))) == 4


def test_11_2_and_11_3_render_both_editions_and_own_appendices(tmp_path):
    first, second = member(), member("other", 種類="新しい型")
    first["状態"] = "仮"
    previous = {
        "questions": [
            {"番号": "UP-1", "状態": "閉じた", "理由": "照合", "頁": "TEST-01", "答え": {"数": 5}}
        ],
        "帳票の段別測定": [
            {"段": "S10", "門の記録": "S10-gate", "測定": {"門": "仮で進める"}, "根拠": []}
        ],
    }
    check = {
        "帳票の付録": {
            "参考の一覧": [
                row("ref-low", {"影響面積_m2": 2, "参考の理由": "元の記録"}, stage="S8"),
                row("ref-high", {"影響面積_m2": 8, "参考の理由": "別の読み"}, stage="S8"),
            ]
        }
    }
    result, _ = run(first, second, check=check, previous=previous, out=tmp_path)
    assert result["測定"]["帳票の行"] == {"確定": 0, "仮": 1, "不明": 1, "手拾い": 0}
    assert result["帳票"]["社内向け"]["合計"] == {"㎡": 6.0, "m³": 0.72}
    assert result["帳票"]["社内向け"]["明細"][-1]["type"] == "その他"
    assert result["帳票の段別測定"][-1]["測定"] == result["gate"]
    assert result["gate"]["帳票の単位別の一致"] == {"㎡": True, "m³": True}
    for edition, files in result["帳票のファイル"].items():
        excel = openpyxl.load_workbook(tmp_path / files["Excel"])
        assert excel["Details"].max_row == 3
        internal = edition == "社内向け"
        assert ("段ごとの門の数" in excel.sheetnames) == internal
        assert ("質問と答え" in excel.sheetnames) == internal
        if internal:
            assert excel["参考"][2][0].value == "ref-high"
            assert any(cell.value == "UP-1" for cell in excel["質問と答え"]["A"])
        rendered = subprocess.run(
            ["pdftotext", str(tmp_path / files["PDF"]), "-"], check=True, capture_output=True
        ).stdout.decode()
        pages = rendered.rstrip("\f").split("\f")
        assert all("確定していない（仮1件）" in "".join(p.split()) for p in pages)
        assert any("段ごとの門の数" in p for p in pages) == internal


def test_question_appendix_does_not_scan_preceding_rows_for_each_answer(tmp_path, monkeypatch):
    from openpyxl.worksheet.worksheet import Worksheet

    original = Worksheet.max_row
    scans = []

    def max_row(sheet):
        if sheet.title == "質問と答え":
            scans.append(sheet.title)
        return original.fget(sheet)

    monkeypatch.setattr(Worksheet, "max_row", property(max_row))
    questions = [
        {"番号": f"Q-{i}", "状態": "閉じた", "頁": "TEST-01", "理由": "=1+1"}
        for i in range(50)
    ]
    result, _ = run(member(), previous={"questions": questions}, out=tmp_path)
    assert len(scans) <= 1
    file = result["帳票のファイル"]["社内向け"]["Excel"]
    with (tmp_path / file).open("rb") as stream:
        book = openpyxl.load_workbook(stream, read_only=True)
        sheet = book["質問と答え"]
        assert [line[0].value for line in sheet.iter_rows(min_row=2, max_row=51)] == [
            question["番号"] for question in questions
        ]
        assert sheet["C51"].value == "=1+1" and sheet["C51"].data_type == "s"
        book.close()


def test_large_provisional_appendix_keeps_every_row_in_bounded_pdf_tables(tmp_path, monkeypatch):
    from src.services.harness_v2 import s11_reports

    make_table = s11_reports.LongTable
    row_counts = []

    def long_table(contents, *args, **kwargs):
        row_counts.append(len(contents))
        return make_table(contents, *args, **kwargs)

    monkeypatch.setattr(s11_reports, "LongTable", long_table)
    backlog = [row(f"open-row-{index:04d}", {}, state="仮") for index in range(530)]
    result, _ = run(member(), current=[member(), *backlog], out=tmp_path)
    assert max(row_counts) <= 257
    path = tmp_path / result["帳票のファイル"]["社内向け"]["PDF"]
    pages = subprocess.run(["pdftotext", str(path), "-"], check=True, capture_output=True)
    pages = pages.stdout.decode().rstrip("\f").split("\f")
    assert all("確定していない（仮530件）" in "".join(page.split()) for page in pages)
    text = "\n".join(pages)
    assert all(text.count(record["番号"]) == 1 for record in backlog)


def test_pdf_provisional_evidence_preserves_long_reference_lists_without_tall_cells(tmp_path, monkeypatch):
    from src.services.harness_v2 import s11_reports

    lengths = []
    make_table = s11_reports.LongTable

    def long_table(contents, *args, **kwargs):
        lengths.extend(len(cells[-1].getPlainText()) for cells in contents)
        return make_table(contents, *args, **kwargs)

    monkeypatch.setattr(s11_reports, "LongTable", long_table)
    references = [f"original-reference-{index:04d}" for index in range(180)]
    backlog = dict(row("long-proof-row", {}, state="仮"), 頼った値=references)
    result, _ = run(member(), current=[member(), backlog], out=tmp_path)

    assert max(lengths) < 500
    path = tmp_path / result["帳票のファイル"]["社内向け"]["PDF"]
    output = subprocess.run(["pdftotext", str(path), "-"], check=True, capture_output=True)
    text = "".join(output.stdout.decode().split())
    assert text.count("long-proof-row") == 1
    assert all(text.count(number) == 1 for number in references)


@pytest.mark.parametrize("mode,calls,state", [("normal", 1, "確定"), ("malformed", 2, "確定")])
def test_11_2b_records_question_shape_retries_and_only_number_material(mode, calls, state):
    result, receipts = run(member(), provider=MockAnswers(mode))
    assert result["測定"]["質問の条件"]["Q12"] == {"評価": 1, "呼び出し": calls}
    receipt = receipts["S11-review"]
    assert receipt["資料"]["crops"] == []
    assert receipt["指示文"]["型"] == "Q12"
    assert receipt["資料"]["shown"]["表"][0]["型枠面積_㎡"] == 6.0
    assert receipt["資料"]["shown"]["門の数"]["部材別の数量"] == [1, 1]
    assert "TEST-01" not in json.dumps(receipt["資料"]["shown"])
    assert result["審査"]["状態"] == state


def reviewer_for(points):
    async def provide(*args, **kwargs):
        return {
            "success": True,
            "ありえない": points,
            "raw_response": json.dumps({"ありえない": points}),
        }

    return provide


def point(comparison, numeric="6.0"):
    return {"行": "1", "数字": numeric, "合わない相手": comparison, "理由": "照合"}


def test_11_2b_only_verified_difference_blocks_and_routes_to_earliest_stage():
    facts = [
        {"行": "1", "数字": "6.0", "何": target, "計算値": 6.0, "照合値": other, "原因の段": stage}
        for target, other, stage in [("比較A", 6, "S2"), ("比較B", 4, "S7"), ("比較C", 5, "S3")]
    ]
    result, _ = run(
        member(),
        review_facts=facts,
        provider=reviewer_for(
            [
                point("比較A"),
                point("比較B"),
                point("比較C"),
                point("比較なし"),
                point("数のない指摘", "なし"),
            ]
        ),
    )
    assert result["gate"]["門"] == gates.STOP
    assert result["審査から戻す段"] == "S3"
    assert [route["段"] for route in result["戻す手"]] == ["S3"]
    assert len(result["審査"]["確認した不一致"]) == 2
    assert len([q for q in result["questions"] if q["種類"] == "審査"]) == 1
    assert result["数量"][0]["値"]["㎡"] == 6


@pytest.mark.parametrize("comparison", ["未測定", "行き先の無い図"])
def test_11_2b_unknown_review_waits_for_person_and_reuses_question_receipt(comparison):
    def next_run(answers=None, receipts=()):
        with PipelineAI(reviewer_for([point(comparison)]), None, {}, receipts=receipts) as ai:
            result = s11_stage.run_stage(
                {},
                {"支え": [member()]},
                {},
                {},
                {},
                {},
                reviewer=s11_stage.question_port(ai),
                answers=answers,
            )
            return result, stage_receipts(ai, result)

    initial, receipts = next_run()
    q = next(q for q in initial["questions"] if q["種類"] == "審査")
    assert initial["gate"]["門"] == gates.PROVISIONAL and q["状態"] == "開いている"
    result, _ = next_run(
        {q["番号"]: {"選んだ": "このままでよい", "理由": "別表を確認"}}, receipts.values()
    )
    assert result["測定"]["質問の条件"]["Q12"] == {"評価": 1, "呼び出し": 0}
    assert result["答えで閉じた問い"] == [q["番号"]]
    assert result["gate"]["門"] == gates.GO


def test_11_gate_keeps_prior_structural_failure_separate_from_pending_values():
    before = {"gate": {**gates.outcome({"前段の食い違い": 2}, {}), "原因の記録": ["S8-failure"]}}
    result, _ = run(member(), previous=before)
    assert result["gate"]["門"] == gates.STOP
    assert "S8-failure" in result["gate"]["原因の記録"]
    assert result["gate"]["測定"]["部材別の数量"] == (1, 1)
    assert result["帳票"] is None
    assert result["帳票のファイル"] == {}


def test_11_gate_measures_comparable_amounts_and_confirmed_amounts_independently():
    source = member()
    source["状態"] = "仮"
    result, receipts = run(source)
    gate = result["gate"]
    assert gate["測定"]["部材別の数量"] == (1, 1)
    assert gate["測定"]["確定した数量"] == (0, 1)
    assert gate["決まった"] == 0 and gate["割合"] == 0
    assert gate["門"] == gates.PROVISIONAL
    assert dict(gate["後で詰める"])["確定前に計算した数量が残る"] == 1
    assert receipts["S11-review"]["資料"]["shown"]["門の数"]["確定した数量"] == [0, 1]


def test_11_1_retains_an_unlinked_candidate_without_inventing_place_or_amount():
    source = member()
    del source["番号"], source["根拠の位置"]
    result, _ = run(source, current=[])
    assert result["数量"][0]["状態"] == "不明"
    assert result["数量"][0]["値"]["㎡"] is None
    assert result["測定"]["不足した欄"]["S6 部材の記録番号"] == 1
    assert result["測定"]["不足した欄"]["S6 図番"] == 1
    assert result["gate"]["測定"]["部材別の数量"] == (0, 1)


def test_11_1_incomplete_match_keeps_the_member_and_counts_missing_metadata():
    source = member()
    match = row("match-1", {"部材の番号": "column-1"}, stage="S8")
    del match["番号"], match["状態"]
    result, _ = run(source, matches=[match])
    assert len(result["数量"]) == 1
    assert result["数量"][0]["状態"] == "仮"
    assert result["数量"][0]["値"]["㎡"] == 6.0
    assert result["数量"][0]["頼った値"] == ["column-1", "plan-1"]
    missing = result["測定"]["不足した欄"]
    assert missing["S8 突き合わせの記録番号"] == 1
    assert missing["S8 突き合わせの状態"] == 1


def test_11_2b_failed_provider_records_last_fallback_as_a_human_question():
    async def failing(*args, **kwargs):
        return {"success": True, "raw_response": "{}"}

    result, receipts = run(member(), provider=failing)
    assert result["審査"]["状態"] == "不明"
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["測定"]["質問の条件"]["Q12"] == {"評価": 1, "呼び出し": 2}
    assert [row["原文"] for row in receipts["S11-review"]["試行"]] == ["{}", "{}"]
    assert [q["入力の型"] for q in result["questions"]] == ["I6"]


@pytest.mark.parametrize(
    "kind,extra,expected",
    [
        ("梁", {}, (7.92, 1.44)),
        ("壁", {"開口_mm": []}, (27.6, 7.2)),
        ("床", {"開口_mm": []}, (2.4, 1.2)),
        ("基礎", {}, (5.2, 1.2)),
    ],
)
def test_c11f_1_known_member_uses_product_formula(kind, extra, expected):
    source = member(種類=kind, 平面寸法_mm=[4000, 600], 高さ_mm=500, **extra)
    if kind == "壁":
        source["値"].update(平面寸法_mm=[4000, 600], 高さ_mm=3000)
    elif kind == "梁":
        source["値"]["高さ_mm"] = 600
    elif kind == "基礎":
        source["値"]["高さ_mm"] = 1000
        source["値"]["平面寸法_mm"] = [2000, 600]
    result, _ = run(source)
    amount = result["数量"][0]["値"]
    assert (amount["㎡"], amount["m³"]) == expected


def test_c11f_1_resolves_contact_by_record_number():
    column = member(接続部材の記録=["beam"])
    beam = member(
        "beam", 種類="梁", 平面寸法_mm=[2000, 600], 位置_mm=[1200, 0],
        下端_階相対_mm=2000, 高さ_mm=500, 接続部材の記録=["column-1"],
    )
    result, _ = run(column, beam)
    amount = next(r for r in result["数量"] if r["値"]["部材の記録"] == "column-1")
    assert amount["値"]["㎡"] == 5.7 and amount["値"]["m³"] == 0.72
    assert "beam" in amount["頼った値"]


def test_c11f_2_compares_embedded_height_and_uses_explicitly_revised_measurement():
    old = member()
    height = row("height", {
        "部材": "column-1", "柱の高さ_mm": 2500,
        "下端の床からの高さ_mm": 0, "階識別子": "1",
    }, stage="S7")
    disputed, _ = run(old, heights=[height])
    amount = disputed["数量"][0]
    assert amount["状態"] == "不明" and amount["値"]["㎡"] is None
    assert {entry["値"] for entry in amount["値"]["積算入力の食い違い"]["高さ_mm"]} == {2500, 3000}
    revised = {**height, "差し替え": {"前の値": {"柱の高さ_mm": 3000}}}
    result, _ = run(old, heights=[height], current=[old, revised], previous_result=disputed)
    amount = result["数量"][0]
    assert (amount["値"]["㎡"], amount["値"]["m³"]) == (5, 0.6)
    assert amount["値"]["積算入力の根拠"]["高さ_mm"] == "height"


def test_c11f_3_new_manual_question_carries_proof_and_accepts_quantity():
    source = member(種類="新しい型", 通り="X1/Y1", 切り出し={"画像の参照": "crop-1"})
    initial, _ = run(source)
    q = next(q for q in initial["questions"] if q["入力の型"] == "I7")
    assert q["手拾いの証明"]["場所"]["図番"] == "TEST-01"
    assert len(q["手拾いの証明"]["試した道"]) == 3
    answer = {"数量": 2.5, "単位": "㎡", "根拠": {"図番": "TEST-01", "計算式": "1.25*2"}}
    result, _ = run(source, answers={q["番号"]: answer})
    assert result["数量"][0]["値"]["㎡"] == 2.5
    assert result["答えで閉じた問い"] == [q["番号"]]


def test_c11f_4_receipt_waiting_for_answer_is_not_proved():
    picked = manual()
    picked["段"] = "S0"
    picked["値"] = {}
    proof = picked["手拾いの証明"]
    proof["試した道"] = ["通常の道:不足", "通常でない時の道:不足", "それも無い時の扱い:人へ"]
    proof["問いと答え"] = "Q-manual:答え待ち"
    result, _ = run(member(), prior_stages={"S0": {"records": [picked]}})
    assert result["gate"]["測定"]["手拾いの証明"] == (0, 1)
    assert result["帳票のファイル"] == {}


def test_c11f_5_review_uses_saved_check_with_its_number():
    source = member()
    check = row("check-1", {
        "検査": "帳票の比較", "区分": "柱", "単位": "㎡",
        "何": "独立した面積", "照合値": 5.0, "原因の段": "S7",
    }, stage="S9")
    check["頼った値"] = [source["番号"], "independent"]
    result, receipts = run(source, check={"records": [check]},
                           provider=reviewer_for([point("独立した面積")]))
    finding, = result["審査"]["確認した不一致"]
    assert finding["差"] == 1.0 and finding["番号"] == "check-1"
    assert result["戻す手"][0]["段"] == "S7"
    shown = receipts["S11-review"]["資料"]["shown"]
    assert shown["表"][0]["面積対体積比"] == pytest.approx(6 / 0.72)


def test_c11f_6_independent_saved_material_triggers_single_reread():
    check = {"帳票の読み直し資料": {"表": [{"行": 1, "型枠面積_㎡": 5}], "検算": []}}
    result, receipts = run(member(), check=check, provider=reviewer_for([point("独立した面積")]))
    trials = [t["型"] for r in receipts.values() for t in r["試行"] if not t.get("呼ばなかった")]
    assert Counter(trials) == {"Q12": 1, "Q11": 1}
    assert any(q["入力の型"] == "I6" for q in result["questions"])


def test_c11f_7_reuses_unaffected_calculation_after_manual_answer(monkeypatch):
    source, other = manual(), member()
    initial, _ = run(source, other)
    called = []
    original = s11_stage.calculation.calculate_member

    def watched(source, *args, **kwargs):
        called.append(source["番号"])
        return original(source, *args, **kwargs)

    monkeypatch.setattr(s11_stage.calculation, "calculate_member", watched)
    answer = {"数量": 2.5, "単位": "㎡", "根拠": {"図番": "TEST-01", "計算式": "1.25*2"}}
    result, _ = run(source, other, answers={"Q-manual": answer}, previous_result=initial)
    assert called == ["manual"]
    assert result["測定"]["流し直した数量"] == ["manual-S11-quantity"]
    assert result["答えで閉じた問い"] == ["Q-manual"]


def test_c11f_7_recalculates_linked_contact_after_its_dimensions_change():
    column = member(接続部材の記録=["beam"])
    beam = member("beam", 種類="梁", 平面寸法_mm=[2000, 600], 位置_mm=[1200, 0],
                  下端_階相対_mm=2000, 高さ_mm=500)
    independent = member("independent")
    initial, _ = run(column, beam, independent)
    revised = {**beam, "値": {**beam["値"], "高さ_mm": 250}}
    result, _ = run(column, revised, independent, previous_result=initial)
    assert set(result["測定"]["流し直した数量"]) == {"column-1-S11-quantity", "beam-S11-quantity"}
    amount = next(r["値"] for r in result["数量"] if r["値"]["部材の記録"] == "column-1")
    assert amount["㎡"] == 5.85


def test_c11f_8_groups_other_rows_with_amounts_and_trace():
    sources = [manual("one"), manual("two")]
    for source in sources:
        source["値"]["手拾い"] = {
            "数量": 1.25 if source["番号"] == "one" else 2.5, "単位": "㎡",
            "根拠": {"図番": "TEST-01", "計算式": "1.25" if source["番号"] == "one" else "2.5"},
        }
    result, _ = run(member(), *sources)
    for model in result["帳票"].values():
        assert len(model["明細"]) == 2
        assert model["明細"][-1]["name"] == "その他"
        assert model["明細"][-1]["formwork_area"] == 3.75
    internal = result["帳票"]["社内向け"]
    assert [r["formwork_area"] for r in internal["その他の内訳"]] == [1.25, 2.5]
    assert [r["根拠の記録"] for r in internal["その他の内訳"]] == ["one-S11-quantity", "two-S11-quantity"]


@pytest.mark.parametrize("cause", ["upstream", "proof"])
def test_c11f_9_stop_withdraws_current_reports_in_same_output(tmp_path, cause):
    source = member()
    initial, _ = run(source, out=tmp_path)
    assert len(list(tmp_path.glob("S11-*.xlsx"))) == 2
    before = {"gate": gates.outcome({"前段の食い違い": 1}, {})} if cause == "upstream" else {}
    current = [source, manual(proof=False)] if cause == "proof" else [source]
    stopped, _ = run(source, out=tmp_path, previous=before, current=current)
    assert stopped["gate"]["門"] == gates.STOP and stopped["帳票のファイル"] == {}
    assert stopped["帳票"] is None
    assert not list(tmp_path.glob("S11-*.xlsx")) and not list(tmp_path.glob("S11-*.pdf"))
    assert initial["帳票のファイル"]


def test_c11f_10_uses_current_nonmember_provisionals_and_bundled_questions():
    source = member()
    provisional = row("level", {"高さ_mm": 12}, stage="S7", state="仮", target="階の補足")
    result, receipts = run(source, current=[source, provisional],
                           provider=reviewer_for([point("比較A"), point("比較B")]))
    for model in result["帳票"].values():
        assert model["表紙"]["仮"] == 1
        assert model["表紙"]["頁上の印"] == "確定していない（仮 1 件）"
    assert [r["番号"] for r in result["帳票"]["社内向け"]["仮"]] == ["level"]
    assert result["gate"]["人に聞く"] == result["測定"]["人への問い"] == 1
    assert receipts["S11-review"]["資料"]["shown"]["門の数"]["仮"] == 1


def test_c11f_10_preserves_upstream_hold_without_calculating_its_member(monkeypatch, tmp_path):
    held = {**member("held", 符号="held"), "根拠の位置": {"頁": "TEST-01", "図": "TEST-01"}}
    kept = {**member("kept", 符号="kept"), "根拠の位置": {"頁": "TEST-02", "図": "TEST-02"}}
    calls = []
    calculate = s11_stage.calculation.calculate_member

    def spy(source, contacts=None):
        calls.append(source["番号"])
        return calculate(source, contacts)

    monkeypatch.setattr(s11_stage.calculation, "calculate_member", spy)
    result, _ = run(
        held, kept, out=tmp_path,
        previous={"帳票の付録": {"人への質問": {
            "保留した記録": [held["番号"]],
            "保留した図": ["TEST-01"],
            "確定帳票にできる": False,
        }}},
    )
    assert calls == ["kept"]
    assert result["数量"][0]["値"]["㎡"] == 6.0
    assert result["測定"]["数量を保留した部材"] == 1
    assert result["gate"]["門"] == gates.PROVISIONAL
    for model in result["帳票"].values():
        assert model["表紙"]["頁上の印"] == "確定していない（仮 1 件）"
    assert [record["番号"] for record in result["帳票"]["社内向け"]["仮"]] == ["held"]
    for files in result["帳票のファイル"].values():
        details = list(openpyxl.load_workbook(tmp_path / files["Excel"])["Details"].values)
        assert len(details) == 2 and details[1][0] == "kept"
        text = subprocess.run(["pdftotext", str(tmp_path / files["PDF"]), "-"],
                              check=True, capture_output=True).stdout.decode()
        assert "仮" in text and "kept" in text and "held" not in text.split("\f")[0]


def test_c11f_11_keeps_saved_gate_id_and_nested_measurement_in_both_exports(tmp_path):
    earlier = row("saved-gate-2", {"門": gates.GO, "手ごとの数": {"区画": [2, 3]}},
                  stage="S2", target="土台の出口の門")
    earlier["手"] = "2-門"
    result, _ = run(member(), prior_stages={"S2": {"records": [earlier]}}, out=tmp_path)
    file = result["帳票のファイル"]["社内向け"]
    sheet = openpyxl.load_workbook(tmp_path / file["Excel"])["段ごとの門の数"]
    assert sheet["B2"].value == "saved-gate-2"
    assert json.loads(sheet["C2"].value)["手ごとの数"]["区画"] == [2, 3]
    text = subprocess.run(["pdftotext", str(tmp_path / file["PDF"]), "-"],
                          check=True, capture_output=True).stdout.decode()
    assert "saved-gate-2" in text and "2/3" in text


def test_c11f_11_keeps_multiple_gate_records_from_the_same_stage(tmp_path):
    first = {**row("gate-6-support", {"測定": {"支え": [2, 3]}}, stage="S6"), "手": "6-門"}
    second = {**row("S6-gate", {"測定": {"区画": [4, 5]}}, stage="S6"), "手": "6-門"}
    result, _ = run(
        member(), out=tmp_path,
        prior_stages={"S6": {"records": [first, second], "帳票の段別測定": gates.internal_report([second])}},
    )
    file = result["帳票のファイル"]["社内向け"]
    with (tmp_path / file["Excel"]).open("rb") as stream:
        book = openpyxl.load_workbook(stream, read_only=True)
        saved = {number: json.loads(measurement) for _, number, measurement, _ in
                 book["段ごとの門の数"].iter_rows(min_row=2, values_only=True)}
        book.close()
    assert saved["gate-6-support"]["測定"]["支え"] == [2, 3]
    assert saved["S6-gate"]["測定"]["区画"] == [4, 5]
    text = subprocess.run(
        ["pdftotext", str(tmp_path / file["PDF"]), "-"], check=True, capture_output=True,
    ).stdout.decode()
    assert "gate-6-support" in text and "2/3" in text
    assert "S6-gate" in text and "4/5" in text


def test_c11f_12_saved_receipt_reads_records_and_keeps_gate(tmp_path):
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-c11/run_c11.py"
    spec = spec_from_file_location("verify_c11", path)
    replay = module_from_spec(spec)
    spec.loader.exec_module(replay)
    folder = tmp_path / "A"
    folder.mkdir()
    receipt = dict(manual(proof=False), 段="S0", 値={})
    for i in range(10):
        (folder / f"S{i}.json").write_text(json.dumps({
            "原本の指紋": "same", "gate": {"門": gates.GO},
            "records": [receipt] if i == 0 else [],
        }, ensure_ascii=False))
    args = type("Args", (), dict(input=tmp_path, 棟="A", height=None, matching=None, checks=None))
    before, _, _ = replay.saved_inputs(args, replay._reader())
    assert before["S0"]["records"][0]["番号"] == "manual"
    result, _ = run(member(), prior_stages={"S0": before["S0"]})
    assert result["gate"]["測定"]["手拾いの証明"] == (0, 1)
    assert result["帳票のファイル"] == {}


def test_compact_s10_handoff_matches_saved_quantity_records(tmp_path, monkeypatch):
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "docs/verification"
    monkeypatch.syspath_prepend(str(root / "harness-v2-c10"))
    modules = {}
    for name, path in (
        ("run_c10", root / "harness-v2-c10/run_c10.py"),
        ("run_c11", root / "harness-v2-c11/run_c11.py"),
        ("read_saved_stage", root / "harness-v2-c10/read_saved_stage.py"),
    ):
        spec = spec_from_file_location(name, path)
        modules[name] = module_from_spec(spec)
        spec.loader.exec_module(modules[name])

    replay = modules["run_c11"]
    reader = modules["read_saved_stage"]
    candidate = member("old")
    replacement = member("new", 接続部材の記録=["contact"])
    values = [
        dict(candidate, 差し替え先="new"),
        dict(replacement, 頼った値=["source"]),
        row("source", {"元の寸法_mm": 400}),
        row("contact", {"位置_mm": [1, 2]}),
        manual(),
        row("held", {"行き先": "後回し", "大きな資料": [1, 2, 3]}, state="仮"),
        row("unrelated", {"大きな資料": [1, 2, 3]}),
        row("added", {"形の採用": True}),
    ]
    picked, question = s6_hand_pick_and_question()
    values[4] = picked
    receipt = {"元の問いの番号": [question["番号"]], "閉じた問い": [question["番号"]],
               "差し替えた値": {"manual": picked}, "計画の記録": "S10-answer", "答え": {"確認": True}}
    handoff = {
        "原本の指紋": "same", "値の記録": values,
        "questions": [{"番号": "bundle", "項目": [question]}],
        "答えの記録": {question["番号"]: receipt},
        "追加の引き渡し": {"S6": {"支え": ["added"]}},
    }
    before = {"S6": {"支え": [candidate]}}
    original = tmp_path / "original.json"
    original.write_text(json.dumps(handoff, ensure_ascii=False))
    selected = reader.report_candidates(before)
    expected = replay.saved_questions(original, "same", selected, reader)
    compact = reader.compact_report_records(modules["run_c10"].report_handoff(handoff), before)
    output = tmp_path / "compact.json"
    output.write_text(json.dumps(compact, ensure_ascii=False))
    actual = replay.saved_questions(output, "same", selected, reader)
    assert actual == expected
    assert actual["questions"][0]["項目"] == [question]
    assert actual["答えの記録"][question["番号"]] == receipt
    rows = {record["番号"]: record for record in actual["値の記録"]}
    assert set(rows) == {"old", "new", "source", "contact", "manual", "held", "added"}
    assert rows["held"]["値"] == {"行き先": "後回し"}
    assert values[5]["値"]["大きな資料"] == [1, 2, 3]


def test_c11f_7_management_repair_numbers_do_not_close_an_individual_comparison():
    source = member()
    old, _ = run(source, provider=reviewer_for([point("別表")]))
    q = next(q for q in old["questions"] if q["種類"] == "審査")
    calls = []

    def remeasure(stage, records):
        calls.append((stage, records))
        return {"保存済みの修正": {"S11": {"修正した記録": list(records)}}}

    result, _ = run(source, previous_result=old, provider=reviewer_for([point("別表")]),
                    answers={q["番号"]: {"選んだ": "直す", "理由": "別表を差し替え"}},
                    remeasure=remeasure)
    assert calls == []
    assert q["番号"] not in result["答えで閉じた問い"]
    assert next(item for item in result["questions"] if item["番号"] == q["番号"])["状態"] == "直す待ち"
    assert result["gate"]["門"] == gates.PROVISIONAL


def test_c11f_1_uses_stair_formula_with_confirmed_sides_and_landing():
    stair = member(種類="階段", 平面寸法_mm=[1000, 4000], 高さ_mm=3000,
                   段数=10, 踏面_mm=400, 蹴上_mm=300, 側板のせい_mm=200, 踊り場_mm=[])
    result, _ = run(stair)
    amount = result["数量"][0]["値"]
    # 斜面 5 × 1、踏面 10 × 0.4 × 1、蹴上 10 × 0.3 × 1、側板 5 × 0.2 × 2。
    assert (amount["㎡"], amount["m³"]) == (14.0, 6.0)


def _normal_entry_case(monkeypatch, tmp_path, *, receipt=None):
    import hashlib
    from src.services.harness_v2 import pipeline

    output = tmp_path / "run"
    output.mkdir()
    pdf = tmp_path / "synthetic.pdf"
    pdf.write_bytes(b"synthetic")
    fingerprint = hashlib.sha256(pdf.read_bytes()).hexdigest()
    monkeypatch.setattr(s0_intake, "load_truth", lambda _: {"source_sha256": fingerprint, "pages": []})
    before = {}
    for i in range(11):
        stage = f"S{i}"
        result = {"原本の指紋": fingerprint, "gate": {"門": gates.GO}, "records": [], "questions": []}
        if i == 0 and receipt:
            result["records"] = [receipt]
        if i == 6:
            result["支え"] = [member()]
        before[stage] = result
        pipeline.save_json(output / f"{stage}.json", result)
    return pipeline, pdf, output, before


def test_c11f_12_normal_entry_and_saved_entry_stop_for_same_receipt(monkeypatch, tmp_path):
    receipt = dict(manual(proof=False), 段="S0", 値={})
    pipeline, pdf, output, before = _normal_entry_case(monkeypatch, tmp_path, receipt=receipt)

    pipeline.run_stage("S11", pdf, tmp_path / "intake", output)
    saved = pipeline.read_json(output / "S11.json")
    with PipelineAI(MockAnswers(), None, {}) as ai:
        direct = s11_stage.run_saved_stages(before, ai)
    assert saved["gate"]["測定"]["手拾いの証明"] == [0, 1]
    assert direct["gate"]["測定"]["手拾いの証明"] == (0, 1)
    assert saved["帳票のファイル"] == direct["帳票のファイル"] == {}


@pytest.mark.parametrize("cause", ["停止", "不足", "古い版"])
def test_c11f_9_normal_entry_withdraws_current_reports_when_upstream_changes(monkeypatch, tmp_path, cause):
    pipeline, pdf, output, before = _normal_entry_case(monkeypatch, tmp_path)
    pipeline.run_stage("S11", pdf, tmp_path / "intake", output)
    current = output / "S11-帳票"
    files = {p.name: p.read_bytes() for p in current.glob("S11-*")}
    assert len(files) == 4

    prior = output / "S9.json"
    if cause == "停止":
        before["S9"]["gate"] = gates.outcome({"元の段で直す": 1}, {})
        pipeline.save_json(prior, before["S9"])
        pipeline.run_stage("S11", pdf, tmp_path / "intake", output)
        saved = pipeline.read_json(output / "S11.json")
        assert saved["gate"]["門"] == gates.STOP
        assert saved["帳票のファイル"] == {}
    elif cause == "不足":
        prior.unlink()
        with pytest.raises(FileNotFoundError):
            pipeline.run_stage("S11", pdf, tmp_path / "intake", output)
    else:
        before["S9"]["上流の版"] = {"S8": "古い版"}
        pipeline.save_json(prior, before["S9"])
        with pytest.raises(ValueError, match="前の記録が変わりました"):
            pipeline.run_stage("S11", pdf, tmp_path / "intake", output)

    assert not list(current.glob("S11-*"))
    assert {p.name: p.read_bytes() for p in (current / "履歴").glob("*/*")} == files


def test_report_open_ends_are_rechecked_from_the_product_quantity_and_not_the_edge_count(monkeypatch, tmp_path):
    pipeline, pdf, output, before = _normal_entry_case(monkeypatch, tmp_path)
    wall = member("wall", 種類="壁", 位置_mm=[0, 0], 平面寸法_mm=[2000, 200],
                  接続部材の記録=["stopper"], 開口_mm=[])
    wall.update(対象="壁の形")
    stopper = member("stopper", 位置_mm=[1200, 0], 断面_mm=[400, 600])
    check = row("S9-ends-wall", {"検査": "小口の件数", "部材の番号": "wall",
                                "小口の件数": 2, "帳票の件数": None}, stage="S9", state="不明")
    before["S6"].update({"壁": [wall], "支え": [stopper], "records": [wall, stopper]})
    before["S9"]["records"] = [check]
    for name in ("S6", "S9"):
        pipeline.save_json(output / f"{name}.json", before[name])

    pipeline.run_stage("S11", pdf, tmp_path / "intake", output)
    result = pipeline.read_json(output / "S11.json")
    end, = [line for line in result["帳票の掲載行"] if line["値"]["区分"] == "小口"]
    assert end["値"]["部材の番号"] == "wall"
    rechecked, = result["小口の帳票照合"]
    assert rechecked["値"]["不足の件数"] == 1
    assert rechecked["値"]["帳票の件数"] == 1
    assert rechecked["値"]["小口の件数"] == 2
    assert check["番号"] in rechecked["頼った値"]
    assert end["番号"] in rechecked["頼った値"]
    assert "wall-S9-report" not in rechecked["頼った値"]
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert any(q["段"] == "S9" and rechecked["番号"] in q["頼った値"] for q in result["questions"])

    before["S6"]["壁"] = [{**wall, "値": {**wall["値"], "接続部材の記録": None}}]
    pipeline.save_json(output / "S6.json", before["S6"])
    pipeline.run_stage("S11", pdf, tmp_path / "intake", output)
    saved = pipeline.read_json(output / "S11.json")
    assert saved["小口の帳票照合"][0]["値"]["帳票の件数"] is None


def test_shape_handoff_requires_complete_faces_before_publishing_contacts():
    from src.services.harness_v2 import s6_stage

    ring = [(0, 0), (400, 0), (400, 600), (0, 600), (0, 0)]
    source = member(外周_mm=ring)
    source["値"].pop("接続部材の記録")
    sides = list(zip(ring, ring[1:]))
    source["辺ごとの接する物"] = [
        {"辺": edge, "面": face, "接する物": "beam" if face == "側面1" else "小口"}
        for face in ("側面1", "上端") for edge in sides
    ]
    assert s6_stage._contact_inventory([source], {"beam", "小口"}) == [False]
    assert "接続部材の記録" not in source["値"]
    source["辺ごとの接する物"].extend(
        {"辺": edge, "面": "下端", "接する物": "小口"} for edge in sides
    )
    assert s6_stage._contact_inventory([source], {"beam", "小口"}) == [True]
    assert source["値"]["接続部材の記録"] == ["beam"]
    assert source["値"]["接続の根拠"] == [source["番号"]]


def test_quantity_without_its_saved_drawing_reference_stays_unconfirmed(tmp_path):
    source = member()
    decision = {"値の記録": [source], "数量への記録の番号": [source["番号"]]}
    result, _ = run(source, previous=decision, out=tmp_path)
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["gate"]["測定"]["部材別の数量"] == (0, 1)
    assert result["数量"][0]["値"]["㎡"] is None
    assert result["数量"][0]["値"]["根拠が無い記録"] == ["plan-1"]


def test_calculation_cross_checks_the_saved_shelf_without_silently_replacing_dimensions():
    source = member()
    source["頼った値"] = []
    shelf = {**row("shelf", {}, stage="S4"), "頼った値": [], "仮置き": {
        "使う段の手": "11-1", "行き先": "未定", "使用先の記録": [source["番号"]],
        "最初の読み": {"高さ_mm": 3000},
    }}
    recorded, _ = run(source, previous={"棚": [shelf]})
    assert recorded["数量"][0]["値"]["㎡"] == 6
    assert recorded["棚"][0]["仮置き"]["後の読み"] == {"高さ_mm": 3000}
    assert "shelf" in recorded["数量"][0]["頼った値"]
    different = {**shelf, "仮置き": {**shelf["仮置き"], "最初の読み": {"高さ_mm": 3100}}}
    pending, _ = run(source, previous={"棚": [different]})
    assert pending["数量"][0]["値"]["㎡"] is None
    assert pending["棚"][0]["仮置き"]["最初の読み"] == {"高さ_mm": 3100}
    assert pending["棚"][0]["仮置き"]["後の読み"] == {"高さ_mm": 3000}
    assert pending["questions"]


def test_report_uses_drawing_title_number_without_overwriting_the_page_reference(tmp_path):
    part = {**member(), "根拠の位置": {"頁": "source#p3"}, "頼った値": []}
    title = row("S1-original-p3-title", {"図番": "D-123"}, stage="S1", page="source#p3")
    title["頼った値"] = []
    result, _ = run(part, prior_stages={"S1": {"records": [title]}}, out=tmp_path)
    issued = result["帳票のファイル"]["社内向け"]["Excel"]
    details = openpyxl.load_workbook(tmp_path / issued)["Details"]
    assert details["G2"].value == "D-123"
    assert result["数量"][0]["根拠の位置"]["頁"] == "source#p3"
    assert title["番号"] in result["数量"][0]["頼った値"]


def test_report_reads_new_native_member_rows_after_an_upstream_answer():
    old, added = member("old"), member("new")
    for item in (old, added):
        item["頼った値"] = []
    saved = {
        "値の記録": [added], "数量への記録の番号": ["new"], "除いた記録": ["old"],
        "追加の引き渡し": {"S6": {"支え": ["new"]}},
    }
    result, _ = run(old, current=[added], previous=saved)
    amount, = result["数量"]
    assert amount["値"]["部材の記録"] == "new"
    assert amount["値"]["㎡"] == 6.0


@pytest.mark.parametrize("landing, expected", [([], 14.0), ([1500, 2000], 17.0), ([31000, 2000], None)])
def test_end_stair_landing_omission_requires_an_answer(landing, expected):
    stair = member(種類="階段", 平面寸法_mm=[1000, 4000], 高さ_mm=3000,
                   段数=10, 踏面_mm=400, 蹴上_mm=300, 側板のせい_mm=200, 踊り場_mm=landing)
    result, _ = run(stair)
    amount, = result["数量"]
    assert amount["値"]["㎡"] == expected
    if expected is None:
        assert amount["値"]["m³"] is None
        assert amount["状態"] == "不明"
        assert result["gate"]["測定"]["部材別の数量"] == (0, 1)
        inquiry, = result["questions"]
        assert inquiry["入力の型"] == "I7" and "踊り場" in inquiry["理由"]


def test_end_manual_answer_uses_drawing_number_and_preserves_page():
    part = member(種類="未分類", 通り="X1/Y1", 切り出し={"画像の参照": "crop"},)
    part["根拠の位置"]["頁"] = "p1"
    title = row("S1-p1-title", {"図番": "S-01"}, stage="S1", page="p1")
    earlier = {"S1": {"records": [title]}}
    prior, _ = run(part, prior_stages=earlier)
    inquiry, = prior["questions"]
    assert inquiry["手拾いの証明"]["場所"]["図番"] == "S-01"
    answer = {"数量": 6, "単位": "㎡", "根拠": {"図番": "S-01", "計算式": "2*3"}}
    result, _ = run(part, prior_stages=earlier, answers={inquiry["番号"]: answer})
    assert result["答えで閉じた問い"] == [inquiry["番号"]]
    quantity, = result["数量"]
    assert quantity["根拠の位置"]["頁"] == "p1"
    assert result["手拾い"]["一覧"][0]["手拾いの証明"]["場所"]["図番"] == "S-01"


def test_end_positive_small_exposure_is_listed_before_display_rounding():
    wall = member("wall", 種類="壁", 平面寸法_mm=[2000, 200], 高さ_mm=1000,
                  接続部材の記録=["stopper"], 開口_mm=[])
    stopper = member("stopper", 位置_mm=[1200, -4], 断面_mm=[400, 200], 高さ_mm=1000)
    quantity, _ = s11_calculation.calculate_member(wall, {"stopper": stopper})
    lines = list(s11_stage._report_open_end_lines([quantity]))
    end, = [line for line in lines if line["値"].get("側") == "+"]
    assert end["値"]["㎡"] == pytest.approx(0.004)
    assert end["値"]["表示_㎡"] == 0.0


@pytest.mark.parametrize("opening_state, expected", [("なし", (12.8, 1.2)),
                                                        ("確定", (10.8, 1.0)),
                                                        ("仮", (None, None))])
def test_end_shape_openings_reach_the_normal_entry(monkeypatch, tmp_path, opening_state, expected):
    from src.services.harness_v2 import s6_stage
    from src.services.harness_v2.stage_parts import StageParts
    from test_harness_v2_pre6b_wall import JOB, opening_mark

    pipeline, pdf, output, before = _normal_entry_case(monkeypatch, tmp_path)
    ring = [(-1500, -100), (1500, -100), (1500, 100), (-1500, 100), (-1500, -100)]
    wall = member("wall", 種類="壁", 外周_mm=ring, 高さ_mm=2000, 両面の外形の面積_mm2=12000000,
                  長さ_mm=3000, 下端_mm=0, 上端_mm=2000, 図=JOB["図"], 棟=JOB["棟"], 床の階=JOB["床の階"])
    wall["値"].pop("接続部材の記録")
    wall.update(対象="壁の形", 頼った値=[])
    wall["辺ごとの接する物"] = [{"辺": edge, "面": face, "接する物": "小口"}
                               for face in ("側面1", "上端", "下端") for edge in zip(ring, ring[1:])]
    ledger = row("joinery", {"記号": "AW1", "種類": "窓", "幅_mm": 1000, "高さ_mm": 1000},
                 target="建具の台帳", state="仮" if opening_state == "仮" else "確定")
    walls = [wall]
    parts = StageParts([wall, ledger], "合成", "S6", "代役", {}, {})
    openings, _ = s6_stage._wall_opening_parts(
        [ledger], [] if opening_state == "なし" else [opening_mark()], walls, {}, parts,
        s6_stage.geometry.OPENING_LIMIT_MM2,
    )
    wall, = walls
    s6_stage._contact_inventory([wall], {"小口"})
    before["S6"].update({"壁": [wall], "records": [wall, ledger, *openings]})
    pipeline.save_json(output / "S6.json", before["S6"])
    pipeline.run_stage("S11", pdf, tmp_path / "intake", output)
    result = pipeline.read_json(output / "S11.json")
    quantity = next(r for r in result["数量"] if r["値"]["部材の記録"] == "wall")
    assert (quantity["値"]["㎡"], quantity["値"]["m³"]) == expected
    if opening_state == "確定":
        assert openings[0]["番号"] in quantity["頼った値"]
    if opening_state == "なし":
        assert wall["値"]["開口_mm"] == []


def independent_amount(number, amount, *, alternate=False):
    return {**row(number, {"区分": "柱", "単位": "㎡", "数量": amount, "何": "独立した面積",
                           "読み直し用": alternate}, stage="S2", target="帳票の独立資料"), "頼った値": []}


def checked_report_sources(*evidence):
    from src.services.harness_v2 import s9_stage

    return s9_stage.run_stage({}, {}, {}, {}, {}, {}, {}, prior_records=evidence)


def test_end_s9_transfers_independent_amounts_to_s11():
    check = checked_report_sources(independent_amount("other-takeoff", 5))
    result, _ = run(member(), check=check, provider=reviewer_for([point("独立した面積")]))
    finding, = result["審査"]["確認した不一致"]
    assert (finding["計算値"], finding["照合値"], finding["差"]) == (6, 5, 1)
    assert "other-takeoff" in finding["頼った値"]


@pytest.mark.parametrize("with_verification", [False, True])
def test_end_reread_replaces_unverified_finding_only_with_independent_comparison(with_verification):
    alternative = [
        independent_amount("other-takeoff", 6, alternate=True)
    ] if with_verification else [independent_amount("other-takeoff", 6, alternate=True),
                                  independent_amount("conflicting-takeoff", 5, alternate=True)]
    check = checked_report_sources(*alternative)
    result, receipts = run(member(), check=check, provider=reviewer_for([point("独立した面積")]))
    trials = [t["型"] for r in receipts.values() for t in r["試行"] if not t.get("呼ばなかった")]
    assert Counter(trials) == {"Q12": 1, "Q11": 1}
    pending = [q for q in result["questions"] if q.get("入力の型") == "I6"]
    assert len(pending) == int(not with_verification)


@pytest.mark.parametrize("replace_member", [True, False])
def test_end_review_cannot_reuse_an_answer_after_member_or_evidence_changes(replace_member):
    source = member()
    initial, _ = run(source, provider=reviewer_for([point("未測定")]))
    inquiry, = [q for q in initial["questions"] if q["種類"] == "審査"]
    revised = member("other") if replace_member else {**source, "理由": "元の証拠の改訂"}
    answer = {"選んだ": "このままでよい", "理由": "前の版を確認"}
    accepted, _ = run(source, previous_result=initial, provider=reviewer_for([point("未測定")]),
                      answers={inquiry["番号"]: answer})
    assert inquiry["番号"] in accepted["答えで閉じた問い"]
    result, _ = run(revised, previous_result=accepted, provider=reviewer_for([point("未測定")]),
                    answers={inquiry["番号"]: answer})
    assert inquiry["番号"] not in result["答えで閉じた問い"]
    assert result["審査の回答履歴"][inquiry["番号"]]["答え"]["理由"] == answer["理由"]
    pending, = [q for q in result["questions"] if q["種類"] == "審査"]
    assert pending["番号"] != inquiry["番号"] and pending["状態"] == "開いている"


def test_end_saved_report_restores_transitive_sources_and_compares_explicit_amounts(monkeypatch, tmp_path):
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    pipeline, pdf, out, before = _normal_entry_case(monkeypatch, tmp_path)
    part = member()
    plan = row("plan-1", {"寸法の根拠": 1}, stage="S2")
    plan["頼った値"] = ["source-1"]
    origin = row("source-1", {"計測": 1}, stage="S0")
    origin["頼った値"] = []
    before["S0"]["records"] = [origin]
    before["S2"]["records"] = [plan]
    before["S6"].update({"records": [part], "支え": [part]})
    before["S10"].update({"値の記録": [part], "数量への記録の番号": [part["番号"]]})
    for stage, data in before.items():
        pipeline.save_json(out / f"{stage}.json", data)
    pipeline.run_stage("S11", pdf, tmp_path / "intake", out)
    normal = pipeline.read_json(out / "S11.json")

    spec = spec_from_file_location("run_c11", Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-c11/run_c11.py")
    replay = module_from_spec(spec)
    spec.loader.exec_module(replay)
    args = type("Args", (), dict(input=out.parent, 棟=out.name, height=None, matching=None, checks=None))
    reader = replay._reader()
    saved, _, fingerprint = replay.saved_inputs(args, reader)
    question = replay.saved_questions(out / "S10.json", fingerprint, reader.report_candidates(saved), reader)
    replay.restore_dependencies(args, saved, question, reader)
    with PipelineAI(MockAnswers(), None, {}) as ai:
        recovered = s11_stage.run_saved_stages({**saved, "S10": question}, ai)
    assert recovered["数量"] == normal["数量"]
    amounts = replay.compare_amounts(recovered, {"column-1": {"㎡": 6.0, "m³": 0.720}})
    assert amounts == {"一致": 2, "不一致": 0, "未計算": 0, "照合対象": 2}
    assert replay.compare_amounts(recovered, {"column-1": {"㎡": 5.0}})["不一致"] == 1
    assert replay.compare_amounts(recovered, {"missing": {"㎡": 6.0}})["未計算"] == 1


@pytest.mark.parametrize("wanted, closes", [(5.0, True), (4.0, False)])
def test_end_individual_report_answer_rechecks_the_same_comparison(monkeypatch, tmp_path, wanted, closes):
    from test_harness_v2_c10_stage import inquiry

    pipeline, pdf, output, before = _normal_entry_case(monkeypatch, tmp_path)
    origin = row("dimension", {"図": "first", "高さ_mm": 3000}, stage="S4", state="仮")
    origin.update(手="4-2", 問いの番号="dimension-q", 頼った値=[])
    origin_question = inquiry("dimension-q", "高さ", stage="S4", 手="4-2", 受ける形={"単位": "mm"})
    prior = {**member("column", 図="first"), "頼った値": ["dimension"]}
    independent = {**member("beam", 種類="梁", 平面寸法_mm=[2000, 400], 図="second"), "頼った値": []}
    before["S4"].update(records=[origin], questions=[origin_question])
    before["S6"].update(records=[prior, independent], 支え=[prior, independent])
    for name in ("S4", "S6"):
        pipeline.save_json(output / f"{name}.json", before[name])

    provider = reviewer_for([point("独立した面積")])
    pipeline.run_stage("S11", pdf, tmp_path / "intake", output, transport=provider)
    initial = pipeline.read_json(output / "S11.json")
    question, = [q for q in initial["questions"] if q.get("種類") == "審査"]
    [comparison] = [r for r in checked_report_sources(independent_amount("comparison", wanted))["records"]
                    if r["対象"] == "帳票の比較"]
    before["S9"]["records"] = [comparison]
    pipeline.save_json(output / "S9.json", before["S9"])
    calls = []

    def reexecute(name, history, saved, submitted, **_):
        calls.append(name)
        if name == "S4":
            assert submitted["dimension-q"]["値"] == 2500
            fixed = {**origin, "値": {**origin["値"], "高さ_mm": 2500}, "状態": "確定", "確かめ": "通った"}
            return {**saved, "records": [fixed], "questions": []}
        assert name == "S6" and history["S4"]["records"][0]["値"]["高さ_mm"] == 2500
        return {**saved, "records": [{**prior, "値": {**prior["値"], "高さ_mm": 2500}}, independent]}

    monkeypatch.setattr(pipeline, "_saved_stage_execution", reexecute)
    answer = {"選んだ": "直す", "理由": "照合資料で高さを確認", "元の問いの番号": "dimension-q",
              "訂正した答え": {"値": 2500, "単位": "mm"}}
    pipeline.run_stage("S11", pdf, tmp_path / "intake", output, transport=reviewer_for([point("独立した面積", "5.0")]),
                       answers={question["番号"]: answer})
    observed = pipeline.read_json(output / "S11.json")
    assert calls == ["S4", "S6"]
    assert observed["測定"]["流し直した数量"] == ["column-S11-quantity"]
    followup, = [q for q in observed["questions"] if q["番号"] == question["番号"]]
    assert followup["状態"] == ("閉じた" if closes else "直す待ち")
    assert followup["再検算"]["差"] == (0 if closes else 1)


def test_end_partial_group_is_not_compared_with_a_complete_independent_amount():
    unknown = member("unknown", 接続部材の記録=None)
    check = checked_report_sources(independent_amount("other-takeoff", 12))
    result, _ = run(member(), unknown, check=check, provider=reviewer_for([point("独立した面積")]))
    assert result["gate"]["門"] == gates.PROVISIONAL
    assert result["審査"]["確認した不一致"] == []
    assert {"区分": "柱", "単位": "㎡", "状態": "未比較"} in result["帳票の区分比較"]


def test_saved_checks_read_only_the_report_fields_and_keep_the_same_result():
    from collections import UserDict

    item = member()
    check = {"records": [row("fact", {"検査": "照合"}, stage="S9")], "帳票の検算": []}

    class Saved(UserDict):
        def __getitem__(self, key):
            assert key != "質問の記録", "帳票の検算には前段の全受領票の展開は不要"
            return super().__getitem__(key)

    expected, _ = run(item, check=check)
    actual, _ = run(item, check=Saved({**check, "質問の記録": []}))
    for field in ("数量", "gate", "審査", "計算の入力の指紋"):
        assert actual[field] == expected[field]


@pytest.mark.parametrize("broken_proof", (False, True))
def test_saved_report_keeps_all_results_without_expanding_input_columns(tmp_path, monkeypatch, broken_proof):
    from hashlib import sha256
    from pypdf import PdfReader
    from src.services.harness_v2 import pipeline, pipeline_stream

    source = member()
    evidence = row("plan-1", {}, stage="S2")
    evidence["頼った値"] = []
    settled = row("settled", {"長い補助欄": "保管する"}, stage="S8")
    pending = row("pending", {"数": 3}, state="仮")
    unknown = row("unknown", {"理由": "未確認"}, state="不明")
    shelf = row("shelf", {"数": 3}, state="仮")
    shelf["仮置き"] = {"使う段の手": "11-1", "最初の読み": 3}
    review = row("s9-ends", {"検査": "小口の件数", "部材の番号": "column-1", "小口の件数": 2}, stage="S9")
    questions = [{"番号": "group", "理由": "合成", "状態": "開いている", "頁": "P1", "項目": [
        {"番号": "q-one", "状態": "開いている"}, {"番号": "q-two", "状態": "閉じた"},
    ]}]
    current = [source, settled, pending, unknown, shelf]
    if broken_proof:
        current.append(manual("manual", proof=False))
    before = {f"S{i}": {"records": [], "questions": []} for i in range(11)}
    before["S2"]["records"] = [evidence]
    before["S6"] = {"支え": [source], "records": [source], "questions": []}
    before["S9"]["records"] = [review]
    before["S10"].update({"値の記録": current, "数量への記録の番号": [source["番号"]], "questions": questions})
    for stage, saved in before.items():
        pipeline.save_json(tmp_path / f"{stage}.json", saved)
    paths = [tmp_path / "full", tmp_path / "indexed"]
    with PipelineAI(MockAnswers(), None, {}) as ai:
        expected = s11_stage.run_saved_stages(before, ai, out=paths[0])
    expected_versions = pipeline.stage_versions(before)
    normal_read = pipeline_stream._Field.read

    with pipeline_stream.stage_io(minimum_bytes=0):
        saved = {stage: pipeline.read_json(tmp_path / f"{stage}.json") for stage in before}
        assert pipeline.stage_versions(saved) == expected_versions
        def prevent_whole_column(field, key):
            assert key not in ("records", "値の記録"), f"{key} を全行展開"
            return normal_read(field, key)
        monkeypatch.setattr(pipeline_stream._Field, "read", prevent_whole_column)
        with PipelineAI(MockAnswers(), None, {}) as ai:
            actual = s11_stage.run_saved_stages(saved, ai, out=paths[1])
        assert pipeline._cause_versions(saved, [evidence["番号"]]) == pipeline._cause_versions(before, [evidence["番号"]])
    assert actual == expected
    assert actual["計算の入力の指紋"]["settled"] == sha256(json.dumps(settled, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    assert actual["測定"]["前の段の未回答"] == 1
    assert actual["小口の帳票照合"]
    if broken_proof:
        assert actual["手拾い"]["不足"]
        assert not actual["帳票のファイル"]
    else:
        assert actual["帳票"]["提出用"]["表紙"]["不明"] == 1
        assert set(actual["帳票のファイル"]) == {"提出用", "社内向け"}
        for documents in actual["帳票のファイル"].values():
            books = [openpyxl.load_workbook(path / documents["Excel"], read_only=True) for path in paths]
            try:
                assert books[0].sheetnames == books[1].sheetnames
                for title in books[0].sheetnames:
                    assert list(books[0][title].values) == list(books[1][title].values)
            finally:
                for book in books:
                    book.close()
            texts = [[p.extract_text() for p in PdfReader(path / documents["PDF"]).pages] for path in paths]
            assert texts[0] == texts[1]


def test_internal_pdf_groups_only_contiguous_pending_questions_and_matching_references(tmp_path):
    questions = [
        {"番号": f"open-{i}", "頁": "A", "状態": "開いている", "理由": "照合", "件数": i + 1}
        for i in range(10)
    ]
    for i, change in enumerate((
        {"答え": {"数": 0}}, {"状態": "閉じた"}, {"答え": False}, {"頁": "B"},
        {"状態": "直す待ち"}, {"理由": "再確認"}, {},
    )):
        questions.append({**questions[0], "番号": f"one-{i}", **change})
    references = [
        {**row(f"ref-{i}", {"参考の理由": "読み", "影響面積_m2": 2}),
         "頼った値": [f"proof-{i}"]}
        for i in range(13)
    ]
    references[10]["根拠の位置"]["頁"] = "B"
    references[11]["状態"] = "仮"
    references[12]["値"]["影響面積_m2"] = 0
    result, _ = run(
        member(), previous={"questions": questions},
        check={"帳票の付録": {"参考の一覧": references}}, out=tmp_path,
    )
    files = result["帳票のファイル"]
    book = openpyxl.load_workbook(tmp_path / files["社内向け"]["Excel"], read_only=True)
    assert list(book["質問と答え"].values)[1:18] == [
        (q["番号"], q["頁"], q["理由"], q["状態"],
         json.dumps(q["答え"], ensure_ascii=False) if "答え" in q else None, q["件数"])
        for q in questions
    ]
    assert list(book["参考"].values)[1:] == [
        (r["番号"], r["値"]["影響面積_m2"], "読み", r["頼った値"][0]) for r in references
    ]
    book.close()

    def read(edition):
        path = tmp_path / files[edition]["PDF"]
        output = subprocess.run(["pdftotext", str(path), "-"], check=True, capture_output=True)
        return "".join(output.stdout.decode().split())

    text = read("社内向け")
    assert "未回答10件・55項目" in text and "Excel「質問と答え」2〜11行" in text
    assert "open-0" not in text
    assert all(f"one-{i}" in text for i in range(7))
    assert '"数":0' in text and "false" in text
    assert "参考10件" in text and "Excel「参考」2〜11行" in text
    assert "proof-0" not in text and all(f"proof-{i}" in text for i in range(10, 13))
    assert "Excel「" not in read("提出用")


def test_internal_pdf_indexes_large_provisional_runs_and_excel_preserves_long_fields(tmp_path):
    from src.services.harness_v2 import s11_reports

    records = [
        {**row(f"number-{i}", {}, state="仮"), "頼った値": [f"proof-{i}"]}
        for i in range(1001)
    ]
    long_text = "あ" * 32767 + "=2+3"
    records[-1].update(理由="別の読み", 頼った値=[long_text, "末尾"])
    model = s11_reports.format_reports([], records)["社内向け"]
    measurements = {"確認": long_text}
    model.update(質問と答え=[], 参考=[], 段ごとの門の数=[
        {"段": "S10", "門の記録": "gate", "測定": measurements}
    ])
    files = s11_stage._write_reports({"社内向け": model}, tmp_path)["社内向け"]
    book = openpyxl.load_workbook(tmp_path / files["Excel"], read_only=True)
    provisional = list(book["仮"].values)[1:]
    assert [r[0] for r in provisional] == [r["番号"] for r in records]
    assert [r[4] for r in provisional[:-1]] == [f"proof-{i}" for i in range(1000)]
    assert provisional[-1][-1] == "全文は「仮の長文」2～3行"
    evidence = list(book["仮の長文"].values)[1:]
    assert [r[:3] for r in evidence] == [(1002, "根拠の記録", 1), (1002, "根拠の記録", 2)]
    assert "".join(r[3] for r in evidence) == long_text + "、末尾"
    assert book["仮の長文"]["D3"].data_type == "s"
    extra = list(book["段ごとの門の数の長文"].values)[1:]
    assert "".join(r[3] for r in extra if r[1] == "測定") == json.dumps(
        measurements, ensure_ascii=False
    )
    assert "".join(r[3] for r in extra if r[1] == "数の内訳") == "確認 " + long_text
    book.close()
    output = subprocess.run(
        ["pdftotext", "-layout", str(tmp_path / files["PDF"]), "-"],
        check=True, capture_output=True,
    )
    pages = output.stdout.decode().rstrip("\f").split("\f")
    assert len(pages) == 3
    assert all("確定していない（仮1001件）" in "".join(page.split()) for page in pages)
    text = "".join("".join(pages).split())
    assert "1000件" in text and "2〜1001行" in text
    assert "number-1000" in text and "1002行" in text
    assert "Excel「段ごとの門の数」2行" in text


def test_saved_and_normal_report_include_only_current_grid_reply(tmp_path, monkeypatch):
    from src.services.harness_v2 import pipeline_stream, s2_grid

    pipeline, pdf, output, before = _normal_entry_case(monkeypatch, tmp_path)
    number = "Q-grid-test"
    question = s2_grid.question(number, "2-1", "合成", "通り芯に使いますか", "端の丸がない")
    question.update(記録="grid-test", 頁="p1", 状態="閉じた")
    record = dict(row("grid-test", {"名前": "X2"}, stage="S2"), 問いの番号=number, 出どころ="人")
    before["S2"].update(records=[record], questions=[question])
    before["S10"]["値の記録"] = [record]
    for name in ("X2", "X4"):
        reply = {"選んだ": "使う（名前を入力する）", "文字": name}
        answer = {**reply, "添付": "/private/photo", "画像_png": "hidden", "備考": "hidden"}
        question["答え"] = answer
        record["値"]["名前"] = name
        before["S2"]["人の答え"] = {number: answer, "other": reply}
        for stage in ("S2", "S10"):
            pipeline.save_json(output / f"{stage}.json", before[stage])
        pipeline.run_stage("S11", pdf, tmp_path / "intake", output)
        saved = pipeline.read_json(output / "S11.json")
        assert number not in saved["人の答え"]
        assert "質問と答え" not in saved["帳票"]["提出用"]
        documents = saved["帳票のファイル"]["社内向け"]
        folder = output / "S11-帳票"
        book = openpyxl.load_workbook(folder / documents["Excel"], read_only=True)
        assert list(book["質問と答え"].values)[1:] == [
            (number, "p1", "端の丸がない", "閉じた", json.dumps(reply, ensure_ascii=False), 1)
        ]
        book.close()
        text = subprocess.run(
            ["pdftotext", str(folder / documents["PDF"]), "-"], capture_output=True, check=True
        ).stdout.decode()
        assert text.count(number) == 1 and name in text and "hidden" not in text
        assert "/private/" not in text
    read = pipeline_stream._Field.read

    def prevent_full_questions(field, key):
        assert key != "questions"
        return read(field, key)

    with pipeline_stream.stage_io(minimum_bytes=0), PipelineAI(MockAnswers(), None, {}) as ai:
        stages = {stage: pipeline.read_json(output / f"{stage}.json") for stage in before}
        monkeypatch.setattr(pipeline_stream._Field, "read", prevent_full_questions)
        direct = s11_stage.run_saved_stages(stages, ai)
    assert direct["帳票"]["社内向け"]["質問と答え"] == saved["帳票"]["社内向け"]["質問と答え"]


def test_earlier_answers_keep_distinct_questions_and_respect_newer_status():
    reply = {"選んだ": "X1"}
    common = {"答え": reply, "状態": "閉じた", "理由": "名前", "頁": "p1"}
    questions = [
        {"番号": name, **common}
        for name in ("a", "b", "open", "new", "nested", "removed", "replaced", "changed")
    ]
    questions += [
        questions[0], {**common, "番号": "rejected", "受けなかった答え": "再確認"},
        {**common, "番号": "other", "対象外": True},
        {**common, "番号": "retry", "状態": "直す待ち"},
        {**common, "番号": "missing"}, {**common, "番号": "mixed", "状態": "開いている"},
        {**common, "番号": "mixed"}, {**common, "番号": "covered"},
        {**common, "番号": "file", "答え": {"文字": "/private/photo"}},
    ]
    questions[5]["記録"] = "gone"
    questions[6]["記録"] = "old"
    answers = {q["番号"]: q["答え"] for q in questions if q["番号"] != "missing"}
    answers["changed"] = {"選んだ": "X2"}
    earlier = s11_stage._earlier_answers(
        [{"questions": questions, "人の答え": answers}],
        {"old": {"差し替え先": "current"}}, {"gone"},
    )
    current = [
        {"番号": "open", "状態": "開いている"},
        {"番号": "group", "状態": "開いている", "項目": [{"番号": "nested"}]},
    ]
    revised = {"選んだ": "X3"}
    appendix = s11_stage._question_appendix(current, {"new": revised}, earlier, closed=["covered"])
    assert [q["番号"] for q in appendix] == ["open", "group", "new", "a", "b"]
    assert appendix[0]["答え"] is None
    assert appendix[2]["答え"] == revised
