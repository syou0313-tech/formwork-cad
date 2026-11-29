"""最下階の柱（基礎梁上面から）と基礎柱を、形の計算（幾何 B）と積算式 A で測る（DB を使う・2026-11-14）。

期待値は製品のコードを使わない手計算（非公開の置き場 experiments/2026-11-14-drafts/lowest-column/
lowest_column_handcalc.py → expected-11.json・壁打ちが 46 行を検算）の数を、ここに数で書いたもの。
柱 C1 は 1.0×1.0・芯 0,0・今の箱 z 0〜4.0（今 16.00㎡・4.000m³）。基礎梁は天端 1FL-400・成 1.5（z −1.9〜−0.4）・
底面は数えない（'exclude'）。部材は全部 1F（階の高さ 0）に置く（積算式 A の隣は同じ階の部材だけのため）。
"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.services.calculation_constants import CalculationMode
from src.services.estimation_service import EstimationService
from src.services.lowest_column_records import LOWEST_COLUMN_REASON_TYPE
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

STANDARD = {}
BEAM_TOP = {"lowest_column_bottom": "beam_top"}
FLOOR = {"lowest_column_bottom": "floor"}


async def _project(db, organization, user, settings):
    project = Project(id=uuid4(), name="最下階の柱", organization_id=organization.id, created_by=user.id,
                      settings=dict(settings))
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    return project, floor


def _box(floor, kind, name, x0, x1, y0, y1, z0, z1, policy=None):
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=kind, width=x1 - x0, depth=y1 - y0,
                  height=z1 - z0, pos_x=(x0 + x1) / 2, pos_y=(y0 + y1) / 2, pos_z=(z0 + z1) / 2,
                  is_confirmed=True, bottom_face_policy=policy)


def _column(floor, z0=0.0):
    return _box(floor, "COL", "C1", -0.5, 0.5, -0.5, 0.5, z0, 4.0)


def _ring(floor, top=-0.4, width=0.5, depth=1.5, length=3.0):
    spans = {"E": (0.5, 0.5 + length, -width / 2, width / 2), "W": (-0.5 - length, -0.5, -width / 2, width / 2),
             "N": (-width / 2, width / 2, 0.5, 0.5 + length), "S": (-width / 2, width / 2, -0.5 - length, -0.5)}
    return [_box(floor, "FGB", f"FG-{k}", x0, x1, y0, y1, top - depth, top, "exclude") for k, (x0, x1, y0, y1) in spans.items()]


def _cross(floor):
    """幅 0.5 の基礎梁が四方から柱の芯へ入る（K1・長さ 3.5）"""
    return [_box(floor, "FGB", "FG-E", 0.0, 3.5, -0.25, 0.25, -1.9, -0.4, "exclude"),
            _box(floor, "FGB", "FG-W", -3.5, 0.0, -0.25, 0.25, -1.9, -0.4, "exclude"),
            _box(floor, "FGB", "FG-N", -0.25, 0.25, 0.0, 3.5, -1.9, -0.4, "exclude"),
            _box(floor, "FGB", "FG-S", -0.25, 0.25, -3.5, 0.0, -1.9, -0.4, "exclude")]


async def _geometry(db, project, members):
    db.add_all(members)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    return await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)


async def _volume(db, member_id) -> float:
    return float((await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"),
                                   {"id": member_id})).scalar_one())


async def _decision(db, member_id) -> dict:
    return (await db.execute(text("""
        SELECT input_values FROM calculation_reasons WHERE member_id = :id AND calculation_type = :t
    """), {"id": member_id, "t": LOWEST_COLUMN_REASON_TYPE})).scalar_one()


async def _stale_after_request(db, project_id) -> str | None:
    """API の要求の終わりと同じく、確定（commit）していない変更を巻き戻してから、要再計算の理由を読む。
    本物の get_db は commit せずに閉じる（確定は log_operations などが持つ）。試験の client は同じ取引を開いたまま
    渡すので、巻き戻さないと、確定されずに消える印も見えてしまう（2026-11-14 実画面で見つけた）"""
    await db.rollback()
    return (await db.execute(text("SELECT calculation_stale_reason FROM projects WHERE id = :id"),
                             {"id": project_id})).scalar_one()


def _a(results, member) -> tuple[float, float]:
    """積算式 A の型枠（net_area）と、採用値のコンクリート"""
    r = next(item for item in results["results"] if str(item["member_id"]) == str(member.id))
    return round(r["net_area"], 2), round(r["concrete_volume"], 3)


@pytest.mark.parametrize("settings,area,volume", [
    (BEAM_TOP, 17.60, 4.400),   # 1: 最下階の柱だけ（基礎柱は数えない設定）
    (FLOOR, 16.00, 4.000),      # 7: 階の床から（今までの数え方）
    (STANDARD, 23.60, 5.900),   # 基礎柱も: 基礎梁の一番低い下端 −1.9 まで（端は各面 0.75㎡ で引かない）
])
async def test_1_four_beams_geometry_and_formula_a(async_db_session, test_organization, test_user, settings, area, volume):
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, settings)
    column = _column(floor)
    beams = _ring(floor)
    area_map, _ = await _geometry(db, project, [column] + beams)
    assert area_map[column.id] == pytest.approx(area)
    assert await _volume(db, column.id) == pytest.approx(volume, abs=1e-6)
    # 形の計算の根拠（体積の証明）を書く流れの後の積算式 A と採用値
    await Spatial.calculate_formwork_areas(db, project.id)
    a = await EstimationService.calculate_project(db, project.id)
    assert _a(a, column) == (pytest.approx(area), pytest.approx(volume))


async def test_k1_cross_beams_foundation_column_and_split_reason(async_db_session, test_organization, test_user):
    """K1: 柱 23.60・5.900（延びた分 +1.60・基礎柱 +6.00）。基礎梁は柱の面から外 3.0m の側面 2 つ＋空いた小口 0.75
    ＝9.75 ずつ・2.250m³ ずつ。柱＋基礎梁＝14.900（外形の和・二重に数えない）"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    beams = _cross(floor)
    area_map, breakdown = await _geometry(db, project, [column] + beams)
    assert area_map[column.id] == pytest.approx(23.60)
    assert await _volume(db, column.id) == pytest.approx(5.9, abs=1e-6)
    for beam in beams:
        assert area_map[beam.id] == pytest.approx(9.75)
        assert await _volume(db, beam.id) == pytest.approx(2.25, abs=1e-6)
    zones = breakdown[str(column.id)]["column_zones"]
    assert zones["lowest_column_extension"]["area_m2"] == pytest.approx(1.60)
    assert zones["foundation_column"]["area_m2"] == pytest.approx(6.00)
    decision = await _decision(db, column.id)
    assert (decision["state"], decision["bottom"], decision["solid_bottom"]) == ("extend", -0.4, -1.9)
    assert decision["foundation_column"]["state"] == "no_foundation"
    assert decision["foundation_column"]["question"]["kind"] == "no_foundation"
    assert (decision["extension_volume_m3"], decision["foundation_column"]["volume_m3"]) == (0.4, 1.5)


