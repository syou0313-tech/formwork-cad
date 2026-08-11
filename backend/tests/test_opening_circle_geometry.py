"""円形開口の3D減算が円柱になる回帰テスト（2026-08-11 バグハント）

固定する仕様:
- 円形開口（S9）は面積計算では π/4·d² を使う（COALESCE(area, w*h) が SSoT）のに、
  **3D減算だけ矩形のまま**だった。円を外接正方形でくり抜くと控除が約27%過大になり、
  壁の採用値（幾何B）がその分小さく出る＝請求できるはずの型枠が消える。
- 矩形開口の形状は**一切変えない**（既存案件の数量を動かさないための不変条件）。

検証は生成された WKT を PostGIS に読ませ、体積で確かめる
（文字列比較だと分割数や頂点順の変更で無意味に赤くなる）。
"""
import math
from uuid import uuid4

from sqlalchemy import text

from src.db.models import Floor, Member, Opening, Organization, Project, User
from src.services.opening_service import OpeningProcessingService

# 壁: 長さ6m（X方向）・厚0.25m・下端Z=0・高さ3.0m
WALL_WKT = "POLYGON((0 0, 6 0, 6 0.25, 0 0.25, 0 0))"
WALL_BASE_Z = 0.0
WALL_HEIGHT = 3.0
THICKNESS = 0.25


async def _volume(db, wkt_str: str) -> float:
    """生成された立体の体積（貫通方向の厚みは wall_thickness+1.0 で固定）"""
    return float((await db.execute(
        text("SELECT ST_Volume(ST_MakeSolid(ST_GeomFromText(:w, 0)))"),
        {"w": wkt_str})).scalar())


async def _new_opening(db, org, user, width=1.0, height=1.0,
                       shape=None, diameter=None):
    """実在する開口行を1つ作って返す。

    update_opening_wkt は生成した WKT を **その行へ UPDATE する**ため、
    id を None で呼ぶと asyncpg が uuid 型で落ち、セッションが壊れて
    後続テストまで巻き込む（2026-08-11 に実際に起こした）。
    """
    project = Project(id=uuid4(), name="円形開口テスト",
                      organization_id=org.id, created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
                  width=6.0, depth=0.25, height=3.0,
                  pos_x=3.0, pos_y=0.125, pos_z=1.5)
    opening = Opening(id=uuid4(), member_id=wall.id, type="OPENING", name="OP1",
                      width=width, height=height, offset_x=1.0, offset_z=0.5,
                      shape=shape, diameter=diameter)
    db.add_all([project, floor, wall, opening])
    await db.commit()
    return opening


class TestCircularOpeningIsCylinder:
    async def test_circle_volume_matches_pi_r2(
            self, async_db_session, test_organization: Organization, test_user: User):
        """φ0.6 の円形開口は円柱になる（断面積 π/4·d² と一致）"""
        op = await _new_opening(async_db_session, test_organization, test_user,
                                width=0.6, height=0.6, shape="circle", diameter=0.6)
        wkt_str = await OpeningProcessingService.update_opening_wkt(
            async_db_session, op.id, WALL_WKT, WALL_BASE_Z, WALL_HEIGHT, THICKNESS,
            op_width=0.6, op_height=0.6, op_offset_x=2.0, op_offset_z=1.0,
            op_shape="circle", op_diameter=0.6,
        )
        assert wkt_str, "WKT が生成されていない"
        vol = await _volume(async_db_session, wkt_str)
        depth = THICKNESS + 1.0                      # 実装の貫通マージン
        expected = math.pi * (0.6 / 2) ** 2 * depth  # 円柱 = 断面積 × 厚み
        # 48分割の内接多角形は真円よりわずかに小さい（-0.14%）。許容 0.5%
        assert abs(vol - expected) / expected < 0.005, \
            f"円柱になっていない: 体積={vol:.6f} 期待={expected:.6f}"

    async def test_circle_is_smaller_than_square(
            self, async_db_session, test_organization: Organization, test_user: User):
        """円は外接正方形より約21.5%小さい＝旧実装の過大控除が解消している"""
        op = await _new_opening(async_db_session, test_organization, test_user,
                                width=0.6, height=0.6, shape="circle", diameter=0.6)
        circle = await OpeningProcessingService.update_opening_wkt(
            async_db_session, op.id, WALL_WKT, WALL_BASE_Z, WALL_HEIGHT, THICKNESS,
            op_width=0.6, op_height=0.6, op_offset_x=2.0, op_offset_z=1.0,
            op_shape="circle", op_diameter=0.6)
        square = await OpeningProcessingService.update_opening_wkt(
            async_db_session, op.id, WALL_WKT, WALL_BASE_Z, WALL_HEIGHT, THICKNESS,
            op_width=0.6, op_height=0.6, op_offset_x=2.0, op_offset_z=1.0)
        v_c = await _volume(async_db_session, circle)
        v_s = await _volume(async_db_session, square)
        ratio = v_c / v_s
        assert 0.77 < ratio < 0.79, f"円/正方形の比が π/4 でない: {ratio:.4f}"


