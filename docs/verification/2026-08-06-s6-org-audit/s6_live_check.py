"""S6 実測: dev 実機で案件削除 → org_audit_logs に証跡が残ることを確認

backend コンテナ内で実行する（uvicorn は再起動済みであること）。
demo ユーザーのパスワードは不明のため、トークンを直接鋳造して API を叩く
（dev 検証専用・本番では行わない）。
"""
import asyncio

import httpx


async def main():
    from sqlalchemy import select
    from src.core.security import create_access_token
    from src.db.models import User
    from src.db.session import async_session_maker

    async with async_session_maker() as db:
        demo = (await db.execute(
            select(User).where(User.email == "demo@example.com"))).scalar_one()
        token = create_access_token(
            user_id=demo.id,
            organization_id=demo.organization_id,
            role=demo.role,
        )

    cookies = {"access_token": token}
    async with httpx.AsyncClient(base_url="http://localhost:8000",
                                 cookies=cookies, timeout=30) as ac:
        # 1. 使い捨て案件を作成
        r = await ac.post("/api/projects", json={
            "name": "S6実測_削除監査テスト", "description": "S6 検証用（削除される）"})
        r.raise_for_status()
        pid = r.json()["id"]
        print("created:", pid)

        # 2. 削除
        r = await ac.delete(f"/api/projects/{pid}")
        print("delete status:", r.status_code, r.json())

        # 3. 閲覧 API で確認
        r = await ac.get("/api/audit/organizations/audit-events")
        print("audit-events status:", r.status_code)
        data = r.json()
        print("total:", data["total"])
        mine = [e for e in data["events"] if e["project_id"] == pid]
        assert mine, "削除イベントが閲覧APIに出ていない"
        e = mine[0]
        print("event:", {k: e[k] for k in
                         ("action_type", "user_email", "project_name", "created_at")})
        print("counts:", e["detail"]["counts"])
        print("members_omitted:", e["detail"]["members_omitted"])


asyncio.run(main())
