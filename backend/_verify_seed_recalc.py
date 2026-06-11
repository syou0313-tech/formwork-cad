"""seed プロジェクトを修正後ロジックで再計算し、二重計上解消・過剰控除有無・
P3一気通貫(API total = 書込A)を確認する。検証用・seed の formwork_area は
修正後の正しい値に更新される（正当な再計算）。
"""
import asyncio
from uuid import UUID
from src.db.session import async_session_maker
from src.services.estimation_service import EstimationService
from src.services.calculation_service import CalculationService

SEED = UUID("00000000-0000-4000-a000-000000000001")


async def main():
    async with async_session_maker() as db:
        res = await EstimationService.calculate_project(db, SEED)
        s = res["summary"]
        print("=== 修正後 seed 再計算 (書込A/EstimationService) ===")
        print(f"total_formwork = {s['total_formwork']}  (修正前実測: 120.09)")
        print("by_type:")
        for t, v in sorted(s["by_type"].items()):
            print(f"  {t:4} count={v['count']} formwork={v['formwork']}")
        print()
        print("WAL 詳細:")
        for r in res["results"]:
            if r["member_type"] == "WAL":
                print(f"  {r['member_name']}: gross={r['gross_area']} "
                      f"deduction={r['deduction']} net={r['net_area']}")
                for rs in r["reasons"]:
                    print(f"    - {rs}")
        neg = [(r["member_name"], r["member_type"], r["net_area"])
               for r in res["results"] if r["net_area"] < 0]
        print()
        print(f"過剰控除(net<0)の部材: {neg if neg else 'なし(OK)'}")

        rep = await CalculationService.get_formwork_report(db, SEED, "standard")
        print()
        print("=== P3 一気通貫: API standard (= 書込A formwork_area 列) ===")
        print(f"API total_formwork_area = {rep['total_formwork_area']}")
        print(f"書込A summary total      = {s['total_formwork']}")
        match = abs(rep["total_formwork_area"] - s["total_formwork"]) < 0.01
        print(f"一致: {'OK（画面=内訳書=DB列）' if match else 'NG（要調査）'}")


asyncio.run(main())