async def test_k2_same_width_beam_through_the_column(async_db_session, test_organization, test_user):
    """K2: 柱 20.60（東西の面は同一幅で引く・南北 1.5 ずつ）。基礎梁 24.00 → 21.00・10.500 → 9.000"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    beam = _box(floor, "FGB", "FG-X", -3.5, 3.5, -0.5, 0.5, -1.9, -0.4, "exclude")
    area_map, _ = await _geometry(db, project, [column, beam])
    assert area_map[column.id] == pytest.approx(20.60)
    assert area_map[beam.id] == pytest.approx(21.00)
    assert await _volume(db, column.id) + await _volume(db, beam.id) == pytest.approx(14.9, abs=1e-6)
    a = await EstimationService.calculate_project(db, project.id)
    assert _a(a, column) == (pytest.approx(20.60), pytest.approx(5.9))


async def test_k3_beam_along_the_column_edge(async_db_session, test_organization, test_user):
    """K3（岐阜の C1 の形）: 柱 22.10（南の面 1.5 は 1.0㎡ 超で引く・東西の 0.45 は引かない）。
    基礎梁 22.80 → 21.30（北の側面の柱の中 −1.50）・6.300 → 5.850。和 11.750"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    beam = _box(floor, "FGB", "FG-S", -3.5, 3.5, -0.8, -0.2, -1.9, -0.4, "exclude")
    area_map, _ = await _geometry(db, project, [column, beam])
    assert area_map[column.id] == pytest.approx(22.10)
    assert area_map[beam.id] == pytest.approx(21.30)
    assert await _volume(db, beam.id) == pytest.approx(5.85, abs=1e-6)
    assert await _volume(db, column.id) + await _volume(db, beam.id) == pytest.approx(11.75, abs=1e-6)


