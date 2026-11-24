"""本人変更と、組織の管理者が手渡す一回限りの再設定。外部送信なし。"""
import asyncio
import hashlib
import json
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from fastapi import Cookie, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

from src.config import settings
from src.core.security import get_password_hash
from src.db.models import Organization, User
from src.main import app
from src.api.deps import get_db, get_current_user

CHANGE = '/api/auth/password/change'
ISSUE = '/api/auth/password-reset/issue'
RESET = '/api/auth/password/reset'
NEW_PASSWORD = 'Synthetic-new-passphrase-53'


@pytest_asyncio.fixture
async def production_client(real_client, async_db_engine):
    engine = create_async_engine(async_db_engine.url, isolation_level='REPEATABLE READ')
    factory = async_sessionmaker(engine, expire_on_commit=False)
    original = app.dependency_overrides[get_db]

    async def sessions():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = sessions
    try:
        yield real_client
    finally:
        app.dependency_overrides[get_db] = original
        await engine.dispose()


async def login(client, user, password='password123'):
    client.cookies.clear()
    response = await client.post('/api/auth/login', json={'email': user.email, 'password': password})
    assert response.status_code == 200
    return dict(response.cookies)


async def issue(client, actor, target):
    await login(client, actor)
    response = await client.post(ISSUE, json={'user_id': str(target.id), 'current_password': 'password123'})
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    return response.json()['reset_token']


async def test_change_revokes_old_sessions_and_accepts_new_password(real_client, test_user):
    old = await login(real_client, test_user)
    response = await real_client.post(CHANGE, json={'current_password': 'password123',
                                                   'new_password': NEW_PASSWORD})
    assert response.status_code == 200
    assert (await real_client.get('/api/auth/me')).status_code == 401
    real_client.cookies.update(old)
    assert (await real_client.get('/api/auth/me')).status_code == 401
    assert (await real_client.post('/api/auth/refresh')).status_code == 401
    assert (await real_client.post('/api/auth/login', json={'email': test_user.email,
                    'password': 'password123'})).status_code == 401
    await login(real_client, test_user, NEW_PASSWORD)


async def test_change_requires_current_password(real_client, test_user):
    await login(real_client, test_user)
    assert (await real_client.post(CHANGE, json={'current_password': 'incorrect',
                              'new_password': NEW_PASSWORD})).status_code == 401
    assert (await real_client.get('/api/auth/me')).status_code == 200


async def test_issue_requires_issuer_password(real_client, test_user, test_member_user):
    await login(real_client, test_user)
    response = await real_client.post(ISSUE, json={'user_id': str(test_member_user.id),
                                                  'current_password': 'incorrect'})
    assert response.status_code == 401


@pytest.mark.parametrize('password', ['short', 'password', 'PASSWORD123', '12345678',
                                      'qwerty123', 'a' * 73, 'あ' * 25])
async def test_new_password_policy_preserves_current_session(real_client, test_user, password):
    await login(real_client, test_user)
    response = await real_client.post(CHANGE, json={'current_password': 'password123',
                                                   'new_password': password})
    assert response.status_code == 400
    assert (await real_client.get('/api/auth/me')).status_code == 200


async def test_reset_hash_single_use_and_session_revocation(
    real_client, test_user, test_member_user, async_db_session,
):
    from src.db.models import PasswordResetToken, RefreshToken
    old = await login(real_client, test_member_user)
    token = await issue(real_client, test_user, test_member_user)
    row = (await async_db_session.execute(select(PasswordResetToken))).scalar_one()
    assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert not hasattr(row, 'token')
    assert row.issued_by == test_user.id
    assert row.expires_at > datetime.utcnow()
    real_client.cookies.clear()
    response = await real_client.post(RESET, json={'reset_token': token, 'new_password': NEW_PASSWORD})
    assert response.status_code == 200
    assert (await real_client.post(RESET, json={'reset_token': token,
                        'new_password': 'Another-synthetic-pass-61'})).status_code == 401
    real_client.cookies.update(old)
    assert (await real_client.get('/api/auth/me')).status_code == 401
    assert (await real_client.post('/api/auth/refresh')).status_code == 401
    await async_db_session.refresh(row)
    assert row.used_at is not None
    assert not (await async_db_session.execute(select(RefreshToken).where(
        RefreshToken.user_id == test_member_user.id))).scalars().all()
    await login(real_client, test_member_user, NEW_PASSWORD)


