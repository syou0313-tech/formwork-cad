# formwork-cad ハンドオフ

**パス**: `/home/syou/Projects/formwork-cad`
**種別**: 自社開発製品（株式会社 Three-Piece の製品）
**顧客**: 檀社長（型枠工事専業会社・下請け・試用合意済み・実図面入手可能）
**Plan ファイル**: `~/.claude/plans/a1-3-ux-pro-vivid-simon.md`
**最終更新**: 2026-05-12（Sprint 0 完了）

---

## 現在の状態

### ✅ Sprint 0 完了（2026-05-12）

土台整理が完了。`git status` クリーン・Docker 起動 OK・README/AGENTS/docs 実態反映済み。

#### Sprint 0 で実施した内容（15 コミット）

| # | コミット | 内容 |
|---|---|---|
| 1 | `8a258ad` | chore(db): subscriptions/quota マイグレーション + quota_service 追加 |
| 2 | `2f0dc84` | feat(backend): JIS 丸め utility + 計算定数 constants 分離 |
| 3 | `5e59653` | refactor(backend): operation_log を独立サービス化 |
| 4 | `080e871` | fix(error-handling): エラーハンドリング統一基盤 + ErrorModal |
| 5 | `2620d70` | refactor(backend): models/session/main + API ハンドラ整理 |
| 6 | `c967587` | refactor(backend): spatial_calculation / ai_agent サービス整理 |
| 7 | `7c91e77` | test(backend): estimation_service / integration テスト追加 |
| 8 | `f0dc8f5` | chore(scripts): seed_and_calculate.py 微調整 |
| 9 | `b7102ad` | refactor(frontend): FabricCanvas を hooks/constants で分割 |
| 10 | `ea4b4be` | refactor(frontend): SpreadsheetPanel をコンポーネント分割 |
| 11 | `cf74319` | refactor(frontend): ProjectPage を hooks 抽出 + 関連 UI 整理 |
| 12 | `6332bec` | feat(frontend-pages): privacy / terms ページ追加 |
| 13 | `a730cca` | chore(ci/deps): GitHub Actions CI + Docker 環境変数 + httpx 0.28.1 統一 |
| 14 | `646f56d` | docs: CLAUDE.md / REPORT.md / Gemini API ガイド追加 |
| 15 | `d8dfd55` | chore(layout): ルート PoC src/ + 補助スクリプト 43 件を _archive 退避 |
| 16 | `389e71c` | docs(layout): README / AGENTS 実態反映 + docs/0X archive + SYSTEM_OVERVIEW 新規作成 |

#### 副次的な退避（git 管理外・物理移動のみ）
- `ai-quantity-takeoff/`（root 所有 32K 残骸）→ `~/Projects/_archive/formwork-cad-legacy-2026-05/ai-quantity-takeoff-root-residual-2026-05-12/`
- `src/`（ルート PoC 496K）→ `~/Projects/_archive/.../src-root-poc-2026-05-12/`
- ルート散在 *.py 43 件 → `~/Projects/_archive/.../root-scripts/`

---

## ✅ 過去フェーズ完了済み（変わらず）

### Phase 1（手計算照合）★合格★

最小構成（1 スパン × 1 スパン × 1 階）で手計算と完全一致確認済み。

#### 検証済み積算ルール
- 柱: 周長 × 高さ。梁取付部 1.0 m² 以下は控除しない
- 梁: (底面 + 側面 × 2) × スパン。スラブ接続部は控除
- 壁: 両面 × 面積。開口 0.5 m² 以下は控除しない
- スラブ: 底面のみ

### Phase 2（3D Box 統一）★合格★（コミット bed1a51）

- WKT ExtrudeGeometry を廃止し、BoxGeometry + worldToThree に統一
- InstancedMesh（BoxMembers）+ Individual Mesh（ComplexMembers）のハイブリッド構成
- 部材同士が貫通しない 3D 表示を実機検証済み

### 中期対応 13 件の進捗

| 状態 | 件数 | 項目番号 |
|---|---|---|
| ✅ 完了 | 4 | 1, 2, 3, 10 |
| 🟢 実質完了 | 1 | 13 |
| 🟡 部分実装 | 8 | 4, 5, 6, 7, 8, 9, 11, 12 |

