"""段の境目だけを、合成した保存記録で確かめる。"""

from copy import deepcopy

import pytest

from src.services.estimation_service import EstimationService
from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2.thin_path import run_column

FIGURE = "S0-fixture-p1-f1"
ROLE = "S1-fixture-p1-f1"
CROSSING = f"{FIGURE}-thin-0-crossing"


def record(stage, number, value, *depends):
    result = s0.make_record(
        number,
        number,
        value,
        "確定",
        "線",
        ["D16"],
        "合成図の記録",
        page="T-01",
        check="通った",
        depends=depends,
    )
    result["段"] = stage
    return result


@pytest.fixture
def saved():
    plan = {
        "number": FIGURE,
        "state": "確定",
        "mm_per_pt": 10,
        "data": {
            "lines": [],
            "fills": [],
            "texts": [{"text": "C1", "bbox_mm": [710, 810, 780, 850]}],
        },
    }

    def table_page(number, words):
        xs, ys = (10, 70, 130), (10, 40, 70)
        lines = [(x, ys[0], x, ys[-1]) for x in xs] + [(xs[0], y, xs[-1], y) for y in ys]
        table = {
            "data_unit": "紙の上の mm",
            "data": {
                "lines": [[*(p * s0.PT_MM for p in line), 0.1, False, "black"] for line in lines],
                "fills": [],
                "texts": [
                    {
                        "text": value,
                        "bbox_mm": [p * s0.PT_MM for p in (x, y, x + 12, y + 7)],
                        "dir": "h",
                        "size_mm": 7 * s0.PT_MM,
                    }
                    for value, (x, y) in zip(words, ((22, 20), (82, 20), (22, 50), (82, 50)))
                ],
            },
        }
        return {
            "page": number,
            "size_pt": [500, 300],
            "counts": {"lines": len(lines), "words": len(words)},
            "blocks": [table],
        }

    intake = {
        "source_sha256": "fixture",
        "pages": [
            {"page": 1, "figures": [plan]},
            table_page(2, ("階", "C1", "1F", "400×600")),
            table_page(3, ("符号", "B×D", "G1", "400×500")),
        ],
    }
    pages = [
        {
            "page": 1,
            "図番": "T-01",
            "使う": True,
            "図": [
                {
                    "s0": FIGURE,
                    "number": ROLE,
                    "読む": True,
                    "役目": "床伏図・梁伏図",
                    "役目の状態": "確定",
                    "階": ["2階"],
                    "階の状態": "確定",
                    "支える柱": ["1階の柱（頭）"],
                },
            ],
        },
        {
            "page": 2,
            "図番": "T-02",
            "図名": "柱リスト",
            "役目": "柱・梁・基礎リスト",
            "役目の状態": "確定",
            "使う": True,
        },
        {
            "page": 3,
            "図番": "T-03",
            "図名": "梁リスト",
            "役目": "柱・梁・基礎リスト",
            "役目の状態": "確定",
            "使う": True,
        },
    ]
    records = [
        record("S0", f"{FIGURE}-actual", {"線": 2}),
        record("S0", "S0-fixture-p2-raw", {"線": 6, "文字": 4}),
        record("S0", "S0-fixture-p3-raw", {"線": 6, "文字": 4}),
        record("S1", f"{ROLE}-split", {"役目": "床伏図・梁伏図"}, f"{FIGURE}-actual"),
        record(
            "S1",
            f"{ROLE}-floor",
            {"床の階": ["2階"], "支える柱": ["1階の柱（頭）"]},
            f"{ROLE}-split",
        ),
        record("S1", "S1-fixture-p2-role", "柱・梁・基礎リスト"),
        record("S1", "S1-fixture-p3-role", "柱・梁・基礎リスト"),
    ]
    evidence = {
        "axes": record(
            "S2",
            "axes",
            {
                "図": FIGURE,
                "線_mm": [[500, 0, 500, 2000], [0, 500, 2000, 500]],
                "通り": ["X2", "Y2"],
            },
            f"{FIGURE}-actual",
        ),
        "position": record(
            "S5",
            "position",
            {
                "符号": "C1",
                "階": "1階",
                "文字の位置_mm": [710, 810, 780, 850],
                "外形_mm": [400, 300, 800, 900],
                "原点_mm": [100, 100],
                "正の向き": [1, -1],
            },
            CROSSING,
        ),
        "levels": record(
            "S2",
            "levels",
            {
                "階": "1階",
                "上の階": "2階",
                "階高_mm": 3500,
                "基準": "1階FL",
                "階FL_mm": 0,
                "下端_mm": 0,
            },
            f"{ROLE}-floor",
        ),
        "beam": record(
            "S7",
            "beam",
            {"柱": "position", "階": "2階", "符号": "G1", "リストの記録": "S3-fixture-p3-t1-G1-1"},
            "position",
        ),
        "contacts": record("S6", "contacts", {"柱": "position"}, "position"),
    }
    evidence["contacts"]["辺ごとの接する物"] = [
        {"辺": edge, "接する物": "小口"}
        for edge in (
            [[400, 300], [800, 300]],
            [[800, 300], [800, 900]],
            [[800, 900], [400, 900]],
            [[400, 900], [400, 300]],
        )
    ]
    return intake, pages, records, evidence


