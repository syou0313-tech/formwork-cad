from sqlalchemy import create_engine, text
from src.config import settings

# Force using localhost/formwork_db
DATABASE_URL = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
# Use sync engine for simple migration
if "asyncpg" in DATABASE_URL:
     DATABASE_URL = DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")

print(f"Connecting to: {DATABASE_URL}")
engine = create_engine(DATABASE_URL)

with engine.connect() as conn:
    print("Checking if 'created_at' column exists in 'projects' table...")
    result = conn.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name='projects' AND column_name='created_at'"))
    if result.fetchone():
        print("Column 'created_at' ALREADY EXISTS.")
    else:
        print("Column 'created_at' MISSING. Adding it now...")
        try:
            conn.execute(text("ALTER TABLE projects ADD COLUMN created_at TIMESTAMP DEFAULT NOW()"))
            conn.commit()
            print("Successfully added 'created_at' column.")
        except Exception as e:
            print(f"Error adding column: {e}")

print("Verification complete.")
