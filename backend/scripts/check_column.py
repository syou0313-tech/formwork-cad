
import psycopg2
import sys

try:
    conn = psycopg2.connect('postgresql://postgres:postgres@localhost:5432/formwork')
    cur = conn.cursor()
    
    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_name='members' AND column_name='formwork_area_sfcgal';")
    if cur.fetchone():
        print("Column 'formwork_area_sfcgal' exists.")
    else:
        print("Column 'formwork_area_sfcgal' MISSING!")

    conn.close()
except Exception as e:
    print(f"DB CHECK FAIL: {e}")
    sys.exit(1)
