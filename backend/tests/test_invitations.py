"""
招待API テスト
"""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.permissions import Role, can_assign_role
from src.core.security import generate_invitation_token, get_password_hash
from src.db.models import Invitation, Organization, User


class TestInvitationCreate:
    """招待作成テスト"""

    async def test_create_invitation_success(
        self, client: AsyncClient, test_user: User, auth_cookies: dict
    ):
        """招待作成成功（URLがレスポンスに含まれる）"""
        response = await client.post(
            "/api/invitations",
            cookies=auth_cookies,
            json={
                "email": "newuser@test.com",
                "role": "member",
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert data["email"] == "newuser@test.com"
        assert data["role"] == "member"
        assert "invitation_link" in data  # UX要件: URLがレスポンスに含まれる
        assert "expires_at" in data

    async def test_create_invitation_admin_only(
        self, client: AsyncClient, member_auth_cookies: dict
    ):
        """管理者のみ招待作成可能"""
        response = await client.post(
            "/api/invitations",
            cookies=member_auth_cookies,
            json={
                "email": "newuser@test.com",
                "role": "member",
            }
        )

        # memberは招待作成不可
        assert response.status_code == 403


class TestInvitationVerify:
    """招待検証テスト"""

    @pytest.fixture
    async def valid_invitation(
        self, async_db_session: AsyncSession, test_organization: Organization, test_user: User
    ) -> Invitation:
        """有効な招待"""
        from datetime import datetime, timedelta

        invitation = Invitation(
            id=uuid4(),
            organization_id=test_organization.id,
            email="invited@test.com",
            role="member",
            token=generate_invitation_token(),
            invited_by=test_user.id,
            expires_at=datetime.utcnow() + timedelta(hours=24),
        )
        async_db_session.add(invitation)
        await async_db_session.commit()
        await async_db_session.refresh(invitation)
        return invitation

    @pytest.fixture
    async def expired_invitation(
        self, async_db_session: AsyncSession, test_organization: Organization, test_user: User
    ) -> Invitation:
        """期限切れ招待"""
        from datetime import datetime, timedelta

        invitation = Invitation(
            id=uuid4(),
            organization_id=test_organization.id,
            email="expired@test.com",
            role="member",
            token=generate_invitation_token(),
            invited_by=test_user.id,
            expires_at=datetime.utcnow() - timedelta(hours=1),  # 過去
        )
        async_db_session.add(invitation)
        await async_db_session.commit()
        await async_db_session.refresh(invitation)
        return invitation

    async def test_verify_valid_invitation(
        self, client: AsyncClient, valid_invitation: Invitation
    ):
        """有効な招待の検証成功"""
        response = await client.get(
            f"/api/invitations/verify/{valid_invitation.token}"
        )

        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is True
        assert data["email"] == "invited@test.com"

    async def test_verify_expired_invitation(
        self, client: AsyncClient, expired_invitation: Invitation
    ):
        """期限切れ招待は無効"""
        response = await client.get(
            f"/api/invitations/verify/{expired_invitation.token}"
        )

        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is False

    async def test_verify_nonexistent_invitation(self, client: AsyncClient):
        """存在しない招待"""
        response = await client.get(
            "/api/invitations/verify/nonexistent_token"
        )

        assert response.status_code == 200
        data = response.json()
        assert data["valid"] is False


class TestInvitationAccept:
    """招待受諾テスト"""

    @pytest.fixture
    async def valid_invitation(
        self, async_db_session: AsyncSession, test_organization: Organization, test_user: User
    ) -> Invitation:
        """有効な招待"""
        from datetime import datetime, timedelta

        invitation = Invitation(
            id=uuid4(),
            organization_id=test_organization.id,
            email="accept@test.com",
            role="member",
            token=generate_invitation_token(),
            invited_by=test_user.id,
            expires_at=datetime.utcnow() + timedelta(hours=24),
        )
        async_db_session.add(invitation)
        await async_db_session.commit()
        await async_db_session.refresh(invitation)
        return invitation

    async def test_accept_invitation_success(
        self, client: AsyncClient, valid_invitation: Invitation
    ):
        """招待受諾成功"""
        response = await client.post(
            "/api/invitations/accept",
            json={
                "token": valid_invitation.token,
                "password": "newpassword123",
                "full_name": "新規ユーザー",
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "access_token" in response.cookies  # 自動ログイン

    async def test_accept_invitation_twice(
        self, client: AsyncClient, valid_invitation: Invitation
    ):
        """同じ招待を2回受諾できない"""
        # 1回目
        await client.post(
            "/api/invitations/accept",
            json={
                "token": valid_invitation.token,
                "password": "newpassword123",
                "full_name": "ユーザー1",
            }
        )

        # 2回目
        response = await client.post(
            "/api/invitations/accept",
            json={
                "token": valid_invitation.token,
                "password": "anotherpassword",
                "full_name": "ユーザー2",
            }
        )

        assert response.status_code == 400  # 使用済み


# ============================================================
# 2社目投入の前提: メールアドレスの一意性（2026-08-03 段階5-1）
# ============================================================
#
# 直している不具合（実測で再現済み）:
#     users.email に一意制約が無かったため、同じメールを2社目に招待すると
#     users に2行入り、ログインの scalar_one_or_none() が MultipleResultsFound を
#     投げて 500 になっていた。**重複した双方のユーザーがログイン不能**になる。
#
# ここで機械確認すること:
#     1. DB が同一メールの2行目を拒否する（アプリの if を消しても守られる）
#     2. 2社目からの同一メール招待が、人が読める理由で拒否される
#     3. 拒否して終わりにしない ＝ 所属を移す導線が実際に機能する
#     4. 移行スクリプトは重複を見つけたら消さずに一覧を出して止まる


async def _make_org(db: AsyncSession, name: str) -> Organization:
    org = Organization(id=uuid4(), name=name, slug=f"{name}-{uuid4()}")
    db.add(org)
    await db.commit()
    await db.refresh(org)
    return org


async def _make_user(db: AsyncSession, org: Organization, email: str,
                     role: str = "owner", password: str = "password123",
                     is_active: bool = True) -> User:
    user = User(
        id=uuid4(),
        organization_id=org.id,
        email=email,
        hashed_password=get_password_hash(password),
        full_name="既存ユーザー",
        role=role,
        is_active=is_active,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


def _message(resp) -> str:
    """エラー本文を取り出す

    このアプリの HTTPException は `src/core/error_handlers.py` が
    `{"error": {"code", "message", "details"}}` へ変換して返す（`detail` は無い）。
    素の FastAPI 形式で返る経路（バリデーション等）も拾えるようにしておく。
    """
    body = resp.json()
    if isinstance(body, dict):
        if isinstance(body.get("error"), dict):
            return str(body["error"].get("message", ""))
        if "detail" in body:
            return str(body["detail"])
    return str(body)


def _auth_cookies_for(user: User) -> dict:
    from src.core.security import create_access_token
    return {"access_token": create_access_token(
        user_id=user.id, organization_id=user.organization_id, role=user.role)}


class TestEmailUniqueConstraint:
    """users.email の一意制約（DB 側の最後の砦）"""

    async def test_second_user_with_same_email_is_rejected_by_db(
        self, async_db_session: AsyncSession
    ):
        """同じメールの2人目は DB が拒否する（アプリの検証に依存しない）"""
        email = f"same-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        await _make_user(async_db_session, org_a, email)

        with pytest.raises(IntegrityError) as exc_info:
            await _make_user(async_db_session, org_b, email)
        # どの制約で落ちたかを API 側が判定できる名前になっていること
        assert "uq_users_email" in str(exc_info.value)
        await async_db_session.rollback()

    async def test_login_stays_usable_for_single_account(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """一意制約を入れてもログインは従来どおり通る（回帰確認）"""
        email = f"solo-{uuid4()}@test.com"
        org = await _make_org(async_db_session, "単独社")
        await _make_user(async_db_session, org, email)

        resp = await client.post("/api/auth/login",
                                 json={"email": email, "password": "password123"})
        assert resp.status_code == 200


class TestCrossOrganizationInvitation:
    """2社目に同じメールを招待したときの挙動"""

    async def test_invite_existing_other_org_email_is_rejected_clearly(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """他社に居るメールへの通常招待は 409。理由と対処が本文に書いてある"""
        email = f"tenshoku-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        await _make_user(async_db_session, org_a, email)
        admin_b = await _make_user(async_db_session, org_b,
                                   f"admin-{uuid4()}@b.com", role="owner")

        resp = await client.post("/api/invitations",
                                 cookies=_auth_cookies_for(admin_b),
                                 json={"email": email, "role": "member"})

        assert resp.status_code == 409
        detail = _message(resp)
        # 「拒否されました」だけで終わらせない: 次に何をすればよいか書いてあること
        assert "所属を移す" in detail
        assert "allow_transfer" in detail
        assert "別のメールアドレス" in detail
        # 相手の組織名は漏らさない
        assert "A社" not in detail

    async def test_invite_same_email_in_own_org_is_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """自社に既に居るメールは従来どおり拒否（メッセージは自社向け）"""
        org = await _make_org(async_db_session, "自社")
        admin = await _make_user(async_db_session, org, f"a-{uuid4()}@x.com")
        member_email = f"m-{uuid4()}@x.com"
        await _make_user(async_db_session, org, member_email, role="member")

        resp = await client.post("/api/invitations",
                                 cookies=_auth_cookies_for(admin),
                                 json={"email": member_email, "role": "member"})
        assert resp.status_code == 400
        assert "既に貴社に登録" in _message(resp)

    async def test_invite_is_case_insensitive(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """大文字小文字だけ違うメールも同一人物として扱う（二重アカウントを作らせない）"""
        local = f"case-{uuid4()}"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        await _make_user(async_db_session, org_a, f"{local}@test.com")
        admin_b = await _make_user(async_db_session, org_b, f"admin-{uuid4()}@b.com")

        resp = await client.post("/api/invitations",
                                 cookies=_auth_cookies_for(admin_b),
                                 json={"email": f"{local.upper()}@TEST.COM",
                                       "role": "member"})
        assert resp.status_code == 409

    async def test_pending_invitation_in_other_org_warns_but_does_not_block(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """他社が有効な招待を出していても招待は作れる。ただし黙って通さない

        仕様変更（2026-08-04 段階5-確定）:
            旧仕様は全組織スコープの 409 で拒否していた。実測すると
            **任意のテナントが任意のメールアドレスを全社的に招待不能にできた**:
              - 判定は「そのメールのユーザーが実在するか」を見ないので、
                まだ誰のアカウントも無いアドレスにも効く（＝アドレスの先取り占有）
              - 被害側は相手の招待を取り消せない（DELETE は organization_id で 404）
              - 加害側は期限前に貼り直せば無期限に占有できる
              - エラー本文が他社の招待の存在を明かし、採用動向の偵察にもなる
            受諾側に既に重複を弾く実装がある（accept の 409 と IntegrityError 捕捉）ので、
            併存を許して先着成立にし、後着が失敗し得ることは warning で伝える。
        """
        email = f"pending-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        admin_a = await _make_user(async_db_session, org_a, f"a-{uuid4()}@a.com")
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")

        async_db_session.add(Invitation(
            id=uuid4(), organization_id=org_a.id, email=email, role="member",
            token=generate_invitation_token(), invited_by=admin_a.id,
            expires_at=datetime.utcnow() + timedelta(hours=24),
        ))
        await async_db_session.commit()

        resp = await client.post("/api/invitations",
                                 cookies=_auth_cookies_for(admin_b),
                                 json={"email": email, "role": "member"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        # 「作れた」だけで終わらせない（黙って通す＝新しい沈黙）
        assert body.get("warning"), (
            "他社にも有効な招待がある状況で、管理者への警告が返っていません")
        assert "別の組織" in body["warning"]
        assert "先に承諾された方だけが成立" in body["warning"]
        # 相手が誰かは明かさない（他社の動向を読ませない）
        assert "A社" not in body["warning"]

    async def test_pending_invitation_in_own_org_still_blocks(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """自組織の重複招待は今までどおり拒否（作り直しなら先に取り消させる）"""
        email = f"dup-{uuid4()}@test.com"
        org = await _make_org(async_db_session, "A社")
        admin = await _make_user(async_db_session, org, f"a-{uuid4()}@a.com")
        async_db_session.add(Invitation(
            id=uuid4(), organization_id=org.id, email=email, role="member",
            token=generate_invitation_token(), invited_by=admin.id,
            expires_at=datetime.utcnow() + timedelta(hours=24),
        ))
        await async_db_session.commit()

        resp = await client.post("/api/invitations",
                                 cookies=_auth_cookies_for(admin),
                                 json={"email": email, "role": "member"})
        assert resp.status_code == 400, resp.text
        assert "既に有効な招待があります" in _message(resp)

    async def test_accept_with_existing_email_is_rejected_not_500(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """招待を作った後で相手が他社に登録されても、受諾は 500 でなく 409 で止まる"""
        email = f"race-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")

        invitation = Invitation(
            id=uuid4(), organization_id=org_b.id, email=email, role="member",
            token=generate_invitation_token(), invited_by=admin_b.id,
            expires_at=datetime.utcnow() + timedelta(hours=24),
        )
        async_db_session.add(invitation)
        await async_db_session.commit()

        # 招待発行後に A 社側で同じメールが登録された
        await _make_user(async_db_session, org_a, email)

        resp = await client.post("/api/invitations/accept",
                                 json={"token": invitation.token,
                                       "password": "newpassword123",
                                       "full_name": "後から来た人"})
        assert resp.status_code == 409
        assert "既にアカウントがあります" in _message(resp)

    async def test_verify_marks_unusable_invitation_invalid_with_reason(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """受諾しても必ず失敗する招待は、入力させる前に理由付きで無効と返す"""
        email = f"verify-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")
        await _make_user(async_db_session, org_a, email)

        invitation = Invitation(
            id=uuid4(), organization_id=org_b.id, email=email, role="member",
            token=generate_invitation_token(), invited_by=admin_b.id,
            expires_at=datetime.utcnow() + timedelta(hours=24),
        )
        async_db_session.add(invitation)
        await async_db_session.commit()

        resp = await client.get(f"/api/invitations/verify/{invitation.token}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid"] is False
        assert body["existing_account"] is True
        assert body["reason"] and "既にアカウントがあります" in body["reason"]


class TestTransferInvitation:
    """既存ユーザーの所属を移す導線（拒否して終わりにしない）"""

    async def test_transfer_invitation_can_be_created(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """allow_transfer を明示すれば、他社に居る人への招待を作れる"""
        email = f"move-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        await _make_user(async_db_session, org_a, email, role="member")
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")

        resp = await client.post("/api/invitations",
                                 cookies=_auth_cookies_for(admin_b),
                                 json={"email": email, "role": "member",
                                       "allow_transfer": True})
        assert resp.status_code == 200
        assert resp.json()["allow_transfer"] is True

    async def test_transfer_invitation_without_existing_user_is_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """移す相手が居ないのに転籍招待にはできない（黙って通常招待に落とさない）"""
        org = await _make_org(async_db_session, "B社")
        admin = await _make_user(async_db_session, org, f"b-{uuid4()}@b.com")

        resp = await client.post("/api/invitations",
                                 cookies=_auth_cookies_for(admin),
                                 json={"email": f"nobody-{uuid4()}@test.com",
                                       "role": "member", "allow_transfer": True})
        assert resp.status_code == 400
        assert "既存アカウントが見つかりません" in _message(resp)

    async def test_transfer_moves_user_to_new_organization(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """本人が現在のパスワードで承諾すると所属が移る（行は増えない）"""
        email = f"move-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        user = await _make_user(async_db_session, org_a, email, role="member")
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")

        created = await client.post("/api/invitations",
                                    cookies=_auth_cookies_for(admin_b),
                                    json={"email": email, "role": "admin",
                                          "allow_transfer": True})
        assert created.status_code == 200
        token = created.json()["invitation_link"].rsplit("/", 1)[-1]

        # 受諾画面は「現在のパスワード」を求める形で出る
        verified = await client.get(f"/api/invitations/verify/{token}")
        assert verified.json()["valid"] is True
        assert verified.json()["allow_transfer"] is True
        assert verified.json()["existing_account"] is True

        resp = await client.post("/api/invitations/accept-transfer",
                                 json={"token": token,
                                       "current_password": "password123"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "transferred"
        assert body["user"]["organization_id"] == str(org_b.id)
        assert body["user"]["previous_organization_id"] == str(org_a.id)
        assert body["user"]["role"] == "admin"

        # 同じ1行が移っただけ。アカウントは増えていない
        rows = (await async_db_session.execute(
            select(User).where(User.email == email))).scalars().all()
        assert len(rows) == 1
        await async_db_session.refresh(user)
        assert user.organization_id == org_b.id

        # 移動後もログインできる（パスワードは変わらない）
        login = await client.post("/api/auth/login",
                                  json={"email": email, "password": "password123"})
        assert login.status_code == 200

    async def test_transfer_requires_correct_current_password(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """パスワードが違えば移らない（管理者だけで他社の人を引き抜けない）"""
        email = f"move-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        user = await _make_user(async_db_session, org_a, email, role="member")
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")

        created = await client.post("/api/invitations",
                                    cookies=_auth_cookies_for(admin_b),
                                    json={"email": email, "role": "member",
                                          "allow_transfer": True})
        token = created.json()["invitation_link"].rsplit("/", 1)[-1]

        resp = await client.post("/api/invitations/accept-transfer",
                                 json={"token": token,
                                       "current_password": "wrong-password"})
        assert resp.status_code == 401
        await async_db_session.refresh(user)
        assert user.organization_id == org_a.id  # 動いていない

    async def test_transfer_rejected_on_normal_invitation(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """allow_transfer でない招待では所属を移せない"""
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        email = f"move-{uuid4()}@test.com"
        await _make_user(async_db_session, org_a, email, role="member")
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")

        invitation = Invitation(
            id=uuid4(), organization_id=org_b.id, email=email, role="member",
            token=generate_invitation_token(), invited_by=admin_b.id,
            expires_at=datetime.utcnow() + timedelta(hours=24),
        )
        async_db_session.add(invitation)
        await async_db_session.commit()

        resp = await client.post("/api/invitations/accept-transfer",
                                 json={"token": invitation.token,
                                       "current_password": "password123"})
        assert resp.status_code == 400
        assert "所属を移すためのものではありません" in _message(resp)

    async def test_normal_accept_rejected_on_transfer_invitation(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """転籍招待を新規登録として受諾しようとしたら、正しい導線を案内する"""
        email = f"move-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        await _make_user(async_db_session, org_a, email, role="member")
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")

        created = await client.post("/api/invitations",
                                    cookies=_auth_cookies_for(admin_b),
                                    json={"email": email, "role": "member",
                                          "allow_transfer": True})
        token = created.json()["invitation_link"].rsplit("/", 1)[-1]

        resp = await client.post("/api/invitations/accept",
                                 json={"token": token,
                                       "password": "brandnewpass123",
                                       "full_name": "新規のつもり"})
        assert resp.status_code == 400
        assert "現在お使いのパスワード" in _message(resp)

    async def test_transfer_blocked_for_last_owner(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """移動元の唯一の owner は連れ出せない（組織が管理者不在になる）"""
        email = f"owner-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        owner_a = await _make_user(async_db_session, org_a, email, role="owner")
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")

        created = await client.post("/api/invitations",
                                    cookies=_auth_cookies_for(admin_b),
                                    json={"email": email, "role": "member",
                                          "allow_transfer": True})
        token = created.json()["invitation_link"].rsplit("/", 1)[-1]

        resp = await client.post("/api/invitations/accept-transfer",
                                 json={"token": token,
                                       "current_password": "password123"})
        assert resp.status_code == 409
        assert "唯一の owner" in _message(resp)
        await async_db_session.refresh(owner_a)
        assert owner_a.organization_id == org_a.id

    async def test_transfer_blocked_for_deactivated_account(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """無効化されたアカウントを転籍で黙って復活させない"""
        email = f"dead-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        await _make_user(async_db_session, org_a, email, role="member",
                         is_active=False)
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")

        created = await client.post("/api/invitations",
                                    cookies=_auth_cookies_for(admin_b),
                                    json={"email": email, "role": "member",
                                          "allow_transfer": True})
        token = created.json()["invitation_link"].rsplit("/", 1)[-1]

        resp = await client.post("/api/invitations/accept-transfer",
                                 json={"token": token,
                                       "current_password": "password123"})
        assert resp.status_code == 403
        assert "無効化されています" in _message(resp)

    async def test_transfer_keeps_full_name_when_not_supplied(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """氏名を送らなければ現在の氏名を書き換えない"""
        email = f"name-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        user = await _make_user(async_db_session, org_a, email, role="member")
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")

        created = await client.post("/api/invitations",
                                    cookies=_auth_cookies_for(admin_b),
                                    json={"email": email, "role": "member",
                                          "allow_transfer": True})
        token = created.json()["invitation_link"].rsplit("/", 1)[-1]

        resp = await client.post("/api/invitations/accept-transfer",
                                 json={"token": token,
                                       "current_password": "password123"})
        assert resp.status_code == 200
        await async_db_session.refresh(user)
        assert user.full_name == "既存ユーザー"

    async def test_transfer_invitation_is_single_use(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """転籍招待も1回きり（同じリンクで戻したり移し直したりできない）"""
        email = f"once-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        await _make_user(async_db_session, org_a, email, role="member")
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")

        created = await client.post("/api/invitations",
                                    cookies=_auth_cookies_for(admin_b),
                                    json={"email": email, "role": "member",
                                          "allow_transfer": True})
        token = created.json()["invitation_link"].rsplit("/", 1)[-1]

        first = await client.post("/api/invitations/accept-transfer",
                                  json={"token": token,
                                        "current_password": "password123"})
        assert first.status_code == 200
        second = await client.post("/api/invitations/accept-transfer",
                                   json={"token": token,
                                         "current_password": "password123"})
        assert second.status_code == 400
        assert "既に使用されています" in _message(second)


class TestTransferBruteForceIsBounded:
    """転籍受諾がパスワード総当たり口になっていないこと（2026-08-04 段階5-確定）

    実測で見つかった穴:
        POST /api/invitations/accept-transfer は認証不要で、本人確認は
        リクエスト本文の current_password だけ。ここに @limiter.limit が無く、
        既定の 300回/分（rate_limit.py の default_limits）が適用されていた。
        ログインは 10回/分で守られているので、**ログイン保護の外側に
        実質30倍緩い総当たり口を新設していた**（誤パスワード15連投で 429 が0回）。
        しかも任意の組織の管理者が、無関係な他組織のユーザー宛に転籍招待を作れ、
        トークンは作成APIの応答にそのまま返る（メール配送すら要らない）。

    対策は二段。IP のレート制限（接続元を変えれば回避され得る）だけに頼らず、
    **招待1枚あたりの試行回数**も有限にする。
    conftest は limiter.enabled=False にするため、ここで確かめるのは後者。
    """

    async def _make_transfer_token(self, client, db, password="password123"):
        email = f"bf-{uuid4()}@test.com"
        org_a = await _make_org(db, "A社")
        org_b = await _make_org(db, "B社")
        user = await _make_user(db, org_a, email, role="member", password=password)
        admin_b = await _make_user(db, org_b, f"b-{uuid4()}@b.com")
        created = await client.post("/api/invitations",
                                    cookies=_auth_cookies_for(admin_b),
                                    json={"email": email, "role": "member",
                                          "allow_transfer": True})
        assert created.status_code == 200, created.text
        # rollback で属性が expire すると再読込（別のIO）が走るので、素の値で返す
        return (created.json()["invitation_link"].rsplit("/", 1)[-1],
                user.id, org_a.id)

    async def test_invitation_is_closed_after_repeated_wrong_passwords(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        from src.api.invitations import MAX_TRANSFER_PASSWORD_ATTEMPTS

        token, user_id, original_org = await self._make_transfer_token(
            client, async_db_session)

        codes = []
        for i in range(MAX_TRANSFER_PASSWORD_ATTEMPTS + 3):
            resp = await client.post("/api/invitations/accept-transfer",
                                     json={"token": token,
                                           "current_password": f"wrong{i}"})
            codes.append(resp.status_code)

        assert codes[0] == 401, codes
        assert 429 in codes, (
            f"試行回数の上限が効いていません（応答: {codes}）。"
            "招待1枚で何回でもパスワードを試せる状態です")
        # 上限に達したあとは、正しいパスワードでも通らない
        after = await client.post("/api/invitations/accept-transfer",
                                  json={"token": token,
                                        "current_password": "password123"})
        assert after.status_code == 429, after.text

        # 所属は1ミリも動いていない
        await async_db_session.rollback()
        moved = await async_db_session.scalar(
            select(User.organization_id).where(User.id == user_id))
        assert moved == original_org

    async def test_wrong_password_tells_how_many_attempts_remain(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        """黙って締め出さない（残り回数を本人に伝える）"""
        token, _user_id, _org_id = await self._make_transfer_token(
            client, async_db_session)
        resp = await client.post("/api/invitations/accept-transfer",
                                 json={"token": token, "current_password": "ちがう"})
        assert resp.status_code == 401
        assert "残り" in _message(resp), _message(resp)

    async def test_accept_transfer_route_declares_a_rate_limit(self):
        """ルートにレート制限のデコレータが付いていること（IP側の守り）

        conftest が limiter.enabled=False にするため実挙動では確かめられない。
        宣言が消えたことを機械で落とす（消しても他のテストは全部緑になる）。
        """
        import inspect as _inspect

        from src.api import invitations as inv
        from src.core.rate_limit import TRANSFER_RATE_LIMIT

        src = _inspect.getsource(inv)
        anchor = src.index("async def accept_transfer_invitation")
        head = src[:anchor]
        decorators = head[head.rindex('@router.post("/accept-transfer"'):]
        assert "@limiter.limit(" in decorators, (
            "accept-transfer にレート制限のデコレータがありません。"
            "既定の 300回/分が適用され、ログイン(10回/分)より緩い"
            "パスワード試行口になります")
        assert TRANSFER_RATE_LIMIT == "5/minute", (
            f"転籍のレート制限が緩んでいます: {TRANSFER_RATE_LIMIT}")


class TestTransferIsRecorded:
    """所属の移動が記録に残ること（2026-08-04 段階5-確定）

    以前は users.organization_id を上書きするだけで、移動元の組織IDは応答JSONに
    一度返るのみだった。移動元の管理者から見ると利用者一覧から人が黙って消えるだけで、
    「いつ・誰の招待で・どこへ抜けたのか」を後から追う手段が無かった。
    段階4で監査ログを整備した製品で、テナント所属というアクセス権の根幹の変更だけが
    記録の外にあるのはおかしい。
    """

    async def test_transfer_records_the_previous_organization(
        self, client: AsyncClient, async_db_session: AsyncSession
    ):
        email = f"rec-{uuid4()}@test.com"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        user = await _make_user(async_db_session, org_a, email, role="member")
        admin_b = await _make_user(async_db_session, org_b, f"b-{uuid4()}@b.com")
        org_a_id, org_b_id = org_a.id, org_b.id

        created = await client.post("/api/invitations",
                                    cookies=_auth_cookies_for(admin_b),
                                    json={"email": email, "role": "member",
                                          "allow_transfer": True})
        token = created.json()["invitation_link"].rsplit("/", 1)[-1]
        resp = await client.post("/api/invitations/accept-transfer",
                                 json={"token": token,
                                       "current_password": "password123"})
        assert resp.status_code == 200, resp.text

        await async_db_session.rollback()
        row = (await async_db_session.execute(
            select(Invitation).where(Invitation.token == token))).scalar_one()
        assert row.transferred_from_organization_id == org_a_id, (
            "移動元の組織が記録されていません（移動元からは人が黙って消えたままになります）")
        assert row.organization_id == org_b_id
        assert row.used_at is not None

        # 移動元の組織から「うちから抜けた人」を引ける
        left = (await async_db_session.execute(
            select(Invitation).where(
                Invitation.transferred_from_organization_id == org_a_id)
        )).scalars().all()
        assert [i.email for i in left] == [email]

        moved = await async_db_session.scalar(
            select(User.organization_id).where(User.id == user.id))
        assert moved == org_b_id


class TestEmailIsStoredNormalized:
    """招待されたメールが正規形で保存され、どの表記でもログインできること

    実測された締め出し（2026-08-04）:
        重複判定は lower() で大小無視に統一されたのに、users に保存する値は
        招待の表記のままだった。pydantic の EmailStr はドメイン部だけを小文字化し
        ローカル部の大小を保つため、管理者が Taro.Yamada@Example.com を招待すると
        DB には Taro.Yamada@example.com という「招待した側も本人も知らない
        第三の表記」が入る。ログインは完全一致だったので、本人が届いた表記で
        入れても全部小文字で入れても 401 になり、文言はパスワード誤りと同じで
        本人にも管理者にも原因が分からず、自力の回復手段も無かった。
    """

    async def test_mixed_case_invitation_can_log_in_with_any_spelling(
        self, client: AsyncClient, async_db_session: AsyncSession, auth_cookies: dict
    ):
        local = f"Taro.Yamada.{uuid4().hex[:8]}"
        invited = f"{local}@Example.com"

        created = await client.post("/api/invitations", cookies=auth_cookies,
                                    json={"email": invited, "role": "member"})
        assert created.status_code == 200, created.text
        assert created.json()["email"] == invited.lower(), (
            "招待に入力された表記のまま保存されています"
            "（本人が知らない第三の表記が users に入る原因）")

        token = created.json()["invitation_link"].rsplit("/", 1)[-1]
        accepted = await client.post("/api/invitations/accept",
                                     json={"token": token, "password": "Synthetic-invited-password-53",
                                           "full_name": "山田太郎"})
        assert accepted.status_code == 200, accepted.text

        await async_db_session.rollback()
        stored = await async_db_session.scalar(
            select(User.email).where(func.lower(User.email) == invited.lower()))
        assert stored == invited.lower(), f"正規化されずに保存されています: {stored}"

        for spelling in (invited.lower(), invited, invited.upper()):
            resp = await client.post("/api/auth/login",
                                     json={"email": spelling,
                                           "password": "Synthetic-invited-password-53"})
            assert resp.status_code == 200, (
                f"{spelling!r} でログインできません（{resp.status_code}）。"
                "本人にも管理者にも原因が分からない締め出しです")


class TestDuplicateEmailMigrationGuard:
    """移行スクリプトは重複を消さずに一覧を出して止まる"""

    @staticmethod
    def _load_migration():
        """alembic の版ファイルはパッケージ外なのでパスから読み込む"""
        import importlib.util
        from pathlib import Path

        path = (Path(__file__).resolve().parents[1]
                / "alembic" / "versions" / "20260803_users_email_unique.py")
        assert path.exists(), f"移行ファイルが見つかりません: {path}"
        spec = importlib.util.spec_from_file_location("mig_users_email_uq", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    async def test_migration_passes_when_no_duplicates(
        self, async_db_session: AsyncSession
    ):
        """重複が無ければ素通りする"""
        migration = self._load_migration()
        org = await _make_org(async_db_session, "健全社")
        await _make_user(async_db_session, org, f"ok-{uuid4()}@test.com")

        conn = await async_db_session.connection()
        await conn.run_sync(migration._fail_on_duplicates)  # 例外が出なければ合格

    async def test_migration_stops_and_lists_duplicates(
        self, async_db_session: AsyncSession
    ):
        """重複があれば、消さずに一覧と対処手順を出して止まる"""
        migration = self._load_migration()
        email = f"dup-{uuid4()}@test.com"

        # 一意制約を入れる「前」の状態を作る（本番の既存DBと同じ形）。
        # 2026-08-04 追記: lower(email) の関数一意索引も落とす。
        # 落とさないと重複を作れず、この試験（重複がある既存DBの挙動）が成立しない
        await async_db_session.execute(
            text("ALTER TABLE users DROP CONSTRAINT IF EXISTS uq_users_email"))
        await async_db_session.execute(
            text("DROP INDEX IF EXISTS uq_users_email_lower"))
        await async_db_session.commit()

        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        user_a = await _make_user(async_db_session, org_a, email, role="owner")
        user_b = await _make_user(async_db_session, org_b, email, role="member")

        conn = await async_db_session.connection()
        with pytest.raises(RuntimeError) as exc_info:
            await conn.run_sync(migration._fail_on_duplicates)

        message = str(exc_info.value)
        # どの行が重複しているか人が特定できること
        assert email in message
        assert str(user_a.id) in message
        assert str(user_b.id) in message
        assert "A社" in message and "B社" in message
        # 何をすればよいかが書いてあること
        assert "alembic upgrade head" in message
        # 勝手に消すとは言っていないこと（実際に消していないことは下で確認）
        assert "自動でどれかを消したり書き換えたりしません" in message

        # 止まっただけで、行は1件も消えていない
        remaining = (await async_db_session.execute(
            select(User).where(User.email == email))).scalars().all()
        assert len(remaining) == 2

    async def test_migration_reports_case_variants_without_deleting(
        self, async_db_session: AsyncSession, capsys
    ):
        """大小違いの併存は 20260803 の移行では止めないが警告は出す（黙って小文字化しない）

        2026-08-04 追記: いまは `uq_users_email_lower` が併存そのものを禁じている。
        この試験は **その索引が入る前のDB**（＝本番の既存DB）の挙動を固定するものなので、
        索引を落として当時の状態を作ってから確かめる。
        """
        migration = self._load_migration()
        local = f"case-{uuid4()}"
        await async_db_session.execute(
            text("DROP INDEX IF EXISTS uq_users_email_lower"))
        await async_db_session.commit()
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        await _make_user(async_db_session, org_a, f"{local}@test.com")
        await _make_user(async_db_session, org_b, f"{local.upper()}@TEST.COM")

        conn = await async_db_session.connection()
        await conn.run_sync(migration._fail_on_duplicates)   # 止めない
        await conn.run_sync(migration._warn_on_case_duplicates)

        assert "[警告]" in capsys.readouterr().out

        # 値は書き換えられていない
        rows = (await async_db_session.execute(
            select(User.email).where(func.lower(User.email) == f"{local}@test.com")
        )).scalars().all()
        assert sorted(rows) == sorted([f"{local}@test.com", f"{local.upper()}@TEST.COM"])


class TestCaseInsensitiveEmailIsClosedByTheDatabase:
    """大小違いの同一メールを **DB が** 拒むこと（2026-08-04 段階5-確定）

    `uq_users_email` は生の email 列に張られているため Dan@x.jp と dan@x.jp が
    両方通り、実測で「lower(email) で引くと2行返る」状態を API を通さずに作れた
    （その状態になると招待も転籍も 409 で詰む）。
    「1メール＝1ユーザー＝1組織を DB が機械的に保証する」と宣言する以上、
    ここまで閉じないと宣言が事実にならない。
    """

    async def test_database_rejects_case_variant_of_existing_email(
        self, async_db_session: AsyncSession
    ):
        local = f"dan-{uuid4()}"
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        await _make_user(async_db_session, org_a, f"{local}@x.jp")

        with pytest.raises(IntegrityError):
            await _make_user(async_db_session, org_b, f"{local.upper()}@x.jp")
        await async_db_session.rollback()

        count = await async_db_session.scalar(
            select(func.count()).select_from(User)
            .where(func.lower(User.email) == f"{local}@x.jp"))
        assert count == 1, "大小違いで2行入ってしまいました"

    async def test_migration_halts_on_existing_case_duplicates(
        self, async_db_session: AsyncSession
    ):
        """既存データに大小違いが残っていたら、消さずに一覧を出して止まる"""
        import importlib.util
        from pathlib import Path
        path = (Path(__file__).resolve().parents[1] / "alembic" / "versions"
                / "20260804_invitation_hardening.py")
        assert path.exists(), f"移行ファイルが見つかりません: {path}"
        spec = importlib.util.spec_from_file_location("mig_invite_hardening", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)

        local = f"halt-{uuid4()}"
        await async_db_session.execute(
            text("DROP INDEX IF EXISTS uq_users_email_lower"))
        await async_db_session.commit()
        org_a = await _make_org(async_db_session, "A社")
        org_b = await _make_org(async_db_session, "B社")
        await _make_user(async_db_session, org_a, f"{local}@x.jp")
        await _make_user(async_db_session, org_b, f"{local.upper()}@x.jp")

        conn = await async_db_session.connection()
        with pytest.raises(RuntimeError) as exc:
            await conn.run_sync(migration._fail_on_case_duplicates)
        message = str(exc.value)
        assert f"{local}@x.jp" in message          # どの行かを名指しする
        assert "A社" in message and "B社" in message
        assert "自動でどれかを消したり小文字化したりしません" in message

        # 止まっただけで、行は1件も消えていない
        remaining = (await async_db_session.execute(
            select(User).where(func.lower(User.email) == f"{local}@x.jp")
        )).scalars().all()
        assert len(remaining) == 2


class TestInvitationRoleCeiling:
    """招待は作成者の役割まで。所有者の招待は所有者だけ（転籍招待にも適用）"""

    # 製品の順位表を使わず、期待を直に書く（行=作成者、列=与える役割）
    EXPECTED = {
        "owner": {"owner": True, "admin": True, "member": True, "viewer": True},
        "admin": {"owner": False, "admin": True, "member": True, "viewer": True},
        "member": {"owner": False, "admin": False, "member": True, "viewer": True},
        "viewer": {"owner": False, "admin": False, "member": False, "viewer": True},
    }

    @pytest.mark.parametrize("actor", ["owner", "admin", "member", "viewer"])
    @pytest.mark.parametrize("target", ["owner", "admin", "member", "viewer"])
    def test_can_assign_role_table(self, actor, target):
        expected = self.EXPECTED[actor][target]
        assert can_assign_role(actor, target) is expected
        assert can_assign_role(actor.upper(), target.upper()) is expected
        assert can_assign_role(actor, Role(target)) is expected

    @pytest.mark.parametrize("actor,target", [
        ("owner", "superuser"), ("owner", ""), ("superuser", "viewer"), ("", "viewer"), (None, "viewer"),
    ])
    def test_can_assign_role_unknown_is_false(self, actor, target):
        assert can_assign_role(actor, target) is False

    async def _count_invitations(self, db, org) -> int:
        return (await db.execute(
            select(func.count()).select_from(Invitation).where(Invitation.organization_id == org.id)
        )).scalar_one()

    async def test_admin_cannot_invite_owner(self, client: AsyncClient, async_db_session: AsyncSession):
        org = await _make_org(async_db_session, "招待上限社")
        admin = await _make_user(async_db_session, org, f"admin-{uuid4()}@x.com", role="admin")
        resp = await client.post("/api/invitations", cookies=_auth_cookies_for(admin),
                                 json={"email": f"new-{uuid4()}@x.com", "role": "owner"})
        assert resp.status_code == 403
        assert "オーナーの招待はオーナーだけ" in _message(resp)
        assert await self._count_invitations(async_db_session, org) == 0

    async def test_uppercase_admin_cannot_invite_owner(self, client: AsyncClient, async_db_session: AsyncSession):
        org = await _make_org(async_db_session, "大文字社")
        admin = await _make_user(async_db_session, org, f"admin-{uuid4()}@x.com", role="ADMIN")
        resp = await client.post("/api/invitations", cookies=_auth_cookies_for(admin),
                                 json={"email": f"new-{uuid4()}@x.com", "role": "owner"})
        assert resp.status_code == 403
        assert await self._count_invitations(async_db_session, org) == 0

    async def test_admin_transfer_owner_invite_does_not_reveal_email(
        self, client: AsyncClient, async_db_session: AsyncSession,
    ):
        """実在するメールでも存在しないメールでも同じ 403 で、存在が分からない"""
        org_a = await _make_org(async_db_session, "移籍元社")
        org_b = await _make_org(async_db_session, "移籍先社")
        existing = f"move-{uuid4()}@x.com"
        await _make_user(async_db_session, org_a, existing, role="member")
        admin = await _make_user(async_db_session, org_b, f"admin-{uuid4()}@x.com", role="admin")

        cookies = _auth_cookies_for(admin)
        real = await client.post("/api/invitations", cookies=cookies,
                                 json={"email": existing, "role": "owner", "allow_transfer": True})
        real_no_flag = await client.post("/api/invitations", cookies=cookies,
                                         json={"email": existing, "role": "owner"})
        absent = await client.post("/api/invitations", cookies=cookies,
                                   json={"email": f"none-{uuid4()}@x.com", "role": "owner",
                                         "allow_transfer": True})
        assert real.status_code == real_no_flag.status_code == absent.status_code == 403
        assert _message(real) == _message(real_no_flag) == _message(absent)
        assert await self._count_invitations(async_db_session, org_b) == 0

    @pytest.mark.parametrize("role", ["admin", "member", "viewer"])
    async def test_admin_can_invite_up_to_own_role(
        self, role, client: AsyncClient, async_db_session: AsyncSession,
    ):
        org = await _make_org(async_db_session, f"管理者招待社-{role}")
        admin = await _make_user(async_db_session, org, f"admin-{uuid4()}@x.com", role="admin")
        resp = await client.post("/api/invitations", cookies=_auth_cookies_for(admin),
                                 json={"email": f"new-{uuid4()}@x.com", "role": role})
        assert resp.status_code == 200, resp.text

    async def test_owner_can_invite_owner_normal_and_transfer(
        self, client: AsyncClient, async_db_session: AsyncSession,
    ):
        org_a = await _make_org(async_db_session, "所有者移籍元社")
        org_b = await _make_org(async_db_session, "所有者社")
        existing = f"move-{uuid4()}@x.com"
        await _make_user(async_db_session, org_a, existing, role="member")
        owner = await _make_user(async_db_session, org_b, f"owner-{uuid4()}@x.com", role="owner")

        cookies = _auth_cookies_for(owner)
        normal = await client.post("/api/invitations", cookies=cookies,
                                   json={"email": f"new-{uuid4()}@x.com", "role": "owner"})
        transfer = await client.post("/api/invitations", cookies=cookies,
                                     json={"email": existing, "role": "owner", "allow_transfer": True})
        assert normal.status_code == 200, normal.text
        assert transfer.status_code == 200, transfer.text

    @pytest.mark.parametrize("role", ["owner", "admin", "member", "viewer"])
    async def test_member_cannot_invite_anyone(
        self, role, client: AsyncClient, async_db_session: AsyncSession,
    ):
        org = await _make_org(async_db_session, f"担当者社-{role}")
        member = await _make_user(async_db_session, org, f"member-{uuid4()}@x.com", role="member")
        resp = await client.post("/api/invitations", cookies=_auth_cookies_for(member),
                                 json={"email": f"new-{uuid4()}@x.com", "role": role})
        assert resp.status_code == 403

    async def test_invalid_role_stays_400(self, client: AsyncClient, async_db_session: AsyncSession):
        org = await _make_org(async_db_session, "不正役割社")
        owner = await _make_user(async_db_session, org, f"owner-{uuid4()}@x.com", role="owner")
        resp = await client.post("/api/invitations", cookies=_auth_cookies_for(owner),
                                 json={"email": f"new-{uuid4()}@x.com", "role": "superuser"})
        assert resp.status_code == 400

    async def test_admin_cannot_read_owner_invitation_link(
        self, client: AsyncClient, async_db_session: AsyncSession,
    ):
        """所有者が出した所有者招待のリンクを、管理者が一覧から読み取って受諾できない"""
        org = await _make_org(async_db_session, "一覧社")
        owner = await _make_user(async_db_session, org, f"owner-{uuid4()}@x.com", role="owner")
        admin = await _make_user(async_db_session, org, f"admin-{uuid4()}@x.com", role="admin")

        owner_cookies = _auth_cookies_for(owner)
        owner_invite = await client.post("/api/invitations", cookies=owner_cookies,
                                         json={"email": f"o-{uuid4()}@x.com", "role": "owner"})
        member_invite = await client.post("/api/invitations", cookies=owner_cookies,
                                          json={"email": f"m-{uuid4()}@x.com", "role": "member"})
        assert owner_invite.status_code == member_invite.status_code == 200

        owner_list = await client.get("/api/invitations", cookies=owner_cookies)
        admin_list = await client.get("/api/invitations", cookies=_auth_cookies_for(admin))
        assert {i["id"] for i in owner_list.json()} == {owner_invite.json()["id"], member_invite.json()["id"]}
        assert [i["id"] for i in admin_list.json()] == [member_invite.json()["id"]]
        assert owner_invite.json()["invitation_link"] not in admin_list.text
