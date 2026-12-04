import io
import subprocess

import openpyxl
import pytest

from src.services.harness_v2 import gates, s0_intake
from src.services.harness_v2.question_flow import QuestionFlow, QuestionLedger
from src.services.harness_v2.s11_calculation import calculate_member, column_product_input
from src.services.harness_v2.s11_reports import format_reports, hand_pick_proofs, render_report
from src.services.harness_v2.s11_review import (
    apply_review_answers,
    exit_gate,
    review_report,
    review_table,
)


def member(number="column-1", state="確定", **changes):
    value = {
        "種類": "柱",
        "符号": "C1",
        "階識別子": "1階",
        "位置_mm": [-500, 2200],
        "断面_mm": [400, 600],
        "下端_階相対_mm": -100,
        "高さ_mm": 3000,
        "接続部材の記録": [],
        **changes,
    }
    row = s0_intake.make_record(
        number,
        "積算に渡す部材",
        value,
        state,
        "リスト",
        ["D16", "D73"],
        "合成入力",
        page="TEST-01",
        bbox_mm=[-700, 1900, -300, 2500],
        bbox_pt=[25, 10, 28, 15],
        depends=["plan-1", "height-1"],
        check="通った" if state == "確定" else "未",
    )
    return {**row, "段": "S10"}


def manual(number="manual-1", **proof_changes):
    row = member(number, "手拾い")
    row["段"] = "S5"
    row["値"] = {"手拾い": {"数量": None}}
    row["手拾いの証明"] = {
        "場所": {
            "図番": "TEST-01",
            "切り出し": {"頁": 0, "画像の参照": "crop-1"},
            "通り": {"X": "X1", "Y": "Y1"},
        },
        "手": "5-2",
        "試した道": [
            {"道": way, "理由": why}
            for way, why in [
                ("通常", "札なし"),
                ("代替", "候補が二つ"),
                ("最後", "人が手拾いを指定"),
            ]
        ],
        "問いと答え": {"問いの番号": "q-1", "答え": "手拾いにする"},
        **proof_changes,
    }
    return row


def test_calculation_uses_product_boundary_and_preserves_trace():
    source = member(state="仮")
    converted = column_product_input(source)
    assert (converted.width, converted.height, converted.depth) == (0.4, 3, 0.6)
    assert (converted.member.pos_x, converted.member.pos_y, converted.member.pos_z) == (
        -0.5,
        2.2,
        1.4,
    )
    result, question = calculate_member(source)
    assert question is None
    # 合成値から独立に求めた面積と体積。
    assert result["値"]["㎡"] == 6
    assert result["値"]["m³"] == 0.72
    assert result["状態"] == "仮"
    assert result["頼った値"] == ["column-1", "plan-1", "height-1"]
    assert result["根拠の位置"] == source["根拠の位置"]
    assert result["値"]["計算の根拠"]
    assert result["値"]["単位変換"]["決まり"] == "D73"
    assert result["値"]["単位変換"]["変換後_m"]["z"] == 1.4
    assert source["値"]["位置_mm"] == [-500, 2200]


@pytest.mark.parametrize(
    "changes",
    [
        {"種類": "梁"},
        {"高さ_mm": -1},
        {"高さ_mm": True},
        {"高さ_mm": float("nan")},
        {"下端_階相対_mm": None},
        {"位置_mm": None, "位置_紙mm": [10, 20]},
        {"接続部材の記録": None},
        {"接続部材の記録": ["wall-1"]},
    ],
)
def test_missing_or_unsupported_input_preserves_unknown_and_asks(changes):
    result, question = calculate_member(member(**changes))
    assert result["状態"] == "不明"
    assert result["値"]["㎡"] is None and result["値"]["m³"] is None
    assert question["入力の型"] == "I7"
    assert question["番号"] == result["問いの番号"]
    assert question["頼った値"] == result["頼った値"]


def test_upstream_unknown_is_never_upgraded_by_complete_geometry():
    result, question = calculate_member(member(state="不明"))
    assert result["値"]["㎡"] is None
    assert question["入力の型"] == "I7"


