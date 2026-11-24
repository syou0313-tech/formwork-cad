"""守りのまとめの予行の試し（2026-11-25）。前の版で作った通行証が移行の後も続くこと、失効・変更・再設定、戻した時の再ログインを、
隔離した写しの合成の利用者だけで、HTTP の応答で確かめる。値（通行証・印・合言葉）は返さず、合否だけを返す。
rehearsal.py が段ごとに呼ぶ: prepare（前の版）→ check("new") → check("rollback") → check("new_again")
"""
import json
from urllib import error, request

USERS_CODE = r'''
import asyncio, json
from uuid import uuid4
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.core.security import get_password_hash
from src.db.models import Organization, User
async def main():
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    out = {}
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        org = Organization(id=uuid4(), name="synthetic-probe", slug="synthetic-probe-" + uuid4().hex[:8])
        db.add(org)
        await db.flush()
        for name, role in (("owner", "owner"), ("member", "member"), ("quiet", "member"), ("late", "member")):
            user = User(id=uuid4(), organization_id=org.id, email=f"synthetic-probe-{name}-{uuid4().hex[:8]}@example.invalid",
                        hashed_password=get_password_hash("synthetic-probe-first"), role=role, is_active=True)
            db.add(user)
            out[name] = {"id": str(user.id), "email": user.email}
        await db.commit()
    await engine.dispose()
    print(json.dumps(out))
asyncio.run(main())
'''


def http(url, method, path, cookies=None, body=None):
    headers = {"Content-Type": "application/json"}
    if cookies:
        headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items() if v)
    data = json.dumps(body or {}).encode() if method == "POST" else None
    try:
        response = request.urlopen(request.Request(url + path, method=method, data=data, headers=headers), timeout=60)
    except error.HTTPError as exc:
        response = exc
    with response:
        raw = response.read()
        new = {}
        for line in response.headers.get_all("Set-Cookie") or []:
            key, _, rest = line.partition("=")
            new[key] = rest.split(";", 1)[0].strip('"')
        try:
            payload = json.loads(raw or b"null")
        except ValueError:
            payload = None
        return response.status, payload, new


class Session:
    def __init__(self, url):
        self.url = url

    def login(self, user, password):
        status, _, cookies = http(self.url, "POST", "/api/auth/login", body={"email": user["email"], "password": password})
        return status, {k: cookies.get(k) for k in ("access_token", "refresh_token")}

    def me(self, cookies):
        return http(self.url, "GET", "/api/auth/me", {"access_token": cookies["access_token"]})[0]

    def refresh(self, cookies):
        status, _, new = http(self.url, "POST", "/api/auth/refresh", {"refresh_token": cookies["refresh_token"]})
        return status, {k: new.get(k) for k in ("access_token", "refresh_token")}

    def post(self, path, cookies, body=None):
        status, payload, _ = http(self.url, "POST", path, cookies, body)
        return status, payload


def prepare(E, url):
    users = json.loads(E.sh(["docker", "exec", "-i", E.N["api"], "python", "-B", "-"], stdin=USERS_CODE).splitlines()[-1])
    s = Session(url)
    saved = {"users": users}
    for name in ("owner", "quiet"):
        status, saved[name] = s.login(users[name], "synthetic-probe-first")
        assert status == 200 and all(saved[name].values()), f"前の版のログイン {status}"
        assert s.me(saved[name]) == 200
    return saved


