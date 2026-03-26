
import psycopg2
import sys

try:
    conn = psycopg2.connect('postgresql://postgres:postgres@localhost:5432/formwork')
    print("DB SUCCESS")
    conn.close()
except Exception as e:
    print(f"DB FAIL: {e}")
    sys.exit(1)
