# AGENTS.md — formwork-cad プロジェクトコンテキスト

> AI エージェント（Claude Code 等）が本プロジェクトで作業するための前提情報。
> 人間向けの概要は `README.md`、現状進捗は `HANDOFF.md`、Claude Code 用ルールは `CLAUDE.md` を参照。

## 1. プロジェクト概要

**型枠積算 CAD SaaS（マルチテナント）**。株式会社 Three-Piece の自社製品。

公共建築数量積算基準（令和 5 年改定）準拠の **AI 支援つき型枠工事積算プラットフォーム**。図面（PDF / DXF）から部材を自動検出 → パラメトリックな 3D モデルを構築 → 国の積算基準に基づく型枠面積・コンクリート体積を自動計算 → 監査可能な計算根拠ログを出力。

## 2. アーキテクチャ

### Backend
- **言語 / フレームワーク**: Python 3.11 + FastAPI（async）
- **DB**: PostgreSQL 17 + PostGIS 3.5 + SFCGAL（2D POLYGON / 3D PolyhedralSurfaceZ + GEOMETRYZ）
- **ORM**: SQLAlchemy 2.0（async）+ Alembic マイグレーション
- **非同期処理**: Celery + Redis
- **AI**: Gemini API（vision）+ OpenCV + OCR + 独自の Neuro-Symbolic
- **認証**: JWT + RefreshToken + マルチテナント（Organization / User / Invitation）
- **エントリーポイント**: `backend/src/main.py`

### Frontend
- **フレームワーク**: Next.js（App Router）+ TypeScript + React
- **3D**: Three.js（BoxGeometry + InstancedMesh）
- **2D**: Fabric.js（編集・吸着・通り芯描画）
- **状態管理**: Zustand（`useProjectStore` が SSoT）
- **データ表示**: TanStack Table + TanStack Virtual
- **エントリーポイント**: `frontend/src/app/projects/[id]/page.tsx`

### Infra
- **Docker**: WSL ネイティブ `docker-ce`（Docker Desktop は使わない）
- **構成ファイル**: `docker-compose.dev.yml`（開発）/ `docker-compose.prod.yml`（本番）
- **トンネル**: ngrok（開発時の外部公開）

## 3. 主要な設計ルール

### Backend
- **モジュール構成**: `api/` (FastAPI ルーター) → `services/` (ビジネスロジック) → `db/models.py` (SQLAlchemy)
- **データフロー厳守**: API → Service → DB の単方向。逆流禁止
- **計算根拠ログ**: 全ての積算計算は `CalculationReason` テーブルに「ルール / 入力値 / 出力値 / 日本語推論」を記録（監査証跡）
- **エラーハンドリング**: `core/exceptions.AppError` を統一基底クラスとして使用
- **マイグレーション**: 新規スキーマ変更は必ず Alembic で追加（手書き SQL 禁止）

### Frontend
- **状態管理**: `useProjectStore` (Zustand) が部材・通り芯・選択状態の SSoT
- **コンポーネント分割**: 巨大 component は hooks + sub-components に分解（例: ProjectPage / FabricCanvas / SpreadsheetPanel）
- **API クライアント**: `frontend/src/services/api.ts` を経由（直接 fetch 禁止）
- **キャンバス**: 2D は `FabricCanvas` / 3D は `ThreeCanvas`。両者は `useProjectStore` 経由でリアルタイム同期

### 共通
- **コミットメッセージ**: Conventional Commits（feat / fix / refactor / chore / docs / test）+ スコープ表記
- **テスト**: backend は `backend/tests/` の pytest。frontend は Vitest（TODO）
- **言語**: ドキュメント・コミットメッセージは原則日本語
- **業務基準**: 公共建築数量積算基準（令和 5 年改定）に準拠

## 4. 重要な参照ファイル

| 目的 | パス |
|---|---|
| 現状・次アクション | `HANDOFF.md` |
| Claude Code 用プロジェクトルール | `CLAUDE.md` |
| セッション記録（秘書室連携） | `REPORT.md` |
| 計算エンジン | `backend/src/services/estimation_service.py` |
| データモデル | `backend/src/db/models.py` |
| FastAPI ルーター登録 | `backend/src/main.py` |
| 計算解説 | `docs/formwork_calculation_explanation.md` |
| Anchor 設計 | `docs/anchor-system-design.md` |
| Docker 環境 | `DOCKER_GUIDE.md` |
| 過去フェーズ仕様（参考） | `docs/archive/legacy-docs/SYSTEM_SPECIFICATION.md` |

## 5. 開発フロー

### 起動
```bash
cd ~/Projects/formwork-cad
docker compose -f docker-compose.dev.yml up -d --build
```

### 状態確認
```bash
docker compose -f docker-compose.dev.yml ps
curl http://localhost:8800/api/health
curl http://localhost:3800
```

### マイグレーション
```bash
docker compose -f docker-compose.dev.yml exec backend alembic upgrade head
```

### テスト
```bash
docker compose -f docker-compose.dev.yml exec backend pytest backend/tests/
```

### Seed
```bash
docker compose -f docker-compose.dev.yml exec backend python backend/scripts/seed_and_calculate.py
```

## 6. 作業開始時のチェックリスト

1. `HANDOFF.md` を読む（現状とフェーズ進捗の把握）
2. `CLAUDE.md` を読む（プロジェクト固有ルール）
3. `git status` でクリーン状態を確認（前作業者の未コミット分があれば最初に解消）
4. Docker 起動確認
5. 着手するタスクが Sprint / Dev-Step のどこに位置するか確認

## 7. やってはいけないこと

- 他案件（liquidform / petair-ai / AtomicSFA / STM 等）のコードや memory を自発的に参照しない（`CLAUDE.md` のコンテキスト隔離ルール）
- `--no-verify` で pre-commit hook をスキップしない
- Docker Desktop を起動しない（WSL ネイティブ docker-ce を使う）
- `backend/src/db/models.py` の `pos_x / pos_y / pos_z` への直接書き込み（DB トリガで自動計算される READ-ONLY フィールド）
- 計算結果を `CalculationReason` ログなしで上書きしない（監査証跡が消える）
- ルートに `*.py` の補助スクリプトを置かない（`backend/scripts/` に集約）

## 8. 進行中の Sprint 構成（2026-05-12 起案）

- **Sprint 0**（土台整理）: 未コミット整理 + レガシー退避 + README/AGENTS/docs 書き換え
- **Sprint 1**（MVQ クリティカルパス）: 確信度レビュー UI / 一括修正 / 計算エラー説明 / DXF 進捗 UI / 開口描画
- **Sprint 2**（網羅・精度）: 残 6 部材型（RWL/PIT/DOM/EVE/HRW）+ 座標系検証 + マスタスナップショット

詳細は `HANDOFF.md` と Plan ファイル `~/.claude/plans/a1-3-ux-pro-vivid-simon.md` を参照。

---

**最終更新**: 2026-05-12（Sprint 0 土台整理）