def run(saved):
    intake, pages, records, evidence = saved
    return run_column(intake, pages, records, figure_number=FIGURE, text_index=0, evidence=evidence)


def test_role_and_floor_holes_stop_before_grid_even_when_flagged_for_reading(saved, monkeypatch):
    plan = saved[1][0]["図"][0]
    plan.update({"役目": None, "役目の状態": "不明", "階": []})
    monkeypatch.setattr(
        EstimationService, "_calc_column", lambda *args: pytest.fail("計算へ進んだ")
    )

    result = run(saved)

    assert result["stages"] == ["S0"]
    assert result["row"] is None
    assert [hole["field"] for hole in result["holes"]] == ["値.役目", "値.支える柱"]


@pytest.mark.parametrize(
    ("missing", "last", "field"),
    [
        ("axes", "S1", "値.通り／線_mm"),
        ("position", "S3", "値.外形_mm／原点_mm／正の向き"),
        ("levels", "S6", "値.階高_mm／階FL_mm／下端_mm"),
        ("beam", "S6", "値.上の階の梁／断面.せい"),
        ("contacts", "S7", "辺ごとの接する物"),
    ],
)
def test_stops_at_first_missing_handoff(saved, missing, last, field):
    del saved[3][missing]
    result = run(saved)

    assert result["stages"][-1] == last
    assert field in [hole["field"] for hole in result["holes"]]
    assert result["row"] is None


def test_s3_does_not_promote_uncertain_list_role(saved):
    for page in saved[1][1:]:
        page["役目の状態"] = "仮"
    result = run(saved)

    assert result["stages"][-1] == "S2"
    assert result["holes"][0]["field"] == "値.リストの頁・図"


def test_paper_coordinates_cannot_pass_as_actual_dimensions(saved):
    saved[0]["pages"][0]["figures"][0]["data_unit"] = "紙の上の mm（縮尺が決まるまで）"

    result = run(saved)

    assert result["stages"] == []
    assert result["holes"][0]["field"] == "値／根拠の位置.bbox_mm"
    assert result["row"] is None


def test_grid_lines_must_meet_within_both_segments(saved):
    saved[3]["axes"]["値"]["線_mm"][0] = [500, 600, 500, 2000]

    result = run(saved)

    assert result["stages"][-1] == "S1"
    assert result["holes"][0]["field"] == "値.通り／線_mm"
    assert result["row"] is None


def test_column_cannot_use_an_unrelated_upper_beam_section(saved):
    saved[3]["beam"]["値"]["リストの記録"] = "S3-fixture-p2-t1-C1-1"

    result = run(saved)

    assert result["stages"][-1] == "S6"
    assert result["holes"][0]["field"] == "値.上の階の梁／断面.せい"
    assert result["row"] is None


def test_unknown_side_cannot_be_treated_as_free(saved):
    saved[3]["contacts"]["辺ごとの接する物"][0]["接する物"] = "不明"

    result = run(saved)

    assert result["stages"][-1] == "S7"
    assert result["holes"][0]["field"] == "辺ごとの接する物"
    assert result["row"] is None


def test_only_connected_evidence_can_reach_a_report_row(saved, monkeypatch):
    calculate = EstimationService._calc_column
    seen = []

    def call(member, width, height, depth, adjacent):
        seen.append((member.name, adjacent))
        return calculate(member, width, height, depth, adjacent)

    monkeypatch.setattr(EstimationService, "_calc_column", call)
    before = deepcopy(saved)
    result = run(saved)

    assert saved == before
    assert result["stages"] == ["S0", "S1", "S2", "S3", "S6", "S7", "S11"]
    assert result["holes"] == []
    assert seen == [("C1", [])]
    row = result["row"]
    assert row["単位"] == "㎡" and row["値"] is not None
    assert row["図番"] == "T-01"
    chain = {item["番号"]: item for item in row["根拠の鎖"]}
    assert all(dep in chain for item in chain.values() for dep in item["頼った値"])
    assert any(item["対象"] == "升目の文字" for item in chain.values())
    assert "S3-fixture-p3-t1-G1-1" in chain
    assert {*("axes", "position", "levels", "beam", "contacts"), f"{FIGURE}-actual"} <= chain.keys()

    saved[3]["beam"]["頼った値"].append("missing-record")
    stopped = run(saved)
    assert stopped["row"] is None
    assert stopped["holes"][-1]["field"] == "頼った値"
    assert seen == [("C1", [])]
