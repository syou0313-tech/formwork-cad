"""Create admin user for local development"""
import psycopg2
import uuid
from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
hashed = pwd_context.hash("password")
user_id = str(uuid.uuid4())
org_id = "11111111-1111-1111-1111-111111111111"

conn = psycopg2.connect(
    host="localhost",
    database="formwork_db",
    user="postgres",
    password="postgres"
)
cur = conn.cursor()

# Check if user exists
cur.execute("SELECT id FROM users WHERE email = %s", ("admin@example.com",))
user = cur.fetchone()

if user:
    cur.execute("UPDATE users SET hashed_password = %s, organization_id = %s, is_active = TRUE WHERE email = %s", (hashed, org_id, "admin@example.com"))
    print("Updated existing admin user")
else:
    cur.execute(
        "INSERT INTO users (id, organization_id, email, hashed_password, role, full_name, is_active) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (user_id, org_id, "admin@example.com", hashed, "owner", "System Admin", True)
    )
    print(f"Created new admin user: {user_id}")

conn.commit()
cur.close()
conn.close()