@pytest.mark.parametrize(
    "field, value",
    [
        ("場所", {"図番": "TEST-01", "切り出し": {"bbox_紙pt": [1, 2, 3, 4]}, "通り": "X1/Y1"}),
        ("手", " "),
        ("試した道", [{"道": "通常", "理由": "札なし"}]),
        ("問いと答え", {"問いの番号": "q-1", "答え": None}),
    ],
)
def test_incomplete_manual_proof_stops_both_formats(field, value):
    row = manual(**{field: value})
    proofs = hand_pick_proofs([row])
    assert proofs["不足"] == {row["番号"]: [field]}
    with pytest.raises(ValueError, match="手拾いの証明"):
        format_reports([], [row])


def test_documented_no_question_is_valid_but_manual_area_stays_blank():
    row = manual(**{"問いと答え": {"答え": "聞いていない", "理由": "現場で確認が必要"}})
    result, q = calculate_member(row)
    assert result["状態"] == "手拾い" and result["値"]["㎡"] is None
    assert q["入力の型"] == "I7" and q["手拾いの証明"] == row["手拾いの証明"]
    reports = format_reports([result], [row])
    assert reports["提出用"]["手拾い"][0]["番号"] == row["番号"]
    assert reports["提出用"]["合計"] == {"㎡": None, "m³": None}


def test_validated_manual_area_can_be_carried_without_inventing_volume():
    row = manual()
    row["値"]["手拾い"] = {
        "数量": 2.5,
        "単位": "㎡",
        "根拠": {"図番": "TEST-01", "計算式": "1.25 * 2"},
    }
    row["問いの番号"] = "manual-q"
    result, question = calculate_member(row)
    assert question is None
    assert result["問いの番号"] == "manual-q"
    assert result["値"]["㎡"] == 2.5 and result["値"]["m³"] is None
    gate = exit_gate([row], [result], format_reports([result], [row]))
    assert gate["測定"]["部材別の数量"] == (1, 1)
    assert gate["測定"]["帳票の合計"] == (1, 2)
    assert gate["門"] == gates.PROVISIONAL


def test_report_layout_and_provisional_notice_in_every_pdf_page():
    rows = [member(f"c-{i}", "仮" if i == 0 else "確定", 符号=f"C{i}") for i in range(90)]
    rows.append(manual())
    quantities = [calculate_member(row)[0] for row in rows]
    reports = format_reports(quantities, rows)
    internal, submission = reports["社内向け"], reports["提出用"]
    assert internal["合計"] == submission["合計"] == {"㎡": 540, "m³": 64.8}
    assert internal["仮"][0]["番号"] == "c-0"
    assert "仮" not in submission
    assert submission["手拾い"][0]["手拾いの証明"]["手"] == "5-2"
    for model in reports.values():
        excel, pdf = render_report(model)
        workbook = openpyxl.load_workbook(io.BytesIO(excel))
        details = workbook["Details"]
        columns = [c.value for c in details[1]]
        assert ("図番" in columns) == (model is internal)
        assert ("状態" in columns) == (model is internal)
        assert "手拾い" in workbook.sheetnames
        assert ("仮" in workbook.sheetnames) == (model is internal)
        assert "確定していない（仮 1 件）" == details.oddHeader.center.text
        rendered = subprocess.run(
            ["pdftotext", "-layout", "-", "-"], input=pdf, check=True, capture_output=True
        ).stdout.decode()
        pages = rendered.rstrip("\f").split("\f")
        assert len(pages) > 1
        assert all("確定していない（仮1件）" in "".join(page.split()) for page in pages)


def test_gate_detects_missing_row_and_total_changes_even_under_threshold():
    rows = [member("a"), member("b")]
    quantities = [calculate_member(row)[0] for row in rows]
    reports = format_reports(quantities, rows)
    clean = exit_gate(rows, quantities, reports)
    assert clean["門"] == gates.GO
    assert clean["測定"] == {"部材別の数量": (2, 2), "手拾いの証明": (0, 0), "帳票の合計": (2, 2)}
    reports["提出用"]["明細"][0]["concrete_volume"] = 0
    changed = exit_gate(rows, quantities, reports, min_ratio=0.1)
    assert changed["門"] == gates.STOP
    assert changed["測定"]["帳票の合計"] == (1, 2)
    assert changed["管理の問い"]["入力の型"] == "I6"
    missing = exit_gate(rows, quantities[:1], format_reports(quantities[:1], rows))
    assert missing["門"] == gates.STOP
    assert missing["測定"]["部材別の数量"] == (1, 2)


