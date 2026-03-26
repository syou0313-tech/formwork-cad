
import psycopg2
import sys

try:
    conn = psycopg2.connect('postgresql://postgres:postgres@localhost:5432/formwork')
    cur = conn.cursor()
    cur.execute("SELECT id, email, hashed_password FROM users LIMIT 1;")
    user = cur.fetchone()
    if user:
        print(f"ID: {user[0]}")
        print(f"Email: {user[1]}")
        # print(f"Hash: {user[2]}")
    else:
        print("No users found.")
    conn.close()
except Exception as e:
    print(f"DB QUERY FAIL: {e}")
    sys.exit(1)