async def test_reset_expiry_and_failed_attempts_survive_request_sessions(
    real_client, test_user, test_member_user, async_db_session, monkeypatch,
):
    from src.db.models import PasswordResetToken
    monkeypatch.setattr(settings, 'PASSWORD_RESET_MAX_ATTEMPTS', 2)
    token = await issue(real_client, test_user, test_member_user)
    wrong = token.split('.')[0] + '.incorrect-secret'
    real_client.cookies.clear()
    for _ in range(2):
        assert (await real_client.post(RESET, json={'reset_token': wrong,
                           'new_password': NEW_PASSWORD})).status_code == 401
    assert (await real_client.post(RESET, json={'reset_token': token,
                       'new_password': NEW_PASSWORD})).status_code == 401
    row = (await async_db_session.execute(select(PasswordResetToken))).scalar_one()
    assert row.failed_attempts == 2
    fresh = await issue(real_client, test_user, test_member_user)
    row = await async_db_session.get(PasswordResetToken, UUID(fresh.split('.')[0]))
    row.expires_at = datetime.utcnow() - timedelta(seconds=1)
    await async_db_session.commit()
    assert (await real_client.post(RESET, json={'reset_token': fresh,
                       'new_password': NEW_PASSWORD})).status_code == 401


async def test_reissue_closes_previous_token_and_weak_reset_does_not_consume_it(
    real_client, test_user, test_member_user,
):
    previous = await issue(real_client, test_user, test_member_user)
    fresh = await issue(real_client, test_user, test_member_user)
    real_client.cookies.clear()
    assert (await real_client.post(RESET, json={'reset_token': previous,
                       'new_password': NEW_PASSWORD})).status_code == 401
    assert (await real_client.post(RESET, json={'reset_token': fresh,
                       'new_password': 'password123'})).status_code == 400
    assert (await real_client.post(RESET, json={'reset_token': fresh,
                       'new_password': NEW_PASSWORD})).status_code == 200


@pytest.mark.parametrize('role', ['member', 'viewer', 'admin', 'owner'])
async def test_issuer_roles_and_owner_ceiling(real_client, async_db_session, test_user,
                                             test_member_user, role):
    test_member_user.role = role
    await async_db_session.commit()
    await login(real_client, test_member_user)
    response = await real_client.post(ISSUE, json={'user_id': str(test_user.id), 'current_password': 'password123'})
    assert response.status_code == (200 if role == 'owner' else 403)


async def test_admin_can_issue_for_member_and_other_organizations_are_hidden(
    real_client, async_db_session, test_user, test_member_user,
):
    test_user.role = 'admin'
    await async_db_session.commit()
    await issue(real_client, test_user, test_member_user)
    other = Organization(name='Synthetic other organization', slug='reset-other')
    async_db_session.add(other)
    await async_db_session.flush()
    other_user = User(organization_id=other.id, email='other@example.test', role='member',
                      hashed_password=get_password_hash('password123'))
    async_db_session.add(other_user)
    await async_db_session.commit()
    for uid in (other_user.id, uuid4()):
        assert (await real_client.post(ISSUE, json={'user_id': str(uid), 'current_password': 'password123'})).status_code == 404


async def test_issue_limits_are_persistent_and_ttl_is_configurable(
    real_client, test_user, test_member_user, monkeypatch,
):
    monkeypatch.setattr(settings, 'PASSWORD_RESET_ISSUE_LIMIT_PER_HOUR', 2)
    monkeypatch.setattr(settings, 'PASSWORD_RESET_TTL_MINUTES', 3)
    for _ in range(2):
        await login(real_client, test_user)
        result = await real_client.post(ISSUE, json={'user_id': str(test_member_user.id), 'current_password': 'password123'})
        assert result.status_code == 200
        expires = datetime.fromisoformat(result.json()['expires_at'])
        assert 175 < (expires - datetime.now(timezone.utc)).total_seconds() <= 180
    await login(real_client, test_user)
    assert (await real_client.post(ISSUE, json={'user_id': str(test_member_user.id), 'current_password': 'password123'})).status_code == 429


@pytest.mark.parametrize('same_actor', [True, False])
async def test_each_side_of_issue_limit_is_independent(real_client, async_db_session, test_user,
                                                      test_member_user, monkeypatch, same_actor):
    monkeypatch.setattr(settings, 'PASSWORD_RESET_ISSUE_LIMIT_PER_HOUR', 1)
    extra = User(organization_id=test_user.organization_id, email='second-actor@example.test',
                 role='owner' if not same_actor else 'member',
                 hashed_password=get_password_hash('password123'))
    async_db_session.add(extra)
    await async_db_session.commit()
    await issue(real_client, test_user, test_member_user)
    actor = test_user if same_actor else extra
    target = extra if same_actor else test_member_user
    await login(real_client, actor)
    result = await real_client.post(ISSUE, json={'user_id': str(target.id),
                                               'current_password': 'password123'})
    assert result.status_code == 429


