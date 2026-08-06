"""S7 受入検証: 実JWW × 訂正前（誤読）グリッドで誤読7件全件が挙がるか

- 使い捨て案件を同一トランザクション内で flush のみ（commit しない）→ rollback
  = DB への書き込みはゼロ（ステートレス検証）
- 実JWW は /tmp/acebakery.jww（docker cp で搬入・検証後に削除）
"""
import asyncio
import sys
from uuid import uuid4

sys.path.insert(0, "/app")

from sqlalchemy import select
from src.db.session import get_db_session
from src.db.models import Organization, User, Project, Floor, Grid
from src.services.dimension_oracle_service import DimensionOracleService

JWW = open("/tmp/acebakery.jww", "rb").read()

# 訂正前（PDF誤読・git d0d1565 の値）
WRONG_GRIDS = {
    "排水処理槽": [("X", "X1", 0.0), ("X", "X2", 3.4), ("X", "X3", 8.0), ("X", "X4", 10.9),
                   ("Y", "Y1", 0.0), ("Y", "Y1b", 4.875), ("Y", "Y1c", 5.275),
                   ("Y", "Y1d", 7.075), ("Y", "Y2", 9.75)],
    "棟1F": [("X", "X5", 14.0), ("X", "X6", 17.65), ("X", "X7", 21.575),
             ("Y", "Y1", 0.0), ("Y", "Y1a", 2.525), ("Y", "Y1e", 7.225), ("Y", "Y2", 9.75)],
}
# 訂正後（JWW正・現行 HEAD の値）
CORRECT_GRIDS = {
    "排水処理槽": [("X", "X1", 0.0), ("X", "X2", 3.4), ("X", "X3", 8.0), ("X", "X4", 10.9),
                   ("Y", "Y1", 0.0), ("Y", "Y1b", 4.9), ("Y", "Y1c", 5.3),
                   ("Y", "Y1d", 7.1), ("Y", "Y2", 9.8)],
    "棟1F": [("X", "X5", 14.0), ("X", "X6", 17.7), ("X", "X7", 21.6),
             ("Y", "Y1", 0.0), ("Y", "Y1a", 2.55), ("Y", "Y1e", 7.25), ("Y", "Y2", 9.8)],
}

MISREADS = {9750: 9800, 7575: 7600, 3650: 3700, 3925: 3900,
            2525: 2550, 4875: 4900, 2675: 2700}


async def run_case(title, grids_by_floor):
    async with get_db_session() as db:
        org = (await db.execute(select(Organization).limit(1))).scalars().first()
        user = (await db.execute(select(User).where(
            User.organization_id == org.id).limit(1))).scalars().first()
        project = Project(id=uuid4(), organization_id=org.id,
                          name="S7受入検証(使い捨て)", created_by=user.id)
        db.add(project)
        for fname, grid_defs in grids_by_floor.items():
            floor = Floor(id=uuid4(), project_id=project.id, name=fname,
                          elevation=0.0)
            db.add(floor)
            for axis, label, coord in grid_defs:
                db.add(Grid(id=uuid4(), floor_id=floor.id, axis_type=axis,
                            label=label, coordinate=coord))
        await db.flush()   # commit しない（rollback で消す）
        result = await DimensionOracleService.check(
            db, project.id, JWW, "acebakery.jww")
        await db.rollback()

    print(f"\n===== {title} =====")
    print(f"meta: {result['meta']}")
    print(f"候補 {result['candidate_count']} 件 / 一致 {len(result['matched'])}"
          f" / 図面に無い {len(result['entered_not_in_cad'])}")
    for r in result["entered_not_in_cad"]:
        near = ", ".join(f"{n['value_mm']:,}({n['occurrences']}回,{n['diff_mm']:+d}mm)"
                         for n in r["nearest"])
        print(f"  ⚠ {r['axis']}軸 {r['from_label']}-{r['to_label']}"
              f" {r['value_mm']:,}mm [{'/'.join(r['floors'])}] → 近傍: {near or 'なし'}")
    return result


async def main():
    wrong = await run_case("訂正前（誤読グリッド）", WRONG_GRIDS)
    flagged = {r["value_mm"] for r in wrong["entered_not_in_cad"]}
    print("\n--- 受入基準: 誤読7件全件が entered_not_in_cad に挙がる ---")
    ok_all = True
    for wrong_v, correct_v in MISREADS.items():
        hit = wrong_v in flagged
        row = next((r for r in wrong["entered_not_in_cad"]
                    if r["value_mm"] == wrong_v), None)
        suggested = row and any(n["value_mm"] == correct_v for n in row["nearest"])
        ok_all &= bool(hit and suggested)
        print(f"  {wrong_v:>6,} → 検出:{'✓' if hit else '✗'}"
              f" 正値{correct_v:,}サジェスト:{'✓' if suggested else '✗'}")

    correct = await run_case("訂正後（現行グリッド）", CORRECT_GRIDS)
    matched_vals = {m["value_mm"] for m in correct["matched"]}
    print("\n--- 逆検証: 訂正後は正値7件が全て一致扱い ---")
    for correct_v in MISREADS.values():
        ok = correct_v in matched_vals
        ok_all &= ok
        print(f"  {correct_v:>6,}: {'✓ matched' if ok else '✗ 不一致'}")

    print(f"\n受入判定: {'✅ 全件合格' if ok_all else '❌ 不合格あり'}")

asyncio.run(main())
