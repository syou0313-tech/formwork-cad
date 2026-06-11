"""レートリミッタ（slowapi）の共有インスタンス

2026-06-11 セキュリティ第2弾:
旧実装は main.py で Limiter 生成と 429 ハンドラ登録のみ行い、
SlowAPIMiddleware が未登録だったため default_limits が一度も適用されていなかった
（レートリミッタ死に）。本モジュールで Limiter を一元化し、
main.py がミドルウェアを登録、認証系の強い制限は各ルートのデコレータで掛ける。

運用上の前提:
- ストレージはプロセス内メモリ（uvicorn 1プロセス前提・再起動でリセット）
- 本システムの本線経路はブラウザ→Next.js rewrite→backend のため、接続元 peer は
  常に frontend コンテナの単一IPになる。peer をそのまま鍵にすると login 10/min が
  全ユーザー共有の上限となり、未認証の攻撃者が全員のログインを 429 で遮断できる
  （敵対レビューで実証）。そこで直近ホップがプライベート帯（dockerネット内の
  信頼プロキシ）のときのみ X-Forwarded-For 先頭＝実クライアントを鍵に使う。
  XFF はクライアント偽装可能なため、信頼ホップ経由以外では peer を使う
  （偽装でバケットを散らされても「制限なし」だった従来より悪化しない割り切り）
- テストでは conftest が limiter.enabled = False にして無効化する
"""
import ipaddress

from slowapi import Limiter
from starlette.requests import Request


def client_ip_key(request: Request) -> str:
    """実クライアントIPの鍵関数（信頼プロキシ＝プライベート帯経由のみ XFF を採用）"""
    peer = request.client.host if request.client else "127.0.0.1"
    xff = request.headers.get("x-forwarded-for")
    if xff:
        try:
            if ipaddress.ip_address(peer).is_private:
                return xff.split(",")[0].strip()
        except ValueError:
            pass
    return peer


# 通常API: 300回/分/IP（エディタのバースト操作を許容しつつ、暴走スクリプトを遮断）
limiter = Limiter(key_func=client_ip_key, default_limits=["300/minute"])

# 認証系の強い制限（ルートデコレータで使用）
LOGIN_RATE_LIMIT = "10/minute"
REFRESH_RATE_LIMIT = "30/minute"