class TestRectangularOpeningUnchanged:
    async def test_rectangle_volume_is_exact_box(
            self, async_db_session, test_organization: Organization, test_user: User):
        """矩形開口は従来どおり直方体（既存案件の数量を動かさない）"""
        op = await _new_opening(async_db_session, test_organization, test_user,
                                width=1.6, height=2.0)
        wkt_str = await OpeningProcessingService.update_opening_wkt(
            async_db_session, op.id, WALL_WKT, WALL_BASE_Z, WALL_HEIGHT, THICKNESS,
            op_width=1.6, op_height=2.0, op_offset_x=1.0, op_offset_z=0.5)
        vol = await _volume(async_db_session, wkt_str)
        expected = 1.6 * 2.0 * (THICKNESS + 1.0)
        assert abs(vol - expected) < 1e-6, \
            f"矩形の形状が変わった: 体積={vol} 期待={expected}"

    async def test_shape_none_is_rectangle(
            self, async_db_session, test_organization: Organization, test_user: User):
        """shape 未設定（既存行は全て NULL）は矩形のまま＝後方互換"""
        op = await _new_opening(async_db_session, test_organization, test_user)
        a = await OpeningProcessingService.update_opening_wkt(
            async_db_session, op.id, WALL_WKT, WALL_BASE_Z, WALL_HEIGHT, THICKNESS,
            op_width=1.0, op_height=1.0, op_offset_x=0.5, op_offset_z=0.5,
            op_shape=None, op_diameter=None)
        b = await OpeningProcessingService.update_opening_wkt(
            async_db_session, op.id, WALL_WKT, WALL_BASE_Z, WALL_HEIGHT, THICKNESS,
            op_width=1.0, op_height=1.0, op_offset_x=0.5, op_offset_z=0.5)
        assert a == b, "shape=None の扱いが既定と食い違う"

    async def test_circle_without_diameter_falls_back_to_rectangle(
            self, async_db_session, test_organization: Organization, test_user: User):
        """shape='circle' でも直径が無ければ矩形へ倒す（推測で円を作らない）"""
        op = await _new_opening(async_db_session, test_organization, test_user,
                                width=0.8, height=0.9, shape="circle")
        wkt_str = await OpeningProcessingService.update_opening_wkt(
            async_db_session, op.id, WALL_WKT, WALL_BASE_Z, WALL_HEIGHT, THICKNESS,
            op_width=0.8, op_height=0.9, op_offset_x=1.0, op_offset_z=0.4,
            op_shape="circle", op_diameter=None)
        vol = await _volume(async_db_session, wkt_str)
        expected = 0.8 * 0.9 * (THICKNESS + 1.0)
        assert abs(vol - expected) < 1e-6
