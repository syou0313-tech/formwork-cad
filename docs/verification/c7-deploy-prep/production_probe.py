"""G6の隔離コンテナ内だけで使う確認。資格情報を出力しない。"""
import asyncio
import json
import sys
from urllib.parse import urlsplit

sys.path.insert(0, '/app')

from src.config import settings


def guard():
    url = urlsplit(settings.DATABASE_URL.replace('postgresql+asyncpg', 'postgresql'))
    assert url.path == '/formwork_guard_g6'
    assert (url.hostname or '').startswith('fwc1-ci-guardg6-runtime-')
    assert settings.DEBUG is False
    assert not settings.GEMINI_API_KEY and not settings.ANTHROPIC_API_KEY


async def seed():
    from src.core.security import get_password_hash
    from src.db.models import Organization, Project, User
    from src.db.session import async_session_maker, engine
    async with async_session_maker() as db:
        org = Organization(name='Synthetic production rehearsal', slug='guard-production')
        db.add(org)
        await db.flush()
        user = User(organization_id=org.id, email='guard@example.test', role='owner',
                    hashed_password=get_password_hash('password123'))
        db.add(user)
        await db.flush()
        db.add(Project(organization_id=org.id, created_by=user.id,
                       name='Synthetic production rehearsal'))
        await db.commit()
    await engine.dispose()
    return {'seeded_users': 1, 'seeded_projects': 1}


def worker():
    from src.celery_app import celery_app
    replies = celery_app.control.inspect(timeout=3).ping() or {}
    assert len(replies) == 1 and all(v.get('ok') == 'pong' for v in replies.values())
    result = celery_app.send_task('celery.accumulate', args=['guard-g6']).get(timeout=20)
    assert result == ['guard-g6']
    return {'worker_ping_count': 1, 'redis_task_roundtrip': True}


def http_flow():
    import httpx

    # 公開側のTLS終端後の契約を再現する。TLS通信そのものはこの道具の対象外。
    # Cookie jarにはHTTPSのURLを見せ、実際のHTTPは隔離ネットワークのAPIへ送る。
    class TerminatedHttps(httpx.BaseTransport):
        def __init__(self):
            self.inner = httpx.HTTPTransport()

        def handle_request(self, request):
            headers = request.headers.copy()
            headers['X-Forwarded-Proto'] = 'https'
            internal = httpx.Request(
                request.method, request.url.copy_with(scheme='http', host='127.0.0.1', port=8000),
                headers=headers, stream=request.stream, extensions=request.extensions,
            )
            return self.inner.handle_request(internal)

        def close(self):
            self.inner.close()

    origin = settings.CORS_ORIGINS.split(',')[0].strip()
    assert origin.startswith('https://')
    statuses = {}
    with httpx.Client(base_url=origin, transport=TerminatedHttps(), timeout=20,
                      headers={'Origin': origin}) as client:
        response = client.options('/api/auth/login', headers={
            'Access-Control-Request-Method': 'POST',
            'Access-Control-Request-Headers': 'Content-Type',
        })
        statuses['preflight'] = response.status_code
        assert response.status_code == 200
        assert response.headers['access-control-allow-origin'] == origin
        assert response.headers['access-control-allow-credentials'] == 'true'
        response = client.post('/api/auth/login', json={'email': 'guard@example.test', 'password': 'password123'})
        statuses['login'] = response.status_code
        assert response.status_code == 200
        headers = response.headers.get_list('set-cookie')
        assert len(headers) == 2
        assert all('Secure' in h and 'HttpOnly' in h and 'SameSite=lax' in h for h in headers)
        old = dict(response.cookies)
        response = client.get('/api/projects')
        statuses['projects'] = response.status_code
        assert response.status_code == 200 and response.json()['total'] == 1
        assert response.json()['projects'][0]['name'] == 'Synthetic production rehearsal'
        statuses['logout'] = client.post('/api/auth/logout').status_code
        assert statuses['logout'] == 200
        statuses['after_logout'] = client.get('/api/projects').status_code
        assert statuses['after_logout'] == 401
        client.cookies.update(old)
        statuses['replayed_cookie'] = client.get('/api/projects').status_code
        assert statuses['replayed_cookie'] == 401
        for path in ('/docs', '/openapi.json', '/redoc'):
            statuses[path] = client.get(path).status_code
            assert statuses[path] == 404
        response = client.options('/api/auth/login', headers={
            'Origin': 'https://unlisted.ngrok-free.dev', 'Access-Control-Request-Method': 'POST',
        })
        statuses['unlisted_origin'] = response.status_code
        assert response.status_code == 400 and 'access-control-allow-origin' not in response.headers
    return {'http_statuses': statuses, 'secure_cookies': 2, 'projects_seen': 1,
            'transport': 'real internal HTTP after simulated HTTPS termination',
            'tls_handshake_tested': False}


def main():
    guard()
    mode = sys.argv[1]
    if mode == 'seed':
        result = asyncio.run(seed())
    elif mode == 'worker':
        result = worker()
    elif mode == 'http':
        result = http_flow()
    else:
        raise ValueError('unknown probe')
    print('GUARD_RESULT=' + json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # 引数や応答・Cookie・環境変数を例外表示へ流さない。
        print('GUARD_ERROR=' + type(error).__name__)
        sys.exit(1)
