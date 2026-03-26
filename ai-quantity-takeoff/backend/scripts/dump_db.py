
import sys
import os
import json
import datetime
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Setup path
sys.path.append(os.path.join(os.path.dirname(__file__), '../'))

# DB Setup
DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://postgres:postgres@localhost:5432/formwork_db').replace('+asyncpg', '')
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def dump_db():
    session = SessionLocal()
    print("="*60)
    print(">>> Dumping Database Content (Master & Spatial)")
    print("="*60)

    data = {}

    # Helper to serialize
    def alchemy_encoder(obj):
        if isinstance(obj, datetime.date):
            return obj.isoformat()
        elif isinstance(obj, datetime.datetime):
            return obj.isoformat()
        return str(obj)

    # 1. Member Masters
    print("Fetching Member Masters...")
    masters = session.execute(text("SELECT * FROM member_master")).mappings().all()
    data['member_masters'] = [dict(row) for row in masters]

    # 2. Spatial Data
    print("Fetching Spatial Columns...")
    cols = session.execute(text("SELECT * FROM spatial_columns")).mappings().all()
    data['spatial_columns'] = [dict(row) for row in cols]

    print("Fetching Spatial Beams...")
    beams = session.execute(text("SELECT * FROM spatial_beams")).mappings().all()
    data['spatial_beams'] = [dict(row) for row in beams]

    print("Fetching Spatial Walls...")
    walls = session.execute(text("SELECT * FROM spatial_walls")).mappings().all()
    data['spatial_walls'] = [dict(row) for row in walls]

    print("Fetching Spatial Slabs...")
    slabs = session.execute(text("SELECT * FROM spatial_slabs")).mappings().all()
    data['spatial_slabs'] = [dict(row) for row in slabs]

    # Output file path
    output_path = os.path.join(os.path.dirname(__file__), 'db_dump.json')
    
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, default=alchemy_encoder, indent=2, ensure_ascii=False)

    print(f"\n[SUCCESS] Database dumped to: {output_path}")
    print(f"Stats:")
    print(f"  - Master Records: {len(data['member_masters'])}")
    print(f"  - Columns: {len(data['spatial_columns'])}")
    print(f"  - Beams: {len(data['spatial_beams'])}")
    print(f"  - Walls: {len(data['spatial_walls'])}")
    print(f"  - Slabs: {len(data['spatial_slabs'])}")

if __name__ == "__main__":
    dump_db()
