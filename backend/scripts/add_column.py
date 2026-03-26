
import psycopg2
import sys

try:
    conn = psycopg2.connect('postgresql://postgres:postgres@localhost:5432/formwork')
    conn.autocommit = True
    cur = conn.cursor()
    
    # Check if column exists
    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_name='members' AND column_name='formwork_area_sfcgal';")
    if cur.fetchone():
        print("Column 'formwork_area_sfcgal' already exists.")
    else:
        print("Adding column 'formwork_area_sfcgal'...")
        cur.execute("ALTER TABLE members ADD COLUMN formwork_area_sfcgal FLOAT;")
        print("Done.")

    conn.close()
except Exception as e:
    print(f"DB MIGRATION FAIL: {e}")
    sys.exit(1)