@pytest.mark.parametrize("footing_z,area,volume", [
    ((-2.6, -1.4), 21.60, 5.400),   # K5a: 独立基礎の上面が基礎梁の下端より上
    ((-3.0, -2.2), 24.80, 6.200),   # K5b: 下
])
async def test_k5_footing_top_is_the_foundation_column_bottom(
        async_db_session, test_organization, test_user, footing_z, area, volume):
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    footing = _box(floor, "FND", "F1", -0.5, 0.5, -0.5, 0.5, *footing_z)
    area_map, _ = await _geometry(db, project, [column, footing] + _ring(floor))
    assert area_map[column.id] == pytest.approx(area)
    assert await _volume(db, column.id) == pytest.approx(volume, abs=1e-6)
    decision = await _decision(db, column.id)
    assert (decision["foundation_column"]["state"], decision["foundation_column"]["question"]) == ("footing", None)


async def test_k6_beam_end_over_one_square_metre_is_deducted(async_db_session, test_organization, test_user):
    """K6: 幅 0.8 の基礎梁の端 0.8×1.5＝1.2㎡ は 1.0㎡ を超えるので引く。基礎柱 +1.20 → 柱 18.80"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    area_map, _ = await _geometry(db, project, [column] + _ring(floor, width=0.8))
    assert area_map[column.id] == pytest.approx(18.80)


async def test_k8_beam_through_counts_the_overlap_once(async_db_session, test_organization, test_user):
    """K8: 基礎梁が先（beam_through）なら柱から十字 0.75㎡×1.5 を引く: 柱 4.775・基礎梁 10.125・和 14.900"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, {"foundation_beam_column": "beam_through"})
    column = _column(floor)
    beams = _cross(floor)
    await _geometry(db, project, [column] + beams)
    column_volume = await _volume(db, column.id)
    beam_volume = sum([await _volume(db, beam.id) for beam in beams])
    assert column_volume == pytest.approx(4.775, abs=1e-6)
    assert column_volume + beam_volume == pytest.approx(14.9, abs=1e-6)


async def test_k9_mat_foundation_counts_base_slab_overlap_in_both(async_db_session, test_organization, test_user):
    """K9: べた基礎（答えた底盤 FS1 の天端 1FL-600）。基礎柱は基礎梁の下端まで・聞かない: 柱 23.60・5.900。
    底盤は柱の分を引かない（基準 4)①）ので、重なり 1.0×1.0×0.5＝0.500 は両方に入り、根拠に別の数で残す"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    base = _box(floor, "SLB", "FS1", -4.0, 4.0, -4.0, 4.0, -1.1, -0.6, "base")
    area_map, _ = await _geometry(db, project, [column, base] + _ring(floor))
    assert area_map[column.id] == pytest.approx(23.60)
    assert await _volume(db, column.id) == pytest.approx(5.9, abs=1e-6)
    decision = await _decision(db, column.id)
    assert (decision["foundation_column"]["state"], decision["foundation_column"]["question"]) == ("mat", None)
    assert decision["base_slab_overlap_m3"] == pytest.approx(0.5)


async def test_8b_slab_quadrants_keep_their_volume(async_db_session, test_organization, test_user):
    """8b: 床板 4 枚が柱の芯で会う（1FL-150〜1FL）。基礎梁が先なので延ばす: 柱 17.60・4.400（基礎柱は数えない設定）。
    床板は柱の分を引かない（基準 (4)1)）ので 4.0×4.0×0.15＝2.400 ずつのまま"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, BEAM_TOP)
    column = _column(floor)
    quads = [_box(floor, "SLB", f"S-{k}", x0, x1, y0, y1, -0.15, 0.0) for k, (x0, x1, y0, y1) in
             {"NE": (0, 4, 0, 4), "NW": (-4, 0, 0, 4), "SW": (-4, 0, -4, 0), "SE": (0, 4, -4, 0)}.items()]
    area_map, _ = await _geometry(db, project, [column] + _ring(floor) + quads)
    assert area_map[column.id] == pytest.approx(17.60)
    for slab in quads:
        assert await _volume(db, slab.id) == pytest.approx(2.4, abs=1e-6)


