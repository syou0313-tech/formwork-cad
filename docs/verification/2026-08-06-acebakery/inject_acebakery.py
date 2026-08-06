"""エースベーカリー春日井 排水処理棟・排水処理槽 手動投入スクリプト

出典: エースベーカリー_排水処理施設_構造図.pdf（S-201〜S-305・ワイ・エム・エー建築設計事務所）
読取: 2026-08-06 Claude目視読取（Gemini無料枠上限のためAI取込から切替・翔さん指示)
訂正: 2026-08-06(続き2) JWW原図（書き込み版）の文字要素照合で通り芯寸法7箇所を訂正
      （PDF目視の 9,750/7,575/3,650/3,925/2,525/4,875/2,675 はJWWに0回出現＝誤読。
        正= 9,800/7,600/3,700/3,900/2,550/4,900/2,700。詳細=REPORT.md）

座標系: Z=0 を GL とする。槽=原点配置、棟=X+14.0m オフセット（配置図がないため相対位置は仮置き・数量非影響）
規約: pos=中心 / width=X / depth=Y / height=Z（seed_and_calculate.py と同一）
"""
import asyncio
import sys
from uuid import uuid4, UUID

sys.path.insert(0, "/app")

from sqlalchemy import select, delete, text
from src.db.session import get_db_session
from src.db.models import Project, Floor, Member, Grid, MemberSchedule

PROJECT_ID = UUID("462a2e57-3bba-4295-b062-b3ea33d8a704")
OX = 14.0  # 棟のXオフセット

# floor_key -> (name, elevation, story_height)
FLOORS = {
    "tank": ("排水処理槽", -0.9, 5.3),
    "pit":  ("棟ピット", -2.5, 2.4),
    "1f":   ("棟1F", 0.0, 3.3),
    "roof": ("棟R階", 3.2, 0.6),
}

GRIDS = {
    "tank": [("X", "X1", 0.0), ("X", "X2", 3.4), ("X", "X3", 8.0), ("X", "X4", 10.9),
             ("Y", "Y1", 0.0), ("Y", "Y1b", 4.9), ("Y", "Y1c", 5.3),
             ("Y", "Y1d", 7.1), ("Y", "Y2", 9.8)],
    "bldg": [("X", "X5", OX), ("X", "X6", OX + 3.7), ("X", "X7", OX + 7.6),
             ("Y", "Y1", 0.0), ("Y", "Y1a", 2.55), ("Y", "Y1e", 7.25), ("Y", "Y2", 9.8)],
}

