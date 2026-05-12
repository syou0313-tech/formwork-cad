# 型枠工事積算ソフト - アーキテクチャ設計書

## 1. システムアーキテクチャ概要

### 1.1 アーキテクチャパターン

本システムは**レイヤードアーキテクチャ**と**組織図モデル**を組み合わせた設計を採用します。

```
┌─────────────────────────────────────┐
│     プレゼンテーション層              │
│   (FastAPI + Swagger UI)            │
└─────────────────────────────────────┘
              ↓
┌─────────────────────────────────────┐
│        API層 (api/)                 │
│   - ルーティング                     │
│   - リクエスト/レスポンス処理         │
└─────────────────────────────────────┘
              ↓
┌─────────────────────────────────────┐
│     ビジネスロジック層 (services/)   │
│   - 積算計算ロジック                 │
│   - データ処理                       │
└─────────────────────────────────────┘
              ↓
┌─────────────────────────────────────┐
│   データアクセス層 (db/models.py)    │
│   - SQLAlchemy ORM                  │
└─────────────────────────────────────┘
              ↓
┌─────────────────────────────────────┐
│      データベース (SQLite)           │
└─────────────────────────────────────┘
```

### 1.2 設計原則

1. **関心の分離**: 各層は明確な責任を持つ
2. **依存性の逆転**: 上位層は下位層に依存するが、詳細には依存しない
3. **単一責任の原則**: 各モジュールは1つの責任のみを持つ
4. **開放閉鎖の原則**: 拡張に開いており、修正に閉じている

## 2. ディレクトリ構造

```
formwork_estimation_system/
│
├── src/                          # ソースコードのルート
│   ├── main.py                   # アプリケーションエントリーポイント
│   │
│   ├── core/                     # コア機能・共通設定
│   │   ├── __init__.py
│   │   ├── config.py             # 環境変数、設定管理
│   │   └── app_setup.py          # FastAPIアプリケーション初期化
│   │
│   ├── api/                      # APIエンドポイント層
│   │   ├── __init__.py
│   │   ├── projects.py           # プロジェクト管理API
│   │   ├── estimations.py        # 積算データAPI
│   │   └── masters.py            # マスタデータAPI
│   │
│   ├── services/                 # ビジネスロジック層
│   │   ├── __init__.py
│   │   ├── project_service.py    # プロジェクト管理ロジック
│   │   ├── estimation_service.py # 積算計算ロジック
│   │   └── master_service.py     # マスタデータ管理ロジック
│   │
│   ├── db/                       # データベース関連
│   │   ├── __init__.py
│   │   ├── database.py           # DB接続設定
│   │   ├── models.py             # SQLAlchemyモデル定義
│   │   └── session.py            # セッション管理
│   │
│   └── schemas/                  # Pydanticスキーマ
│       ├── __init__.py
│       ├── project.py            # プロジェクト関連スキーマ
│       ├── estimation.py         # 積算データ関連スキーマ
│       └── master.py             # マスタデータ関連スキーマ
│
├── tests/                        # テストコード
│   ├── __init__.py
│   ├── test_api/                 # APIテスト
│   ├── test_services/            # サービス層テスト
│   └── test_db/                  # データベーステスト
│
├── docs/                         # ドキュメント
│   ├── 01_requirements_definition.md
│   ├── 02_architecture_design.md (このファイル)
│   └── 03_database_schema.md
│
├── .env                          # 環境変数（Gitには含めない）
├── .gitignore                    # Git除外設定
├── requirements.txt              # Python依存ライブラリ
├── README.md                     # プロジェクト説明
├── guideline.md                  # プロジェクトガイドライン
├── taskplan.md                   # タスク管理
├── memory_state.md               # 長期記憶
└── execution_log.md              # 実行ログ
```

## 3. 各層の詳細設計

### 3.1 API層 (`src/api/`)

**責務**: HTTPリクエストの受付とレスポンスの返却

#### 3.1.1 projects.py - プロジェクト管理API

```python
# エンドポイント例
GET    /api/projects          # プロジェクト一覧取得
GET    /api/projects/{id}     # プロジェクト詳細取得
POST   /api/projects          # プロジェクト新規作成
PUT    /api/projects/{id}     # プロジェクト更新
DELETE /api/projects/{id}     # プロジェクト削除
```

#### 3.1.2 estimations.py - 積算データAPI

```python
GET    /api/estimations                    # 積算データ一覧
GET    /api/estimations/{id}               # 積算データ詳細
POST   /api/estimations                    # 積算データ作成
PUT    /api/estimations/{id}               # 積算データ更新
POST   /api/estimations/{id}/calculate     # 積算計算実行
```

#### 3.1.3 masters.py - マスタデータAPI

```python
GET    /api/masters/materials     # 材料マスタ一覧
POST   /api/masters/materials     # 材料マスタ追加
GET    /api/masters/labor         # 労務単価マスタ一覧
POST   /api/masters/labor         # 労務単価マスタ追加
```

### 3.2 サービス層 (`src/services/`)

**責務**: ビジネスロジックの実装

#### 3.2.1 estimation_service.py - 積算計算ロジック

