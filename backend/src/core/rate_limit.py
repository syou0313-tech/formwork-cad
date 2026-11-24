"""レートリミッタ（slowapi）の共有インスタンス

2026-06-11 セキュリティ第2弾:
旧実装は main.py で Limiter 生成と 429 ハンドラ登録のみ行い、
SlowAPIMiddleware が未登録だったため default_limits が一度も適用されていなかった
（レートリミッタ死に）。本モジュールで Limiter を一元化し、
main.py がミドルウェアを登録、認証系の強い制限は各ルートのデコレータで掛ける。

運用上の前提:
- ストレージはプロセス内メモリ（uvicorn 1プロセス前提・再起動でリセット）
- 稼働の経路は ngrok → Next.js の rewrite → backend。接続元はいつも frontend コンテナなので、
  接続元をそのまま鍵にすると全員が 1 つの枠を共有し、未認証の攻撃者が全員のログインを止められる。
- X-Forwarded-For の左側は利用者が自由に書ける。信頼する中継が足した右側だけを読む。
  Next.js の rewrite はこの見出しに追記しない（next/dist/server/lib/router-utils/proxy-request.js に
  xfwd が無く、base-server.js は無い時だけ接続元を入れる）ので、足すのは ngrok の 1 段だけ。
  段数は RATE_LIMIT_TRUSTED_PROXY_HOPS（既定 1）、中継の名前は RATE_LIMIT_TRUSTED_PROXY_HOST。
- テストでは conftest が limiter.enabled = False にして無効化する
"""
import ipaddress
import socket
import time

from limits import parse as parse_limit
from slowapi import Limiter
from starlette.requests import Request

from src.config import settings

_PROXY_HOST_CACHE_SECONDS = 30.0
_proxy_host_cache: tuple[float, str, str | None] = (0.0, "", None)


def _resolve_proxy_host(host: str) -> str | None:
    """中継の名前を IP へ引く。コンテナの作り直しで変わるので短い間だけ覚える。"""
    global _proxy_host_cache
    now = time.monotonic()
    expires, cached_host, cached_ip = _proxy_host_cache
    if cached_host == host and now < expires:
        return cached_ip
    try:
        resolved: str | None = socket.gethostbyname(host)
    except OSError:
        resolved = None
    _proxy_host_cache = (now + _PROXY_HOST_CACHE_SECONDS, host, resolved)
    return resolved


def _peer_is_trusted_proxy(peer: str) -> bool:
    """接続元が信頼する中継か。名前を引けない時はプライベート帯かどうかで代える。"""
    try:
        if not ipaddress.ip_address(peer).is_private:
            return False
    except ValueError:
        return False
    host = settings.RATE_LIMIT_TRUSTED_PROXY_HOST.strip()
    if not host:
        return True
    resolved = _resolve_proxy_host(host)
    return resolved is None or resolved == peer


def client_ip_key(request: Request) -> str:
    """実クライアントIPの鍵関数。信頼する中継が足した X-Forwarded-For の値だけを使う。"""
    peer = request.client.host if request.client else "127.0.0.1"
    hops = settings.RATE_LIMIT_TRUSTED_PROXY_HOPS
    xff = request.headers.get("x-forwarded-for")
    if hops <= 0 or not xff or not _peer_is_trusted_proxy(peer):
        return peer
    entries = [entry.strip() for entry in xff.split(",") if entry.strip()]
    if len(entries) < hops:
        return peer
    candidate = entries[-hops]
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return peer
    return candidate


# 通常API: 300回/分/IP（エディタのバースト操作を許容しつつ、暴走スクリプトを遮断）
limiter = Limiter(key_func=client_ip_key, default_limits=["300/minute"])

# 認証系の強い制限（ルートデコレータで使用）
LOGIN_RATE_LIMIT = "10/minute"
# メールアドレス単位の失敗回数。接続元の枠とは別に数える（多数の接続元から 1 人を狙う総当たりを止める）。
# 成功は数えない。存在しないアドレスも同じに数え、登録の有無を応答の差で漏らさない
# 接続元の枠（10 回/分）より大きくして、1 つの接続元だけでは本人を締め出せないようにする
LOGIN_EMAIL_FAILURE_LIMIT = "20/minute"
REFRESH_RATE_LIMIT = "30/minute"
PASSWORD_RATE_LIMIT = "5/minute"

# 転籍受諾（POST /api/invitations/accept-transfer・2026-08-04 段階5-確定）。
# 認証不要でパスワードを検証する経路なので、ログインと同格以上に絞る。
# ここが無いと default_limits の 300回/分が適用され、
# **ログイン保護の外側に30倍緩い総当たり口ができる**（実測: 誤パスワード15連投で 429 が0回）。
# ログインより厳しくしているのは、転籍が「年に数回あるかどうか」の操作で、
# 正当な利用者が5回/分を超えて叩くことが実務上ありえないため
TRANSFER_RATE_LIMIT = "5/minute"

_login_email_limit = parse_limit(LOGIN_EMAIL_FAILURE_LIMIT)
_LOGIN_EMAIL_SCOPE = "login-email"


def _login_email_key(email: str) -> str:
    return email.strip().lower()


def login_email_blocked(email: str) -> bool:
    if not limiter.enabled:
        return False
    return not limiter.limiter.test(_login_email_limit, _LOGIN_EMAIL_SCOPE, _login_email_key(email))


def record_login_failure(email: str) -> None:
    if limiter.enabled:
        limiter.limiter.hit(_login_email_limit, _LOGIN_EMAIL_SCOPE, _login_email_key(email))
