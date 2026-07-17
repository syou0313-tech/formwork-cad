"""セキュリティ第2弾の回帰テスト（2026-06-11）

固定する仕様:
1. レートリミッタ: SlowAPIMiddleware 登録により login 10回/分/IP が実際に発火する
   （旧実装は Limiter 生成のみでミドルウェア未登録＝一度も発火しなかった）
2. リフレッシュトークン: HttpOnly Cookie から読取・ローテーション・logout で DB 失効
   （旧実装はクエリパラメータ宣言で Cookie を読まず、構造的に死んでいた）
3. admin API: /admin/users・/admin/stats は自組織スコープ
4. ai-agent: restore/preview の組織スコープ・ロック部材の復元拒否
"""
from uuid import uuid4

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.ai_agent_api import create_snapshot
from src.core.rate_limit import limiter
from src.core.security import create_access_token, get_password_hash
from src.db.models import Floor, Member, Organization, Project, User


# ============================================================
# Fixtures（admin ロール）
# ============================================================

@pytest_asyncio.fixture
async def admin_user(async_db_session: AsyncSession, test_organization: Organization) -> User:
    user = User(
        id=uuid4(),
        organization_id=test_organization.id,
        email=f"admin-{uuid4()}@test.com",
        hashed_password=get_password_hash("password123"),
        full_name="テスト管理者",
        role="admin",
    )
    async_db_session.add(user)
    await async_db_session.commit()
    await async_db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def other_admin_user(async_db_session: AsyncSession, other_organization: Organization) -> User:
    user = User(
        id=uuid4(),
        organization_id=other_organization.id,
        email=f"other-admin-{uuid4()}@other.com",
        hashed_password=get_password_hash("password123"),
        full_name="他社管理者",
        role="admin",
    )
    async_db_session.add(user)
    await async_db_session.commit()
    await async_db_session.refresh(user)
    return user


def _cookies_for(user: User) -> dict:
    return {"access_token": create_access_token(
        user_id=user.id, organization_id=user.organization_id, role=user.role,
    )}


async def _make_project_with_member(
    db: AsyncSession, org_id, user_id, *, locked: bool = False
) -> tuple[Project, Member]:
    project = Project(id=uuid4(), name="SEC-PJ", description="",
                      organization_id=org_id, created_by=user_id)
    db.add(project)
    await db.commit()
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add(floor)
    await db.commit()
    member = Member(
        id=uuid4(), floor_id=floor.id, name="C1", type="COL",
        width=0.6, height=2.85, depth=0.6,
        pos_x=0.0, pos_y=0.0, pos_z=1.425,
        is_locked=locked,
    )
    db.add(member)
    await db.commit()
    return project, member


# ============================================================
# 1. リフレッシュトークン（Cookie 読取・ローテーション・失効）
# ============================================================

class TestRefreshToken:

    async def test_refresh_without_cookie_401(self, client: AsyncClient):
        resp = await client.post("/api/auth/refresh")
        assert resp.status_code == 401

    async def test_refresh_with_cookie_rotates(self, client: AsyncClient, test_user: User):
        login = await client.post("/api/auth/login", json={
            "email": test_user.email, "password": "password123",
        })
        assert login.status_code == 200
        old_refresh = login.cookies.get("refresh_token")
        assert old_refresh

        resp = await client.post("/api/auth/refresh")
        assert resp.status_code == 200, resp.text
        new_refresh = resp.cookies.get("refresh_token")
        assert new_refresh and new_refresh != old_refresh, "リフレッシュトークンはローテーションされる"
        assert resp.cookies.get("access_token"), "新しいアクセストークンが発行される"

    async def test_old_refresh_token_revoked_after_rotation(self, client: AsyncClient, test_user: User):
        login = await client.post("/api/auth/login", json={
            "email": test_user.email, "password": "password123",
        })
        old_refresh = login.cookies.get("refresh_token")

        resp = await client.post("/api/auth/refresh")
        assert resp.status_code == 200

        # 旧トークンを再提示 → DB から失効済みで 401
        client.cookies.set("refresh_token", old_refresh)
        resp2 = await client.post("/api/auth/refresh")
        assert resp2.status_code == 401, "ローテーション後の旧トークンは使えない"

    async def test_logout_revokes_refresh_token(self, client: AsyncClient, test_user: User):
        login = await client.post("/api/auth/login", json={
            "email": test_user.email, "password": "password123",
        })
        refresh = login.cookies.get("refresh_token")

        resp = await client.post("/api/auth/logout")
        assert resp.status_code == 200

        client.cookies.set("refresh_token", refresh)
        resp2 = await client.post("/api/auth/refresh")
        assert resp2.status_code == 401, "logout したリフレッシュトークンは DB から失効される"


