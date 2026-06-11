"""実害再現(実測Y): 柱×壁が重なる最小ケースで書込A(EstimationService)が
柱接触面を控除せず二重計上することを顕在化する。検証専用・一時データ・実行後削除。
"""
import asyncio
from uuid import uuid4
from sqlalchemy import text
from src.db.session import async_session_maker
from src.db.models import Project, Floor, Member
from src.services.estimation_service import EstimationService


async def main():
    pid, fid = uuid4(), uuid4()
    col_id, wal_id = uuid4(), uuid4()
    async with async_session_maker() as db:
        db.add_all([
            Project(id=pid, name="_verify_wall_overlap"),
            Floor(id=fid, project_id=pid, name="1F", elevation=0),
            # 壁: 長さ5.0 厚0.2 高3.0
            Member(id=wal_id, floor_id=fid, name="W1", type="WAL",
                   width=5.0, depth=0.2, height=3.0,
                   pos_x=2.5, pos_y=0.0, pos_z=0.0,
                   geometry="POLYGON((0 0,5 0,5 0.2,0 0.2,0 0))"),
            # 柱: 1.2x1.2 高3.2、壁の端(0,0)に重なる配置
            Member(id=col_id, floor_id=fid, name="C1", type="COL",
                   width=1.2, depth=1.2, height=3.2,
                   pos_x=0.0, pos_y=0.0, pos_z=0.0,
                   geometry="POLYGON((-0.6 -0.6,0.6 -0.6,0.6 0.6,-0.6 0.6,-0.6 -0.6))"),
        ])
        await db.commit()

        res = await EstimationService.calculate_project(db, pid)
        by_id = {r["member_id"]: r for r in res["results"]}
        wal, col = by_id[str(wal_id)], by_id[str(col_id)]

        print("=== 書込A (EstimationService) 実測 ===")
        print(f"[WAL] gross={wal['gross_area']} deduction={wal['deduction']} net={wal['net_area']}")
        print(f"  reasons={wal['reasons']}")
        print(f"[COL] gross={col['gross_area']} deduction={col['deduction']} net={col['net_area']}")
        print(f"  reasons={col['reasons']}")
        print(f"[summary] total_formwork={res['summary']['total_formwork']}")
        print()
        print("=== 積算基準による期待 ===")
        print("柱(1.2幅)が壁端(x=0)に接触: 接触面≈柱幅1.2×壁高3.0≈3.6m² > 1.0m²")
        print("→ 積算基準(estimation_service docstring:8 さきの部分=柱)では壁から約3.6m²控除すべき")
        verdict = ("控除あり(OK)" if wal["deduction"] > 0
                   else "控除ゼロ=柱接触面を二重計上(欠陥再現)")
        print(f"→ 実測 壁deduction={wal['deduction']} : {verdict}")

        await db.execute(text("DELETE FROM members WHERE floor_id=:f"), {"f": fid})
        await db.execute(text("DELETE FROM floors WHERE id=:f"), {"f": fid})
        await db.execute(text("DELETE FROM projects WHERE id=:p"), {"p": pid})
        await db.commit()
        print("\n(一時データ削除完了)")


asyncio.run(main())
