"""傾斜上面が「保存 → 積算 → 数量」まで届くことの識別テスト

なぜ別ファイルか:
    test_slope_formwork.py は判定と面積の関数を直接呼ぶため、
    **その関数を積算が呼んでいなくても全緑になる**。
    実際に数量へ効くかは、DB に保存した properties が
    formwork_area（A系統）へ届くところまで通さないと分からない
    （test_stair_properties_read_path.py と同じ型の識別テスト）。

このファイルが赤になる条件:
    estimation_service の合流点から傾斜上面の加算を外すと、
    test_haunch_reaches_the_quantity_through_the_db が
    「ハンチ分が数量に入っていない」で失敗する。

⚠ A系統とB系統の両方に足すこと:
    GIR/BEM/SLB は HYBRID_B_TYPES なので、採用値（契約数量）は
    幾何B（formwork_area_sfcgal）が優先される。A だけに足すと
    社内Excelの積算A欄だけが動いて採用値が変わらない、という食い違いになる。
    B 側（spatial_calculation_service_v2）にも同じ関数を通している。
"""
import pytest
from uuid import uuid4

from src.db.models import Project, Floor, Member
from src.services.estimation_service import EstimationService
from src.utils.jis_round import jis_round


# 梁: スパン6.0 × 梁幅0.4 × せい0.7
BEAM_W, BEAM_H, BEAM_D = 6.0, 0.7, 0.4
# A式の梁 = 底面(0.4×6.0) + 側面(0.7×6.0×2) + 空いた両端(0.4×0.7×2) = 2.4 + 8.4 + 0.56 = 11.36
BEAM_BASE = 11.36
# ハンチ 300/600（勾配 0.5 > 3/10）→ 斜面√(0.3²+0.6²)=0.67082 × 6.0 × 2面 = 8.04984
HAUNCH_ADD = 8.05


async def _make_beam_project(db_session, properties, settings=None):
    """梁1本だけの案件を作る（properties は DB へ実際に保存する）"""
    project_id, floor_id, member_id = uuid4(), uuid4(), uuid4()
    db_session.add(Project(id=project_id, name="傾斜上面 読込テスト",
                           settings=settings or {}))
    db_session.add(Floor(id=floor_id, project_id=project_id, name="1F", elevation=0.0))
    db_session.add(Member(
        id=member_id, floor_id=floor_id, type="GIR", name="G1",
        pos_x=0.0, pos_y=0.0, pos_z=0.0,
        width=BEAM_W, height=BEAM_H, depth=BEAM_D,
        properties=properties,
    ))
    await db_session.commit()
    return project_id, member_id


async def _estimate(db_session, properties, settings=None) -> dict:
    project_id, member_id = await _make_beam_project(db_session, properties, settings)
    result = await EstimationService.calculate_project(db_session, project_id)
    rows = [r for r in result["results"] if r["member_id"] == str(member_id)]
    assert len(rows) == 1, f"梁 {member_id} の結果が {len(rows)} 件"
    return rows[0]


@pytest.mark.asyncio
async def test_haunch_reaches_the_quantity_through_the_db(async_db_session):
    """★主目的: DB に保存したハンチが積算の数量まで届く

    合流点から加算を外すと 19.41 期待に対し 11.36 になって赤くなる。
    """
    row = await _estimate(async_db_session, {"slope_rise": 300, "slope_run": 600})
    assert row["gross_area"] == jis_round(BEAM_BASE + HAUNCH_ADD, 2), (
        "ハンチ分が数量に入っていない"
        "（estimation_service の合流点で slope_top_area を足しているか確認）")
    assert any("ハンチ上面型枠" in r for r in row["reasons"])


@pytest.mark.asyncio
async def test_gentle_slope_does_not_change_the_quantity(async_db_session):
    """基準以下の勾配では数量が1㎡も動かない（正しい 0）"""
    row = await _estimate(async_db_session, {"slope_rise": 100, "slope_run": 600})
    assert row["gross_area"] == jis_round(BEAM_BASE, 2)
    assert any("計測しません" in r for r in row["reasons"])


