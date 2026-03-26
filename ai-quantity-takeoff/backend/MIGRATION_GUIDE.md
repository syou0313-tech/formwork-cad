# マイグレーション管理ガイド

## 現在のマイグレーション状態

### 適用済みマイグレーション

1. `0436129030f1` - 初期マイグレーション
2. `optimize_indexes_001` - 空間インデックス最適化
3. `layer_management_001` - レイヤー管理
4. `004_master_specs` - 仕様書マスタ
5. `005_add_zone_id` - 区画ID追加

### マイグレーションチェーン

```
0436129030f1
  ↓
optimize_indexes_001
  ↓
004_master_specs
  ↓
005_add_zone_id
```

## マイグレーション実行コマンド

### 最新版に更新

```bash
docker-compose exec api alembic upgrade head
```

### 現在の状態確認

```bash
docker-compose exec api alembic current
```

### 履歴確認

```bash
docker-compose exec api alembic history
```

### ロールバック（1つ前）

```bash
docker-compose exec api alembic downgrade -1
```

## 新規マイグレーション作成

```bash
docker-compose exec api alembic revision -m "description"
```

## 注意事項

1. **VACUUM文は使用禁止**: トランザクション内で実行できないため
2. **down_revisionを正確に**: マイグレーションチェーンを壊さない
3. **本番環境では慎重に**: 必ずバックアップを取る