def test_gate_distinguishes_pending_from_a_broken_manual_proof():
    rows = [member("a", "仮"), manual()]
    quantities = [calculate_member(row)[0] for row in rows]
    reports = format_reports(quantities, rows)
    gate = exit_gate(rows, quantities, reports, max_open=0)
    assert gate["門"] == gates.PROVISIONAL
    assert gate["測定"]["手拾いの証明"] == (1, 1)
    assert gate["後で詰める"]
    rows[-1]["手拾いの証明"] = None
    gate = exit_gate(rows, quantities, None)
    assert gate["門"] == gates.STOP
    assert gate["測定"]["手拾いの証明"] == (0, 1)
    assert gate["測定"]["帳票の合計"] == (0, 2)


def test_review_counts_each_measure_independently_and_has_no_drawing_identifiers():
    rows = [member("a", "仮"), manual()]
    quantities = [calculate_member(row)[0] for row in rows]
    table = review_table(quantities)
    assert table == [
        {
            "行": 1,
            "種類": "柱",
            "面積対体積比": pytest.approx(6 / 0.72),
            "型枠面積_㎡": 6.0,
            "コンクリート体積_m³": 0.72,
            "部材数": 1,
            "仮": 1,
            "手拾い": 0,
            "面積あり": 1,
            "体積あり": 1,
        },
        {
            "行": 2,
            "種類": "その他",
            "面積対体積比": None,
            "型枠面積_㎡": None,
            "コンクリート体積_m³": None,
            "部材数": 1,
            "仮": 0,
            "手拾い": 1,
            "面積あり": 0,
            "体積あり": 0,
        },
    ]


@pytest.mark.asyncio
async def test_review_uses_question_flow_retries_shape_and_routes_unverifiable_findings():
    rows = [member()]
    quantities = [calculate_member(rows[0])[0]]
    gate = exit_gate(rows, quantities, format_reports(quantities, rows))
    point = {"行": "1", "数字": "8", "合わない相手": "許容比", "理由": "面積と体積の比が 8"}
    calls = []

    class Stub:
        async def analyze_with_prompt(self, image, system, user, **options):
            calls.append((image, user))
            return {
                "success": True,
                **({"ありえない": [point]} if len(calls) > 1 else {"壊れた": True}),
            }

    flow = QuestionFlow(Stub(), QuestionLedger(), None, {})
    result = await review_report(quantities, gate, flow.ask)
    assert len(calls) == 2
    assert result.record["問いの番号"] == result.human_questions[0]["番号"]
    assert result.record["AI の答え"]["ありえない"] == [point]
    assert result.record["頼った値"] == ["S11-gate", "column-1-S11-quantity"]
    assert result.human_questions[0]["入力の型"] == "I6"
    assert "TEST-01" not in str(calls)


def test_s4_manual_record_keeps_grid_interval_and_direct_quantity():
    row = manual(
        **{
            "場所": {
                "図番": "TEST-01",
                "切り出し": {"画像の参照": "crop-4"},
                "通り": {"X": ["X1", "X2"], "Y": ["Y1"]},
            }
        }
    )
    row["段"] = "S4"
    row["値"] = {"数量": 1.25, "単位": "㎡", "根拠": {"図番": "TEST-01", "計算式": "0.5 * 2.5"}}
    row["問いの番号"] = "Q-s4-manual"
    result, question = calculate_member(row)
    assert result["値"]["㎡"] == 1.25 and question is None
    assert hand_pick_proofs([row])["不足"] == {}
    excel, _ = render_report(format_reports([result], [row])["提出用"])
    workbook = openpyxl.load_workbook(io.BytesIO(excel))
    assert "X1–X2 / Y1" in workbook["手拾い"]["B2"].value


def test_gate_applies_the_configured_threshold_to_a_recorded_shortfall():
    rows = [member("a"), member("b", state="不明")]
    quantities = [calculate_member(row)[0] for row in rows]
    reports = format_reports(quantities, rows)
    assert exit_gate(rows, quantities, reports, min_ratio=0.5)["門"] == gates.GO
    gate = exit_gate(rows, quantities, reports, min_ratio=0.51)
    assert gate["門"] == gates.PROVISIONAL
    assert gate["後で詰める"] == [("部材の積算入力が未確認", 1)]


