# formwork-cad — システム全体像（実態反映版）

> **作成日**: 2026-05-12
> **対象バージョン**: Sprint 0 完了時点
> **対象読者**: 開発者 / 新規参画者 / 営業 / 顧客説明

旧 PoC 期の設計書（`docs/01_requirements_definition.md` / `02_architecture_design.md` / `03_database_schema.md`）は `docs/archive/legacy-poc/` に移動済み。本ドキュメントが現行の実装と一致する正本。

---

## 1. プロダクトポジショニング

**型枠工事の積算業務（拾い出し）を AI と CAD で半自動化する SaaS**。

- **所有**: 株式会社 Three-Piece（自社開発製品）
- **準拠規格**: 公共建築数量積算基準（令和 5 年改定）
- **想定ユーザー**: 型枠工事専業会社（下請け）の積算担当者 / ゼネコン・サブコンの積算部門
- **デプロイ形態**: マルチテナント SaaS（Organization 単位）
- **競合との差別化**:
  1. **計算根拠の完全な可視化**（CalculationReason ログ）
  2. **2D / 3D / Spreadsheet のリアルタイム同期 UX**
  3. **AI 図面解析 + Anchor（基準寸法線）方式**で実寸スケールを自動確定

## 2. 業務フロー（10 ステップ）

| # | ステップ | 主要画面・API |
|---|---|---|
| 1 | プロジェクト作成 | `projects` API + Sidebar UI |
| 2 | 図面インポート（AI Vision）| `AIVisionImportPanel` + `import_routes` + `import_pipeline_service` |
| 3 | 部材確認・修正 | `SpreadsheetPanel` + `PropertyPanel` + `Canvas2D/3D` |
| 4 | 通り芯・グリッド調整 | `GridEditor` + `grids` API |
| 5 | 構造整合性検証 | `WarningList` + `spatial_calc` |
| 6 | 積算実行 | `CalculationModal` + `calculation_stream`（SSE）+ `estimation_service` |
| 7 | 結果確認（Dashboard / Details）| `CalculationModal` |
| 8 | 根拠監査（Audit）| `auditApi` + `calculation_reasons` テーブル |
| 9 | マスタ管理 | `master_data` API |
| 10 | MLIT 様式 Excel 出力 | `MLITExportPanel` + `export` API + `mlit_export_service` |

## 3. データモデル（13 エンティティ）

`backend/src/db/models.py` に定義。

```
Organization (マルチテナント)
  ├─ User ─ RefreshToken / Invitation
  └─ Project
      ├─ Floor ─ Grid (LINESTRING)
      │     └─ Member (パラメトリック位置 + 2D POLYGON + 3D PolyhedralSurfaceZ)
      │           ├─ Opening (開口部)
      │           └─ Rebar (鉄筋)
      ├─ Anchor (AI 抽出の基準寸法線)
      ├─ Snapshot (バージョン管理)
      ├─ CalculationHistory (積算実行履歴)
      └─ CalculationReason (計算根拠ログ・監査証跡)

BackgroundTask (Celery 連携)
```

### Member 設計の肝

- `grid_id_x / grid_id_y + offset_x / offset_y` のパラメトリック位置（Source of Truth）
- DB トリガで `pos_x / pos_y / pos_z`（READ-ONLY）を自動計算
- 2D / 3D ジオメトリは PostGIS で持つ（SFCGAL で 3D ブール演算）
- `confidence_score` / `needs_review` / `integrity_status` で AI 検出品質を管理

## 4. API 構造（FastAPI Router 一覧）

`backend/src/main.py` で登録。

| カテゴリ | プレフィックス | 主機能 |
|---|---|---|
| Health | `/api` | ヘルスチェック |
| Auth | `/api/auth` | JWT + RefreshToken + ログイン・ログアウト |
| Organizations | `/api/organizations` | 組織管理 |
| Invitations | `/api/invitations` | 招待管理 |
| Admin | `/api/admin` | 管理画面 |
| Projects | `/api/projects` | プロジェクト CRUD |
| Members | `/api` | 部材 CRUD |
| Openings | `/api` | 開口部 CRUD |
| Grids | `/api` | 通り芯 CRUD |
| Snapshots | `/api` | スナップショット |
| Calculation | `/api` | 積算実行 |
| Calculation Stream | `/api` | SSE 進捗 |
| Calculation Detail | `/api` | 部材別計算詳細 |
| Spatial Calc | `/api/spatial-calc` | 空間計算 |
| Analysis | `/api/analysis` | AI 解析 |
| Neuro Analysis | `/api/analysis/neuro-symbolic` | ニューロシンボリック AI |
| AI Agent | `/api` | AI エージェント |
| Import | `/api` | 図面インポート |
| Export | `/api` | MLIT 様式出力 |
| Master Data | `/api` | マスタ管理 |
| Operation Log | `/api` | 操作ログ |
| Audit | `/api/audit` | 監査 |

