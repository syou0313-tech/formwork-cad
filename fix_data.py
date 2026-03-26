import asyncio
import os
import sys

# BackendのパスをPythonパスに追加
backend_dir = os.path.join(os.getcwd(), "backend")
sys.path.append(backend_dir)

from sqlalchemy import select, text
from src.db.session import async_session_maker
from src.db.models import Member

async def fix_data():
    async with async_session_maker() as session:
        print("Checking for invalid member types...")
        
        # マッピング定義 (不正 -> 正)
        mapping = {
            'girder': 'GIR',
            'column': 'COL',
            'beam': 'BEM',
            'slab': 'SLB',
            'wall': 'WAL',
            'foundation': 'FND',
            'opening': 'OPN'
        }
        
        updated_count = 0
        
        result = await session.execute(select(Member))
        members = result.scalars().all()
        
        for m in members:
            old_type = m.type.lower()
            if old_type in mapping:
                new_type = mapping[old_type]
                print(f"Fixing Member {m.name} (ID: {m.id}): {m.type} -> {new_type}")
                m.type = new_type
                updated_count += 1
            elif m.type not in mapping.values():
                # 既に正しいかチェック (GIR, COL等)
                # mapping.values()に含まれていればOK
                # 含まれていなければ未知
                valid_types = set(mapping.values())
                valid_types.add('STR') 
                valid_types.add('FGB')
                valid_types.add('RWL')
                valid_types.add('PAR')
                valid_types.add('PIT')
                valid_types.add('OTH')
                
                if m.type not in valid_types:
                     print(f"WARNING: Unknown type for {m.name}: {m.type}")

        if updated_count > 0:
            await session.commit()
            print(f"Successfully updated {updated_count} members.")
        else:
            print("No invalid members found.")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(fix_data())
