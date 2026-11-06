"""セキュリティ第2弾の回帰テスト（2026-06-11）

固定する仕様:
1. レートリミッタ: SlowAPIMiddleware 登録により login 10回/分/IP が実際に発火する
   （旧実装は Limiter 生成のみでミドルウェア未登録＝一度も発火しなかった）
2. リフレッシュトークン: HttpOnly Cookie から読取・ローテーション・logout で DB 失効
   （旧実装はクエリパラメータ宣言で Cookie を読まず、構造的に死んでいた）
3. admin API: /admin/users・/admin/stats は自組織スコープ
4. ai-agent: restore/preview の組織スコープ・ロック部材の復元拒否
5. レートリミッタの鍵関数がプロキシ経由でも実クライアント単位で効く

2026-08-01 追加（製品監査 critical）:
6. 操作ログ API: 履歴取得・undo は自組織のプロジェクトのみ（他組織は 404 かつ無改変）
7. 網羅チェック: project_id を受ける全ルートが組織依存を持つ（新しい漏れの再発防止）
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
            body = resp.json()
            assert body["error"]["code"] == "RATE_LIMITED"
            assert "1 分ほど待って" in body["error"]["message"]
            assert "Rate limit" not in resp.text
        finally:
            limiter.enabled = False
            limiter.reset()

    async def test_login_failures_are_also_counted_per_email(self, client: AsyncClient):
        """接続元を変えても同じアドレスへの総当たりは止まる。別のアドレスは巻き込まない"""
        limiter.enabled = True
        try:
            # 1 つの接続元の枠（10 回/分）だけでは本人を締め出せない
            for _ in range(10):
                rate_limit.record_login_failure("Target@Example.com ")
            assert not rate_limit.login_email_blocked("target@example.com")
            for _ in range(10):
                rate_limit.record_login_failure("Target@Example.com ")
            blocked = await client.post("/api/auth/login", json={
                "email": "target@example.com", "password": "wrong",
            })
            assert blocked.status_code == 429, blocked.text
            assert "1分ほど待って" in blocked.text
            other = await client.post("/api/auth/login", json={
                "email": "other@example.com", "password": "wrong",
            })
            assert other.status_code == 401, other.text
        finally:
            limiter.enabled = False
            limiter.reset()

    async def test_default_limit_through_middleware_has_same_shape(
        self, client: AsyncClient, monkeypatch,
    ):
        """デコレータの無い経路は SlowAPIMiddleware が同期で処理する。そこでも同じ形か"""
        from slowapi.wrappers import LimitGroup

        monkeypatch.setattr(limiter, "_default_limits", [
            LimitGroup("2/minute", limiter._key_func, None, False, None, None, None, 1, False),
        ])
        limiter.enabled = True
        limiter.reset()
        try:
            statuses = []
            last = None
            for _ in range(3):
                last = await client.get("/api/auth/me")
                statuses.append(last.status_code)
            assert statuses[-1] == 429, statuses
            assert last.json()["error"]["code"] == "RATE_LIMITED"
            assert "1 分ほど待って" in last.json()["error"]["message"]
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

from src.config import settings  # noqa: E402
from src.core import rate_limit  # noqa: E402
from src.core.rate_limit import client_ip_key  # noqa: E402


class TestClientIpKey:
    """敵対レビュー指摘: Next.js rewrite 経由で全ユーザーが frontend コンテナの
    単一IPに集約され、login 10/min が全員共有になる問題の鍵関数を固定"""

    def _req(self, peer: str, xff: str | None):
        headers = {"x-forwarded-for": xff} if xff else {}
        return SimpleNamespace(client=SimpleNamespace(host=peer), headers=headers)

    def test_right_end_is_the_client_behind_one_relay(self, monkeypatch):
        """ngrok が右端に足した値だけを使う。利用者が書いた左側では枠が増えない"""
        monkeypatch.setattr(settings, "RATE_LIMIT_TRUSTED_PROXY_HOST", "")
        assert client_ip_key(self._req("172.19.0.7", "198.51.100.1, 203.0.113.10")) == "203.0.113.10"
        assert client_ip_key(self._req("172.19.0.7", "198.51.100.2, 203.0.113.10")) == "203.0.113.10"

    def test_hops_are_counted_from_the_right(self, monkeypatch):
        monkeypatch.setattr(settings, "RATE_LIMIT_TRUSTED_PROXY_HOST", "")
        monkeypatch.setattr(settings, "RATE_LIMIT_TRUSTED_PROXY_HOPS", 2)
        assert client_ip_key(self._req("172.19.0.7", "198.51.100.1, 203.0.113.10, 10.0.0.5")) == "203.0.113.10"
        # 段数より少ない見出しは中継を通っていないので読まない
        assert client_ip_key(self._req("172.19.0.7", "203.0.113.10")) == "172.19.0.7"

    def test_zero_hops_never_reads_the_header(self, monkeypatch):
        monkeypatch.setattr(settings, "RATE_LIMIT_TRUSTED_PROXY_HOST", "")
        monkeypatch.setattr(settings, "RATE_LIMIT_TRUSTED_PROXY_HOPS", 0)
        assert client_ip_key(self._req("172.19.0.7", "203.0.113.10")) == "172.19.0.7"

    def test_only_the_named_relay_is_trusted(self, monkeypatch):
        """公開ポートへ直接届いた要求（接続元が別のプライベート IP）は見出しで枠を増やせない"""
        monkeypatch.setattr(settings, "RATE_LIMIT_TRUSTED_PROXY_HOST", "frontend")
        monkeypatch.setattr(rate_limit, "_resolve_proxy_host", lambda host: "172.19.0.7")
        assert client_ip_key(self._req("172.19.0.7", "203.0.113.10")) == "203.0.113.10"
        assert client_ip_key(self._req("172.19.0.1", "203.0.113.10")) == "172.19.0.1"
        assert client_ip_key(self._req("172.19.0.1", "203.0.113.11")) == "172.19.0.1"

    def test_garbage_in_the_header_does_not_make_a_new_bucket(self, monkeypatch):
        monkeypatch.setattr(settings, "RATE_LIMIT_TRUSTED_PROXY_HOST", "")
        assert client_ip_key(self._req("172.19.0.7", "not-an-ip")) == "172.19.0.7"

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


# ============================================================
# 6. 操作ログ API の組織スコープ（2026-08-01 製品監査 critical）
# ============================================================

import json  # noqa: E402

from src.services.operation_log_service import log_operation  # noqa: E402


async def _make_update_log(
    db: AsyncSession, user_id, project_id, member_id, *, old_value: dict, new_value: dict
) -> None:
    """undo 対象になる UPDATE ログを1件用意する

    log_operation() は JSONB 列に dict をそのまま渡すため asyncpg が DataError で落ちる
    （2026-08-01 実測・本テストのスコープ外の既知バグ）。テーブル生成と行の挿入は
    本番と同じサービスに任せ、JSON 列だけ ::jsonb キャストで後入れする。
    """
    await log_operation(
        db, user_id=user_id, project_id=project_id, action_type="UPDATE",
        target_table="members", target_id=member_id, target_name="C1",
    )
    await db.execute(text("""
        UPDATE operation_logs
        SET old_value = CAST(:old AS jsonb), new_value = CAST(:new AS jsonb)
        WHERE project_id = :pid
    """), {"old": json.dumps(old_value), "new": json.dumps(new_value), "pid": str(project_id)})
    await db.commit()


async def _members_fingerprint(db: AsyncSession, project_id) -> str:
    """プロジェクト配下の部材全行の指紋。1行でも変わればハッシュが変わる"""
    row = (await db.execute(text("""
        SELECT md5(COALESCE(string_agg(
                   m.id::text || m.name || m.width::text || m.depth::text || m.height::text,
                   ',' ORDER BY m.id), ''))
        FROM members m JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :pid
    """), {"pid": str(project_id)})).first()
    return row[0]


class TestOperationLogOrgScope:
    """固定する仕様: /api/operation-logs は自組織のプロジェクトしか触れない

    旧実装は project_id を無検証で受けていたため、認証さえ通れば
    他組織の操作履歴の閲覧と、undo 経由での他組織部材の書き換えができた。
    """

    async def test_get_logs_cross_org_404(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_user: User, other_user: User, other_organization: Organization,
    ):
        """他組織プロジェクトの操作履歴は 404（存在も明かさない）"""
        project, member = await _make_project_with_member(
            async_db_session, other_organization.id, other_user.id,
        )
        await _make_update_log(
            async_db_session, other_user.id, project.id, member.id,
            old_value={"height": 2.85}, new_value={"height": 9.99},
        )

        client.cookies.update(_cookies_for(test_user))
        resp = await client.get(f"/api/operation-logs?project_id={project.id}")
        assert resp.status_code == 404, "他組織の操作履歴は読めない"

    async def test_undo_cross_org_404_and_no_write(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_user: User, other_user: User, other_organization: Organization,
    ):
        """他組織プロジェクトの undo は 404 かつ部材が1行も変わらない

        404 を返すだけでなく「DB に触っていない」ことまで固定する
        （検証を UPDATE の後ろに置く実装では 404 でも書き換わってしまうため）
        """
        project, member = await _make_project_with_member(
            async_db_session, other_organization.id, other_user.id,
        )
        await async_db_session.execute(
            text("UPDATE members SET height = 9.99 WHERE id = :mid"), {"mid": str(member.id)}
        )
        await async_db_session.commit()
        await _make_update_log(
            async_db_session, other_user.id, project.id, member.id,
            old_value={"height": 2.85}, new_value={"height": 9.99},
        )
        before = await _members_fingerprint(async_db_session, project.id)

        client.cookies.update(_cookies_for(test_user))
        resp = await client.post(f"/api/operation-logs/undo?project_id={project.id}")
        assert resp.status_code == 404, "他組織プロジェクトの undo は遮断"

        after = await _members_fingerprint(async_db_session, project.id)
        assert after == before, "他組織の部材は1行も書き換わらない"

        log_count = (await async_db_session.execute(
            text("SELECT count(*) FROM operation_logs WHERE project_id = :pid"),
            {"pid": str(project.id)},
        )).scalar()
        assert log_count == 1, "他組織の操作ログも削除されない"

    async def test_own_org_undo_still_works(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_user: User, test_organization: Organization,
    ):
        """自組織のプロジェクトなら従来どおり undo できる（正常系の非破壊）"""
        project, member = await _make_project_with_member(
            async_db_session, test_organization.id, test_user.id,
        )
        await async_db_session.execute(
            text("UPDATE members SET height = 9.99 WHERE id = :mid"), {"mid": str(member.id)}
        )
        await async_db_session.commit()
        await _make_update_log(
            async_db_session, test_user.id, project.id, member.id,
            old_value={"height": 2.85}, new_value={"height": 9.99},
        )

        client.cookies.update(_cookies_for(test_user))
        logs = await client.get(f"/api/operation-logs?project_id={project.id}")
        assert logs.status_code == 200, logs.text
        assert len(logs.json()) == 1

        resp = await client.post(f"/api/operation-logs/undo?project_id={project.id}")
        assert resp.status_code == 200, resp.text
        assert resp.json()["success"] is True

        height = (await async_db_session.execute(
            text("SELECT height FROM members WHERE id = :mid"), {"mid": str(member.id)}
        )).scalar()
        assert abs(float(height) - 2.85) < 0.001, "old_value の寸法へ戻る"


# ============================================================
# 7. 網羅チェック: project_id を受ける全ルートが組織依存を持つ
# ============================================================

from fastapi.routing import APIRoute  # noqa: E402

from src.api.deps import get_current_org_id  # noqa: E402
from src.main import app  # noqa: E402

# 組織検証を免除するルート。除外は必ず理由を書く（空 = 例外なし）
# 書式: ("METHOD", "/api/path")
#
# ここに載せる＝「組織検証が無いことを承知のうえで許容している」という宣言。
# 追加するときは必ず理由と、なぜ許容できるのかを書くこと。
_ORG_SCOPE_EXEMPT: dict[tuple[str, str], str] = {
    # 2026-08-03 段階5 で空になった。
    #
    # ここには spatial-calc の task 系2本
    #   GET  /api/spatial-calc/tasks/{task_id}
    #   POST /api/spatial-calc/tasks/{task_id}/cancel
    # が「BackgroundTask に organization_id 列が無いので辿れない／タスクIDは UUID で
    # 推測困難だから許容」という理由で載っていた（2026-08-01 明示化の負債）。
    #
    # 段階5 の実測でその許容が成り立たないことが分かった:
    # A社のトークンで B社の RUNNING タスクへ cancel を撃つと 200「中止しました」が返り、
    # DB の行が RUNNING → FAILED / error='cancelled by user' に変わった
    # ＝ **他社の取込・積算を黙って止められた**。タスクIDは 202 応答・画面のポーリングURL・
    # ログに出るので、推測困難性は防御になっていない。
    # migration 20260803_bg_task_org で organization_id を足し、両ルートを絞って解消した。
    # 再発検知は tests/test_org_scope.py::TestBackgroundTaskIsolation。
}


def _flatten_dependency_calls(dependant, acc: set | None = None) -> set:
    """ルートの依存関係ツリーを平坦化して呼び出し可能オブジェクトを集める"""
    acc = acc if acc is not None else set()
    for sub in dependant.dependencies:
        if sub.call is not None:
            acc.add(sub.call)
        _flatten_dependency_calls(sub, acc)
    return acc


def _routes_taking_any_id(only_project: bool = False) -> list[tuple[str, str, APIRoute]]:
    """識別子（*_id）をパス/クエリ/ボディで受ける全ルートを列挙する

    project_id だけを見ていると、member_id / floor_id / task_id しか受けない
    新しいルートが組織検証なしで追加されても網に掛からない
    （実際 spatial-calc の task_id 系2本が漏れていた）。
    識別子全般へ広げ、例外は _ORG_SCOPE_EXEMPT に理由付きで載せる方針にする。
    """
    found: list[tuple[str, str, APIRoute]] = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        param_names = {
            p.name for p in route.dependant.path_params + route.dependant.query_params
        }
        if route.body_field is not None:
            model_fields = getattr(route.body_field.type_, "model_fields", None) or {}
            param_names |= set(model_fields.keys())
        if only_project:
            if "project_id" not in param_names:
                continue
        elif not any(n.endswith("_id") for n in param_names):
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            found.append((method, route.path, route))
    return found


class TestAllProjectRoutesAreOrgScoped:
    """固定する仕様: project_id を受けるルートは必ず組織依存 (get_current_org_id) を持つ

    個別 API の見落とし（operation_log がまさにそれだった）を、
    新しい API が増えた時点で機械的に検知するための網羅テスト。
    """

    def test_every_id_taking_route_depends_on_org_id(self):
        """識別子を受ける全ルートに組織検証があること（例外は理由付きで明示）"""
        violations = [
            f"{method} {path}"
            for method, path, route in _routes_taking_any_id()
            if get_current_org_id not in _flatten_dependency_calls(route.dependant)
            and (method, path) not in _ORG_SCOPE_EXEMPT
        ]
        assert not violations, (
            "識別子を受けるのに組織検証がないルート（他組織のデータに触れる恐れ）: "
            + ", ".join(sorted(violations))
            + "\n組織検証を入れるか、理由を書いて _ORG_SCOPE_EXEMPT に載せること"
        )

    def test_exempt_list_has_no_stale_entries(self):
        """免除リストに、もう存在しないルートや実は組織検証済みのルートが残っていないこと

        免除は「承知のうえで許容している」宣言なので、
        解消されたのに載りっぱなしだと実態と食い違う。
        """
        actual = {(m, p) for m, p, _ in _routes_taking_any_id()}
        stale = [f"{m} {p}" for (m, p) in _ORG_SCOPE_EXEMPT if (m, p) not in actual]
        assert not stale, f"存在しないルートが免除リストに残っている: {stale}"

        now_scoped = [
            f"{m} {p}"
            for m, p, route in _routes_taking_any_id()
            if (m, p) in _ORG_SCOPE_EXEMPT
            and get_current_org_id in _flatten_dependency_calls(route.dependant)
        ]
        assert not now_scoped, (
            "組織検証が入ったのに免除リストに残っている（負債が解消済み）: "
            + ", ".join(now_scoped)
        )

    def test_scan_actually_finds_routes(self):
        """走査が0件に空振りして「常に緑」になっていないことの担保"""
        assert len(_routes_taking_any_id(only_project=True)) >= 30
        assert len(_routes_taking_any_id()) >= 60
