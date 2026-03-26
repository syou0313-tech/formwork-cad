
from src.config import settings
import os

print(f"Current Working Directory: {os.getcwd()}")
print(f"DATABASE_URL from settings: {settings.DATABASE_URL}")
print(f"Env file exists?: {os.path.exists('.env')}")
if os.path.exists('.env'):
    print("Content of .env:")
    with open('.env') as f:
        print(f.read())
