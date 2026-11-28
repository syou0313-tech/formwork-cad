"""Run the isolated HTTP login probe with a disposable synthetic account."""

import asyncio
import json
import secrets
import time
from http.cookiejar import CookieJar
from urllib.error import URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from src.core.security import get_password_hash
from src.db.models import Organization, User
from src.db.session import async_session_maker

base = "http://127.0.0.1:8000"
cookies = CookieJar()
client = build_opener(HTTPCookieProcessor(cookies))
for _ in range(60):
    try:
        with client.open(base + "/api/health", timeout=2) as response:
            if response.status == 200:
                print("health_http=200")
                break
    except URLError:
        time.sleep(1)
else:
    raise SystemExit("Isolated API did not become healthy")

suffix = secrets.token_hex(12)
email = f"restore-{suffix}@example.com"
password = secrets.token_urlsafe(32)


async def seed():
    async with async_session_maker() as session:
        organization = Organization(name="Restore drill", slug=f"restore-{suffix}")
        user = User(organization=organization, email=email, hashed_password=get_password_hash(password))
        session.add(user)
        await session.commit()


asyncio.run(seed())
request = Request(
    base + "/api/auth/login",
    data=json.dumps({"email": email, "password": password}).encode(),
    headers={"Content-Type": "application/json"},
)
with client.open(request, timeout=10) as response:
    assert response.status == 200
    cookie_names = {cookie.name for cookie in cookies}
    assert {"access_token", "refresh_token"} <= cookie_names
    print("login_http=200 cookies=2")
with client.open(base + "/api/auth/me", timeout=10) as response:
    assert response.status == 200 and json.load(response)["email"] == email
    print("authenticated_me_http=200")
