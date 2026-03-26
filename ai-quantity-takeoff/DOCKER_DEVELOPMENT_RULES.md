# Docker環境開発ルール（法典）

このドキュメントは、型枠積算CADシステムの開発において**絶対に遵守すべきルール**を定めた法典です。

## 🔴 CRITICAL RULES（絶対遵守事項）

### Rule 1: API接続先の指定

**禁止**: `localhost` の使用

**必須**: 以下のいずれかを使用

- `127.0.0.1` （IPv4アドレスを明示）
- `host.docker.internal` （Docker推奨のホスト参照）

**理由**:

- Windowsでは `localhost` がIPv6 (`::1`) に解決される場合があり、Dockerのポートマッピング（IPv4）と不一致
- `localhost` のDNS解決がキャッシュされ、古い情報が使われる可能性がある
- Hyper-V仮想スイッチとの競合により、接続が不安定になる

**適用箇所**:

- `frontend/.env.docker` の `NEXT_PUBLIC_API_URL`
- `docker-compose.yml` の環境変数デフォルト値
- フロントエンドのAPIクライアント設定

**例**:

```bash
# ❌ 禁止
NEXT_PUBLIC_API_URL=http://localhost:8085

# ✅ 正しい
NEXT_PUBLIC_API_URL=http://127.0.0.1:8085
# または
NEXT_PUBLIC_API_URL=http://host.docker.internal:8085
```

---

### Rule 2: Next.js環境変数の変更後の必須手順

**必須**: `NEXT_PUBLIC_*` 環境変数を変更した後は、**必ず** `--no-cache` でビルドすること

**理由**:

- Next.jsの `NEXT_PUBLIC_*` 環境変数はビルド時にクライアントサイドコードに焼き込まれる
- ランタイムでの変更は反映されない
- キャッシュを使用すると、古い環境変数がバンドルに残る

**手順**:

```bash
# 1. コンテナを停止
docker-compose stop web

# 2. キャッシュなしで再ビルド
docker-compose build --no-cache web

# 3. コンテナを起動
docker-compose up -d web
```

**検証方法**:

```javascript
// ブラウザコンソールで確認（ただしprocess.envは使えない）
// 代わりにネットワークタブでリクエストURLを確認
```

---

### Rule 3: SQLAlchemy 2.0の非同期パターン

**必須**: `async with` パターンを厳守し、`finally: close()` は書かないこと

**理由**:

- SQLAlchemy 2.0の `async with` は自動的にセッションをクローズする
- 明示的な `close()` は二重クローズを引き起こし、エラーの原因になる
- `async_sessionmaker` の `expire_on_commit=False` により、コミット後もオブジェクトにアクセス可能

**正しいパターン**:

```python
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI依存性注入用のデータベースセッション取得関数"""
    async with async_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        # async with が自動的にセッションをクローズするため、
        # 明示的な close() は不要（二重クローズを防ぐ）
```

**禁止パターン**:

```python
# ❌ これは書かない
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()  # ❌ 二重クローズ！
```

---

### Rule 4: バリデーションエラーのbytes型処理

**必須**: ファイルアップロードを含むエンドポイントでは、バリデーションエラーに `bytes` 型が含まれる可能性を考慮すること

**理由**:

- Pydanticのバリデーションエラーには、入力値がそのまま含まれる
- マルチパートリクエストの場合、ファイルデータ（`bytes` 型）が含まれる
- `bytes` 型はJSON化できず、エラーハンドラーがクラッシュする

**対策**:

1. **プロジェクト全体**: `app/schemas/base.py` の `SafeBytes` 型を使用
2. **エラーハンドラー**: `serialize_bytes()` 関数で `bytes` を文字列に変換

**実装例**:

```python
from app.schemas.base import serialize_bytes

def sanitize_error_detail(errors):
    """エラー詳細からbytes型を除去してJSON化可能にする"""
    sanitized = []
    for error in errors:
        sanitized_error = {}
        for key, value in error.items():
            if isinstance(value, bytes):
                sanitized_error[key] = serialize_bytes(value)
            elif isinstance(value, list):
                sanitized_error[key] = [
                    serialize_bytes(v) if isinstance(v, bytes) else v
                    for v in value
                ]
            else:
                sanitized_error[key] = value
        sanitized.append(sanitized_error)
    return sanitized
```

---

### Rule 5: Docker環境の完全リセット手順

**状況**: 原因不明のネットワークエラー、ポート競合、DBロック等が発生した場合

**手順**:

```bash
# 1. 全コンテナ停止 + ボリューム削除 + 孤立コンテナ削除
docker-compose down -v --remove-orphans

# 2. APIイメージの再ビルド（キャッシュなし）
docker-compose build --no-cache api

# 3. 全サービスの起動
docker-compose up -d

# 4. ログ確認
docker-compose logs -f
```

**効果**:

- 孤立コンテナの削除
- ゴーストポートのクリーンアップ
- ボリューム内の残留データ（DBロック等）の削除
- ネットワーク設定のリセット

---

## 📋 チェックリスト

新機能実装前に、以下を確認してください：

- [ ] API接続先は `127.0.0.1` または `host.docker.internal` を使用しているか？
- [ ] `NEXT_PUBLIC_*` 環境変数を変更した場合、`--no-cache` でビルドしたか？
- [ ] SQLAlchemy 2.0の `async with` パターンを使用しているか？
- [ ] ファイルアップロードエンドポイントで `bytes` 型のエラーハンドリングを実装したか？
- [ ] `docker-compose.yml` に `extra_hosts` を設定したか？

---

## 🔧 トラブルシューティング

### 問題: ブラウザからAPIにアクセスできない

**確認事項**:

1. `docker-compose ps` でコンテナが起動しているか
2. `netstat -ano | Select-String "8085"` でポートがリスニングしているか
3. `curl http://127.0.0.1:8085/` でホストから接続できるか
4. ブラウザのネットワークタブでリクエストURLを確認

**解決策**:

- `frontend/.env.docker` を `127.0.0.1` に変更
- フロントエンドを `--no-cache` で再ビルド

### 問題: SQLAlchemy関連のエラー

**確認事項**:

1. `async with` パターンを使用しているか
2. `finally: close()` を書いていないか
3. `echo=True` でSQLログを確認

**解決策**:

- `get_db()` 関数のパターンを確認
- `async_sessionmaker` の設定を確認

### 問題: バリデーションエラーで500エラー

**確認事項**:

1. エラーハンドラーで `bytes` 型を処理しているか
2. `app/schemas/base.py` の `SafeBytes` を使用しているか

**解決策**:

- `error_handlers.py` の `sanitize_error_detail()` を確認
- バックエンドログでスタックトレースを確認

---

## 📚 参考資料

- [Docker Compose - extra_hosts](https://docs.docker.com/compose/compose-file/compose-file-v3/#extra_hosts)
- [Next.js - Environment Variables](https://nextjs.org/docs/basic-features/environment-variables)
- [SQLAlchemy 2.0 - Async](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)
- [Pydantic - Custom Serializers](https://docs.pydantic.dev/latest/concepts/serialization/#custom-serializers)

---

**最終更新**: 2025-12-22  
**作成者**: AI Quantity Takeoff Team  
**バージョン**: 1.0.0
