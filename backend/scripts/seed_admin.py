"""
テストユーザー作成スクリプト - 同期版
"""
import os
import sys

# パス追加
sys.path.insert(0, '/app')

from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def main():
    password = "password123"
    hashed = pwd_context.hash(password)
    print(f"HASH:{hashed}")

if __name__ == "__main__":
    main()
