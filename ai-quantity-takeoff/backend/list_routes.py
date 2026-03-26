import sys
import os
import asyncio
from app.main import app

# Print all routes
print("ROOT_PATH:", app.root_path)
for route in app.routes:
    print(f"Path: {route.path} | Name: {route.name} | Methods: {route.methods}")
