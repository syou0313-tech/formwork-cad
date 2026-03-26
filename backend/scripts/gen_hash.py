import bcrypt

# password123のハッシュ生成
password = b'password123'
salt = bcrypt.gensalt(rounds=12)
hashed = bcrypt.hashpw(password, salt)

print("=== HASH START ===")
print(hashed.decode())
print("=== HASH END ===")
