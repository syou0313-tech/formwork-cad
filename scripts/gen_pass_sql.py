import bcrypt

# 正しいハッシュを生成
password = b"password123"
hashed = bcrypt.hashpw(password, bcrypt.gensalt()).decode("utf-8")

# SQLファイルを作成
sql_content = f"""
UPDATE users 
SET hashed_password = '{hashed}' 
WHERE email = 'admin@example.com';
"""

with open("update_pass.sql", "w", encoding="utf-8") as f:
    f.write(sql_content)

print(f"Generated SQL with hash: {hashed}")
