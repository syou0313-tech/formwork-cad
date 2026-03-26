"""
PostGIS計算を実行して結果を表示するスクリプト
"""
import asyncio
from app.db.database import async_session_maker
from app.services.spatial_calculator import SpatialCalculator

async def run_calculation():
    async with async_session_maker() as session:
        # プロジェクトIDを取得
        from sqlalchemy import text
        result = await session.execute(text("SELECT id FROM projects LIMIT 1"))
        project_id = result.scalar()
        
        if not project_id:
            print("❌ プロジェクトが見つかりません")
            return
        
        print(f"📊 プロジェクトID: {project_id}")
        print("🔄 計算を開始...")
        
        # 計算を実行
        calculator = SpatialCalculator(session)
        results = await calculator.calculate_net_geometries(project_id)
        
        print("\n✅ 計算完了:")
        print(f"  柱: {results['columns']}件")
        print(f"  梁: {results['beams']}件")
        print(f"  壁: {results['walls']}件")
        print(f"  スラブ: {results['slabs']}件")
        
        # 結果を確認
        result = await session.execute(text("""
            SELECT 
                id, 
                width_mm, 
                height_mm, 
                formwork_area_sqm,
                ST_Area(geometry) as base_area_sqm
            FROM spatial_columns 
            LIMIT 5
        """))
        
        print("\n📋 計算結果（柱）:")
        for row in result:
            print(f"  ID={row[0]}: {row[1]}mm x {row[2]}mm, 型枠面積={row[3]:.2f}m², 底面積={row[4]:.6f}m²")
        
        await session.commit()

if __name__ == "__main__":
    asyncio.run(run_calculation())
