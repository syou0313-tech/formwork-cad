# Alembic Broken Migration Chain Archive (2026-04-13)

## 退避理由

このディレクトリは 2026-04-13 の成熟化作業時点で `backend/alembic/versions/` に
存在していた 10 個の migration ファイルを退避保管したものです。

`backend/alembic.ini` が欠落していたため alembic 運用自体が成立しておらず、
その期間に作成された migration ファイルは以下の整合性問題を抱えていました。

### Broken chain の詳細

3 つの **ghost revision** が存在しないのに down_revision として参照されている:

| Ghost ID | 参照元 migration | 影響 |
|---|---|---|
| `7f497db20f11` | `20260105_add_auth.py` | 繋ぐ親が存在しない |
| `57b7e5be250a` | `20260112_integrity.py` | 同上 |
| `ae009883b4ce` | `beefe0925c25_add_effective_area.py` | 同上 |

### 重複と分岐

- `7df4b4ff27ad_initial_schema_clean.py` は `organizations`, `users`, `invitations`,
  `refresh_tokens` などを作成する「clean な初期スキーマ」だが、
  `20260105_add_auth.py` が **同じテーブル** を作成する（完全重複）。
  片方しか適用できない。
- `dc967a9168da` を親とする子が 2 つある:
  - `ae90fad0343a_hardening_schema.py`
  - `20260326_anchor_pickup_order.py`
  → head が複数化し alembic 的に merge が必要な状態

これらの理由により、fresh DB に対する `alembic upgrade head` は
`KeyError: '7f497db20f11'` で失敗します。

## 代替戦略

成熟化ロードマップ M0 時点:
- `backend/alembic/versions/` は空に保つ (`.gitkeep` のみ)
- `backend/src/scripts/bootstrap_empty_db.py` が `Base.metadata.create_all` で
  直接スキーマを構築し、`alembic_version` テーブルを空のまま確保
- M2 で `alembic revision --autogenerate` により正規の initial migration を
  生成し、この archive を `docs/archive/alembic_broken_chain/` に最終移動

## 削除予定

**2026-10-13**（6 ヶ月後）に削除判断を行います。条件:
- M2 の autogenerate で作成した新 initial migration が差分ゼロを維持している
- 新栄1丁目シードがフル再現できる
- 過去 migration の履歴参照需要がない

削除時は必ず `docs/archive/alembic_broken_chain/RESOLUTION.md` に経緯を
要約して永久保存してから削除する。

## 格納ファイル一覧

```
0c504566a462_sync_schema_with_models.py
20260105_add_auth.py
20260107_openings.py
20260112_integrity.py
20260326_anchor_pickup_order.py
20260327a_add_opening_geometry_2d.py
7df4b4ff27ad_initial_schema_clean.py
ae90fad0343a_hardening_schema.py
beefe0925c25_add_effective_area.py
dc967a9168da_add_anchor_and_relative_columns.py
```

合計 10 ファイル。各ファイルの中身は原本のまま保存されており、
必要があればこのディレクトリから参照可能です。
