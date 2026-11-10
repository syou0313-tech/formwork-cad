"""Run via docker exec -i formwork-backend-dev python - < this file.

Reads existing ngrok captures and matches credentials in memory only.
Never prints or saves submitted bodies, email, password, hash, or tokens.
Does not send authentication requests or mutate the database.
"""
import asyncio
import base64
import datetime
import json
import logging
import urllib.request

logging.disable(logging.CRITICAL)

import asyncpg
from src.config import settings
from src.core.security import verify_password


async def run():
    try:
        with urllib.request.urlopen("http://ngrok:4040/api/requests/http", timeout=8) as response:
            data = json.load(response)
        connection = await asyncpg.connect(settings.DATABASE_URL, timeout=8)
        try:
            async with connection.transaction(isolation="repeatable_read", readonly=True):
                readonly = await connection.fetchval("show transaction_read_only")
                users = await connection.fetch(
                    "select email,hashed_password,full_name,is_active,role from users"
                )
                target = [
                    user for user in users
                    if any(character in (user["full_name"] or "") for character in ["檀", "壇"])
                ]
                results = []
                for capture in data.get("requests", []):
                    request = capture.get("request", {})
                    if request.get("method") != "POST" or request.get("uri", "").split("?")[0] != "/api/auth/login":
                        continue
                    raw = base64.b64decode(request["raw"])
                    body = raw.split(b"\r\n\r\n", 1)[1]
                    submitted = json.loads(body)
                    email = submitted.get("email", "").strip().lower()
                    matches = [user for user in users if user["email"].lower() == email]
                    password_matches = False
                    if len(matches) == 1:
                        try:
                            password_matches = verify_password(
                                submitted.get("password", ""), matches[0]["hashed_password"]
                            )
                        except Exception:
                            pass
                    results.append({
                        "start_utc": capture.get("start"),
                        "http_status": capture.get("response", {}).get("status_code"),
                        "email_matches_target": len(target) == 1 and target[0]["email"].lower() == email,
                        "registered_matches": len(matches),
                        "active": len(matches) == 1 and matches[0]["is_active"],
                        "password_matches_store": password_matches,
                    })
                print(json.dumps({
                    "transaction_read_only": readonly,
                    "identified_target_count": len(target),
                    "login_checks": results,
                }, ensure_ascii=False))
        finally:
            await connection.close()
    except Exception as error:
        print(json.dumps({"error_type": type(error).__name__}))


asyncio.run(run())