# (floor, type, name, cx, cy, bot_z_global, w, h, d, needs_review, reason)
MEMBERS = [
    # ============ 排水処理槽（S-301〜S-305） ============
    ("tank", "SLB", "FS50",      5.45,   4.9,   -0.9, 11.3,  0.5, 10.2,  False, None),
    ("tank", "WAL", "W40-X1s",   0.0,    2.65,  -0.4, 0.4,  4.6, 5.3,   False, None),
    ("tank", "WAL", "W40-X1n",   0.0,    7.55,  -0.4, 0.4,  3.7, 4.5,   False, None),  # R1F低層部
    ("tank", "WAL", "W40-X2",    3.4,    4.9,   -0.4, 0.4,  4.6, 9.8,   False, None),
    ("tank", "WAL", "W40-X3",    8.0,    4.9,   -0.4, 0.4,  4.6, 9.8,   False, None),
    ("tank", "WAL", "W40-X4",    10.9,   4.9,   -0.4, 0.4,  4.6, 9.8,   False, None),
    ("tank", "WAL", "W40-Y1",    5.45,   0.0,   -0.4, 10.9, 4.6, 0.4,   False, None),
    ("tank", "WAL", "W40-Y1bc",  4.0,    5.1,   -0.4, 8.0,  4.6, 0.4,   True,
     "内部間仕切り壁の範囲(X1〜X3)は軸組図からの推定・要照合"),
    ("tank", "WAL", "W40-Y1d",   9.45,   7.1,   -0.4, 2.9,  4.6, 0.4,   True,
     "内部間仕切り壁の範囲(X3〜X4)は軸組図からの推定・要照合"),
    ("tank", "WAL", "W40-Y2w",   1.7,    9.8,   -0.4, 3.4,  3.7, 0.4,   False, None),  # R1F低層部
    ("tank", "WAL", "W40-Y2e",   7.15,   9.8,   -0.4, 7.5,  4.6, 0.4,   False, None),
    ("tank", "SLB", "S20-R2Fa",  5.45,   2.65,   4.2, 10.9, 0.2, 5.3,   False, None),
    ("tank", "SLB", "S20-R2Fb",  7.15,   7.55,   4.2, 7.5,  0.2, 4.5,   False, None),
    ("tank", "SLB", "S20-R1F",   1.7,    7.55,   3.3, 3.4,  0.2, 4.5,   False, None),
    ("tank", "GIR", "B1-R1F",    1.7,    8.2,    2.9, 3.4,  0.6, 0.3,   True,
     "梁位置はR1F伏図からの読取・要照合"),
    ("tank", "GIR", "B2-R1F",    1.7,    7.64,   2.9, 0.3,  0.6, 1.125, True,
     "梁位置・長さはR1F伏図からの読取・要照合"),
    ("tank", "SLB", "CS30-GL",  -0.825,  9.125, -0.25, 1.25, 0.3, 1.25, True,
     "階段スラブ(鉄骨階段支持)・形状簡略化・S-305詳細要照合"),
    ("tank", "SLB", "CS30-R1F", -0.825,  9.125,  3.2, 1.25, 0.3, 1.25, True,
     "階段スラブ(鉄骨階段支持)・形状簡略化・S-305詳細要照合"),
    # ============ 棟ピット（S-201/S-202） ============
    ("pit", "SLB", "FS40A-pit", OX+1.85,  4.9,  -2.5, 3.95, 0.4, 10.05, False, None),
    ("pit", "WAL", "W25A-X5",   OX+0.0,   4.9,  -2.1, 0.25, 2.0, 9.8,  False, None),
    ("pit", "WAL", "W25A-X6",   OX+3.7,   4.9,  -2.1, 0.25, 2.0, 9.8,  False, None),
    ("pit", "WAL", "W25A-Y1",   OX+1.85,  0.0,  -2.1, 3.7,  2.0, 0.25, False, None),
    ("pit", "WAL", "W25A-Y1a",  OX+1.85,  2.55, -2.1, 3.7,  2.0, 0.25, False, None),
    ("pit", "WAL", "W25A-Y1e",  OX+1.85,  7.25, -2.1, 3.7,  2.0, 0.25, False, None),
    ("pit", "WAL", "W25A-Y2",   OX+1.85,  9.8,  -2.1, 3.7,  2.0, 0.25, False, None),
    # ============ 棟1F（S-201/S-202） ============
    ("1f", "SLB", "S20A-1Fs",   OX+1.85,  2.45,  -0.1, 3.7,  0.2, 4.9, False, None),
    ("1f", "SLB", "S20A-1Fn",   OX+1.85,  7.35,  -0.1, 3.7,  0.2, 4.9, False, None),
    ("1f", "GIR", "B1A",        OX+1.85,  4.9,   -0.5, 3.7,  0.6, 0.3, False, None),
    ("1f", "SLB", "FS40A-east", OX+5.65,  4.9,   -0.3, 3.9,  0.4, 9.8, False, None),
    ("1f", "WAL", "W20A-X5",    OX+0.0,   4.9,    0.1, 0.2, 3.1, 9.8, False, None),
    ("1f", "WAL", "W20A-X6",    OX+3.7,   4.9,    0.1, 0.2, 3.1, 9.8, False, None),
    ("1f", "WAL", "W20A-X7",    OX+7.6,   4.9,    0.1, 0.2, 3.1, 9.8, False, None),
    ("1f", "WAL", "W20A-Y1w",   OX+1.85,  0.0,    0.1, 3.7, 3.1, 0.2, False, None),
    ("1f", "WAL", "W20A-Y1e",   OX+5.65,  0.0,    0.1, 3.9, 3.1, 0.2, False, None),
    ("1f", "WAL", "W20A-Y2w",   OX+1.85,  9.8,    0.1, 3.7, 3.1, 0.2, False, None),
    ("1f", "WAL", "W20A-Y2e",   OX+5.65,  9.8,    0.1, 3.9, 3.1, 0.2, False, None),
    ("1f", "SLB", "FS30A-小水槽", OX+8.95, 2.25,  -0.3, 2.5, 0.3, 4.5, True,
     "東側小水槽のレベル(GL基準)は軸組図読取・要確認"),
    ("1f", "WAL", "W15A-w",     OX+7.775, 2.25,   0.0, 0.15, 0.8, 4.5, True,
     "W15A高さ800は軸組図読取・要確認"),
    ("1f", "WAL", "W15A-e",     OX+10.125, 2.25,  0.0, 0.15, 0.8, 4.5, True,
     "W15A高さ800は軸組図読取・要確認"),
    ("1f", "WAL", "W15A-s",     OX+8.95,  0.075,  0.0, 2.5, 0.8, 0.15, True,
     "W15A高さ800は軸組図読取・要確認"),
    ("1f", "WAL", "W15A-n",     OX+8.95,  4.425,  0.0, 2.5, 0.8, 0.15, True,
     "W15A高さ800は軸組図読取・要確認"),
    # ============ 棟R階（S-201/S-202） ============
    ("roof", "SLB", "S20A-R",   OX+3.8,   4.9,   3.2, 7.6,  0.2, 9.8, False, None),
    ("roof", "GIR", "B2A-w",    OX+1.85,  4.9,   2.8, 3.7,  0.6, 0.3, False, None),
    ("roof", "GIR", "B2A-e",    OX+5.65,  4.9,   2.8, 3.9,  0.6, 0.3, False, None),
    ("roof", "GIR", "G1A-w",    OX+1.85,  9.8,   2.0, 3.7,  1.4, 0.2, False, None),
    ("roof", "GIR", "G1A-e",    OX+5.65,  9.8,   2.0, 3.9,  1.4, 0.2, False, None),
    ("roof", "SLB", "CS20A-n",  OX+3.8,   10.1125, 3.2, 7.6, 0.2, 0.425, True,
     "庇の出425はR階伏図の印字読取・適用範囲要確認"),
    ("roof", "SLB", "CS20A-e",  OX+7.9125, 4.9,    3.2, 0.425, 0.2, 9.8, True,
     "庇の出425はR階伏図の印字読取・適用範囲要確認"),
    ("roof", "SLB", "CS20A-s",  OX+3.8,   -0.3125, 3.2, 7.6, 0.2, 0.425, True,
     "庇の出425はR階伏図の印字読取・適用範囲要確認"),
]

