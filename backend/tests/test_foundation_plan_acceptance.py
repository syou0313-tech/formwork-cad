"""先行受け入れ試験。合成の基礎伏図を手で拾った期待値を使う。

                    X11     X12     X13          X14
    Y23 (10 m)       │       │       │            ■
    Y22 ( 5 m)       │       ╵       │            │  FG82（縦）
    Y21 ( 0 m)       ■───── FG81 ────■            ■
                     0       4       8           14 m

X12 は Y22 で止まる。X14/Y22 は線が交わるが支えなし。
FG81: Y21 の X11→X13。支えの X 幅 0.60 と 1.00、
      内法 8.00 - 0.30 - 0.50 = 7.20 m。
FG82: X14 の Y21→Y23。支えの Y 幅 0.80 と 1.40、
      内法 10.00 - 0.40 - 0.70 = 8.90 m。
FS83: FG81 の片側、内法のうち 3.00 m に接する。盤厚 0.20 m。
      底面 3.00 × 2.00 = 6.00 m² を拾わず、梁の側面から
      3.00 × 0.20 = 0.60 m² を引く（判断表 ER-DRW-18・ER-BAS-01・ER-FBM-03）。
"""
from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import select

from src.config import settings
from src.db.models import Member
from src.services.ai_vision_service import AIVisionService
from src.services.calculation_constants import CalculationMode
from src.services.drawing_preprocess_service import DrawingPreprocessService
from src.services.drawing_text_reading import plan_notes
from src.services.import_pipeline_service import ImportPipelineService
from src.services.label_anchored_extraction_service import LabelAnchoredExtractionService
from src.services.member_schedule_service import MemberScheduleService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from test_base_slab_order import _member, _project
from test_label_anchored_extraction import FakeAI, HEIGHT, WIDTH, word


pending_base = pytest.mark.xfail(strict=True, raises=AssertionError, reason="底盤の導出を実装する前")
pending_beam = pytest.mark.xfail(strict=True, raises=AssertionError, reason="梁の区間導出を実装する前")

X = {"X11": 120, "X12": 220, "X13": 320, "X14": 470}
Y = {"Y21": 620, "Y22": 495, "Y23": 370}
# 各支えの箱は図上の画素（1画素 40 mm）。幅・奥行を別々に持つ。
SUPPORTS = [
    ("X11", "Y21", 15, 20), ("X13", "Y21", 25, 25),
    ("X14", "Y21", 15, 20), ("X14", "Y23", 25, 35),
]
NOTE = "特記なき限り、耐圧スラブはFS83とする。"
BEAMS = {"FG81": word("FG81", 207, 613), "FG82": word("FG82", 463, 534, 8, 30)}
FLAGS = {
    "off_grid": [word("FG84", 165, 286)],  # 最寄りの Y23 まで 84画素 = 3.36m
    "missing_support": [word("FG85", 520, 613)],
    "duplicate_interval": [word("FG86", 262, 613)],
}


def plan(extra=()):
    words = [
        *(word(label, x, 710) for label, x in X.items()),
        *(word(label, 50, y) for label, y in Y.items()),
        word("4,000", 170, 665), word("4,000", 270, 665), word("6,000", 395, 665),
        word("5,000", 70, 557.5, 8, 36), word("5,000", 70, 432.5, 8, 36),
        *BEAMS.values(), word("FS83", 191, 587), word(NOTE, 710, 745, 290), *extra,
    ]
    image = Image.new("RGB", (WIDTH, HEIGHT), "white")
    draw = ImageDraw.Draw(image)
    for name, x in X.items():
        draw.line((x, 370, x, 495 if name == "X12" else 620), fill="gray")
    for y in Y.values():
        draw.line((120, y, 470, y), fill="gray")
    for gx, gy, w, d in SUPPORTS:
        x, y = X[gx], Y[gy]
        draw.rectangle((x - w / 2, y - d / 2, x + w / 2, y + d / 2), fill="gray")
    draw.line((120, 620, 320, 620), fill="black", width=5)
    draw.line((470, 370, 470, 620), fill="black", width=5)
    draw.rectangle((149, 565, 224, 615), outline="black")
    for item in words:
        if item["text"].isascii() and item["text"] != "FG82":
            left, top, *_ = item["bbox_2d"]
            draw.text((left * WIDTH, top * HEIGHT), item["text"], fill="black")
    vertical_label = Image.new("RGB", (28, 10), "white")
    ImageDraw.Draw(vertical_label).text((0, 0), "FG82", fill="black")
    image.paste(vertical_label.rotate(90, expand=True), (458, 520))
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue(), words


