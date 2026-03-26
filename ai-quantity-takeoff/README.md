# AI Quantity Takeoff System

**Neuro-Symbolic AI積算システム**

型枠積算の自動化を実現するAI積算システム

---

## 🎯 主要機能

### Phase 1: 仕様書Agent ✅

型枠仕様の自動抽出

- 仕様書PDFから型枠タイプを抽出
- マスタデータへの自動登録
- API: `/api/specs/*`

### Phase 2: 打設区画認識 ✅

PostGIS空間分割

- 境界線による部材の物理的分割
- 区画別の型枠数量集計
- API: `/api/zones/*`

### Phase 3: Neuro-Symbolic Feedback Loop ✅

AI自己検証

- 幾何学的矛盾検出（PostGIS）
- AI再考メカニズム（フィードバックループ）
- エラー可視化（React UI）
- API: `/api/validation/*`

---

## 🚀 クイックスタート

### 前提条件

- Docker Desktop
- Docker Compose

### 起動方法

```bash
# リポジトリをクローン
git clone <repository-url>
cd ai-quantity-takeoff

# Docker起動
docker-compose up -d

# マイグレーション実行
docker-compose exec api alembic upgrade head
```

### アクセス

- **フロントエンド**: <http://localhost:3000>
- **バックエンドAPI**: <http://localhost:8085>
- **API仕様書**: <http://localhost:8085/docs>
- **データベース**: localhost:5432

---

## 📚 API仕様

### Phase 1: 仕様書API

```bash
# 仕様書タイプ一覧
GET /api/specs/types

# プロジェクトの仕様書取得
GET /api/specs/{project_id}

# 仕様書抽出
POST /api/specs/extract/{project_id}
```

### Phase 2: 区画API

```bash
# 区画一覧
GET /api/zones/{project_id}

# 区画別数量
GET /api/zones/quantities/{project_id}

# 境界線で分割
POST /api/zones/split/{project_id}
```

### Phase 3: 検証API

```bash
# 検証実行
POST /api/validation/check/{project_id}

# 検証サマリー
GET /api/validation/summary/{project_id}

# AI自動修正
POST /api/validation/auto-fix/{project_id}
```

---

## 🏗️ アーキテクチャ

### バックエンド

- **FastAPI**: RESTful API
- **PostgreSQL + PostGIS**: 空間データベース
- **SQLAlchemy**: ORM
- **Alembic**: マイグレーション
- **Google Gemini AI**: 画像認識

### フロントエンド

- **Next.js**: Reactフレームワーク
- **TypeScript**: 型安全
- **Tailwind CSS**: スタイリング
- **Fabric.js**: CADエディタ

---

## 📊 実装統計

- **コード行数**: 2,570行
- **実装ファイル数**: 20+
- **APIエンドポイント数**: 15+
- **実装期間**: 約2時間

---

## 🧪 テスト

### 統合テスト実行

```bash
docker-compose exec api python tests/test_complete_integration.py
```

### マイグレーションテスト

```bash
docker-compose exec api alembic history
docker-compose exec api alembic current
```

---

## 📖 ドキュメント

- [マイグレーション管理ガイド](backend/MIGRATION_GUIDE.md)
- [API仕様書](http://localhost:8085/docs)
- [実装計画](docs/implementation_plan.md)

---

## 🤝 貢献

このプロジェクトは積極的に開発中です。

---

## 📝 ライセンス

MIT License

---

## 🎉 完成した機能

✅ Phase 1: 仕様書Agent  
✅ Phase 2: 打設区画認識  
✅ Phase 3: Neuro-Symbolic Feedback Loop  
✅ API統合テスト  
✅ エラーハンドリング  
✅ OpenAPI仕様書  
✅ フロントエンド統合  

**Neuro-Symbolic AI積算システムが完成しました！** 🚀
