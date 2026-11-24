"""DEBUG=false の配信設定。鍵は既存の試験用定数のみ使う。外部へ送信しない。"""
import importlib.util
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.api.deps import get_db
from src.config import Settings, settings
from src.db.models import Invitation
from tests.test_ai_config import GOOD_PRODUCTION_VALUES

ORIGIN = GOOD_PRODUCTION_VALUES['CORS_ORIGINS']


@pytest.fixture
def production_app(monkeypatch):
    monkeypatch.setattr(settings, 'DEBUG', False)
    monkeypatch.setattr(settings, 'CORS_ORIGINS', ORIGIN + ', https://second.example.test ')
    path = Path(__file__).parents[1] / 'src/main.py'
    spec = importlib.util.spec_from_file_location('src._guard_production_main', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.app


@pytest_asyncio.fixture
async def production_client(production_app):
    async with AsyncClient(transport=ASGITransport(app=production_app, raise_app_exceptions=False),
                           base_url=ORIGIN) as client:
        yield client


@pytest.mark.parametrize('path', ['/docs', '/openapi.json', '/redoc'])
async def test_production_documentation_is_not_published(production_client, path):
    assert (await production_client.get(path)).status_code == 404


@pytest.mark.parametrize('origin', [ORIGIN, 'https://second.example.test'])
async def test_production_cors_uses_configured_origins(production_client, origin):
    response = await production_client.options('/api/auth/login', headers={
        'Origin': origin, 'Access-Control-Request-Method': 'POST',
        'Access-Control-Request-Headers': 'Content-Type, X-Requested-With',
    })
    assert response.status_code == 200
    assert response.headers['access-control-allow-origin'] == origin
    assert response.headers['access-control-allow-credentials'] == 'true'


@pytest.mark.parametrize('origin', ['https://unlisted.ngrok-free.dev', 'http://localhost:3000'])
async def test_production_does_not_implicitly_allow_development_origins(production_client, origin):
    response = await production_client.options('/api/auth/login', headers={
        'Origin': origin, 'Access-Control-Request-Method': 'POST',
    })
    assert response.status_code == 400
    assert 'access-control-allow-origin' not in response.headers


async def test_production_error_does_not_expose_details(production_app, production_client):
    @production_app.get('/test-production-error')
    def error():
        raise RuntimeError('synthetic internal detail')

    response = await production_client.get('/test-production-error')
    assert response.status_code == 500
    assert 'synthetic internal detail' not in response.text
    assert response.json()['error']['details'] == {}
    assert production_app.debug is False


def test_invalid_production_settings_do_not_echo_input_values():
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, **{**GOOD_PRODUCTION_VALUES, 'CORS_ORIGINS': ''})
    assert 'CORS_ORIGINS' in str(error.value)
    assert 'input_value=' not in str(error.value)


@pytest_asyncio.fixture
async def production_db_client(production_app, production_client, async_db_engine):
    factory = async_sessionmaker(async_db_engine, expire_on_commit=False)

    async def sessions():
        async with factory() as session:
            yield session

    production_app.dependency_overrides[get_db] = sessions
    yield production_client


async def test_https_login_list_logout_with_secure_cookies(production_db_client, test_user):
    client = production_db_client
    response = await client.post('/api/auth/login', json={'email': test_user.email, 'password': 'password123'},
                                 headers={'Origin': ORIGIN, 'X-Forwarded-Proto': 'https'})
    assert response.status_code == 200
    cookie_headers = response.headers.get_list('set-cookie')
    assert len(cookie_headers) == 2
    assert all('Secure' in c and 'HttpOnly' in c and 'SameSite=lax' in c for c in cookie_headers)
    saved = dict(response.cookies)
    assert (await client.get('/api/projects', headers={'Origin': ORIGIN})).status_code == 200
    assert (await client.post('/api/auth/logout')).status_code == 200
    assert (await client.get('/api/projects')).status_code == 401
    client.cookies.update(saved)
    assert (await client.get('/api/projects')).status_code == 401


@pytest.mark.parametrize('transfer', [False, True])
async def test_production_invitation_cookies_are_secure(production_db_client, async_db_session,
                                                       test_member_user, other_user, transfer):
    invitation = Invitation(organization_id=other_user.organization_id,
                            email=test_member_user.email if transfer else 'production-new@example.test',
                            token='synthetic-production-invitation', role='member',
                            invited_by=other_user.id, allow_transfer=transfer)
    async_db_session.add(invitation)
    await async_db_session.commit()
    path = '/api/invitations/accept-transfer' if transfer else '/api/invitations/accept'
    body = ({'token': invitation.token, 'current_password': 'password123'} if transfer
            else {'token': invitation.token, 'password': 'Synthetic-invited-password-53', 'full_name': 'Synthetic'})
    response = await production_db_client.post(path, json=body)
    assert response.status_code == 200
    cookies = response.headers.get_list('set-cookie')
    assert len(cookies) == 2
    assert all('Secure' in c and 'HttpOnly' in c for c in cookies)


@pytest.mark.parametrize('path', ['/docs', '/openapi.json', '/redoc'])
async def test_development_documentation_remains_available(real_client, path):
    assert (await real_client.get(path)).status_code == 200
