# Alembic Broken Migration Chain - Resolution Record

## 解決日: 2026-04-13 (M2 完了)

## 経緯

このディレクトリには `backend/alembic/versions/` から退避された 10 個の旧
migration が格納されている。これらは 3 つの ghost revision を参照しており
chain が断絶していた。

詳細は同階層の `README.md` を参照。

## 解決策

成熟化ロードマップの M2 で以下の手順により正規化:

1. 退避先を最初は `backend/alembic/versions_archive_20260413/` としていた
2. M2 で `alembic revision --autogenerate` を一時 DB (formwork_autogen) に
   対して実行し、現在の `models.py` から **正規 initial migration**
   `20260413_initial_from_models_20260413_0a01f87cb5cb.py` を生成
3. 生成 migration をレビューし、`geoalchemy2` の自動 spatial index と
   `op.create_index` の重複を解消 (6 箇所修正)
4. 一時 DB で `alembic upgrade head` を実行 → 16 テーブル全作成成功
5. 2 回目の autogenerate で `pass` のみ (差分ゼロ) を確認
6. `bootstrap_empty_db.py` を改修: `create_all` を廃止し、PostGIS 拡張だけを
   有効化する責務に限定。テーブル作成は `alembic upgrade head` に一本化
7. `alembic/env.py` を改修:
   - `_include_object` で tiger/topology スキーマと PostGIS 管理テーブルを除外
   - `SET search_path TO public` で reflection 対象を限定
   - `compare_type=False` で GeoAlchemy2 false positive を回避
   - `connection.commit()` を明示追加して silent rollback bug を解消
8. クリーン DB から cold boot を成功させて完成
9. 退避 archive を本ディレクトリ (`docs/archive/alembic_broken_chain/`) に
   最終移動

## 削除予定

**2026-10-13** (6 ヶ月後) に削除判断。条件:

- M2 の正規 initial migration が差分ゼロを維持
- 新栄1丁目シードがフル再現できる (M5 で確認予定)
- 過去 migration の参照需要がない

削除する場合も、本 RESOLUTION.md は永久保存してリポジトリのどこかに残す。

## 教訓

- **alembic + async SQLAlchemy** の組合せは silent rollback の罠がある。
  `connection.run_sync()` の後で明示 `await connection.commit()` が必須
- **PostGIS の search_path** は `public, topology, tiger` を含むため、
  reflection 時に `SET search_path TO public` で限定しないと外部テーブルが
  対象になる
- **GeoAlchemy2 の自動 spatial index** と `op.create_index` の組合せで
  重複エラーになる。autogenerate 後に手動で重複を削除する必要あり
- **alembic の `script.py.mako`** は `alembic init` で生成される。後付けで
  新設する場合は async テンプレートをコピーし、`import geoalchemy2` も
  追加する (geoalchemy2 を使うプロジェクト用カスタム)

## 関連ファイル

- 新 initial migration: `backend/alembic/versions/20260413_initial_from_models_20260413_0a01f87cb5cb.py`
- 改修済み bootstrap: `backend/src/scripts/bootstrap_empty_db.py`
- 改修済み env: `backend/alembic/env.py`
- script template: `backend/alembic/script.py.mako`