async def test_3_beam_top_above_column_bottom_keeps_the_column(async_db_session, test_organization, test_user):
    """3: 基礎梁の天端 1FL+200（柱の下端より上）は短くしない: 16.00（端は各面 0.10㎡ で引かない）"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    area_map, _ = await _geometry(db, project, [column] + _ring(floor, top=0.2))
    assert area_map[column.id] == pytest.approx(16.00)
    assert (await _decision(db, column.id))["state"] == "above"


async def test_decisions_are_rewritten_on_every_calculation(async_db_session, test_organization, test_user):
    """設定を「階の床から」に変えて計算し直すと、柱は元の高さに戻る（決めの行は計算のたびに作り直す）"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    area_map, _ = await _geometry(db, project, [column] + _ring(floor))
    assert area_map[column.id] == pytest.approx(23.60)
    await db.execute(text("UPDATE projects SET settings = CAST(:s AS jsonb) WHERE id = :id"),
                     {"s": '{"lowest_column_bottom": "floor"}', "id": project.id})
    await db.commit()
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    area_map, _ = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.STANDARD)
    assert area_map[column.id] == pytest.approx(16.00)
    rows = (await db.execute(text("SELECT count(*) FROM calculation_reasons WHERE member_id=:id AND calculation_type=:t"),
                             {"id": column.id, "t": LOWEST_COLUMN_REASON_TYPE})).scalar_one()
    assert rows == 1


