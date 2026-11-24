"""通行証の失効、平文を残さない保存、既存セッションの移行。"""
import hashlib
import asyncio
import importlib.util
import json
import statistics
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from jose import jwt
from httpx import AsyncClient, ASGITransport
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

from src.config import settings
from src.core.security import create_access_token, create_refresh_token, get_password_hash
from src.db.models import Invitation, Organization, RefreshToken, User
from src.main import app
from src.api.deps import get_db


@pytest_asyncio.fixture
async def repeatable_client(real_client, async_db_engine):
    """公開APIと同じ分離レベルでも競合の失敗を確認する。"""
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


async def login(client, user):
    response = await client.post('/api/auth/login', json={
        'email': user.email, 'password': 'password123',
    })
    assert response.status_code == 200
    return dict(response.cookies)


@pytest.mark.parametrize('change', ['logout', 'password', 'disabled', 'reenabled',
                                   'sql_password', 'sql_disabled', 'sql_reenabled'])
async def test_old_credentials_are_rejected(real_client, async_db_session, test_user, change):
    cookies = await login(real_client, test_user)
    if change == 'logout':
        # An access-only logout must also revoke every refresh session.
        real_client.cookies.clear()
        real_client.cookies.set('access_token', cookies['access_token'])
        assert (await real_client.post('/api/auth/logout')).status_code == 200
    elif change.startswith('sql_'):
        # Existing maintenance scripts also update users without the ORM.
        values = {'uid': test_user.id}
        if change == 'sql_password':
            values['password'] = get_password_hash('changed-through-maintenance')
            statement = 'UPDATE users SET hashed_password=:password WHERE id=:uid'
        else:
            statement = 'UPDATE users SET is_active=false WHERE id=:uid'
        await async_db_session.execute(text(statement), values)
        await async_db_session.commit()
        if change == 'sql_reenabled':
            await async_db_session.execute(text('UPDATE users SET is_active=true WHERE id=:uid'), values)
            await async_db_session.commit()
    else:
        if change == 'password':
            test_user.hashed_password = get_password_hash('different-long-password')
        else:
            test_user.is_active = False
        await async_db_session.commit()
        if change == 'reenabled':
            test_user.is_active = True
            await async_db_session.commit()
    real_client.cookies.clear()
    real_client.cookies.update(cookies)
    assert (await real_client.get('/api/auth/me')).status_code == 401
    assert (await real_client.post('/api/auth/refresh')).status_code == 401


async def test_logout_revokes_other_device_but_new_login_works(real_client, test_user):
    first = await login(real_client, test_user)
    second = await login(real_client, test_user)
    assert (await real_client.post('/api/auth/logout')).status_code == 200
    for cookies in [first, second]:
        real_client.cookies.clear()
        real_client.cookies.update(cookies)
        assert (await real_client.get('/api/auth/me')).status_code == 401
        assert (await real_client.post('/api/auth/refresh')).status_code == 401
    await login(real_client, test_user)
    assert (await real_client.get('/api/auth/me')).status_code == 200
    assert (await real_client.post('/api/auth/refresh')).status_code == 200


async def test_simultaneous_rotation_accepts_only_once(real_client, test_user):
    cookies = await login(real_client, test_user)

    async def refresh():
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test',
                               cookies=cookies) as client:
            return (await client.post('/api/auth/refresh')).status_code

    assert sorted(await asyncio.gather(refresh(), refresh())) == [200, 401]


async def test_rotation_cannot_restore_logged_out_session(real_client, test_user):
    cookies = await login(real_client, test_user)

    async def post(path):
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test',
                               cookies=cookies) as client:
            return await client.post(path)

    refreshed, logged_out = await asyncio.gather(post('/api/auth/refresh'), post('/api/auth/logout'))
    assert logged_out.status_code == 200
    assert refreshed.status_code in (200, 401)
    if refreshed.status_code == 200:
        real_client.cookies.clear()
        real_client.cookies.update(refreshed.cookies)
        assert (await real_client.get('/api/auth/me')).status_code == 401
        assert (await real_client.post('/api/auth/refresh')).status_code == 401