async def test_production_isolation_serializes_first_issuance(production_client, test_user,
                                                             test_member_user, monkeypatch,
                                                             async_db_session):
    from src.db.models import PasswordResetToken
    monkeypatch.setattr(settings, 'PASSWORD_RESET_ISSUE_LIMIT_PER_HOUR', 1)
    cookies = await login(production_client, test_user)
    barrier = asyncio.Barrier(2)
    authenticated_requests = 0

    async def same_snapshot(request: Request, db: AsyncSession = Depends(get_db),
                            access_token: str | None = Cookie(default=None)):
        nonlocal authenticated_requests
        user = await get_current_user(request, db, access_token)
        authenticated_requests += 1
        if authenticated_requests <= 2:
            await barrier.wait()
        return user

    # 両方が同じ発行前の状態を読んだ後で進め、古いCOUNTのすり抜けを再現する。
    app.dependency_overrides[get_current_user] = same_snapshot

    async def create():
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test',
                               cookies=cookies) as client:
            return (await client.post(ISSUE, json={'user_id': str(test_member_user.id),
                                     'current_password': 'password123'})).status_code

    try:
        statuses = await asyncio.wait_for(asyncio.gather(create(), create()), timeout=20)
        assert statuses.count(200) == 1
        assert all(s in (200, 409, 429) for s in statuses)
        assert await create() == 429
    finally:
        app.dependency_overrides.pop(get_current_user)
    rows = (await async_db_session.execute(select(PasswordResetToken).where(
        PasswordResetToken.revoked_at.is_(None)))).scalars().all()
    assert len(rows) == 1


async def test_issuer_can_log_out_after_handing_over_the_token(real_client, test_user, test_member_user):
    token = await issue(real_client, test_user, test_member_user)
    assert (await real_client.post('/api/auth/logout')).status_code == 200
    assert (await real_client.post(RESET, json={'reset_token': token,
                        'new_password': NEW_PASSWORD})).status_code == 200


async def test_reactivating_issuer_does_not_revive_tokens(real_client, async_db_session,
                                                        test_user, test_member_user):
    token = await issue(real_client, test_user, test_member_user)
    test_user.is_active = False
    await async_db_session.commit()
    test_user.is_active = True
    await async_db_session.commit()
    real_client.cookies.clear()
    assert (await real_client.post(RESET, json={'reset_token': token,
                        'new_password': NEW_PASSWORD})).status_code == 401


@pytest.mark.parametrize('change', ['logout', 'password', 'deactivate', 'transfer',
                                    'issuer_disabled', 'issuer_password', 'issuer_role',
                                    'issuer_transfer', 'promote'])
async def test_changed_authority_invalidates_pending_reset(
    real_client, async_db_session, test_user, test_member_user, change,
):
    test_user.role = 'admin'
    await async_db_session.commit()
    token = await issue(real_client, test_user, test_member_user)
    if change == 'logout':
        await login(real_client, test_member_user)
        assert (await real_client.post('/api/auth/logout')).status_code == 200
    elif change == 'password':
        test_member_user.hashed_password = get_password_hash('Changed-outside-the-API')
    elif change == 'deactivate':
        test_member_user.is_active = False
    elif change == 'issuer_disabled':
        test_user.is_active = False
    elif change == 'issuer_password':
        test_user.hashed_password = get_password_hash('Issuer-changed-passphrase')
    elif change == 'issuer_role':
        test_user.role = 'member'
    elif change == 'promote':
        test_member_user.role = 'owner'
    else:
        org = Organization(name='Synthetic destination', slug='reset-destination')
        async_db_session.add(org)
        await async_db_session.flush()
        if change == 'issuer_transfer':
            test_user.organization_id = org.id
        else:
            test_member_user.organization_id = org.id
    await async_db_session.commit()
    real_client.cookies.clear()
    assert (await real_client.post(RESET, json={'reset_token': token,
                       'new_password': NEW_PASSWORD})).status_code == 401


async def test_concurrent_reset_is_single_use(real_client, test_user, test_member_user):
    token = await issue(real_client, test_user, test_member_user)

    async def redeem():
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            return (await client.post(RESET, json={'reset_token': token,
                               'new_password': NEW_PASSWORD})).status_code

    assert sorted(await asyncio.gather(redeem(), redeem())) == [200, 401]


