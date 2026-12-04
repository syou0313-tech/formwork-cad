"""保存形式の受付から、偽の AI と確認者を通して実帳票を確かめる。"""

import asyncio
import io
import runpy
from pathlib import Path

import test_harness_v2_thin_path as original_column
from openpyxl import load_workbook
from test_harness_v2_thin_real_questions import Fake

from src.services.harness_v2.column_replay import ColumnReplay, export_column
from src.services.harness_v2.question_flow import QuestionFlow, QuestionLedger

FIGURE = original_column.FIGURE
saved = original_column.saved


def prepare(saved):
    truth, pages, records, _ = saved
    truth["pages"][0]["size_pt"] = [500, 500]
    truth["pages"][0]["figures"][0]["bbox_pt"] = [0, 0, 500, 500]
    truth["pages"][0]["figures"][0]["data"]["lines"] = [
        [500, 0, 500, 2000],
        [0, 500, 2000, 500],
        [400, 300, 800, 300],
        [800, 300, 800, 900],
        [800, 900, 400, 900],
        [400, 900, 400, 300],
    ]
    plan = pages[0]["図"][0]
    plan.update({"役目": None, "役目の状態": "不明", "階": [], "階の状態": "不明"})
    pages[0]["図名"] = "二層伏図"
    scenario = {
        "figure": FIGURE,
        "text_index": 0,
        "drawing": "T-01",
        "role": {"value": "床伏図・梁伏図", "by": "試験の確認者"},
        "floor": {"value": "2階", "by": "試験の確認者"},
        "axes": [
            {
                "segment": 0,
                "neighbours": ["X1", "X3"],
                "mark_pt": [40, 20, 60, 45],
                "by": "試験の確認者",
            },
            {"segment": 1, "name": "Y2", "by": "試験の確認者"},
        ],
        "box_edges": [2, 3, 4, 5],
        "origin": {"mm": [100, 100], "directions": [1, -1], "by": "試験の確認者"},
        "beam": {"symbol": "G1", "floor": "2階", "support_verified": True, "by": "試験の確認者"},
        "contacts": {"edges_without_contacts": [2, 3, 4, 5], "by": "試験の確認者"},
        "levels": {
            "floor": "1階",
            "upper_floor": "2階",
            "datum": "1階FL",
            "floor_mm": 0,
            "upper_mm": 3500,
            "bottom_mm": 0,
            "upper_beam_top_mm": 3500,
            "by": "試験の確認者",
            "section": {"page": 1, "box_pt": [10, 10, 90, 100], "marks_pt": [[14, 18, 25, 28]]},
        },
    }
    return truth, pages, records, scenario


def execute(saved, *, strip=None, simulate=True):
    truth, pages, records, scenario = prepare(saved)
    if strip:
        scenario.pop(strip)
    review = {"ありえない": []}
    answers = [
        review,
        {"役目": "床伏図・梁伏図", "図名の文字": "二層伏図", "根拠": "表題"},
        {"言い回し": "二層", "階": "2階", "根拠": "表題"},
        review,
        {"名前": "X2", "根拠": "丸の中"},
        review,
        review,
        review,
        {"種類": "柱", "近くの文字": "C1", "根拠": "四角の中"},
        review,
        review,
        {"天端": None, "下端": None, "せい": 500, "根拠": "断面の寸法"},
        review,
        review,
        review,
        review,
        review,
    ]
    ledger = QuestionLedger()
    sizes = {1: (500, 500), 2: (500, 300), 3: (500, 300)}
    command = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-thin-real/run_column.py"
    render = runpy.run_path(str(command))["_saved_images"](truth, sizes)
    flow = QuestionFlow(Fake(ledger, answers), ledger, render, sizes)
    return asyncio.run(ColumnReplay(flow, truth, pages, records, simulated=simulate).run(scenario))


def test_one_column_reaches_both_reports(saved):
    report = execute(saved)
    assert report["段"] == [f"S{i}" for i in range(12)]
    assert report["止まった手"] is None
    assert [q["型"] for q in report["AIへの問い"]].count("Q12") == 12
    assert [q["型"] for q in report["AIへの問い"]].count("Q8") == 1
    row = report["明細"][0]
    assert len(report["明細"]) == 1
    assert row["name"] == "C1" and row["drawing_number"] == "T-01"
    assert row["calculation_reasons"]
    records = {r["番号"]: r for r in report["記録"]}
    assert len(row["根拠の鎖"]) > 8
    assert all(number in records for number in row["根拠の鎖"])
    xlsx, pdf = export_column(report)
    assert load_workbook(io.BytesIO(xlsx), read_only=True)["Details"].max_row == 2
    assert pdf.startswith(b"%PDF")


def test_unconfirmed_contacts_keep_the_column_out_of_the_report(saved):
    report = execute(saved, strip="contacts")
    assert report["止まった手"] == "6-9b"
    assert report["明細"] == []
    assert report["人への問い"][-1]["状態"] == "開いている"
