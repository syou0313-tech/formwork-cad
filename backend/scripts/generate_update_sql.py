import bcrypt

# Generate Hash
password = b"admin"
salt = bcrypt.gensalt()
hashed = bcrypt.hashpw(password, salt).decode('utf-8')

# Create SQL
sql = f"UPDATE users SET hashed_password = '{hashed}' WHERE email = 'admin@example.com';"

# Write to file
with open("update_pw.sql", "w", encoding="utf-8") as f:
    f.write(sql)

print(f"Generated SQL with hash: {hashed}")