def test_two_missing_report_totals_are_not_counted_as_matching_blank_values():
    rows = [manual()]
    quantities = [calculate_member(rows[0])[0]]
    reports = format_reports(quantities, rows)
    for variant in reports.values():
        variant["合計"].pop("㎡")
    gate = exit_gate(rows, quantities, reports)
    assert gate["門"] == gates.STOP
    assert gate["測定"]["帳票の合計"] == (0, 2)


def test_blank_report_totals_are_pending_when_both_editions_explicitly_keep_them_blank():
    rows = [manual()]
    quantities = [calculate_member(rows[0])[0]]
    gate = exit_gate(rows, quantities, format_reports(quantities, rows))
    assert gate["門"] == gates.PROVISIONAL
    assert gate["測定"]["帳票の合計"] == (0, 2)
    assert gate["帳票の単位別の一致"] == {"㎡": None, "m³": None}


@pytest.mark.asyncio
async def test_review_keeps_calculated_mismatch_and_resolves_i6_by_number():
    from copy import deepcopy

    rows = [member()]
    quantities = [calculate_member(rows[0])[0]]
    gate = exit_gate(rows, quantities, format_reports(quantities, rows))
    verified = {"行": "1", "数字": "8", "合わない相手": "許容比", "理由": "比が合わない"}
    unclear = {"行": "1", "数字": "12", "合わない相手": "階数", "理由": "階数との比較が要る"}
    fact = {"行": "1", "数字": "8", "何": "許容比", "計算値": 8, "照合値": 5, "原因の段": "S9"}

    class Stub:
        points = [verified, unclear]

        async def analyze_with_prompt(self, image, system, user, **options):
            return {"success": True, "ありえない": deepcopy(self.points)}

    stub = Stub()
    flow = QuestionFlow(stub, QuestionLedger(), None, {})
    result = await review_report(quantities, gate, flow.ask, review_facts=[fact])
    assert result.record["確認した不一致"] == [fact]
    assert result.review_from == "S9"
    number = result.human_questions[0]["番号"]
    stub.points = [unclear, verified]
    accepted = await review_report(quantities, gate, flow.ask, review_facts=[fact])
    assert accepted.human_questions[0]["番号"] == number
    previous_calls = len(flow.ledger.calls)
    apply_review_answers(
        accepted, {number: {"選んだ": "このままでよい", "理由": "比較の対象外と確認"}}
    )
    assert len(flow.ledger.calls) == previous_calls
    assert accepted.human_questions[0]["状態"] == "閉じた"
    assert accepted.record["確認した不一致"] == [fact]
    assert accepted.record["AI の答え"]["ありえない"] == [unclear, verified]


def test_report_keeps_proof_image_from_existing_support_record():
    import base64

    from PIL import Image

    image = io.BytesIO()
    Image.new("RGB", (6, 6), color="gray").save(image, "PNG")
    row = manual(
        **{
            "場所": {
                "図番": "TEST-01",
                "通り": {"X": "X1", "Y": "Y1"},
                "切り出し": {"画像_png": base64.b64encode(image.getvalue()).decode()},
            }
        }
    )
    model = format_reports([], [row])["提出用"]
    assert model["表紙"]["頁上の印"]
    excel, pdf = render_report(model)
    assert len(openpyxl.load_workbook(io.BytesIO(excel))["手拾い"]._images) == 1
    images = subprocess.run(["pdfimages", "-list", "-"], input=pdf, capture_output=True, check=True)
    assert b"image" in images.stdout.splitlines()[-1]


def test_gate_record_carries_references_into_review_and_internal_report():
    from src.services.harness_v2.s11_review import gate_record

    rows = [member("a", "仮"), manual()]
    quantities = [calculate_member(row)[0] for row in rows]
    reports = format_reports(quantities, rows)
    gate = exit_gate(rows, quantities, reports, max_open=0)
    record = gate_record(gate, quantities, rows)
    assert record["番号"] == "S11-gate" and record["状態"] == "仮"
    assert record["頼った値"] == ["a-S11-quantity", "manual-1-S11-quantity", "manual-1"]
    assert gates.internal_report([record])[0]["測定"]["測定"] == gate["測定"]


