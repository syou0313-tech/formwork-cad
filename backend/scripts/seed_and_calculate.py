"""
Phase 1: 最小構成 seed + 積算基準計算

1スパン×1スパン×1階の最小RC構造:
- 柱4本 (C1): 600×600, h=2.85m
- 梁2本X方向 (G1-X): 350×600, L=7.0m
- 梁2本Y方向 (G1-Y): 350×600, L=4.0m
- 壁1面 (W1): t=200, 6.4m×2.25m
- スラブ1枚 (S1): 7.0×4.0, t=150mm

手計算検証値:
  柱C1: 6.84 m² × 4本 = 27.36 m²
  梁G1-X: 8.75 m² × 2本 = 17.50 m²
  梁G1-Y: (0.35+0.6×2)×4.0 - 0.15×4.0×2 = 6.20-1.20 = 5.00 m² × 2本 = 10.00 m²
  壁W1: 28.80 m²
  スラブS1: 28.00 m²
"""
import asyncio
import sys
import os
from uuid import uuid4, UUID

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import select, text
from src.db.session import get_db_session
from src.db.models import Project, Floor, Member, Grid, User

PROJECT_NAME = "Antigravity Showcase (High Density)"
FIXED_PROJECT_ID = UUID("00000000-0000-4000-a000-000000000001")

# ================================================================
# 建物スペック（最小構成: 1スパン×1スパン×1階）
# ================================================================

# 通り芯
X1, X2 = 0.0, 7.0   # X方向スパン 7m
Y1, Y2 = 0.0, 4.0    # Y方向スパン 4m

# レベル
FL = 0.0              # 1F床レベル
H_STORY = 3.0         # 階高 3.0m
SLB_T = 0.150         # スラブ厚 150mm
SLB_BOT = FL + H_STORY - SLB_T  # スラブ底面 = 2.85m

# 部材寸法
COL_W = 0.600         # 柱幅
COL_D = 0.600         # 柱奥行
COL_H = SLB_BOT - FL  # 柱高さ = 2.85m（FL〜スラブ底）

GIR_W_SECTION = 0.350 # 梁幅（断面の幅）
GIR_H_SECTION = 0.600 # 梁せい（断面の高さ）
GIR_BOT = SLB_BOT - GIR_H_SECTION  # 梁底面 = 2.25m
GIR_TOP = SLB_BOT     # 梁天端 = スラブ底 = 2.85m

WAL_T = 0.200         # 壁厚
WAL_H = GIR_BOT - FL  # 壁高さ = 梁底まで = 2.25m
WAL_L = X2 - X1 - COL_W  # 壁長さ = 柱面間 = 6.4m


def member(floor_id, mtype, name, cx, cy, bot_z, w, h, d):
    """
    部材作成
    cx, cy: 部材の中心XY座標
    bot_z: 部材の底面Z座標
    w: X方向寸法
    h: 高さ（Z方向）
    d: Y方向寸法
    pos_z: 重心Z = bot_z + h/2
    """
    return Member(
        id=uuid4(), floor_id=floor_id, type=mtype, name=name,
        pos_x=cx, pos_y=cy, pos_z=bot_z + h / 2,
        width=w, height=h, depth=d,
    )