@pytest.mark.asyncio
async def test_no_input_keeps_the_old_number_but_says_so(async_db_session):
    """勾配未入力の既存案件は数量が変わらない（後方互換）

    ただし「入れていないので計上していない」と根拠に残す。
    これが無いと、利用者は自分の案件にハンチが計上されているのか
    分からないまま提出することになる。
    """
    row = await _estimate(async_db_session, None)
    assert row["gross_area"] == jis_round(BEAM_BASE, 2)
    assert any("入力" in r and "計上していません" in r for r in row["reasons"])


@pytest.mark.asyncio
async def test_project_can_override_the_threshold(async_db_session):
    """閾値 n は案件設定で上書きできる

    勾配 0.2（2/10）は既定 n=3 では計測しないが、n=1 にすれば計測する。
    """
    props = {"slope_rise": 200, "slope_run": 1000}
    default_n = await _estimate(async_db_session, props)
    assert default_n["gross_area"] == jis_round(BEAM_BASE, 2)

    overridden = await _estimate(async_db_session, props, settings={"slope_top_n": 1})
    assert overridden["gross_area"] > jis_round(BEAM_BASE, 2), (
        "案件設定 slope_top_n が効いていない")


# ============================================================
# 幾何B（採用値）への反映
# ============================================================
#
# GIR/BEM/SLB は HYBRID_B_TYPES なので、採用値（契約数量）は
# formwork_area_sfcgal が優先される。A だけに足すと社内Excelの積算A欄しか
# 動かず、元請へ出す数量は変わらない＝一番まずい食い違いになる。


async def _make_and_run_spatial(db_session, properties):
    """梁1本の案件を作り、幾何B（SFCGAL経路）まで実際に走らせる"""
    from src.db.queries import spatial_queries as sq
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    project_id, member_id = await _make_beam_project(db_session, properties)
    # 2D形状（伏図の矩形）を寸法から作る。generate_solids は m.geometry が
    # 無い部材を対象にしないため、これが無いと立体が1つも生成されない
    await db_session.execute(sq.UPDATE_MEMBER_GEOMETRY_FROM_PARAMS,
                             {"mid": str(member_id)})
    await db_session.commit()
    await SpatialCalculationServiceV2.generate_solids(db_session, project_id)
    area_map, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
        db_session, project_id)
    return member_id, area_map, breakdown


@pytest.mark.asyncio
async def test_haunch_reaches_the_adopted_value_through_geometry_b(async_db_session):
    """★ハンチが幾何B（採用値の系統）にも足される

    A だけに足すと、社内Excelの積算A欄は増えるのに
    元請へ出す採用値は増えない。片系統だけの反映は
    「どちらが正なのか誰にも分からない」状態を作る。
    """
    member_id, with_haunch, breakdown = await _make_and_run_spatial(
        async_db_session, {"slope_rise": 300, "slope_run": 600})
    _, without, _ = await _make_and_run_spatial(async_db_session, None)

    b_with = with_haunch.get(member_id)
    b_without = list(without.values())[0] if without else None
    assert b_with is not None, "幾何Bの面積が出ていない"
    assert b_without is not None
    assert b_with > b_without, (
        "ハンチが幾何B（採用値の系統）に足されていない"
        "（spatial_calculation_service_v2 の slope_area_map を確認）")
    assert b_with == pytest.approx(b_without + HAUNCH_ADD, abs=0.02)


@pytest.mark.asyncio
async def test_geometry_b_breakdown_shows_the_addition(async_db_session):
    """加算した量を根拠（breakdown）に残す

    0 でも欄を出す＝「足されていない」ことが検算で見える。
    欄が無いと、面合計と採用値が合わない理由を人が追えない。
    """
    member_id, _, breakdown = await _make_and_run_spatial(
        async_db_session, {"slope_rise": 300, "slope_run": 600})
    detail = breakdown.get(str(member_id))
    assert detail is not None
    assert "slope_top_addition" in detail, "傾斜上面の加算量が根拠に無い"
    assert detail["slope_top_addition"] == pytest.approx(HAUNCH_ADD, abs=0.02)
