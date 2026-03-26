
import psycopg2
import bcrypt
import sys

# Hash function matching backend logic
def get_password_hash(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')

TARGET_EMAIL = "test@example.com"
NEW_PASSWORD = "password"

try:
    conn = psycopg2.connect('postgresql://postgres:postgres@localhost:5432/formwork')
    cur = conn.cursor()
    
    hashed = get_password_hash(NEW_PASSWORD)
    
    cur.execute("UPDATE users SET hashed_password = %s WHERE email = %s;", (hashed, TARGET_EMAIL))
    conn.commit()
    
    if cur.rowcount > 0:
        print(f"Password updated for {TARGET_EMAIL}")
    else:
        print(f"User {TARGET_EMAIL} not found")
        
    conn.close()
except Exception as e:
    print(f"DB UPDATE FAIL: {e}")
    sys.exit(1)