async def test_answer_lowest_top_marks_stale_and_the_next_calculation_uses_it(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """天端が 2 通り（東の基礎梁 1FL-650・ほか 1FL-400）の柱の問いに「一番低い天端」と答えると、要再計算の印が立ち、
    次の計算で柱は 1FL-650 まで延びる（基礎柱は数えない設定で見る: 16.00 → 18.60㎡）。答えを外すと既定に戻る"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, BEAM_TOP)
    column = _column(floor)
    beams = _ring(floor)
    east = next(b for b in beams if b.name == "FG-E")
    east.pos_z, east.height = (-0.65 - 1.5 / 2), 1.5
    area_map, _ = await _geometry(db, project, [column] + beams)
    assert area_map[column.id] == pytest.approx(17.60)
    watch = (await client.get(f"/api/projects/{project.id}/watch", cookies=auth_cookies)).json()
    row = next(r for r in watch["suspicions"] if r["key"] == "lowest_column:mixed_tops:1F")
    project_id, column_id = project.id, column.id
    response = await client.put(f"/api/projects/{project_id}/watch/answers", cookies=auth_cookies, json={
        "answers": [{"key": row["key"], "answer": "lowest", "fingerprint": row["fingerprint"]}]})
    assert response.status_code == 200, response.text
    assert await _stale_after_request(db, project_id) == "最下階の柱の答え"
    await Spatial.generate_solids(db, project_id)
    await Spatial.calculate_net_geometries_batch(db, project_id)
    area_map, _ = await Spatial.compute_formwork_breakdown(db, project_id, CalculationMode.STANDARD)
    assert area_map[column_id] == pytest.approx(18.60)   # 北・南・西の基礎梁の端 0.125㎡ ずつは引かない
    assert (await _decision(db, column_id))["choice"] == ["lowest"]
    response = await client.put(f"/api/projects/{project_id}/watch/answers", cookies=auth_cookies, json={
        "answers": [{"key": row["key"], "answer": None}]})
    assert response.status_code == 200, response.text
    assert await _stale_after_request(db, project_id) == "最下階の柱の答え"
    await Spatial.generate_solids(db, project_id)
    await Spatial.calculate_net_geometries_batch(db, project_id)
    area_map, _ = await Spatial.compute_formwork_breakdown(db, project_id, CalculationMode.STANDARD)
    assert area_map[column_id] == pytest.approx(17.60)


async def test_answer_no_foundation_column_marks_stale_and_the_next_calculation_uses_it(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """基礎が入力に無い柱の問いに「基礎柱は数えない」と答えると、要再計算の印が立ち、次の計算で柱は基礎梁上面 -0.400 まで
    （基準どおりの設定で 24.60 → 17.60㎡）。答えを外すと 24.60㎡ に戻る。画面の確かめ（check-lowest-column-ui.cjs）と
    同じ形（東だけ天端 -0.650・ほか -0.400）で、天端が 2 通りの問いと基礎が入力に無い問いの両方が同じ柱に出る"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    beams = _ring(floor)
    east = next(b for b in beams if b.name == "FG-E")
    east.pos_z, east.height = (-0.65 - 1.5 / 2), 1.5
    area_map, _ = await _geometry(db, project, [column] + beams)
    assert area_map[column.id] == pytest.approx(24.60)
    watch = (await client.get(f"/api/projects/{project.id}/watch", cookies=auth_cookies)).json()
    row = next(r for r in watch["suspicions"] if r["key"] == "lowest_column:no_foundation:1F")
    project_id, column_id = project.id, column.id
    response = await client.put(f"/api/projects/{project_id}/watch/answers", cookies=auth_cookies, json={
        "answers": [{"key": row["key"], "answer": "no_foundation_column", "fingerprint": row["fingerprint"]}]})
    assert response.status_code == 200, response.text
    assert await _stale_after_request(db, project_id) == "最下階の柱の答え"
    await Spatial.generate_solids(db, project_id)
    await Spatial.calculate_net_geometries_batch(db, project_id)
    area_map, _ = await Spatial.compute_formwork_breakdown(db, project_id, CalculationMode.STANDARD)
    assert area_map[column_id] == pytest.approx(17.60)
    assert "no_foundation_column" in (await _decision(db, column_id))["choice"]
    response = await client.put(f"/api/projects/{project_id}/watch/answers", cookies=auth_cookies, json={
        "answers": [{"key": row["key"], "answer": None}]})
    assert response.status_code == 200, response.text
    assert await _stale_after_request(db, project_id) == "最下階の柱の答え"
    await Spatial.generate_solids(db, project_id)
    await Spatial.calculate_net_geometries_batch(db, project_id)
    area_map, _ = await Spatial.compute_formwork_breakdown(db, project_id, CalculationMode.STANDARD)
    assert area_map[column_id] == pytest.approx(24.60)


# ---- 2026-11-14 レビューの直し（守りを外すと落ちる試験）----

async def test_formula_a_beam_end_sees_the_extended_column(async_db_session, test_organization, test_user):
    """積算式 A の隣の部材も延ばした柱を見る: 柱の面で終わる基礎梁の柱の側の端は接続で数えない（形の計算と同じ 9.75㎡＝
    側面 1.5×3.0×2＋先の端 0.75）。隣に元の柱（1FL から上）を渡すと、柱の側の端 0.75 も空いた端として 10.50 になる"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    beams = _ring(floor)
    area_map, _ = await _geometry(db, project, [column] + beams)
    await Spatial.calculate_formwork_areas(db, project.id)
    a = await EstimationService.calculate_project(db, project.id)
    for beam in beams:
        assert area_map[beam.id] == pytest.approx(9.75)
        assert _a(a, beam)[0] == pytest.approx(9.75)


async def test_column_off_the_half_millimetre_grid_keeps_its_height_in_formula_a(
        async_db_session, test_organization, test_user):
    """2 階の柱の pos_z が 0.5mm の格子に乗らない（AI の読み）時も、下に柱がある柱は積算式 A で高さを差し替えない
    （決めの「元の下端 − 決めた下端」は 0）。丸めていない部材の値と丸めた決めを比べると約 0.2mm の差で写しが作られ、
    根拠の先頭に意味の無い「柱の高さ 4.0m → 4.0m」の行が入っていた"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    upper = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=4.0)
    db.add(upper)
    await db.flush()
    lower = _column(floor)
    top = _box(upper, "COL", "C2", -0.5, 0.5, -0.5, 0.5, 0.0, 4.0)
    top.pos_z = 1.9997
    await _geometry(db, project, [lower, top] + _ring(floor))
    await Spatial.calculate_formwork_areas(db, project.id)
    a = await EstimationService.calculate_project(db, project.id)
    assert (await _decision(db, top.id))["state"] == "not_lowest"
    reasons = next(item for item in a["results"] if str(item["member_id"]) == str(top.id))["reasons"]
    assert not any("柱の高さ" in reason for reason in reasons)
    lower_reasons = next(item for item in a["results"] if str(item["member_id"]) == str(lower.id))["reasons"]
    assert lower_reasons[0].startswith("柱の高さ 4.0m → 5.9m")


async def test_column_zones_are_split_only_in_the_standard_mode(async_db_session, test_organization, test_user):
    """区間（延びた分・基礎柱）の型枠は基準どおりの方式だけで分ける。ほかの方式は矩形の控除を区間に割り付けないので、
    区間の内数が合計を超え得る（区間を出さない）"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    _, breakdown = await _geometry(db, project, [column] + _cross(floor))
    assert set(breakdown[str(column.id)]["column_zones"]) == {"lowest_column_extension", "foundation_column"}
    _, net = await Spatial.compute_formwork_breakdown(db, project.id, CalculationMode.NET)
    assert "column_zones" not in net[str(column.id)]


async def test_quantity_answer_response_carries_the_stale_note(
        client, async_db_session, test_organization, test_user, auth_cookies):
    """数量を変える答えの応答の見張りは、要再計算の印を見る（数えすぎの側の量に「最後の計算の値」の注記が付く）。
    印を DB にだけ書いて応答の案件の値を揃えないと、注記が付かず、古い数量を最新として見せる"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, BEAM_TOP)
    column = _column(floor)
    beams = _ring(floor)
    east = next(b for b in beams if b.name == "FG-E")
    east.pos_z, east.height = (-0.65 - 1.5 / 2), 1.5
    # 離れた底盤の候補（底面が未回答・候補の理由は「最も低い床板」）。記号 FS の床板は 2026-11-30 から既定で底盤になり
    # 候補に出ない（決定 27・test_base_slab_defaults.py）ので、名前は手がかりの無い S1 にした（試すことは同じ）
    candidate = _box(floor, "SLB", "S1", 10.0, 14.0, 10.0, 14.0, -0.6, -0.4)
    await _geometry(db, project, [column, candidate] + beams)
    watch = (await client.get(f"/api/projects/{project.id}/watch", cookies=auth_cookies)).json()
    assert watch["overcount"]["items"] and watch["overcount"]["stale"] is False
    row = next(r for r in watch["suspicions"] if r["key"] == "lowest_column:mixed_tops:1F")
    response = await client.put(f"/api/projects/{project.id}/watch/answers", cookies=auth_cookies, json={
        "answers": [{"key": row["key"], "answer": "lowest", "fingerprint": row["fingerprint"]}]})
    assert response.status_code == 200, response.text
    assert response.json()["overcount"]["stale"] is True
    assert response.json()["overcount"]["stale_note"]


# ---- 2026-11-14 壁打ちの 7 点（DB を使う・守りを外すと落ちる試験）----

async def _two_floors(db, organization, user, settings):
    """1F（高さ 0）と基礎の階（高さ -1.0）。柱は 1F、基礎梁は基礎の階に置く（岐阜と同じ別の階の形）"""
    project, floor = await _project(db, organization, user, settings)
    base = Floor(id=uuid4(), project_id=project.id, name="基礎", elevation=-1.0)
    db.add(base)
    await db.flush()
    return project, floor, base


def _on_base(base, kind, name, x0, x1, y0, y1, z0, z1, policy="exclude"):
    """基礎の階（高さ -1.0）の部材を、絶対の高さ z0〜z1 で置く"""
    return _box(base, kind, name, x0, x1, y0, y1, z0 + 1.0, z1 + 1.0, policy)


@pytest.mark.parametrize("shape", ["k2_same_width", "k6_wide_ends"])
async def test_formula_a_sees_foundation_beams_on_another_floor(async_db_session, test_organization, test_user, shape):
    """積算式 A も、延ばした柱と、延ばした高さの範囲にある別の階（基礎の階）の基礎梁を互いの隣として見る。
    同じ階だけを見ると、柱は基礎梁との接続（同一幅・1.0㎡ 超）を引かず、参考の積算式の値が採用値（形の計算）より
    大きくずれた（岐阜の 1 階の柱 72 本で A − B 計 +385.78㎡）。柱の A と B が一致すること（K2 20.60・K6 18.80）"""
    db = async_db_session
    project, floor, base = await _two_floors(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    if shape == "k2_same_width":
        beams = [_on_base(base, "FGB", "FG-X", -3.5, 3.5, -0.5, 0.5, -1.9, -0.4)]
        expected = 20.60
    else:
        spans = {"E": (0.5, 3.5, -0.4, 0.4), "W": (-3.5, -0.5, -0.4, 0.4), "N": (-0.4, 0.4, 0.5, 3.5), "S": (-0.4, 0.4, -3.5, -0.5)}
        beams = [_on_base(base, "FGB", f"FG-{k}", *v, -1.9, -0.4) for k, v in spans.items()]
        expected = 18.80
    area_map, _ = await _geometry(db, project, [column] + beams)
    assert area_map[column.id] == pytest.approx(expected)
    await Spatial.calculate_formwork_areas(db, project.id)
    a = await EstimationService.calculate_project(db, project.id)
    assert _a(a, column)[0] == pytest.approx(expected)
    if shape == "k6_wide_ends":
        for beam in beams:   # 柱の面で終わる基礎梁の柱の側の端は、A でも延ばした柱に接して数えない（10.20＝9.00＋先の端 1.20）
            assert area_map[beam.id] == pytest.approx(10.20)
            assert _a(a, beam)[0] == pytest.approx(10.20)


async def test_locked_column_keeps_its_recorded_bottom_in_formula_a(async_db_session, test_organization, test_user):
    """人が固定した柱（ロック）は、形の計算が決めの行を書き直さず元の下端で立体を作る。積算式 A も同じく延ばさない:
    隣の基礎梁は A も B も「延びていない柱」を見て、柱の側の端を空いた端として 10.50㎡（9.00＋0.75×2）"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    column.is_locked, column.formwork_area, column.concrete_volume = True, 16.0, 4.0
    beams = _ring(floor)
    area_map, _ = await _geometry(db, project, [column] + beams)
    rows = (await db.execute(text("SELECT count(*) FROM calculation_reasons WHERE member_id=:id AND calculation_type=:t"),
                             {"id": column.id, "t": LOWEST_COLUMN_REASON_TYPE})).scalar_one()
    assert rows == 0
    await Spatial.calculate_formwork_areas(db, project.id)
    a = await EstimationService.calculate_project(db, project.id)
    for beam in beams:
        assert area_map[beam.id] == pytest.approx(10.50)
        assert _a(a, beam)[0] == pytest.approx(10.50)
    reasons = next(item for item in a["results"] if str(item["member_id"]) == str(column.id))["reasons"]
    assert not any("柱の高さ" in reason for reason in reasons)


async def test_decision_rows_roll_back_with_the_solids(async_db_session, test_organization, test_user, monkeypatch):
    """決めの行の作り直し（DELETE → INSERT）は立体の作り直しと同じ取引。立体の作り直しが失敗して巻き戻すと、
    決めの行は前のまま残る（決めの行だけ消えた状態を残さない）"""
    import src.services.spatial_calculation_service_v2 as v2

    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    column = _column(floor)
    await _geometry(db, project, [column] + _ring(floor))
    column_id, project_id = column.id, project.id
    before = await _decision(db, column_id)
    monkeypatch.setattr(v2.sq, "GENERATE_SOLIDS", text("SELECT 1 / 0"))
    with pytest.raises(Exception):
        await Spatial.generate_solids(db, project_id)
    await db.rollback()
    assert await _decision(db, column_id) == before


async def test_oblique_foundation_beam_is_read_from_its_outline(async_db_session, test_organization, test_user):
    """60 度に回した基礎梁（輪郭は柱の東の面に取り付く）: 置かれ方は輪郭で見るので柱は基礎梁上面 -0.4 まで延びる。
    位置と幅・奥行きの箱（軸に平行）で見ると、箱は柱から 0.55m 離れて「何も接しない」になる"""
    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, BEAM_TOP)
    column = _column(floor)
    cx, cy = 0.5 + 1.5 * 0.5, 1.5 * (3 ** 0.5) / 2     # 端の中点 (0.5, 0) のまわりに 60 度回した中心
    beam = _box(floor, "FGB", "FG-D", cx - 1.5, cx + 1.5, cy - 0.25, cy + 0.25, -1.9, -0.4, "exclude")
    db.add_all([column, beam])
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await db.execute(text("UPDATE members SET geometry = ST_Rotate(geometry, pi() / 3, ST_Centroid(geometry)) WHERE id = :id"),
                     {"id": beam.id})
    await db.commit()
    await Spatial.generate_solids(db, project.id)
    decision = await _decision(db, column.id)
    assert (decision["state"], decision["bottom"]) == ("extend", -0.4)


@pytest.mark.parametrize("shape", ["column_through_beams", "beam_tee", "slab_on_beams"])
async def test_measuring_both_agrees_for_generated_shapes(async_db_session, test_organization, test_user, monkeypatch,
                                                          caplog, shape):
    """製品の計算の道（立体を作る → 差をとる）で作った合成の形は、箱の差の結果の覚えた体積と ST_Volume が部材ごとに
    0.001m³ 以内でそろう（両方で測る照合・CALC_VERIFY_VOLUME_BOTH=1・2026-11-14 壁打ち）。柱が基礎梁を貫く形（最下階の
    柱と基礎柱）・梁の T の取り合い・梁の上の床板"""
    import logging

    db = async_db_session
    project, floor = await _project(db, test_organization, test_user, STANDARD)
    if shape == "column_through_beams":
        members = [_column(floor)] + _cross(floor)
    elif shape == "beam_tee":
        members = [_box(floor, "GIR", "G1", 0.0, 6.0, -0.2, 0.2, 3.3, 4.0),
                   _box(floor, "GIR", "G2", 2.8, 3.2, 0.2, 4.0, 3.4, 4.0)]
    else:
        members = [_box(floor, "GIR", "G1", 0.0, 6.0, -0.2, 0.2, 3.3, 4.0),
                   _box(floor, "GIR", "G2", 0.0, 6.0, 3.8, 4.2, 3.3, 4.0),
                   _box(floor, "SLB", "S1", 0.0, 6.0, -0.2, 4.2, 3.85, 4.0)]
    await _geometry(db, project, members)
    monkeypatch.setenv("CALC_VERIFY_VOLUME_BOTH", "1")
    caplog.set_level(logging.INFO, logger="src.services.spatial_calculation_service_v2")
    result = await Spatial.verify_calculation(db, project.id)
    assert result.is_valid and result.messages == [], result.messages
    line = next(r.getMessage() for r in caplog.records if "体積の照合（両方で測る）" in r.getMessage())
    checked = int(line.split("箱の差の結果で測った ")[1].split(" 個")[0])
    assert checked >= 1 and "差が 0.001m³ を超えた部材 0 個" in line

