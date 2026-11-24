"""実際のミドルウェア経路で、エラー・Cookie・CORS・ストリームも確かめる。"""
import pytest
import pytest_asyncio
from fastapi import Response
from httpx import ASGITransport, AsyncClient
from starlette.responses import StreamingResponse

from src.main import app

EXPECTED = {
    "strict-transport-security": "max-age=31536000",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
}


def assert_headers(response):
    for key, value in EXPECTED.items():
        assert response.headers.get_list(key) == [value]
    assert "x-powered-by" not in response.headers


@pytest_asyncio.fixture
async def secured_client():
    original_routes = list(app.router.routes)

    @app.get("/test-security/cookies")
    async def cookies():
        response = Response("ok", headers={"x-powered-by": "must-be-removed"})
        response.set_cookie("first", "one", httponly=True, samesite="lax", secure=True)
        response.set_cookie("second", "two", httponly=True, samesite="lax", secure=True)
        return response

    @app.get("/test-security/error")
    async def error():
        raise RuntimeError("synthetic failure")

    @app.get("/test-security/stream")
    async def stream():
        async def chunks():
            yield b"first\n"
            yield b"second\n"
        return StreamingResponse(chunks(), media_type="text/event-stream")

    try:
        async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False),
                               base_url="http://test") as client:
            yield client
    finally:
        app.router.routes[:] = original_routes


@pytest.mark.parametrize(("method", "path", "status"), [
    ("GET", "/", 200), ("GET", "/no-such-route", 404),
    ("HEAD", "/api/health", 405), ("GET", "/api/auth/me", 401),
    ("POST", "/api/auth/login", 422), ("GET", "/test-security/error", 500),
])
async def test_security_headers_on_success_and_errors(secured_client, method, path, status):
    response = await secured_client.request(method, path)
    assert response.status_code == status
    assert_headers(response)


async def test_cors_preflight_and_cookie_responses_stay_intact(secured_client):
    origin = "http://localhost:3000"
    response = await secured_client.options("/api/auth/login", headers={
        "Origin": origin, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "Content-Type, X-Requested-With",
    })
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"
    assert_headers(response)
    response = await secured_client.get("/test-security/cookies", headers={"Origin": origin})
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"
    cookies = response.headers.get_list("set-cookie")
    assert len(cookies) == 2
    assert all("HttpOnly" in value and "Secure" in value and "SameSite=lax" in value for value in cookies)
    assert response.cookies["first"] == "one"
    assert response.cookies["second"] == "two"
    assert_headers(response)


async def test_denied_cors_origin_stays_denied(secured_client):
    response = await secured_client.options("/api/auth/login", headers={
        "Origin": "https://untrusted.invalid", "Access-Control-Request-Method": "POST",
    })
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers
    assert_headers(response)


async def test_stream_keeps_body_and_content_type(secured_client):
    response = await secured_client.get("/test-security/stream")
    assert response.text == "first\nsecond\n"
    assert response.headers["content-type"].startswith("text/event-stream")
    assert_headers(response)