def test_s0_hand_pick_records_surface_missing_place_without_losing_other_proof_fields():
    row = manual(
        **{
            "手": "0-4",
            "場所": {"ファイル": "test.pdf", "頁": "test.pdf#p1", "位置_pt": "頁全体"},
            "試した道": [
                "通常の道: 文字なし",
                "通常でない時の道: 差し替えなし",
                "それも無い時の扱い: 手拾い",
            ],
            "問いと答え": "file-q: 手拾いにする",
        }
    )
    row["段"] = "S0"
    assert hand_pick_proofs([row])["不足"] == {"manual-1": ["場所"]}


def test_s6_hand_pick_proof_keeps_its_answer_pending_until_received():
    from base64 import b64encode

    from PIL import Image

    data = io.BytesIO()
    Image.new("RGB", (6, 6), color="gray").save(data, "PNG")
    row = manual(
        **{
            "手": "6-9",
            "場所": {
                "図番": "TEST-01",
                "切り出し画像": b64encode(data.getvalue()).decode(),
                "通り": "X1/Y1",
            },
            "試した道": [
                {"道": way, "足りない物": "詳細図がない"} for way in ("通常", "代替", "最後")
            ],
            "問いと答え": {"番号": "Q-s6", "答え": None},
        }
    )
    row["段"] = "S6"
    row["問いの番号"] = "Q-s6"
    assert hand_pick_proofs([row])["不足"] == {"manual-1": ["問いと答え"]}
    answer = {"数量": 2, "単位": "㎡", "根拠": {"図番": "TEST-01", "計算式": "1 * 2"}}
    row["手拾いの証明"]["問いと答え"]["答え"] = answer
    row["値"]["手拾い"] = answer
    result, question = calculate_member(row)
    assert question is None and result["値"]["㎡"] == 2
    assert not hand_pick_proofs([row])["不足"]
    render_report(format_reports([result], [row])["提出用"])


def test_manual_area_with_conflicting_arithmetic_is_preserved_as_pending():
    row = manual()
    row["値"]["手拾い"] = {
        "数量": 1,
        "単位": "㎡",
        "根拠": {"図番": "TEST-01", "計算式": "1 + 1"},
    }
    row["問いの番号"] = "Q-manual-1"
    result, question = calculate_member(row)
    assert result["値"]["㎡"] is None
    assert question["番号"] == row["問いの番号"]


def test_provisional_beam_sides_without_height_basis_never_confirm():
    result, question = calculate_member(member(
        "beam-1", state="仮", 種類="大梁", 幅_mm=400, 長さ_mm=7748.4, 高さ_mm=720,
        内法の長さは仮="区分の配置が確認待ち", 下端_階相対_mm=None, 位置_mm=None, 断面_mm=None))
    assert result["状態"] == "仮" and question is None
    assert result["値"]["㎡"] == 11.16  # 2 × 7.7484 × 0.72 = 11.1577
    assert result["値"]["m³"] == 2.232  # 0.4 × 7.7484 × 0.72 = 2.23154
    assert any("控除は未確認" in item for item in result["値"]["未確認"])
    assert result["確かめ"] == "未"


def test_beam_without_provisional_length_marker_stays_unknown():
    result, _ = calculate_member(member("beam-2", state="仮", 種類="大梁", 幅_mm=400, 長さ_mm=7000,
                                        高さ_mm=720, 下端_階相対_mm=None))
    assert result["状態"] == "不明" and result["値"]["㎡"] is None


def test_span_beam_with_kind_from_section_gets_provisional_quantity_but_without_kind_stays_unknown():
    common = dict(state="仮", 符号="FG12", 幅_mm=400, 長さ_mm=9066.8, 高さ_mm=750,
                  内法の長さは仮="区分の配置が確認待ち", 下端_階相対_mm=None, 位置_mm=None, 断面_mm=None)
    with_kind, question = calculate_member(member("span-1", 種類="大梁", **common))
    assert with_kind["状態"] == "仮" and question is None
    assert with_kind["値"]["㎡"] == 13.6  # 2 × 9.0668 × 0.75 = 13.6002
    without_kind, _ = calculate_member(member("span-2", 種類=None, **common))
    assert without_kind["状態"] == "不明" and without_kind["値"]["㎡"] is None