def check(E, url, label, saved):
    s, users, out = Session(url), saved["users"], {}
    first = "synthetic-probe-first"
    # 一度もログアウト・変更していない人の、前の版で作った通行証は、どの版でも続く
    out["quiet_old_access_continues"] = s.me(saved["quiet"]) == 200
    if label == "new":
        out["old_access_continues"] = s.me(saved["owner"]) == 200
        status, renewed = s.refresh(saved["owner"])
        out["old_refresh_continues"] = status == 200 and s.me(renewed) == 200
        out["old_refresh_cannot_be_reused"] = s.refresh(saved["owner"])[0] == 401
        out["no_plaintext_left"] = E.psql("select count(*) from refresh_tokens where token is not null") == "0"
        status, second = s.login(users["owner"], first)
        out["new_login"] = status == 200 and s.me(second) == 200
        out["logout"] = s.post("/api/auth/logout", renewed)[0] == 200
        out["logout_closes_every_device"] = [s.me(renewed), s.me(second), s.refresh(renewed)[0], s.refresh(second)[0]] == [401] * 4
        status, third = s.login(users["owner"], first)
        out["login_after_logout"] = status == 200 and s.me(third) == 200
        saved["revoked"] = second
        status, _ = s.post("/api/auth/password/change", third, {"current_password": first, "new_password": "synthetic-probe-second"})
        out["password_change"] = status == 200 and s.me(third) == 401 and s.login(users["owner"], first)[0] == 401
        status, fourth = s.login(users["owner"], "synthetic-probe-second")
        out["login_with_new_password"] = status == 200
        status, issued = s.post("/api/auth/password-reset/issue", fourth,
                                {"user_id": users["member"]["id"], "current_password": "synthetic-probe-second"})
        out["reset_issued"] = status == 200
        body = {"reset_token": (issued or {}).get("reset_token", ""), "new_password": "synthetic-probe-third"}
        out["reset_used_once"] = [s.post("/api/auth/password/reset", None, body)[0] for _ in range(2)] == [200, 401]
        out["reset_unknown_is_401"] = s.post("/api/auth/password/reset", None, dict(body, reset_token="unknown"))[0] == 401
        status, member = s.login(users["member"], "synthetic-probe-third")
        out["login_after_reset"] = status == 200 and s.me(member) == 200
        saved["new_version"] = fourth
    elif label == "rollback_kept":
        # 前の版が、移行の後の DB のまま動いている間（公開の戻しの途中）
        out["refresh_needs_login"] = s.refresh(saved["new_version"])[0] == 401
        status, saved["kept"] = s.login(users["owner"], "synthetic-probe-second")
        out["login"] = status == 200 and s.me(saved["kept"]) == 200
        status, saved["kept"] = s.refresh(saved["kept"])
        out["refresh_after_login"] = status == 200 and s.me(saved["kept"]) == 200
    elif label == "rollback_downgraded":
        # 同じ前の版の API のまま、DB を下げた後
        out["access_continues"] = s.me(saved["kept"]) == 200
        status, saved["kept"] = s.refresh(saved["kept"])
        out["refresh_continues"] = status == 200 and s.me(saved["kept"]) == 200
        status, again = s.login(users["owner"], "synthetic-probe-second")
        out["login"] = status == 200 and s.me(again) == 200
    elif label == "rollback":
        out["refresh_needs_login"] = s.refresh(saved["new_version"])[0] == 401 and s.refresh(saved["quiet"])[0] == 401
        status, again = s.login(users["owner"], "synthetic-probe-second")
        out["login"] = status == 200 and s.me(again) == 200
        status, renewed = s.refresh(again)
        out["refresh_after_login"] = status == 200
        status, saved["late"] = s.login(users["late"], first)
        out["late_login"] = status == 200
    else:
        status, renewed = s.refresh(saved["late"])
        out["session_made_during_rollback_continues"] = s.me(saved["late"]) == 200 and status == 200 and s.me(renewed) == 200
        out["revoked_does_not_come_back"] = s.me(saved["revoked"]) == 401 and s.refresh(saved["revoked"])[0] == 401
        out["generation_kept"] = s.me(saved["new_version"]) == 200
        out["quiet_refresh_after_rollback_needs_login"] = s.refresh(saved["quiet"])[0] == 401
        status, again = s.login(users["owner"], "synthetic-probe-second")
        out["login"] = status == 200 and s.me(again) == 200
    return out