# (symbol, member_type, width, depth, height, remarks, source_page)
SCHEDULES = [
    ("W40",   "WAL", 0.40, None, None, "壁厚400 タテD16,D19@200 S-304", 7),
    ("B1",    "GIR", 0.30, 0.60, None, "300×600 S-304", 7),
    ("B2",    "GIR", 0.30, 0.60, None, "300×600 S-304", 7),
    ("S20",   "SLB", None, None, 0.20, "版厚200 S-305", 8),
    ("CS30",  "SLB", None, None, 0.30, "版厚300 階段スラブ S-305", 8),
    ("FS50",  "SLB", None, None, 0.50, "版厚500 耐圧盤 S-305", 8),
    ("W25A",  "WAL", 0.25, None, None, "壁厚250 S-203", 3),
    ("W20A",  "WAL", 0.20, None, None, "壁厚200 S-203", 3),
    ("W15A",  "WAL", 0.15, None, None, "壁厚150 S-203", 3),
    ("B1A",   "GIR", 0.30, 0.60, None, "300×600 S-203", 3),
    ("B2A",   "GIR", 0.30, 0.60, None, "300×600 S-203", 3),
    ("G1A",   "GIR", 0.20, 1.40, None, "200×1400 S-203", 3),
    ("S20A",  "SLB", None, None, 0.20, "版厚200 S-203", 3),
    ("CS20A", "SLB", None, None, 0.20, "版厚200 片持スラブ S-203", 3),
    ("FS40A", "SLB", None, None, 0.40, "版厚400 耐圧盤 S-203", 3),
    ("FS30A", "SLB", None, None, 0.30, "版厚300 S-203", 3),
]