def answer(kind, start, end):
    return {"t": kind, "a": [start[0] / WIDTH, start[1] / HEIGHT],
            "b": [end[0] / WIDTH, end[1] / HEIGHT]}


class PlanReader(FakeAI):
    def __init__(self):
        super().__init__(
            layout={"success": True,
                    "grid_x": [{"label": k, "px": x / WIDTH, "y_end": (495 if k == "X12" else 620) / HEIGHT}
                               for k, x in X.items()],
                    "grid_y": [{"label": k, "py": y / HEIGHT} for k, y in Y.items()],
                    "columns": [{"x": gx, "y": gy, **answer("COL", (X[gx] - w / 2, Y[gy] - d / 2),
                                                              (X[gx] + w / 2, Y[gy] + d / 2))}
                                for gx, gy, w, d in SUPPORTS]},
            answers={"FS83": answer("SLB", (149, 565), (224, 615))},
        )
        self.requested_symbols = []

    async def read_plan_labels(self, image_data, labels, mime_type="image/png", recheck=False):
        self.requested_symbols.extend(label["s"] for label in labels)
        return await super().read_plan_labels(image_data, labels, mime_type, recheck)


async def read_plan(reader, extra=()):
    image, words = plan(extra)
    types = {"FS83": {"SLB"}, **{w["text"]: {"FGB"} for w in [*BEAMS.values(), *extra]}}
    service = LabelAnchoredExtractionService()
    labels, stats = service.candidate_labels(words, types)
    result = await service.extract(image, (WIDTH, HEIGHT), words, labels, stats, reader, uuid4(),
                                   plan_notes=plan_notes(words))
    if result.get("success") is not True:
        pytest.fail(f"伏図の読取そのものが失敗: {result}")
    return result


@pending_beam
@pytest.mark.parametrize("symbol,expected", [
    ("FG81", ("X", "Y21", "X11", "X13", 7.20)),
    ("FG82", ("Y", "X14", "Y23", "Y21", 8.90)),
])
async def test_beam_interval_and_clear_length_from_label_and_supports(symbol, expected):
    # 代役には端点を教えない。製品が符号の位置・向きと支えの箱だけから決める。
    reader = PlanReader()
    result = await read_plan(reader)
    members = [row for row in result["members"] if row["name"] == symbol and row["type"] == "FGB"]
    assert len(members) == 1, f"{symbol} が支えから支えまでの1本にならなかった"
    beam = members[0]
    assert (beam["direction"], beam.get("grid_y") or beam.get("grid_x")) == expected[:2]
    assert {beam.get("from_grid"), beam.get("to_grid")} == set(expected[2:4])
    # 接続点の案。芯間の格納値を内法で上書きせず、内法を別に照合する。
    assert beam.get("clear_length_m") == pytest.approx(expected[4])
    assert symbol not in reader.requested_symbols


@pending_beam
@pytest.mark.parametrize("reason,flagged", [
    ("off_grid", {"FG84"}),
    ("missing_support", {"FG85"}),
    ("duplicate_interval", {"FG81", "FG86"}),
])
async def test_only_flagged_foundation_beams_go_to_the_reader(reason, flagged):
    reader = PlanReader()
    result = await read_plan(reader, FLAGS[reason])
    # 接続点の案。個々の符号に理由を残し、同じ区間の競合は両方を確かめる。
    flags = result["label_reading"].get("beam_flags", [])
    assert sorted((flag["symbol"], flag["reason"]) for flag in flags) == sorted(
        (symbol, reason) for symbol in flagged
    )
    assert set(reader.requested_symbols) - {"FS83"} == flagged


@pytest.fixture
async def foundation_slab(async_db_session, test_organization, test_user, monkeypatch):
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    await db.commit()
    await MemberScheduleService.save_extracted(db, project.id, [{
        "symbol": "FS83", "list_title": "耐圧スラブリスト",
        "member_type": "SLB", "material": "RC", "width_mm": 200,
    }], source_page=2)
    reader = PlanReader()
    monkeypatch.setattr(settings, "LABEL_READING_MIN_LABELS", 1)
    monkeypatch.setattr(settings, "LABEL_READING_REGION_CHECK", False)
    monkeypatch.setattr(AIVisionService, "read_plan_layout", lambda self, image: reader.read_plan_layout(image))
    monkeypatch.setattr(AIVisionService, "read_plan_labels",
                        lambda self, *args, **kwargs: reader.read_plan_labels(*args, **kwargs))

    async def unexpected_reader(*args, **kwargs):
        pytest.fail("伏図が符号を使う読取経路から外れた")

    monkeypatch.setattr(AIVisionService, "extract_anchor_layout", unexpected_reader)
    image, words = plan()

    monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(
        lambda *args, **kwargs: (image, "image/png", {"source": "pdf", "page": 1, "page_count": 2})))
    monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence", staticmethod(lambda *args: words))
    result = await ImportPipelineService.run_import_pipeline(
        db, project.id, b"%PDF-synthetic", floor.id, run_calculation=False,
    )
    assert result["status"] == "SUCCESS", result
    slab = (await db.execute(select(Member).where(Member.floor_id == floor.id, Member.name == "FS83"))).scalar_one()
    return project, floor, slab