→ 部分実装 8 件は Sprint 1 / 2 でクローズ予定。

---

## 🔵 Sprint 1（次の作業・MVQ クリティカルパス）

### 目的

**「檀社長の社内で実プロジェクト 1 件を、現行 Excel フローと並行して完走できる」状態を 2026-07 上旬までに届ける**。

### MVQ 完了条件（5 項目）

- **MVQ-1**: 中規模 RC 工事図面（A3 × 5 枚程度）を取り込み、AI 検出結果を 60 分以内にレビュー・修正完了できる
- **MVQ-2**: 公共建築数量積算基準準拠の積算結果が出る（精度: 手計算 ±3% 以内）
- **MVQ-3**: ゼネコン提出用 Excel（MLIT 様式 + 社内テンプレート）が出力できる
- **MVQ-4**: Audit 根拠を PDF 添付できる（質問対応用）
- **MVQ-5**: 既存 Excel フローと並行運用しても、二重入力にならない

### Sprint 1 の前提

- 檀社長から「ダミーまたは過去案件の図面（A3 × 5 枚程度）」を入手 → `data/test-projects/danshachou-01/` に保管
- 入手図面で AI 検出 → S1 タスクの実装に使用

### Sprint 1 タスクリスト（Dev-Step 単位で翔さんレビュー）

| # | 内容 | 関連既存実装 |
|---|---|---|
| **S1-1** | **G1 — AI Vision 確信度レビュー UI**（バッチレビュー画面・確信度フィルタ + 一括チェック + ハイライト連動）| `AIVisionImportPanel.tsx` / `confidence_scorer.py` / `WarningList.tsx` |
| **S1-2** | **G3 — 一括修正・フィルタ機能**（SpreadsheetPanel 拡張）| `SpreadsheetPanel.tsx` / `useProjectStore.ts` |
| **S1-3** | **G4 — 計算エラー時の理由表示 + 修正ガイダンス**（中期対応 8 の前段）| `calculation.py` / `WarningList.tsx` / `core/exceptions.py` |
| **S1-4** | **DXF パス実証テスト + 進捗 UI**（中期対応 4 + 11 のクローズ）| `import_pipeline_service.py` / `import_routes.py` / `useCalculation.ts` SSE パターン |
| **S1-5** | **開口部 2D/3D 描画**（中期対応 12 のクローズ）| `FabricCanvas.tsx` / `ThreeCanvas.tsx` / `OpeningEditor.tsx` |
| **S1-6** | **MVQ E2E 検証**（檀社長提供図面で MVQ-1〜5 完走テスト）| 全機能 |
| **S1-7** | **HANDOFF.md / REPORT.md 更新 + 檀社長向けデモ準備**（git tag `v0-mvq-2026-07`）| — |

### Dev-Step 進行ルール

- 各 S1-X 着手前に翔さんへ「これから着手します」報告
- 完了後に diff + 動作確認結果を提示 → 翔さん承認 → 次へ
- ブロッカー発生時は判断パッケージとして秘書室経由で翔さんへ

---

## 🟢 Sprint 2（網羅・精度・Sprint 1 完了後）

### 目的

14 部材型全対応 + 残ギャップ（G2/G5）+ 既存中期対応の残部を完了。**任意の案件を通せる状態**にする。

### タスクリスト

| # | 内容 |
|---|---|
| S2-1〜S2-5 | RWL / PIT / DOM / EVE / HRW 5 部材型の estimation 実装 |
| S2-6 | G2 — 座標系検証 UI |
| S2-7 | G5 — マスタスナップショット記録 |
| S2-8 | effective_area / formwork_area 区別実装（中期対応 5）|
| S2-9 | エラーハンドリング統一（中期対応 8）|
| S2-10 | git tag `v1.0-2026-07` 付与 |

詳細は Plan ファイル `~/.claude/plans/a1-3-ux-pro-vivid-simon.md` を参照。

---

## 開発環境

- **URL**: http://localhost:3800/projects/00000000-0000-4000-a000-000000000001
- **Login**: `admin@example.com` / `password`（`demo@example.com` も可）
- **Docker**: WSL ネイティブ docker-ce 29.4.3 + Compose v5.1.3
- **コンテナ**: db (5434) / backend (8800) / frontend (3800) / redis (6379) / celery-worker / ngrok (4041)
- **起動**: `docker compose -f docker-compose.dev.yml up -d`
- **計算エンジン**: `backend/src/services/estimation_service.py`
- **seed**: `backend/scripts/seed_and_calculate.py`

