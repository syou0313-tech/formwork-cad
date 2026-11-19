"""1 枚の壁＋開口の形（残作業 04 の前提・2026-11-18）。

壁の質問の答え（腰壁の高さ・垂壁の高さ・全高）を、区間ごとに「1 枚の壁（柱の面から柱の面・床から梁の下の内法
ちょうど）＋開口」で作る決め（`docs/plans/2026-11-18-wall03-decisions.md` §1）の前に、製品の今の計算がその形を
正しく数えるかを確かめる。数量の式・丸め・控除は変えない。

独立期待値は製品のコードを使わない手計算（長さ L・高さ H・厚さ t・開口 w×h）:
  型枠 = 2 ×（L×H − 0.5㎡ を超える開口の見付）、体積 = t ×（L×H − 0.5㎡ を超える開口の見付）、見込は 0。
壁の両端は柱の面にちょうど接する（重なり 0）ので、両端の小口は数えない。

照合する値（どの形も同じ期待値と一致すること）:
- 採用値: 全計算（EstimationService.calculate_project）の型枠と体積（積算式 A の系統と、形の計算 B を採用した体積）
- 形の計算 B: 立体の差（compute_formwork_breakdown）の型枠と ST_Volume(net_geometry)
- 分けて作った時（腰壁と垂壁を別の部材にした時）の合計
"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Opening, Project
from src.services.calculation_constants import CalculationMode
from src.services.estimation_service import EstimationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

L, H, T = 4.0, 3.0, 0.2      # 柱の面から柱の面・床から梁の下・壁の厚さ
COL = 0.6                     # 柱の幅（壁の両端にちょうど接する）

# 形の名前 → (開口の一覧 [(offset_x, offset_z, w, h)], 手計算の型枠, 手計算の体積, 分けて作った時の壁 [(x0, x1, z0, z1)])
SHAPES = {
    # 区間の幅いっぱい・上下とも届かない（腰壁 0.9＋窓＋垂壁 0.6）。残る壁は離れた 2 つの立体
    "full_width_window": ([(0.0, 0.9, L, 1.5)], 2 * L * (0.9 + 0.6), L * T * (0.9 + 0.6),
                          [(0.0, L, 0.0, 0.9), (0.0, L, 2.4, H)]),
    # 区間の幅いっぱい・上端（梁の下）に届く（腰壁 0.9 だけ）
    "reaches_top": ([(0.0, 0.9, L, 2.1)], 2 * L * 0.9, L * T * 0.9, [(0.0, L, 0.0, 0.9)]),
    # 区間の幅いっぱい・下端（床）に届く（垂壁 0.6 だけ）
    "reaches_bottom": ([(0.0, 0.0, L, 2.4)], 2 * L * 0.6, L * T * 0.6, [(0.0, L, 2.4, H)]),
    # 上下とも届かない窓（幅は区間の一部）
    "middle_window": ([(1.0, 0.9, 1.5, 1.2)], 2 * (L * H - 1.5 * 1.2), T * (L * H - 1.5 * 1.2), None),
    # 2 つの開口が接する（左 1.5m は腰壁 0.9 の上の窓が梁の下まで、右 2.5m は床から梁の下までの入口）
    "touching_openings": ([(0.0, 0.9, 1.5, 2.1), (1.5, 0.0, 2.5, H)], 2 * 1.5 * 0.9, 1.5 * T * 0.9,
                          [(0.0, 1.5, 0.0, 0.9)]),
    # 開口が壁の端（柱の面）に届く（床からの戸 1.0×2.0）
    "reaches_column_face": ([(0.0, 0.0, 1.0, 2.0)], 2 * (L * H - 1.0 * 2.0), T * (L * H - 1.0 * 2.0), None),
}
# 分けて作った時に「空いている端」（壁が途中で止まり、先に開口も壁も無い所）の小口を製品が足す分（別の列）。
# 1 枚の壁＋開口では、その端は開口の脇（見込）なので 0。人の答えの数え方も数えない
SPLIT_OPEN_ENDS = {"touching_openings": T * 0.9}


async def _project(db, organization, user, name, col=COL):
    project = Project(id=uuid4(), name=name, organization_id=organization.id, created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    db.add_all([project, floor])
    await db.flush()
    columns = [Member(id=uuid4(), floor_id=floor.id, name=f"C{i}", type="COL", width=col, depth=col, height=H,
                      pos_x=x, pos_y=0, pos_z=H / 2, is_confirmed=True)
               for i, x in enumerate((-col / 2, L + col / 2))]
    db.add_all(columns)
    return project, floor, columns


def _wall(floor, name, x0, x1, z0, z1, thickness=T):
    return Member(id=uuid4(), floor_id=floor.id, name=name, type="WAL", width=round(x1 - x0, 4), depth=thickness,
                  height=round(z1 - z0, 4), pos_x=round((x0 + x1) / 2, 4), pos_y=0, pos_z=round((z0 + z1) / 2, 4),
                  is_confirmed=True)


async def _quantities(db, project_id, ids):
    await Spatial.generate_polygons_from_params(db, project_id)
    await Spatial.run_optimized_pipeline(db, project_id, force_recalc=True)
    areas, _ = await Spatial.compute_formwork_breakdown(db, project_id, CalculationMode.STANDARD)
    result = await EstimationService.calculate_project(db, project_id)
    rows = {r["member_id"]: r for r in result["results"]}
    out = {}
    for member_id in ids:
        volume = (await db.execute(text("SELECT ST_Volume(net_geometry) FROM members WHERE id=:id"),
                                   {"id": member_id})).scalar_one()
        row = rows[str(member_id)]
        out[member_id] = {"adopted_area": row["net_area"], "adopted_volume": row["concrete_volume"],
                          "error": row["has_error"], "reasons": row["reasons"],
                          "b_area": areas.get(member_id), "b_volume": volume}
    return out


@pytest.mark.parametrize("shape", list(SHAPES))
async def test_one_wall_with_openings_matches_hand_calculation_a_b_and_split(
    shape, async_db_session, test_organization, test_user,
):
    openings, form, volume, split = SHAPES[shape]
    db = async_db_session
    project, floor, _columns = await _project(db, test_organization, test_user, f"壁＋開口 {shape}")
    wall = _wall(floor, "W", 0.0, L, 0.0, H)
    db.add(wall)
    await db.flush()
    for i, (ox, oz, w, h) in enumerate(openings):
        db.add(Opening(id=uuid4(), member_id=wall.id, type="AW", name=f"O{i}", shape="rect",
                       width=w, height=h, offset_x=ox, offset_z=oz, area=round(w * h, 6)))
    await db.commit()
    got = (await _quantities(db, project.id, [wall.id]))[wall.id]
    assert got["error"] is False, got["reasons"]
    assert got["adopted_area"] == pytest.approx(round(form, 2)), got["reasons"]
    assert got["b_area"] == pytest.approx(form, abs=1e-6), got
    assert got["adopted_volume"] == pytest.approx(round(volume, 3)), got["reasons"]
    assert got["b_volume"] == pytest.approx(volume, abs=1e-6), got

    if split is None:
        return
    # 分けて作った時（腰壁と垂壁を別の部材）。別の案件で作る（同じ柱）
    project2, floor2, _columns2 = await _project(db, test_organization, test_user, f"分けた壁 {shape}")
    pieces = [_wall(floor2, f"W{i}", *piece) for i, piece in enumerate(split)]
    db.add_all(pieces)
    await db.commit()
    split_got = await _quantities(db, project2.id, [piece.id for piece in pieces])
    assert all(not row["error"] for row in split_got.values()), split_got
    open_ends = SPLIT_OPEN_ENDS.get(shape, 0.0)
    assert sum(row["adopted_area"] for row in split_got.values()) == pytest.approx(round(form + open_ends, 2))
    assert sum(row["adopted_volume"] for row in split_got.values()) == pytest.approx(round(volume, 3))


# 重なりと開口が併存する時の体積（2026-11-19 第 15 回・岐阜の 3 階 XA4 YA5-YA4 が 0.00 だった理由）。
# 手計算（製品のコードを使わない）: 体積 = 厚さ ×（重なりを引いた残りの立面のうち、開口の外の面積）。
# 名前 → (壁の x0, 開口 [(offset_x, offset_z, w, h)], 手計算の体積, 重なりも開口も二重に引いた時の体積)
OVERLAP_SHAPES = {
    # 柱に 1mm 重なる・開口は重なりから離れている（交わり 0）。T×(L×H − 1.5×1.2) = 2.04
    "one_millimetre_apart": (-0.001, [(1.001, 0.9, 1.5, 1.2)], T * (L * H - 1.5 * 1.2), None),
    # 柱に 0.1m 重なる・腰壁 0.9 の上の開口が壁の端から端まで（重なりの上 2.1m と交わる）。
    # 残るのは柱の面から先の腰壁だけ: T×L×0.9 = 0.72。二重に引くと 0.2×(4.1×3−0.1×3) − 0.2×4.1×2.1 = 0.678
    "overlap_inside_opening": (-0.1, [(0.0, 0.9, L + 0.1, 2.1)], T * L * 0.9,
                               T * ((L + 0.1) * H - 0.1 * H) - T * (L + 0.1) * 2.1),
}


@pytest.mark.parametrize("shape", list(OVERLAP_SHAPES))
async def test_member_overlap_with_a_large_opening_measures_the_exact_volume(
    shape, async_db_session, test_organization, test_user,
):
    """壁が柱に重なり、0.5㎡ を超える開口がある時、重なりと開口の交わりを 1 回だけ引いた体積になる。
    それまでは「部材重複と開口の体積控除が併存」で計算の誤りにして止めていた（岐阜の壁 1 枚が 0.00）。
    型枠（柱の面が開口の中に見える所）は判断待ち（decisions.md 2026-11-19 12:xx）なので、ここでは見ない"""
    x0, openings, volume, doubled = OVERLAP_SHAPES[shape]
    db = async_db_session
    project, floor, _columns = await _project(db, test_organization, test_user, f"重なり {shape}")
    wall = _wall(floor, "W", x0, L, 0.0, H)
    db.add(wall)
    await db.flush()
    for i, (ox, oz, w, h) in enumerate(openings):
        db.add(Opening(id=uuid4(), member_id=wall.id, type="AW", name=f"O{i}", shape="rect",
                       width=w, height=h, offset_x=ox, offset_z=oz, area=round(w * h, 6)))
    await db.commit()
    got = (await _quantities(db, project.id, [wall.id]))[wall.id]
    assert got["error"] is False, got["reasons"]
    assert got["adopted_volume"] == pytest.approx(round(volume, 3)), got["reasons"]
    assert got["b_volume"] == pytest.approx(volume, abs=1e-6), got
    if doubled is not None:
        assert round(doubled, 3) != round(volume, 3)


async def test_overlap_with_an_opening_that_is_not_a_box_is_still_a_calculation_error(
    async_db_session, test_organization, test_user,
):
    """守りの確かめ: 重なりと開口の交わりを箱の差で測れない時（円形の開口）は、今までどおり計算の誤りで止める。
    推測で引き算しない（二重控除を避ける）"""
    db = async_db_session
    project, floor, _columns = await _project(db, test_organization, test_user, "重なり 円形")
    wall = _wall(floor, "W", -0.001, L, 0.0, H)
    db.add(wall)
    await db.flush()
    db.add(Opening(id=uuid4(), member_id=wall.id, type="AW", name="O", shape="circle", diameter=1.0,
                   width=1.0, height=1.0, offset_x=1.5, offset_z=1.0))
    await db.commit()
    got = (await _quantities(db, project.id, [wall.id]))[wall.id]
    assert got["error"] is True
    assert any("併存" in reason for reason in got["reasons"]), got["reasons"]


async def test_column_face_connection_includes_the_opening_jamb_in_one_wall(
    async_db_session, test_organization, test_user,
):
    """柱の面への接続の 1.0㎡ の境界（今の扱いを固定し、作り方の差を記録する試験。直すかは第 2 版）。

    厚い壁（0.8m）の区間の幅いっぱいの窓（腰壁 0.9m・垂壁 0.6m）。柱は 1.0m 角で、壁の端の面は柱の面の中に収まる。
    - 1 枚の壁＋開口: 柱の面のうち壁の端の面の全高 0.8×3.0=2.4㎡（1.0㎡ 超）が接続として引かれる（積算式 A・形の計算 B
      とも 12.0−2.4=9.6㎡）。窓が柱の面まで届く所の柱の面は窓の脇（見込）にあたり、基準の「開口部の見込は数えない」
      と食い違わないので、今の扱いのままにする（2026-11-18 の判断。条文で決まらない部分）。
    - 分けて作る（腰壁と垂壁を別の部材）: 0.72㎡・0.48㎡ の 2 か所で、どちらも 1.0㎡ 以下なので引かない（12.0㎡）。
      窓の脇の柱の面 0.8×1.5=1.2㎡ も数える。
    柱 1 本あたり 2.4㎡ の差。岐阜の壁の厚さ×高さは 1.0㎡ に届かないので差は出ない（第 2 版の一覧に 1 行）"""
    db = async_db_session
    thick, wide = 0.8, 1.0   # 柱は壁より広い（壁の端の面が柱の面の中に収まる）
    project, floor, columns = await _project(db, test_organization, test_user, "接続の境界 1 枚", col=wide)
    wall = _wall(floor, "W", 0.0, L, 0.0, H, thickness=thick)
    db.add(wall)
    await db.flush()
    db.add(Opening(id=uuid4(), member_id=wall.id, type="AW", name="O", shape="rect",
                   width=L, height=1.5, offset_x=0.0, offset_z=0.9, area=L * 1.5))
    await db.commit()
    one = await _quantities(db, project.id, [c.id for c in columns])

    project2, floor2, columns2 = await _project(db, test_organization, test_user, "接続の境界 分けた", col=wide)
    db.add_all([_wall(floor2, "W0", 0.0, L, 0.0, 0.9, thickness=thick), _wall(floor2, "W1", 0.0, L, 2.4, H, thickness=thick)])
    await db.commit()
    split = await _quantities(db, project2.id, [c.id for c in columns2])

    column_full = 4 * wide * H   # 柱の 4 面（接続を引く前）
    for row in list(one.values()) + list(split.values()):
        assert row["error"] is False, row["reasons"]
    got = {"one": sorted(r["adopted_area"] for r in one.values()), "split": sorted(r["adopted_area"] for r in split.values()),
           "one_b": sorted(r["b_area"] for r in one.values()), "split_b": sorted(r["b_area"] for r in split.values())}
    # 2026-11-19（枝 feat/wall-opening-voids・判断待ち）: 開口の空きは接続でない読みにすると、柱の面への接続は
    # 腰壁と垂壁の端 0.8×(0.9＋0.6)＝1.2㎡（1.0㎡ 超）だけになり、窓の脇の柱の面 0.8×1.5＝1.2㎡ は数える
    remaining_end = thick * (0.9 + (H - 2.4))
    assert got["one"] == pytest.approx([round(column_full - remaining_end, 2)] * 2), got
    assert got["one_b"] == pytest.approx([column_full - remaining_end] * 2, abs=1e-6), got
    assert got["split"] == pytest.approx([round(column_full, 2)] * 2), got
    assert got["split_b"] == pytest.approx([column_full] * 2, abs=1e-6), got