Rate Limit: 60 リクエスト / 分 / IP（`slowapi`）

## 5. サービス層（`backend/src/services/`）

40+ ファイル。主要分類:

### 計算系
- `estimation_service.py` — 公共建築数量積算基準準拠の型枠面積計算（**コア**）
- `calculation_service.py` — 計算オーケストレーション
- `calculation_report_service.py` — 計算レポート生成
- `calculation_constants.py` — 計算定数
- `spatial_calculation_service.py` / `_v2.py` — 空間計算（接触判定・控除）

### AI・画像解析系
- `ai_agent.py` / `ai_service.py` — AI エージェント
- `ai_vision_service.py` / `vision_service.py` / `gemini_service.py` — Gemini Vision
- `ocr_service.py` — OCR
- `opencv_service.py` / `image_preprocessor.py` / `image_service.py` — 画像処理
- `confidence_scorer.py` — 確信度スコアリング
- `structmind_service.py` — Neuro-Symbolic（独自）
- `orientation_service.py` / `coordinate_resolver.py` / `coordinate_resolver_service.py` — 座標解決

### インポート系
- `import_service.py` — レガシーインポート
- `import_pipeline_service.py` — 新パイプライン
- `progress_service.py` — 進捗管理

### 業務系
- `master_data_service.py` — マスタデータ
- `opening_service.py` — 開口部処理
- `rebar_service.py` — 鉄筋計算
- `tenant_service.py` — マルチテナント
- `quota_service.py` — クォータ管理
- `audit_service.py` — 監査ログ
- `operation_log_service.py` — 操作ログ
- `watches/` — 見張り（見落としの疑い・読むだけ。部材のつながりもここで見る。旧 `structural_validator.py` は 2026-11-12 に消した）

### エクスポート
- `export_service.py` — Excel エクスポート
- `mlit_export_service.py` — MLIT 様式

### 補助
- `job_store.py` — Job 状態管理

## 6. フロントエンド（`frontend/src/`）

### ページ（App Router）
- `app/projects/[id]/page.tsx` — メイン画面
- `app/login/page.tsx` — ログイン
- `app/privacy/page.tsx` — プライバシーポリシー
- `app/terms/page.tsx` — 利用規約

### 主要コンポーネント
- **キャンバス**: `Canvas2D` / `Canvas3D` / `FabricCanvas` / `ThreeCanvas` / `CanvasContainer`
- **編集**: `MemberEditor` / `GridEditor` / `OpeningEditor` / `PropertyPanel`
- **スプレッドシート**: `SpreadsheetPanel` + `spreadsheet/ImportButton` / `SpreadsheetTable` / `CalculationSummaryPanel`
- **計算**: `CalculationModal` / `CalculationDetailPanel`
- **AI 連携**: `AIVisionImportPanel` / `AnalysisModal`
- **監査**: `WarningList` / `MLITExportPanel`
- **その他**: `Sidebar` / `HistoryControl` / `SnapshotModal` / `ErrorModal` / `SplashScreen`

### Hooks
- `useProjectLoading` — プロジェクト読み込み
- `useCalculation` — 積算実行 + SSE 進捗
- `useFabricCanvas` — Fabric.js キャンバス管理
- `useUndoRedo` — 元に戻す / やり直し

### 状態管理
- `useProjectStore`（Zustand）— 部材・通り芯・選択状態の SSoT
- `useAuthStore`（Zustand）— 認証状態

## 7. 計算エンジン詳細

`backend/src/services/estimation_service.py`

### 部材型と計算ルール（公共建築数量積算基準）

