import asyncio
from src.db.session import async_session_maker
from sqlalchemy import text

async def check_data():
    async with async_session_maker() as db:
        # Check projects
        result = await db.execute(text('SELECT id, name FROM projects'))
        projects = result.fetchall()
        print('=== Projects ===')
        for p in projects:
            print(f'  {p[0]}: {p[1]}')
        
        # Check floors
        result = await db.execute(text('SELECT id, name, project_id FROM floors'))
        floors = result.fetchall()
        print('\n=== Floors ===')
        for f in floors:
            print(f'  {f[0]}: {f[1]} (project: {f[2]})')
        
        # Check members count and sample
        result = await db.execute(text('SELECT COUNT(*) FROM members'))
        count = result.scalar()
        print(f'\n=== Members ({count} total) ===')
        
        result = await db.execute(text('SELECT id, type, floor_id, pos_x, pos_y, pos_z, geometry IS NOT NULL as has_geom FROM members LIMIT 5'))
        members = result.fetchall()
        for m in members:
            print(f'  {m[0][:8]}... type={m[1]}, floor={m[2][:8] if m[2] else None}..., pos=({m[3]}, {m[4]}, {m[5]}), has_geom={m[6]}')

asyncio.run(check_data())
