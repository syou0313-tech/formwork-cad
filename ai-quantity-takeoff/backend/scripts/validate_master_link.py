
import os
import sys
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

# プロジェクトルートをパスに追加
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/formwork_db")
engine = create_engine(DATABASE_URL.replace("+asyncpg", ""))

def validate_links():
    with Session(engine) as session:
        # Check Columns
        result = session.execute(text("SELECT count(*) FROM spatial_columns WHERE member_master_id IS NULL")).scalar()
        print(f"Columns with NULL master_id: {result}")
        
        # Check Walls (should link to W12 or W_EV)
        result = session.execute(text("SELECT count(*) FROM spatial_walls WHERE member_master_id IS NULL")).scalar()
        print(f"Walls with NULL master_id: {result}")
        
        # Check if AW-1 exists in Member Master
        result = session.execute(text("SELECT count(*) FROM member_master WHERE member_code = 'AW-1'")).scalar()
        print(f"AW-1 in Master: {result}")

if __name__ == "__main__":
    validate_links()
