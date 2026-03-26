# 型枠工事積算ソフト - Docker環境構築ガイド

## Docker環境の準備完了

以下のDockerファイルを作成しました:

### 1. Dockerfile

FastAPIアプリケーションをコンテナ化するための設定ファイル

- Python 3.11ベースイメージ
- 依存ライブラリの自動インストール
- Uvicornサーバーの自動起動

### 2. docker-compose.yml

アプリケーション全体を管理する設定ファイル

- FastAPIアプリケーションサービス
- ポート8000でアクセス可能
- ソースコードのホットリロード対応
- データベースファイルの永続化（dataディレクトリ）
- PostgreSQL設定（将来用、現在はコメントアウト）

### 3. .dockerignore

Dockerイメージに含めないファイルを指定

- 仮想環境（venv）
- データベースファイル
- 環境変数ファイル
- IDE設定ファイル

## Docker環境の起動方法

### 前提条件

Docker Desktopがインストールされ、**起動している**必要があります。

### 起動手順

#### 1. Docker Desktopの起動確認

Windowsのタスクバーまたはスタートメニューから「Docker Desktop」を起動してください。
Docker Desktopが完全に起動するまで待ちます（通常30秒〜1分程度）。

#### 2. Dockerコンテナのビルドと起動

```powershell
# プロジェクトディレクトリで実行
docker-compose up --build -d
```

**オプション説明**:

- `--build`: イメージを再ビルド
- `-d`: バックグラウンドで実行（デタッチモード）

#### 3. 起動確認

```powershell
# コンテナの状態を確認
docker-compose ps

# ログを確認
docker-compose logs -f app
```

#### 4. アプリケーションへのアクセス

ブラウザで以下にアクセス:

- **アプリケーション**: <http://localhost:8000>
- **API ドキュメント**: <http://localhost:8000/docs>
- **ReDoc**: <http://localhost:8000/redoc>

## Docker環境の管理コマンド

### コンテナの停止

```powershell
docker-compose down
```

### コンテナの再起動

```powershell
docker-compose restart
```

### ログの確認

```powershell
# 全ログを表示
docker-compose logs

# リアルタイムでログを追跡
docker-compose logs -f

# 特定のサービスのログのみ
docker-compose logs -f app
```

### コンテナ内でコマンド実行

```powershell
# コンテナ内でシェルを起動
docker-compose exec app /bin/bash

# Pythonコマンドを実行
docker-compose exec app python -m pytest
```

### イメージの再ビルド（強制）

```powershell
docker-compose build --no-cache
docker-compose up -d
```

## トラブルシューティング

### ポート8000が既に使用されている

```powershell
# ポートを使用しているプロセスを確認
netstat -ano | findstr :8000

# プロセスを停止（PIDは上記コマンドで確認）
taskkill /F /PID <PID番号>
```

### Docker Desktopが起動していない

エラーメッセージ: `error during connect: This error may indicate that the docker daemon is not running`

**対処法**:

1. Windowsのスタートメニューから「Docker Desktop」を検索して起動
2. タスクバーにDockerアイコンが表示され、「Docker Desktop is running」と表示されるまで待つ
3. 再度 `docker-compose up --build -d` を実行

### コンテナが起動しない

```powershell
# 詳細なログを確認
docker-compose logs app

# コンテナを削除して再作成
docker-compose down
docker-compose up --build
```

## Docker vs 仮想環境（venv）

### Dockerを使用するメリット

✅ **環境の一貫性**: 開発・本番環境が完全に同一
✅ **セットアップの簡素化**: `docker-compose up` 一発で起動
✅ **依存関係の分離**: システム環境に影響を与えない
✅ **スケーラビリティ**: 複数のサービス（DB、Redis等）を簡単に追加
✅ **デプロイの容易性**: クラウド環境へのデプロイが簡単

### 仮想環境（venv）を使用する場合

開発中にDockerを使わず、直接Pythonで実行したい場合:

```powershell
# 仮想環境をアクティベート
.\venv\Scripts\Activate.ps1

# サーバーを起動
python -m uvicorn src.main:app --reload
```

## 現在の状況

✅ Dockerファイル作成完了
✅ docker-compose.yml作成完了
✅ .dockerignore作成完了
✅ dataディレクトリ作成完了
⏸️ Docker Desktopの起動が必要

**次のステップ**: Docker Desktopを起動後、`docker-compose up --build -d` を実行してください。

---

**作成日**: 2025-12-04  
**最終更新**: 2025-12-04 18:05