async def test_production_isolation_rotation_and_logout(repeatable_client, test_user):
    cookies = await login(repeatable_client, test_user)

    async def post(path):
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test',
                               cookies=cookies) as client:
            return await client.post(path)

    rotations = await asyncio.gather(post('/api/auth/refresh'), post('/api/auth/refresh'))
    assert sum(r.status_code == 200 for r in rotations) == 1
    assert all(r.status_code in (200, 401, 409) for r in rotations)
    assert (await post('/api/auth/refresh')).status_code == 401
    cookies = await login(repeatable_client, test_user)
    rotated, logout = await asyncio.gather(post('/api/auth/refresh'), post('/api/auth/logout'))
    # 公開と同じ40001→409。取引は破棄されるので新しい要求でやり直す。
    if logout.status_code == 409:
        logout = await post('/api/auth/logout')
    assert logout.status_code == 200
    assert rotated.status_code in (200, 401, 409)
    if rotated.status_code == 200:
        repeatable_client.cookies.clear()
        repeatable_client.cookies.update(rotated.cookies)
        assert (await repeatable_client.get('/api/auth/me')).status_code == 401
        assert (await repeatable_client.post('/api/auth/refresh')).status_code == 401


async def test_rotation_stores_only_digest(real_client, async_db_session, test_user):
    cookies = await login(real_client, test_user)
    for _ in range(2):
        rows = (await async_db_session.execute(select(RefreshToken))).scalars().all()
        assert len(rows) == 1
        assert rows[0].token is None
        assert rows[0].token_hash == hashlib.sha256(cookies['refresh_token'].encode()).hexdigest()
        previous = cookies['refresh_token']
        response = await real_client.post('/api/auth/refresh')
        assert response.status_code == 200
        cookies = dict(response.cookies)
        assert cookies['refresh_token'] != previous
        real_client.cookies.clear()
        real_client.cookies.set('refresh_token', previous)
        assert (await real_client.post('/api/auth/refresh')).status_code == 401
        real_client.cookies.clear()
        real_client.cookies.update(cookies)
        async_db_session.expire_all()


@pytest.mark.parametrize('transfer', [False, True])
async def test_invitation_sessions_are_hashed_and_usable(
    real_client, async_db_session, test_member_user, transfer,
):
    target = Organization(name='Synthetic organization', slug='synthetic-target')
    async_db_session.add(target)
    await async_db_session.flush()
    invitation = Invitation(organization_id=target.id, email=(test_member_user.email if transfer
                             else 'synthetic-new@example.test'), role='member',
                            token='synthetic-invitation', allow_transfer=transfer)
    async_db_session.add(invitation)
    await async_db_session.commit()
    if transfer:
        old = await login(real_client, test_member_user)
        path = '/api/invitations/accept-transfer'
        body = {'token': invitation.token, 'current_password': 'password123'}
    else:
        path = '/api/invitations/accept'
        body = {'token': invitation.token, 'password': 'synthetic-new-password', 'full_name': 'Test'}
    response = await real_client.post(path, json=body)
    assert response.status_code == 200
    assert (await real_client.get('/api/auth/me')).status_code == 200
    assert (await real_client.post('/api/auth/refresh')).status_code == 200
    rows = (await async_db_session.execute(select(RefreshToken))).scalars().all()
    assert rows and all(row.token is None and len(row.token_hash) == 64 for row in rows)
    if transfer:
        real_client.cookies.clear()
        real_client.cookies.update(old)
        assert (await real_client.get('/api/auth/me')).status_code == 401
        assert (await real_client.post('/api/auth/refresh')).status_code == 401


async def test_digest_comparison_is_constant_time(real_client, test_user, monkeypatch):
    import src.api.auth as auth
    await login(real_client, test_user)
    comparisons = []
    original = auth.secrets.compare_digest

    def compare(a, b):
        comparisons.append((len(a), len(b)))
        return original(a, b)

    monkeypatch.setattr(auth.secrets, 'compare_digest', compare)
    assert (await real_client.post('/api/auth/refresh')).status_code == 200
    assert (64, 64) in comparisons


async def test_optional_auth_rejects_revoked_credentials(client, async_db_session, test_user):
    from starlette.requests import Request
    from src.api.deps import get_current_user_optional
    cookies = await login(client, test_user)
    assert (await client.post('/api/auth/logout')).status_code == 200
    user = await get_current_user_optional(Request({'type': 'http'}), async_db_session,
                                           cookies['access_token'])
    assert user is None


