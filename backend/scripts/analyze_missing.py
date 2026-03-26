import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text

async def analyze_missing():
    engine = create_async_engine(
        'postgresql+asyncpg://postgres:postgres@localhost:5432/formwork_db'
    )
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as db:
        # 最新プロジェクトを取得
        res = await db.execute(text(
            'SELECT p.id, p.name FROM projects p ORDER BY p.created_at DESC LIMIT 1'
        ))
        proj = res.first()
        print(f'Project: {proj[1]} ({proj[0]})')
        pid = str(proj[0])
        
        # 全部材数
        res = await db.execute(text(
            'SELECT COUNT(*) FROM members m JOIN floors f ON m.floor_id = f.id '
            'WHERE f.project_id = :pid'
        ), {'pid': pid})
        total = res.scalar()
        
        # formwork_area_sfcgal > 0 の部材数
        res = await db.execute(text(
            'SELECT COUNT(*) FROM members m JOIN floors f ON m.floor_id = f.id '
            'WHERE f.project_id = :pid AND m.formwork_area_sfcgal > 0'
        ), {'pid': pid})
        with_area = res.scalar()
        
        print(f'\nTotal members: {total}')
        print(f'With area > 0: {with_area}')
        print(f'Zero area: {total - with_area}')
        
        # タイプ別集計
        res = await db.execute(text('''
            SELECT m.type, COUNT(*) as total,
                   SUM(CASE WHEN m.formwork_area_sfcgal > 0 THEN 1 ELSE 0 END) as has_area
            FROM members m 
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
            GROUP BY m.type
            ORDER BY m.type
        '''), {'pid': pid})
        
        print('\n=== Type Breakdown ===')
        print('Type   Total   HasArea  Missing')
        for r in res.all():
            missing = r[1] - r[2]
            print(f'{r[0]:<6} {r[1]:<8} {r[2]:<8} {missing}')
        
        # 0面積の部材を表示
        res = await db.execute(text('''
            SELECT m.type, m.name, m.width, m.height, m.depth
            FROM members m 
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid 
              AND (m.formwork_area_sfcgal IS NULL OR m.formwork_area_sfcgal = 0)
            LIMIT 20
        '''), {'pid': pid})
        
        print('\n=== Zero Area Members (max 20) ===')
        for r in res.all():
            print(f'  {r[0]}: {r[1]} (W={r[2]}, H={r[3]}, D={r[4]})')

asyncio.run(analyze_missing())
