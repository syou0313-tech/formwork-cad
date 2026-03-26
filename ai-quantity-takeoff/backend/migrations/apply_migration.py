import os
import psycopg2
from urllib.parse import urlparse

# Load raw sql
SQL_FILE = os.path.join(os.path.dirname(__file__), '01_create_daika_tables.sql')

def apply():
    db_pass = os.environ.get("SUPABASE_DB_PASSWORD")
    project_ref = os.environ.get("SUPABASE_URL").split("//")[1].split(".")[0]
    
    # Construct Connection String
    # postgres://postgres:[password]@db.[ref].supabase.co:5432/postgres
    dsn = f"postgres://postgres:{db_pass}@db.{project_ref}.supabase.co:5432/postgres"
    
    print(f"Connecting to DB: db.{project_ref}.supabase.co...")
    
    try:
        conn = psycopg2.connect(dsn)
        cur = conn.cursor()
        
        with open(SQL_FILE, 'r', encoding='utf-8') as f:
            sql = f.read()
            
        print("Executing SQL migration...")
        cur.execute(sql)
        conn.commit()
        
        print("✅ Migration applied successfully!")
        
        cur.close()
        conn.close()
    except Exception as e:
        print(f"❌ Migration failed: {e}")

if __name__ == "__main__":
    apply()
