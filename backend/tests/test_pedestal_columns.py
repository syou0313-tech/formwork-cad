"""鉄骨の柱の下の RC の台を、読取が足し、取込が高さを決め、計算が全部を基礎柱として数える（板 T-D2 の (1)・ER-DRW-39）。

顧客の図面を使わない合成の画像と箱で確かめる。期待値は箱の数（手で書いた天端・下端）で、製品の計算を使わない。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from src.db.models import Member
from src.services.import_pipeline_service import ImportPipelineService
from src.services.lowest_column import (
    LOWEST_COLUMN_BEAM_TOP,
    LOWEST_COLUMN_STANDARD,
    PlacementMember,
    decide_columns,
)
from src.services.pedestal_fills import PEDESTAL_ROLE, pedestal_column, pedestal_extent

FLOORS = {"基礎": -3.0, "1F": 0.0, "2F": 4.0}


def box(kind, name, x0, x1, y0, y1, z0, z1, floor="1F", **extra):
    return PlacementMember(id=name, type=kind, name=name, floor_name=floor, floor_elevation=FLOORS[floor],
                           x0=x0, x1=x1, y0=y0, y1=y1, z0=z0, z1=z1, **extra)


def ring(top, cx=0.0, depth=2.35, half=0.405, width=0.5, length=3.0, prefix="FG", floor="1F"):
    """芯 cx,0 の 2×half 角の 4 面で終わる基礎梁（幅 0.5・成 depth）"""
    spans = {"E": (half, half + length, -width / 2, width / 2), "W": (-half - length, -half, -width / 2, width / 2),
             "N": (-width / 2, width / 2, half, half + length), "S": (-width / 2, width / 2, -half - length, -half)}
    return [box("FGB", f"{prefix}{cx}-{k}", x0 + cx, x1 + cx, y0, y1, top - depth, top, floor)
            for k, (x0, x1, y0, y1) in spans.items()]


def pedestal(z0, z1, floor="1F", name="SC1の台", half=0.405):
    return box("COL", name, -half, half, -half, half, z0, z1, floor, is_pedestal=True)


def rc_column(cx=10.0, half=0.55, z0=0.0, z1=4.0):
    return box("COL", "C1", cx - half, cx + half, -half, half, z0, z1, "1F")


# ---- 計算: 台の全部を基礎柱にする ----

def test_pedestal_is_a_foundation_column_from_beam_top_to_beam_bottom():
    d = decide_columns([pedestal(-2.6, -0.25)] + ring(-0.25), LOWEST_COLUMN_STANDARD)["SC1の台"]
    assert (d.kind, d.state, d.extension) == ("pedestal", "same", 0.0)
    assert d.foundation_column is not None
    assert (d.foundation_column.top, d.foundation_column.bottom) == (-0.25, pytest.approx(-2.6))
    assert d.solid_bottom == pytest.approx(-2.6)        # 台の下端のまま（延ばさない・縮めない）


def test_pedestal_bottom_goes_to_footing_top_like_other_foundation_columns():
    footing = box("FND", "F1", -1.0, 1.0, -1.0, 1.0, -3.4, -2.0)
    d = decide_columns([pedestal(-2.6, -0.25), footing] + ring(-0.25), LOWEST_COLUMN_STANDARD)["SC1の台"]
    assert d.foundation_column.state == "footing"
    assert d.foundation_column.bottom == pytest.approx(-2.0)


def test_pedestal_without_foundation_beam_keeps_its_height_and_makes_no_foundation_column():
    d = decide_columns([pedestal(-2.6, -0.25)], LOWEST_COLUMN_STANDARD)["SC1の台"]
    assert (d.kind, d.state, d.foundation_column, d.extension) == ("pedestal", "none", None, 0.0)
    assert d.solid_bottom == pytest.approx(-2.6)


def test_pedestal_with_setting_without_foundation_columns_keeps_its_height():
    d = decide_columns([pedestal(-2.6, -0.25)] + ring(-0.25), LOWEST_COLUMN_BEAM_TOP)["SC1の台"]
    assert (d.state, d.foundation_column, d.solid_bottom) == ("same", None, pytest.approx(-2.6))


@pytest.mark.parametrize("floor", ["1F", "基礎"])
def test_pedestal_does_not_change_the_decisions_of_other_columns(floor):
    """台は柱の階の数え（一番低い階・間に柱のある階）に入れない。基礎の階に台があっても、1 階の柱は基礎梁まで延びる"""
    shift = FLOORS["1F"] - FLOORS[floor]
    others = [rc_column()] + ring(-0.25, cx=10.0, half=0.55)
    alone = decide_columns(others, LOWEST_COLUMN_STANDARD)["C1"]
    beams = ring(-0.25 + shift, floor=floor)
    with_pedestal = decide_columns(others + beams + [pedestal(-2.6 + shift, -0.25 + shift, floor)],
                                   LOWEST_COLUMN_STANDARD)
    assert with_pedestal["C1"] == alone
    assert alone.kind == "lowest" and alone.foundation_column is not None
    assert with_pedestal["SC1の台"].foundation_column is not None


# ---- 取込: 台の高さは取り付く基礎梁の一番高い天端〜一番低い下端 ----

def test_extent_is_highest_beam_top_to_lowest_beam_bottom():
    beams = [(0.405, 3.4, -0.25, 0.25, -2.6, -0.25),      # 接する（東）
             (-3.4, -0.405, -0.25, 0.25, -2.1, -0.15),     # 接する（西・天端が高い）
             (5.0, 8.0, -0.25, 0.25, -3.5, -0.1)]          # 離れている
    assert pedestal_extent((-0.405, 0.405, -0.405, 0.405), beams) == (-0.15, -2.6)


def test_extent_none_without_touching_beam_or_with_flat_beam():
    assert pedestal_extent((-0.4, 0.4, -0.4, 0.4), [(5.0, 8.0, -0.25, 0.25, -2.6, -0.25)]) is None
    assert pedestal_extent((-0.4, 0.4, -0.4, 0.4), [(0.4, 3.0, -0.25, 0.25, -0.25, -0.25)]) is None


def _member(kind, name, x, y, w, d, h, z, level_source="floor_top", role=None):
    return Member(type=kind, name=name, pos_x=x, pos_y=y, pos_z=z, width=w, depth=d, height=h,
                  properties={"column_role": role} if role else None,
                  review_reason="原図と照合してください",
                  ai_extracted={"level_source": level_source, "input_evidence": {"pedestal": {"measured": True}}
                                if role else {}, "derived": {}})


def test_fit_pedestals_sets_height_and_centre_from_attached_beams():
    ped = _member("COL", "SC1の台", 0.0, 0.0, 0.81, 0.81, 3.0, 1.5, level_source="unresolved", role=PEDESTAL_ROLE)
    east = _member("FGB", "FG1", 1.9, 0.0, 3.0, 0.5, 2.35, -1.425)                   # 天端 −0.25・下端 −2.6
    north = _member("FGB", "FB1", 0.0, 1.0, 0.4, 1.2, 1.0, -0.65)                    # 天端 −0.15・下端 −1.15
    unresolved = _member("FGB", "FG9", -1.9, 0.0, 3.0, 0.5, 4.0, 0.0, level_source="unresolved")   # 天端が決まらない
    assert ImportPipelineService._fit_pedestals([ped, east, north, unresolved]) == 1
    assert ped.height == pytest.approx(2.45)
    assert ped.pos_z == pytest.approx((-0.15 - 2.6) / 2)
    evidence = ped.ai_extracted["input_evidence"]["pedestal"]
    assert (evidence["extent"], evidence["top_m"], evidence["bottom_m"]) == ("foundation_beams", -0.15, -2.6)
    assert ped.ai_extracted["height_source"] == "pedestal_beams"
    assert "value_contract" in ped.properties and ped.properties["column_role"] == PEDESTAL_ROLE


def test_fit_pedestals_without_beam_leaves_height_unentered_and_says_why():
    ped = _member("COL", "SC1の台", 0.0, 0.0, 0.81, 0.81, 3.0, 1.5, role=PEDESTAL_ROLE)
    assert ImportPipelineService._fit_pedestals([ped]) == 0
    assert ped.height == 0.0
    assert ped.ai_extracted["input_evidence"]["pedestal"]["extent"] == "no_foundation_beam"
    assert "台の高さを決められません" in ped.review_reason


# ---- 読取: 鉄骨の柱の交点の塗りの四角を、台の柱にする ----

def _grid(label, pixel, position):
    return SimpleNamespace(label=label, pixel=pixel, position=position)


def _page(scale=1):
    image = Image.new("L", (400 * scale, 400 * scale), 255)
    draw = ImageDraw.Draw(image)
    s = scale
    draw.rectangle([192 * s, 192 * s, 208 * s, 208 * s], fill=152, outline=0, width=2 * s)
    draw.line([(0, 200 * s), (399 * s, 200 * s)], fill=0)
    draw.line([(200 * s, 0), (200 * s, 399 * s)], fill=0)
    return image


@pytest.mark.parametrize("scale", [1, 2])
def test_pedestal_column_from_filled_square(scale):
    """頁の画像が通り芯の画素の座標（image_size）より大きくても、同じ大きさに計る"""
    column = pedestal_column(_page(scale), (400, 400), _grid("XA3a", 200, 5.0), _grid("YA2", 200, 7.0), "SC1", 50.0)
    assert column is not None
    assert column["type"] == "COL" and column["name"] == "SC1の台"
    assert 0.70 <= column["width"] <= 0.85 and 0.70 <= column["depth"] <= 0.85   # 縁の線の芯まで（線の太さで ±0.03m）
    assert (column["_x"], column["_y"], column["grid_location"]) == (5.0, 7.0, "XA3a-YA2")
    assert column["properties"] == {"column_role": PEDESTAL_ROLE}
    assert column["input_evidence"]["pedestal"]["rule"] == "ER-DRW-39"
    assert "図から計った" in column["_input_review_reason"]


def test_no_pedestal_where_the_intersection_is_bare():
    image = Image.new("L", (400, 400), 255)
    assert pedestal_column(image, (400, 400), _grid("XA2", 200, 0.0), _grid("YA3", 200, 0.0), "SC1", 50.0) is None