```python
class EstimationService:
    def calculate_material_cost(data) -> Decimal:
        """材料費計算"""
        
    def calculate_labor_cost(data) -> Decimal:
        """労務費計算"""
        
    def calculate_overhead(data) -> Decimal:
        """諸経費計算"""
        
    def calculate_total(data) -> EstimationResult:
        """合計金額計算"""
```

#### 3.2.2 project_service.py - プロジェクト管理ロジック

```python
class ProjectService:
    def create_project(data) -> Project:
        """プロジェクト作成"""
        
    def get_project(id) -> Project:
        """プロジェクト取得"""
        
    def update_project(id, data) -> Project:
        """プロジェクト更新"""
```

### 3.3 データアクセス層 (`src/db/`)

**責務**: データベース操作

#### 3.3.1 models.py - データモデル定義

```python
# SQLAlchemyモデル
class Project(Base):
    """プロジェクトモデル"""
    
class Estimation(Base):
    """積算データモデル"""
    
class Material(Base):
    """材料マスタモデル"""
```

#### 3.3.2 database.py - DB接続管理

```python
# データベース接続設定
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(engine)
```

### 3.4 スキーマ層 (`src/schemas/`)

**責務**: データバリデーションとシリアライゼーション

```python
# Pydanticスキーマ
class ProjectCreate(BaseModel):
    """プロジェクト作成リクエスト"""
    
class ProjectResponse(BaseModel):
    """プロジェクトレスポンス"""
    
class EstimationCreate(BaseModel):
    """積算データ作成リクエスト"""
```

## 4. データフロー

### 4.1 プロジェクト作成のフロー

```
1. クライアント → POST /api/projects (JSON)
2. API層 → リクエストバリデーション (Pydantic)
3. API層 → ProjectService.create_project()
4. Service層 → ビジネスロジック実行
5. Service層 → DB層にデータ保存
6. DB層 → SQLAlchemy ORM経由でINSERT
7. DB層 → 保存されたデータを返却
8. Service層 → データをAPI層に返却
9. API層 → レスポンスをJSON化
10. クライアント ← 201 Created (JSON)
```

### 4.2 積算計算のフロー

```
1. クライアント → POST /api/estimations/{id}/calculate
2. API層 → EstimationService.calculate_total()
3. Service層 → 積算データを取得
4. Service層 → calculate_material_cost()
5. Service層 → calculate_labor_cost()
6. Service層 → calculate_overhead()
7. Service層 → 合計金額を計算
8. Service層 → 計算結果をDBに保存
9. API層 → 計算結果をレスポンス
10. クライアント ← 200 OK (計算結果JSON)
```

## 5. 技術スタック詳細

### 5.1 バックエンド

| 技術 | バージョン | 用途 |
|------|-----------|------|
| Python | 3.11+ | プログラミング言語 |
| FastAPI | 0.104+ | Webフレームワーク |
| Uvicorn | 0.24+ | ASGIサーバー |
| SQLAlchemy | 2.0+ | ORM |
| Pydantic | 2.5+ | データバリデーション |
| SQLite | 3.x | データベース（開発） |

### 5.2 開発ツール

| 技術 | 用途 |
|------|------|
| pytest | テストフレームワーク |
| black | コードフォーマッター |
| flake8 | リンター |
| mypy | 型チェック |

## 6. セキュリティ設計

### 6.1 入力バリデーション

- Pydanticスキーマによる厳格な型チェック
- SQLインジェクション対策（SQLAlchemy ORM使用）
- XSS対策（適切なエスケープ処理）

### 6.2 エラーハンドリング

- 例外の適切なキャッチと処理
- ユーザーフレンドリーなエラーメッセージ
- 詳細なエラーログの記録

## 7. パフォーマンス設計

### 7.1 データベース最適化

- 適切なインデックスの設定
- N+1問題の回避（eager loading）
- コネクションプーリング

### 7.2 キャッシング戦略

- マスタデータのキャッシング（将来実装）
- 計算結果のキャッシング（将来実装）

## 8. 拡張性設計

### 8.1 将来の拡張ポイント

1. **認証・認可**: JWT認証の追加
2. **ファイルアップロード**: 図面ファイルの添付
3. **レポート機能**: PDF/Excel出力
4. **API バージョニング**: `/api/v1/`, `/api/v2/`
5. **マイクロサービス化**: 機能ごとのサービス分割

### 8.2 スケーラビリティ

- 水平スケーリング可能な設計
- ステートレスなAPI設計
- データベースの移行容易性（SQLite → PostgreSQL）

## 9. テスト戦略

### 9.1 テストレベル

1. **ユニットテスト**: 各関数・メソッドの単体テスト
2. **統合テスト**: API層からDB層までの統合テスト
3. **E2Eテスト**: 実際のユースケースのテスト

### 9.2 テストカバレッジ目標

- コードカバレッジ: 80%以上
- 重要なビジネスロジック: 100%

## 10. デプロイメント設計

### 10.1 開発環境

- ローカルマシン（Windows）
- SQLiteデータベース
- Uvicornサーバー

### 10.2 本番環境（将来）

- クラウドプラットフォーム（AWS/Azure/GCP）
- PostgreSQLデータベース
- Docker コンテナ化
- CI/CD パイプライン

---

**作成日**: 2025-12-04  
**作成者**: Google Antigravity  
**バージョン**: 1.0

**変更履歴**:

- 2025-12-04: 初版作成
