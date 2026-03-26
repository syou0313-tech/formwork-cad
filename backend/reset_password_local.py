"""Reset admin password for local development"""
import psycopg2
from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
hashed = pwd_context.hash("password")

conn = psycopg2.connect(
    host="localhost",
    database="formwork_db",
    user="postgres",
    password="postgres"
)
cur = conn.cursor()
cur.execute("UPDATE users SET hashed_password = %s WHERE email = %s", (hashed, "admin@example.com"))
conn.commit()
print(f"Password reset for admin@example.com: password")
cur.close()
conn.close()