# ============================================================
# 2. レートリミッタ（login 10回/分/IP）
# ============================================================

class TestRateLimit:

    async def test_login_rate_limited_after_10_attempts(self, client: AsyncClient):
        limiter.enabled = True
        try:
            for i in range(10):
                resp = await client.post("/api/auth/login", json={
                    "email": "nobody@example.com", "password": "wrong",
                })
                assert resp.status_code == 401, f"{i + 1}回目は通常の認証失敗"
            resp = await client.post("/api/auth/login", json={
                "email": "nobody@example.com", "password": "wrong",
            })
            assert resp.status_code == 429, "11回目はレート制限で遮断される"
        finally:
            limiter.enabled = False
            limiter.reset()


# ============================================================
# 3. admin API の組織スコープ
# ============================================================

class TestAdminOrgScope:

    async def test_admin_users_scoped_to_own_org(
        self, client: AsyncClient, admin_user: User, other_admin_user: User,
    ):
        client.cookies.update(_cookies_for(admin_user))
        resp = await client.get("/api/admin/users")
        assert resp.status_code == 200
        emails = [u["email"] for u in resp.json()]
        assert admin_user.email in emails
        assert other_admin_user.email not in emails, "他組織のユーザーは見えない"

    async def test_admin_stats_scoped_to_own_org(
        self, client: AsyncClient, admin_user: User, other_admin_user: User,
    ):
        client.cookies.update(_cookies_for(admin_user))
        resp = await client.get("/api/admin/stats")
        assert resp.status_code == 200
        # 自組織のユーザーは admin_user のみ（other_admin_user は数えない）
        assert resp.json()["total_users"] == 1

    async def test_admin_users_requires_admin_role(self, client: AsyncClient, test_member_user: User):
        # member は admin 未満 → 403（owner は admin 以上のため許可・別テストで確認）
        client.cookies.update(_cookies_for(test_member_user))
        resp = await client.get("/api/admin/users")
        assert resp.status_code == 403

    async def test_owner_can_access_admin(self, client: AsyncClient, test_user: User):
        """owner（最上位ロール）は管理画面に入れる（2026-06-12 require_admin 階層化）。
        檀社長の owner アカウントが AI設定に到達できることの担保"""
        client.cookies.update(_cookies_for(test_user))  # role=owner
        resp = await client.get("/api/admin/ai-config")
        assert resp.status_code == 200


# ============================================================
# 4. ai-agent restore / preview の組織スコープとロック保護
# ============================================================