async def test_production_isolation_keeps_reset_single_use(production_client, test_user, test_member_user):
    token = await issue(production_client, test_user, test_member_user)

    async def redeem():
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            return (await client.post(RESET, json={'reset_token': token,
                               'new_password': NEW_PASSWORD})).status_code

    statuses = await asyncio.gather(redeem(), redeem())
    assert statuses.count(200) == 1
    assert all(s in (200, 401, 409) for s in statuses)
    assert await redeem() == 401


async def test_reset_migration_rolls_back_without_reverting_passwords(
    real_client, async_db_engine, async_db_session, test_user, test_member_user,
):
    import importlib.util
    from pathlib import Path
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from src.core.security import verify_password
    token = await issue(real_client, test_user, test_member_user)
    uid = test_member_user.id
    assert (await real_client.post(RESET, json={'reset_token': token,
                        'new_password': NEW_PASSWORD})).status_code == 200
    await async_db_session.close()
    path = Path(__file__).parents[1] / 'alembic/versions/20261125_password_resets.py'
    spec = importlib.util.spec_from_file_location('password_reset_migration', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def roundtrip(connection):
        module.op = Operations(MigrationContext.configure(connection))
        module.downgrade()
        module.upgrade()

    async with async_db_engine.begin() as conn:
        await conn.run_sync(roundtrip)
    async with async_db_session.begin():
        user = await async_db_session.get(User, uid)
        assert verify_password(NEW_PASSWORD, user.hashed_password)
        assert user.token_version > 0
    assert (await real_client.post(RESET, json={'reset_token': token,
                        'new_password': 'Another-long-passphrase'})).status_code == 401


@pytest.mark.parametrize('path,body', [(CHANGE, {'current_password': 'old', 'new_password': NEW_PASSWORD}),
                                    (ISSUE, {'user_id': str(uuid4()), 'current_password': 'password123'})])
async def test_mutations_require_authentication(real_client, path, body):
    assert (await real_client.post(path, json=body)).status_code == 401


async def test_reset_comparison_uses_constant_time(real_client, test_user, test_member_user, monkeypatch):
    import src.api.auth_passwords as api
    token = await issue(real_client, test_user, test_member_user)
    calls = []
    original = api.secrets.compare_digest

    def compare(a, b):
        calls.append((len(a), len(b)))
        return original(a, b)

    monkeypatch.setattr(api.secrets, 'compare_digest', compare)
    assert (await real_client.post(RESET, json={'reset_token': token,
                        'new_password': NEW_PASSWORD})).status_code == 200
    assert (64, 64) in calls


async def test_reset_has_an_ip_limit_even_for_unknown_tokens(real_client, monkeypatch):
    from src.core.rate_limit import limiter
    limiter.reset()
    monkeypatch.setattr(limiter, 'enabled', True)
    try:
        statuses = [(await real_client.post(RESET, json={'reset_token': 'unknown',
                            'new_password': NEW_PASSWORD})).status_code for _ in range(6)]
        assert statuses[:5] == [401] * 5
        assert statuses[5] == 429
    finally:
        limiter.reset()


async def test_invitation_rejects_common_password(real_client, async_db_session, test_user):
    from src.db.models import Invitation
    invitation = Invitation(organization_id=test_user.organization_id, email='new-reset@example.test',
                            token='synthetic-policy-invitation', role='member')
    async_db_session.add(invitation)
    await async_db_session.commit()
    response = await real_client.post('/api/invitations/accept', json={'token': invitation.token,
                                    'password': 'password123', 'full_name': 'Synthetic'})
    assert response.status_code == 400
    await async_db_session.refresh(invitation)
    assert invitation.used_at is None


async def test_invalid_unicode_password_is_rejected_without_changing_session(real_client, test_user):
    await login(real_client, test_user)
    response = await real_client.post(CHANGE, content=json.dumps({
        'current_password': 'password123', 'new_password': '\ud800-invalid-password',
    }), headers={'Content-Type': 'application/json'})
    assert response.status_code == 400
    assert (await real_client.get('/api/auth/me')).status_code == 200


async def test_invalid_unicode_reset_token_is_rejected(real_client, test_user, test_member_user):
    token = await issue(real_client, test_user, test_member_user)
    response = await real_client.post(RESET, content=json.dumps({
        'reset_token': token.split('.')[0] + '.\ud800', 'new_password': NEW_PASSWORD,
    }), headers={'Content-Type': 'application/json'})
    assert response.status_code == 401
    assert (await real_client.post(RESET, json={'reset_token': token,
                        'new_password': NEW_PASSWORD})).status_code == 200
