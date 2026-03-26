import bcrypt
import psycopg2
import os

# DB接続情報
DB_HOST = "formwork-db"
DB_NAME = "formwork"
DB_USER = "postgres"
DB_PASS = "password"

def main():
    # ハッシュ生成
    password = b"password123"
    hashed = bcrypt.hashpw(password, bcrypt.gensalt()).decode("utf-8")
    print(f"Generated hash: {hashed}")

    try:
        conn = psycopg2.connect(
            host=DB_HOST,
            database=DB_NAME,
            user=DB_USER,
            password=DB_PASS
        )
        cur = conn.cursor()
        
        # 更新
        cur.execute("UPDATE users SET hashed_password = %s WHERE email = %s", (hashed, "admin@example.com"))
        conn.commit()
        print("Password updated successfully via psycopg2.")
        
        cur.close()
        conn.close()
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    main()