async def main():
    print("=" * 60)
    print("Phase 1: 最小構成 seed + 積算基準計算")
    print("=" * 60)
    print()
    print(f"通り芯: X1={X1}, X2={X2} (span={X2-X1}m)")
    print(f"        Y1={Y1}, Y2={Y2} (span={Y2-Y1}m)")
    print(f"階高: {H_STORY}m, スラブ厚: {SLB_T}m")
    print(f"柱: {COL_W}×{COL_D}, h={COL_H}m (FL={FL}〜SLB底={SLB_BOT})")
    print(f"梁: {GIR_W_SECTION}×{GIR_H_SECTION}, bot={GIR_BOT}, top={GIR_TOP}")
    print(f"壁: t={WAL_T}, L={WAL_L}m, h={WAL_H}m (FL〜梁底)")
    print(f"スラブ: {X2-X1}×{Y2-Y1}, t={SLB_T}m")
    print()

    async with get_db_session() as db:
        # Cleanup
        result = await db.execute(select(Project).where(Project.id == FIXED_PROJECT_ID))
        existing = result.scalar_one_or_none()
        if existing:
            await db.delete(existing)
            await db.commit()

        # User
        result = await db.execute(select(User).where(User.email == "admin@example.com"))
        user = result.scalar_one_or_none()
        if not user:
            print("ERROR: admin@example.com not found")
            return

        # Project
        project = Project(
            id=FIXED_PROJECT_ID, name=PROJECT_NAME,
            description="Phase 1: 最小構成（1スパン×1スパン×1階）",
            organization_id=user.organization_id,
            created_by=user.id,
        )
        db.add(project)
        await db.commit()

        # Floor
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=FL)
        db.add(floor)

        # ================================================================
        # 部材配置（貫通しない正しい配置）
        # ================================================================

        members = []

        # 柱4本（通り芯交点、FL〜スラブ底）
        for gx in [X1, X2]:
            for gy in [Y1, Y2]:
                members.append(member(
                    floor.id, 'COL', 'C1',
                    cx=gx, cy=gy, bot_z=FL,
                    w=COL_W, h=COL_H, d=COL_D
                ))

        # 梁 X方向 2本（Y1通り、Y2通り）
        # 梁の長さ = 柱芯間 = 7.0m
        # 梁の位置: Y通りに沿って、梁底〜梁天端
        for gy in [Y1, Y2]:
            members.append(member(
                floor.id, 'GIR', 'G1-X',
                cx=(X1 + X2) / 2, cy=gy, bot_z=GIR_BOT,
                w=X2 - X1,  # 柱芯間スパン = 7.0m
                h=GIR_H_SECTION,  # 梁せい = 0.6m
                d=GIR_W_SECTION   # 梁幅 = 0.35m
            ))

        # 梁 Y方向 2本（X1通り、X2通り）
        for gx in [X1, X2]:
            members.append(member(
                floor.id, 'GIR', 'G1-Y',
                cx=gx, cy=(Y1 + Y2) / 2, bot_z=GIR_BOT,
                w=GIR_W_SECTION,  # 梁幅 = 0.35m
                h=GIR_H_SECTION,  # 梁せい = 0.6m
                d=Y2 - Y1         # 柱芯間スパン = 4.0m
            ))

        # 壁1面（Y1通り、柱面間）
        # 壁の中心X = (X1+X2)/2 = 3.5
        # 壁の幅 = 柱面間 = 7.0 - 0.6 = 6.4m
        # 壁の高さ = FL〜梁底 = 2.25m
        members.append(member(
            floor.id, 'WAL', 'W1',
            cx=(X1 + X2) / 2, cy=Y1, bot_z=FL,
            w=WAL_L,   # 壁長さ = 6.4m
            h=WAL_H,   # 壁高さ = 2.25m
            d=WAL_T    # 壁厚 = 0.2m
        ))

        # スラブ1枚（梁芯間面積）
        # 天端 = FL + H_STORY = 3.0m
        # 底面 = SLB_BOT = 2.85m
        members.append(member(
            floor.id, 'SLB', 'S1',
            cx=(X1 + X2) / 2, cy=(Y1 + Y2) / 2, bot_z=SLB_BOT,
            w=X2 - X1,   # 梁芯間X = 7.0m
            h=SLB_T,      # スラブ厚 = 0.15m
            d=Y2 - Y1     # 梁芯間Y = 4.0m
        ))

        db.add_all(members)
        print(f"部材投入: {len(members)} 件")

        # 通り芯
        grids = [
            Grid(id=uuid4(), floor_id=floor.id, axis_type='X', label='X1', coordinate=X1),
            Grid(id=uuid4(), floor_id=floor.id, axis_type='X', label='X2', coordinate=X2),
            Grid(id=uuid4(), floor_id=floor.id, axis_type='Y', label='Y1', coordinate=Y1),
            Grid(id=uuid4(), floor_id=floor.id, axis_type='Y', label='Y2', coordinate=Y2),
        ]
        db.add_all(grids)
        await db.commit()
        print(f"通り芯: {len(grids)} 本")

        # ================================================================
        # Geometry 生成
        # ================================================================
        from src.db.queries import spatial_queries as sq

        print("\nGeometry生成...")
        await db.execute(sq.GENERATE_POLYGONS, {'project_id': project.id})
        await db.commit()
        await db.execute(sq.GENERATE_SOLIDS, {'project_id': project.id})
        await db.commit()
        print("  完了")

        # ================================================================
        # 積算基準計算
        # ================================================================
        from src.services.estimation_service import EstimationService

        print("\n積算基準計算...")
        result = await EstimationService.calculate_project(db, FIXED_PROJECT_ID)
        print(f"  計算完了: {result['standard']}")
        print()

        # ================================================================
        # 手計算との照合
        # ================================================================
        print("=" * 60)
        print("手計算照合")
        print("=" * 60)

        expected = {
            'C1': 6.84,        # 柱: (0.6+0.6)×2 × 2.85
            'G1-X': 8.75,      # 梁X: (0.35+0.6×2)×7.0 - 0.15×7.0×2
            'G1-Y': 5.00,      # 梁Y: (0.35+0.6×2)×4.0 - 0.15×4.0×2
            'W1': 28.80,       # 壁: 6.4×2.25×2
            'S1': 28.00,       # スラブ: 7.0×4.0
        }

        all_pass = True
        for r in result['results']:
            name = r['member_name']
            actual = r['net_area']
            exp = expected.get(name)
            if exp is not None:
                diff = abs(actual - exp)
                status = "OK" if diff <= 0.01 else "NG"
                if status == "NG":
                    all_pass = False
                print(f"  {name:6s} ({r['member_type']:3s}): "
                      f"計算={actual:7.2f} m²  期待={exp:7.2f} m²  差={diff:5.2f}  [{status}]")
                for reason in r['reasons']:
                    print(f"    → {reason}")

        print()
        if all_pass:
            print("★★★ Phase 1 合格: 全部材が手計算と一致 ★★★")
        else:
            print("✗✗✗ Phase 1 不合格: 差異あり。修正が必要 ✗✗✗")

        # サマリー
        print(f"\n合計型枠面積: {result['summary']['total_formwork']} m²")
        print(f"合計コンクリート: {result['summary']['total_concrete']} m³")


if __name__ == "__main__":
    asyncio.run(main())