---

## 解決済みの技術課題（再発させないこと）

- ST_SnapToGrid PolyhedralSurface 非対応 → 削除済み
- ST_AsGeoJSON PolyhedralSurface 非対応 → ST_Dump+ST_Collect 変換
- 2D WKT パーサー POLYGON 形式不一致 → 正規表現で対応
- 3D elevation 二重加算 → 削除済み（pos_z が絶対座標）
- SplashScreen hydration → return `<div />` に変更
- BACKEND_URL 未設定 → docker-compose.dev.yml に追加
- tailwind/postcss config 欠落 → 新規作成済み
- WKT ExtrudeGeometry のバグ → BoxGeometry + worldToThree 統一で解消（Phase 2）
- estimation_service が calculation_reasons に INSERT していなかった → `OpeningProcessingService.log_calculation_reason` 統合で解消（項目 3）
- backend/celery-worker が NGROK_AUTHTOKEN 拒否で起動不能 → Settings に extra='ignore' 追加で解消
- `httpx==0.26.0` と `httpx==0.28.1` の二重指定で Docker build 失敗 → `httpx==0.28.1` に統一で解消（2026-05-12）

---

## ファイル配置の方針

| 場所 | 役割 |
|---|---|
| `backend/src/` | バックエンド本体（API / services / db / utils） |
| `backend/scripts/` | seed / 運用スクリプト（残すべきもの） |
| `backend/tests/` | テスト |
| `backend/alembic/` | DB マイグレーション |
| `frontend/src/` | フロントエンド本体 |
| `docs/` | ドキュメント（実態反映版）|
| `docs/SYSTEM_OVERVIEW.md` | システム全体像（新規・2026-05-12）|
| `docs/archive/legacy-poc/` | 旧 PoC 期の設計書（01-03）|
| `docs/archive/legacy-docs/` | 過去フェーズ・PoC のドキュメント記録 |
| `docs/archive/legacy-fixtures/` | 過去のテスト用 fixture（test_*.json / .sql / .ps1）|
| `docs/archive/alembic_broken_chain/` | 旧 alembic broken chain の保管 |
| `data/` | （git 追跡外）ローカル DB ファイル等 |
| ルート | README.md / CLAUDE.md / AGENTS.md / DOCKER_GUIDE.md / HANDOFF.md / REPORT.md / requirements.txt / docker-compose*.yml / .env* / Dockerfile / ngrok.yml のみ |

---

## 関連ドキュメント

- `README.md` — プロジェクト概要（実態反映済み・2026-05-12 更新）
- `CLAUDE.md` — Claude Code 起動時のプロジェクト固有ルール
- `AGENTS.md` — AI エージェント向けプロジェクトコンテキスト（実態反映済み・2026-05-12 更新）
- `REPORT.md` — 各セッションの作業記録（秘書室向け）
- `DOCKER_GUIDE.md` — Docker 環境の使い方
- `docs/SYSTEM_OVERVIEW.md` — システム全体像（実態反映版・2026-05-12 新規作成）
- `docs/formwork_calculation_explanation.md` — 計算ルール解説
- `docs/anchor-system-design.md` — Anchor 設計
- `docs/archive/legacy-docs/SYSTEM_SPECIFICATION.md` — Phase 6 時点の仕様書（参考）
- `docs/archive/legacy-poc/01-03_*.md` — 旧 PoC 期の設計書（参考・2025-12 作成）
- Plan ファイル: `~/.claude/plans/a1-3-ux-pro-vivid-simon.md`

---

## 次のエントリーポイント

Sprint 1 着手時:

1. 翔さんへ「Sprint 1 着手しますか」確認
2. 檀社長から実図面入手済みか確認
3. S1-1（G1 確信度レビュー UI）から開始
   - `frontend/src/components/AIVisionImportPanel.tsx` を起点に調査
   - 確信度フィルタ + バッチレビュー UI の設計案を翔さんに提示
   - 実装 → 翔さんレビュー → 次へ