async def calculate(db, project):
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)


@pending_base
def test_pressure_slab_note_is_a_default_for_unlabelled_bays():
    # 区画の符号がなくても、伏図の注記から既定の符号を取れる。
    notes = plan_notes([word(NOTE, 710, 745, 290)])
    assert (notes.get("default_slab") or {}).get("symbol") == "FS83"


@pending_base
async def test_pressure_slab_policy_is_derived_at_import(foundation_slab):
    _, _, slab = foundation_slab
    assert slab.type == "SLB"
    assert slab.bottom_face_policy == "base"


@pending_base
@pytest.mark.parametrize("human_answer,slab_area", [(False, 0.0), (True, 6.0)], ids=["default", "human"])
async def test_base_slab_bottom_and_beam_contact_can_be_overridden(
    foundation_slab, async_db_session, client, auth_cookies, human_answer, slab_area,
):
    db = async_db_session
    project, floor, slab = foundation_slab
    # 架かりの試験と独立に梁を内法の形で置く。両端は柱の面に接する。
    # 梁側面 7.20 × 0.60 × 2 = 8.64、普通の床板でも片面から接触帯 0.60 を引く。
    slab.pos_x, slab.pos_y, slab.pos_z = 2.66, 1.20, -0.10
    slab.is_confirmed = True
    beam = _member(floor, "FGB", 7.20, .40, .60, 3.90, 0, -.30, "FG81")
    supports = [_member(floor, "COL", .60, .80, 1, 0, 0, -.50, "C81"),
                _member(floor, "COL", 1, 1, 1, 8, 0, -.50, "C82")]
    db.add_all([beam, *supports])
    await db.commit()
    if human_answer:
        assert slab.bottom_face_policy == "base", "人の答えの前は底盤の既定"
        response = await client.patch(f"/api/members/{slab.id}", cookies=auth_cookies, json={
            "changes": {"bottom_face_policy": "include"}, "expected": {"bottom_face_policy": "base"},
        })
        if response.status_code != 200:
            pytest.fail(f"人の答えを保存できなかった: HTTP {response.status_code}")
        await db.refresh(slab)
        assert slab.bottom_face_policy == "include"

    areas, breakdown = await calculate(db, project)
    contacts = [c for c in breakdown[str(beam.id)]["contacts"] if c["other_id"] == str(slab.id)]
    assert sum(c["contact_area"] for c in contacts if c["deducted"]) == pytest.approx(0.60)
    assert areas[beam.id] == pytest.approx(8.04)
    assert areas[slab.id] == pytest.approx(slab_area)


async def test_ground_slab_keeps_its_perimeter_only(
    async_db_session, test_organization, test_user, monkeypatch,
):
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user)
    await db.commit()
    image, _ = plan()
    monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(
        lambda *args, **kwargs: (image, "image/png", {"source": "image", "page": 1, "page_count": 1})))
    monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence", staticmethod(lambda *args: []))

    async def read_ground_slab(*args, **kwargs):
        return {"success": True, "page_type": "FLOOR_PLAN",
                "building_dimensions": {"width": 14, "depth": 10, "grid_spacings_x": [4, 4, 6],
                                        "grid_spacings_y": [5, 5]},
                "members": [{"name": "DOM89", "type": "DOM", "width": 2, "depth": 2,
                             "height": .20, "relative_x": 0, "relative_y": 0, "is_anchor": True,
                             "pos_z": -.10, "confidence": .9, "properties": {"on_ground": True}}]}

    monkeypatch.setattr(AIVisionService, "extract_anchor_layout", read_ground_slab)
    result = await ImportPipelineService.run_import_pipeline(
        db, project.id, b"synthetic-ground-slab", floor.id, run_calculation=False,
    )
    assert result["status"] == "SUCCESS", result
    dom = (await db.execute(select(Member).where(Member.floor_id == floor.id))).scalar_one()
    assert (dom.type, dom.bottom_face_policy) == ("DOM", None)
    dom.is_confirmed = True
    areas, _ = await calculate(db, project)
    assert areas[dom.id] == pytest.approx(1.60)  # 周長 8.00 × 厚さ 0.20、底面なし