| コード | 種別 | 計算式 | 控除ルール |
|---|---|---|---|
| COL | 柱 | 周長 × 高さ | 梁接触面 > 1.0m² で控除 |
| GIR / BEM | 大梁・小梁 | (底面 + 側面 × 2) × スパン | スラブ接続部 > 1.0m² で控除 |
| WAL | 壁 | 長さ × 高さ × 2 面 | 開口 > 0.5m² で両面控除 |
| SLB | スラブ | 底面のみ | — |
| FND | 基礎 | 周長 × 高さ | — |
| FGB | 地中梁 | 底面 + 側面 × 2 | — |
| PAR | パラペット | 両面 × 面積 | — |
| STR | 階段 | 幅 × 斜長 | — |
| RWL | 擁壁 | 未実装（Sprint 2） | — |
| PIT | ピット | 未実装（Sprint 2） | — |
| DOM | 土間 | 未実装（Sprint 2） | — |
| EVE | 庇 | 未実装（Sprint 2） | — |
| HRW | 手摺壁 | 未実装（Sprint 2） | — |

仕上げ: JIS Z 8401 端数処理（`backend/src/utils/jis_round.py`）

### 計算根拠ログ

全ての計算ステップを `calculation_reasons` テーブルに記録:
- `calculation_type`: formwork / opening_deduction / rebar
- `rule_applied`: 適用したルール名（例: 「公共建築数量積算基準 0.5m² ルール」）
- `input_values`: 入力値（JSONB）
- `output_value`: 計算結果
- `reasoning`: 日本語での説明

→ **公共工事監査・発注者質問への即時回答が可能**

## 8. インフラ構成

### Docker サービス（`docker-compose.dev.yml`）

| サービス | イメージ | ホストポート | 内部ポート |
|---|---|---|---|
| db | postgis/postgis:17-3.5 | 5434 | 5432 |
| redis | redis:7-alpine | 6379 | 6379 |
| backend | formwork-cad-backend | 8800 | 8000 |
| celery-worker | formwork-cad-celery-worker | (internal) | 8000 |
| frontend | formwork-cad-frontend | 3800 | 3000 |
| ngrok | ngrok/ngrok:latest | 4041 | 4040 |

### 環境
- WSL ネイティブ docker-ce 29.4.3
- Docker Compose Plugin v5.1.3
- Docker Desktop は使用しない

## 9. 開発フェーズと進捗（2026-05-12 時点）

### 完了
- **Phase 1**（手計算照合）★合格★
- **Phase 2**（3D Box 統一）★合格★（コミット bed1a51）
- **中期対応 13 件**: 5 件完了（実質含む）/ 8 件部分実装
- **Sprint 0**（土台整理）: 進行中（READ ME この時点で 8/9 タスク完了）

### 進行中・予定
- **Sprint 1**（MVQ クリティカルパス）: 確信度レビュー UI / 一括修正 / 計算エラー説明 / DXF 進捗 UI / 開口描画
- **Sprint 2**（網羅・精度）: 残 6 部材型 + 座標系検証 + マスタスナップショット

詳細は `HANDOFF.md` と Plan ファイル `~/.claude/plans/a1-3-ux-pro-vivid-simon.md` を参照。

## 10. 重要なドキュメント

| 用途 | ファイル |
|---|---|
| 現状・次アクション | `HANDOFF.md` |
| Claude Code ルール | `CLAUDE.md` |
| プロジェクトコンテキスト（AI 向け）| `AGENTS.md` |
| セッション記録 | `REPORT.md` |
| 本ドキュメント（実態反映）| `docs/SYSTEM_OVERVIEW.md` |
| 計算ルール解説 | `docs/formwork_calculation_explanation.md` |
| Anchor 設計 | `docs/anchor-system-design.md` |
| Docker 環境 | `DOCKER_GUIDE.md` |
| 旧 PoC 設計書（参考のみ）| `docs/archive/legacy-poc/01_*.md` 〜 `03_*.md` |
| 旧 Phase 6 仕様（参考のみ）| `docs/archive/legacy-docs/SYSTEM_SPECIFICATION.md` |

## 11. やってはいけないこと（再掲）

- `models.py` の `pos_x / pos_y / pos_z` を直接書かない（DB トリガで自動計算）
- `calculation_reasons` ログを残さずに計算結果を更新しない（監査証跡が消える）
- 他案件のコード・memory を自発的に参照しない（`CLAUDE.md` のコンテキスト隔離）
- Docker Desktop を起動しない（WSL ネイティブ docker-ce 専用）
- `--no-verify` で pre-commit hook をスキップしない
- ルートに `*.py` の補助スクリプトを置かない（`backend/scripts/` に集約）

---

**最終更新**: 2026-05-12（Sprint 0 完了時点）