class TestAiAgentScope:

    async def test_restore_cross_org_404(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_user: User, other_user: User, other_organization: Organization,
    ):
        # 他組織（org B）のプロジェクト・部材・スナップショット
        project, member = await _make_project_with_member(
            async_db_session, other_organization.id, other_user.id,
        )
        snapshot_id = await create_snapshot(async_db_session, member.id, other_user.id, project.id)

        # org A ユーザーが復元を試みる → 404（存在も明かさない）
        client.cookies.update(_cookies_for(test_user))
        resp = await client.post(f"/api/ai-agent/restore/{snapshot_id}")
        assert resp.status_code == 404, "他組織のスナップショットは復元できない"

    async def test_restore_locked_member_409(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_user: User, test_organization: Organization,
    ):
        project, member = await _make_project_with_member(
            async_db_session, test_organization.id, test_user.id, locked=True,
        )
        snapshot_id = await create_snapshot(async_db_session, member.id, test_user.id, project.id)

        client.cookies.update(_cookies_for(test_user))
        resp = await client.post(f"/api/ai-agent/restore/{snapshot_id}")
        assert resp.status_code == 409, "ロック済み（人間確定）部材は復元拒否"

    async def test_restore_own_org_success(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_user: User, test_organization: Organization,
    ):
        project, member = await _make_project_with_member(
            async_db_session, test_organization.id, test_user.id,
        )
        snapshot_id = await create_snapshot(async_db_session, member.id, test_user.id, project.id)

        # スナップショット後に寸法を変更 → 復元で戻ること
        await async_db_session.execute(
            text("UPDATE members SET height = 9.99 WHERE id = :mid"), {"mid": str(member.id)}
        )
        await async_db_session.commit()

        client.cookies.update(_cookies_for(test_user))
        resp = await client.post(f"/api/ai-agent/restore/{snapshot_id}")
        assert resp.status_code == 200, resp.text

        row = (await async_db_session.execute(
            text("SELECT height FROM members WHERE id = :mid"), {"mid": str(member.id)}
        )).first()
        assert abs(float(row[0]) - 2.85) < 0.001, "スナップショット時点の寸法へ復元される"

    async def test_preview_cross_org_404(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_user: User, other_user: User, other_organization: Organization,
    ):
        project, _ = await _make_project_with_member(
            async_db_session, other_organization.id, other_user.id,
        )
        client.cookies.update(_cookies_for(test_user))
        resp = await client.post(
            f"/api/ai-agent/preview?project_id={project.id}",
            json={"instruction": "C1の高さを3mに変更して"},
        )
        assert resp.status_code == 404, "他組織プロジェクトへの AI 操作起点を遮断"

    async def test_viewer_role_cannot_use_ai_agent(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_user: User, test_organization: Organization,
    ):
        """敵対レビュー指摘: 閲覧専用ロールが AI 経由で部材を書き換える権限昇格の遮断"""
        viewer = User(
            id=uuid4(), organization_id=test_organization.id,
            email=f"viewer-{uuid4()}@test.com",
            hashed_password=get_password_hash("password123"),
            full_name="閲覧者", role="viewer",
        )
        async_db_session.add(viewer)
        await async_db_session.commit()

        project, member = await _make_project_with_member(
            async_db_session, test_organization.id, test_user.id,
        )
        snapshot_id = await create_snapshot(async_db_session, member.id, test_user.id, project.id)

        client.cookies.update(_cookies_for(viewer))
        preview = await client.post(
            f"/api/ai-agent/preview?project_id={project.id}",
            json={"instruction": "C1の高さを3mに変更して"},
        )
        assert preview.status_code == 403, "viewer は preview から遮断（members API と同一基準）"
        execute = await client.post(
            "/api/ai-agent/execute", json={"confirmation_token": "dummy"},
        )
        assert execute.status_code == 403
        restore = await client.post(f"/api/ai-agent/restore/{snapshot_id}")
        assert restore.status_code == 403


# ============================================================
# 5. レートリミッタの鍵関数（プロキシ経由の単一バケット化防止）
# ============================================================

from types import SimpleNamespace  # noqa: E402

from src.core.rate_limit import client_ip_key  # noqa: E402


class TestClientIpKey:
    """敵対レビュー指摘: Next.js rewrite 経由で全ユーザーが frontend コンテナの
    単一IPに集約され、login 10/min が全員共有になる問題の鍵関数を固定"""

    def _req(self, peer: str, xff: str | None):
        headers = {"x-forwarded-for": xff} if xff else {}
        return SimpleNamespace(client=SimpleNamespace(host=peer), headers=headers)

    def test_private_peer_uses_xff_first(self):
        """信頼プロキシ（dockerネット内）経由は XFF 先頭＝実クライアントを鍵にする"""
        req = self._req("172.19.0.7", "203.0.113.10, 172.19.0.9")
        assert client_ip_key(req) == "203.0.113.10"

    def test_public_peer_ignores_xff(self):
        """直接アクセスの XFF は偽装可能なので無視して peer を使う

        注: TEST-NET 等の文書用レンジは ipaddress が private 扱いするため、
        実在のグローバルIP（8.8.8.8）で検証する
        """
        req = self._req("8.8.8.8", "1.2.3.4")
        assert client_ip_key(req) == "8.8.8.8"

    def test_no_xff_uses_peer(self):
        req = self._req("172.19.0.1", None)
        assert client_ip_key(req) == "172.19.0.1"