async def test_generation_check_uses_one_existing_query(real_client, async_db_engine, test_user):
    await login(real_client, test_user)
    queries, milliseconds = [], []

    def count(conn, cursor, statement, params, context, executemany):
        if statement.lstrip().upper().startswith('SELECT'):
            queries.append(statement)

    event.listen(async_db_engine.sync_engine, 'before_cursor_execute', count)
    try:
        for _ in range(30):
            start = time.perf_counter()
            response = await real_client.get('/api/auth/me')
            milliseconds.append((time.perf_counter() - start) * 1000)
            assert response.status_code == 200
    finally:
        event.remove(async_db_engine.sync_engine, 'before_cursor_execute', count)
    assert len(queries) == 30
    assert all('users.token_version' in query for query in queries)
    proof = {'requests': 30, 'selects': len(queries),
             'median_ms': round(statistics.median(milliseconds), 3),
             'max_ms': round(max(milliseconds), 3)}
    if Path('/proof').is_dir():
        Path('/proof/guard-auth-query-cost.json').write_text(json.dumps(proof))


def migration():
    path = Path(__file__).parents[1] / 'alembic/versions/20261125_auth_generation.py'
    spec = importlib.util.spec_from_file_location('auth_generation_migration', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def migrate(engine, direction):
    module = migration()

    def run(connection):
        module.op = Operations(MigrationContext.configure(connection))
        getattr(module, direction)()

    async with engine.begin() as connection:
        await connection.run_sync(run)


async def test_legacy_rows_migrate_without_logging_out_and_schema_rolls_back(
    real_client, async_db_engine, async_db_session, test_user,
):
    uid, oid = test_user.id, test_user.organization_id
    # Real pre-migration JWTs have no generation claim.
    def legacy(token):
        claims = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=['HS256'])
        claims.pop('ver', None)
        return jwt.encode(claims, settings.JWT_SECRET_KEY, algorithm='HS256')

    access = legacy(create_access_token(uid, oid, 'owner'))
    refresh = legacy(create_refresh_token(uid, oid, 'owner'))
    await async_db_session.close()
    await migrate(async_db_engine, 'downgrade')
    async with async_db_engine.begin() as conn:
        await conn.execute(text('INSERT INTO refresh_tokens (id, user_id, token, expires_at) '
                                'VALUES (gen_random_uuid(), :uid, :token, :expires)'),
                           {'uid': uid, 'token': refresh,
                            'expires': datetime.utcnow() + timedelta(days=1)})
    await migrate(async_db_engine, 'upgrade')
    async with async_db_engine.connect() as conn:
        rows = (await conn.execute(text('SELECT token, token_hash FROM refresh_tokens'))).all()
        assert rows == [(None, hashlib.sha256(refresh.encode()).hexdigest())]
    real_client.cookies.update({'access_token': access, 'refresh_token': refresh})
    assert (await real_client.get('/api/auth/me')).status_code == 200
    assert (await real_client.post('/api/auth/refresh')).status_code == 200
    assert (await real_client.post('/api/auth/logout')).status_code == 200
    real_client.cookies.clear()
    real_client.cookies.set('access_token', access)
    assert (await real_client.get('/api/auth/me')).status_code == 401
    await login(real_client, test_user)
    await migrate(async_db_engine, 'downgrade')
    async with async_db_engine.connect() as conn:
        assert (await conn.execute(text('SELECT count(*) FROM users WHERE id=:uid'), {'uid': uid})).scalar() == 1
        tokens = (await conn.execute(text('SELECT token FROM refresh_tokens'))).scalars().all()
        assert tokens and all(t.startswith('revoked-sha256:') for t in tokens)
    # Downgrading cannot recover plaintext. Re-upgrading must keep those sessions revoked.
    await migrate(async_db_engine, 'upgrade')
    assert (await real_client.post('/api/auth/refresh')).status_code == 401
    real_client.cookies.clear()
    real_client.cookies.set('access_token', access)
    assert (await real_client.get('/api/auth/me')).status_code == 401