async def main():
    async with get_db_session() as db:
        project = (await db.execute(
            select(Project).where(Project.id == PROJECT_ID))).scalar_one()
        print(f"対象案件: {project.name}")

        floors = (await db.execute(
            select(Floor).where(Floor.project_id == PROJECT_ID))).scalars().all()
        floor_ids = [f.id for f in floors]

        # 既存データを一掃（members → grids の順・FK依存）
        n_m = (await db.execute(
            delete(Member).where(Member.floor_id.in_(floor_ids)))).rowcount
        n_g = (await db.execute(
            delete(Grid).where(Grid.floor_id.in_(floor_ids)))).rowcount
        n_s = (await db.execute(
            delete(MemberSchedule).where(
                MemberSchedule.project_id == PROJECT_ID))).rowcount
        print(f"既存データ削除: 部材{n_m} 通り芯{n_g} 符号{n_s}")

        # 階の整備: 既存階を名前で引当・なければ新設
        fmap = {}
        by_name = {f.name: f for f in floors}
        legacy_1f = by_name.get("1F")
        for key, (name, elev, sh) in FLOORS.items():
            f = by_name.get(name)
            if f is None and key == "1f" and legacy_1f is not None:
                f = legacy_1f
            if f is not None:
                f.name, f.elevation, f.story_height = name, elev, sh
                fmap[key] = f.id
            else:
                nf = Floor(id=uuid4(), project_id=PROJECT_ID,
                           name=name, elevation=elev, story_height=sh)
                db.add(nf)
                fmap[key] = nf.id
        await db.flush()

        # 通り芯（槽=tank床のみ・棟=pit/1f/roof の3階に同一セット）
        n_grid = 0
        for ax, label, coord in GRIDS["tank"]:
            db.add(Grid(id=uuid4(), floor_id=fmap["tank"],
                        axis_type=ax, label=label, coordinate=coord))
            n_grid += 1
        for key in ("pit", "1f", "roof"):
            for ax, label, coord in GRIDS["bldg"]:
                db.add(Grid(id=uuid4(), floor_id=fmap[key],
                            axis_type=ax, label=label, coordinate=coord))
                n_grid += 1
        print(f"通り芯投入: {n_grid} 本")

        # 符号表（人間読取=is_manual・confidence=1.0）
        for sym, mt, w, d, h, rem, pg in SCHEDULES:
            db.add(MemberSchedule(
                id=uuid4(), project_id=PROJECT_ID, floor_scope="共通",
                symbol=sym, member_type=mt, width=w, depth=d, height=h,
                remarks=rem, source_page=pg, confidence=1.0, is_manual=True))
        print(f"符号表投入: {len(SCHEDULES)} 件")

        # 部材
        for fkey, mtype, name, cx, cy, botz, w, h, d, nr, reason in MEMBERS:
            elev = FLOORS[fkey][1]
            db.add(Member(
                id=uuid4(), floor_id=fmap[fkey], type=mtype, name=name,
                pos_x=cx, pos_y=cy, pos_z=(botz - elev) + h / 2.0,
                width=w, height=h, depth=d,
                needs_review=nr, review_reason=reason,
                confidence_score=1.0))
        print(f"部材投入: {len(MEMBERS)} 件")
        await db.commit()

        # Geometry 生成 → A式積算（seed_and_calculate.py と同一手順）
        from src.db.queries import spatial_queries as sq
        await db.execute(sq.GENERATE_POLYGONS, {"project_id": PROJECT_ID})
        await db.commit()
        await db.execute(sq.GENERATE_SOLIDS, {"project_id": PROJECT_ID})
        await db.commit()
        print("Geometry生成: 完了")

        from src.services.estimation_service import EstimationService
        result = await EstimationService.calculate_project(db, PROJECT_ID)
        print(f"A式積算: {result['summary']['total_formwork']} m² "
              f"/ コンクリート {result['summary']['total_concrete']} m³")


if __name__ == "__main__":
    asyncio.run(main())
