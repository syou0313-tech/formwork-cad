# formwork-cad ハンドオフ

**パス**: `/home/syou/Projects/formwork-cad`
**種別**: 自社開発製品（株式会社 Three-Piece の製品）
**顧客**: 檀社長（型枠工事専業会社・下請け・試用合意済み・実図面入手可能）
**Plan ファイル**: `~/.claude/plans/a1-3-ux-pro-vivid-simon.md`
**最終更新**: 2026-05-13（Sprint 1B 開始・S1-1 完了・次は S1-3）

---

## 現在の状態

### 🔵 Sprint 1B 進行中（2026-05-13 開始・S1-1 完了）

| タスク | 状態 | コミット |
|---|---|---|
| **S1-1: G1 AI Vision 確信度レビュー UI**（一括承認 + CTA toast + フィールド名整合）| ✅ 完了 | `7c7e1ec` |
| S1-2: G3 一括修正・フィルタ機能 | ⏳ 未着手（S1-1 で一部実装済み）| — |
| **S1-3: G4 計算エラー時の理由表示 + 修正ガイダンス**（次の推奨タスク）| ⏳ 未着手 | — |
| S1-4: DXF パス実証テスト + 進捗 UI | ⏳ 未着手 | — |
| S1-5: 開口部 2D/3D 描画 | ⏳ 未着手 | — |
| S1-C: 特殊型枠の計算追加 | ⏳ 未着手 | — |
| S1-D: 補助項目の自動算出 | ⏳ 未着手 | — |
| S1-E: 打込み金物手間の数量集計 | ⏳ 未着手 | — |
| S1-6: MVQ E2E 検証（UACJ 意匠図 202 ページ）| ⏳ 未着手・規模大 | — |
| S1-7: HANDOFF 更新 + 檀社長向けデモ準備 | ⏳ 未着手 | — |

#### S1-1 で実装したもの（2026-05-13）

- `frontend/src/store/useProjectStore.ts`:
  - `isAiReviewMode` / `confidenceThreshold` を store グローバル状態に
  - `setAiReviewMode` / `setConfidenceThreshold` / `bulkConfirmMembers` アクション追加
  - Member 型に `confidence_score?: number` 追加（backend との整合・副次バグ修正）
- `frontend/src/components/SpreadsheetPanel.tsx`:
  - 「✅ N件承認」ボタン（emerald 系・既存「🗑️ N件削除」の左）
  - AI 検査官モード / 確信度 slider を store 経由に移行
  - confidence フィルタを `confidence_score ?? confidence ?? 1.0` のフォールバックに修正
- `frontend/src/components/AIVisionImportPanel.tsx`:
  - インポート完了後、低確信度部材（confidence < threshold）件数を集計
  - 1 件以上なら action 付き toast「AI検査官モードで確認」CTA を出して `setAiReviewMode(true)` 経由で SpreadsheetPanel に遷移
- `frontend/src/components/PropertyPanel.tsx`:
  - AI 確信度の表示も `confidence_score ?? confidence` のフォールバックに修正

#### S1-1 の副次成果

**確信度フィルタが今まで動いていなかった事実が判明**:
- backend API は `confidence_score` を返すが frontend Member 型は `confidence` のみ宣言していた
- SpreadsheetPanel の AI 検査官モードは常に「全件 1.0 でフォールバック → threshold 以下なし」となっていた
- S1-1 で `confidence_score ?? confidence ?? 1.0` 統一により正常化

---

### ✅ Sprint 1A 4/4 完了（2026-05-12 → 2026-05-13 連続セッション）

**frontend / backend 一気通貫で「檀社長社内フォーマット出力」MVP が動作**。

| タスク | 状態 | コミット |
|---|---|---|
| S1-A: 型枠区分のデータモデル追加（FormworkType + LocationType + Member カラム + migration）| ✅ 完了 | `0ff9896` |
| S1-B: estimation_service の by_classification 追加（多次元集計）| ✅ 完了 | `6265ddc` |
| S1-F: 社内 Excel 内訳書フォーマット出力（InternalBreakdownExportService）| ✅ 完了 | `a3c438c` |
| **S1-G: 部材ごとに型枠区分を設定する UI（PropertyPanel + SpreadsheetPanel）** | ✅ 完了 | （2026-05-13） |
| **S1-F バグ修正（route 順序 + 日本語ファイル名 URL エンコード）** | ✅ 完了 | （2026-05-13） |

#### S1-G で実装したもの（2026-05-13）

- `frontend/src/store/useProjectStore.ts`: `FormworkType` / `LocationType` 型 export + `Member` interface に追加
- `frontend/src/components/properties/ClassificationSection.tsx`: 新規セクション（select 2 つ・既存 SafetySection / DimensionSection と同パターン）
- `frontend/src/components/PropertyPanel.tsx`: SafetySection と StairSection の間に ClassificationSection を差し込み
- `frontend/src/components/SpreadsheetPanel.tsx`: 「仕上げ」「部位」列を新規追加（cell 内 select・既存 type 列と同パターン・グループ化モードで一括編集対応）

#### S1-F バグ修正の経緯（2026-05-13）

S1-G の API レベル動作確認（curl で `/export/internal-breakdown` を叩く）の過程で 2 件のバグを発見・修正：

1. **ルーター順序バグ**: `/projects/{id}/export/{format}` (catch-all) が `internal-breakdown` / `calculation-report` より先に登録されていて、後続ルートが `{format}` 引数として吸収されていた（`400 Bad Request: "無効なフォーマット"` が返る状態）
   - 修正: catch-all ルートを `backend/src/api/export.py` の末尾に移動し、コメントで「具体ルート → catch-all の順」を明示
   - 副次効果: `/export/calculation-report` (S0 以前から存在) と `/export/mlit/{report_type}` のうち単一セグメントの mlit パターンも同様に救済

2. **日本語ファイル名 URL エンコード漏れ**: RFC 5987 の `Content-Disposition: filename*=UTF-8''<urlencoded>` で URL エンコード必須なのに、生 UTF-8 文字列をヘッダに乗せて `latin-1 codec can't encode` 500 を返していた
   - 修正: `urllib.parse.quote(filename)` を `internal-breakdown` と `mlit/{report_type}` の両方に適用

#### 達成できたこと（累積）

1. `formwork_type` (NORMAL/EXPOSED) と `location_type` (FOUNDATION/ABOVE_GROUND/EQUIPMENT_FOUNDATION) を Member モデル + frontend Member 型に追加
2. `EstimationService.calculate_project()` の summary に `by_classification` を追加（6 区分の多次元集計）
3. **PropertyPanel + SpreadsheetPanel の両方から型枠区分を編集可能**（グループ化モードで一括編集も動作）
4. `GET /api/projects/{id}/export/internal-breakdown` で内訳書 Excel ダウンロード可能（ルーター順序 + URL エンコードを修正済み）
5. 既存計算機能を一切壊していない（test_estimation_service.py の 7 テスト全 PASS）
6. Python 単体テスト合計 59 PASSED（S1-A 15 / S1-B 20 / S1-F 10 / 既存 14）
7. **実機検証完了**: PUT で柱を打放×基礎・梁を打放×設備基礎に変更 → 内訳書 Excel に 3 区分（打放×設備基礎 8.75 / 打放×基礎 6.84 / 普通×地上 96.07・合計 111.66 m² = 手計算と一致）が反映

#### 次のエントリーポイント（次セッション）

**Sprint 1B 着手**（Sprint 1A 完成済み・MVQ クリティカルパス継続）。

1. 翔さんへ「Sprint 1B 着手しますか」確認
2. 優先タスクの判断: S1-C（特殊型枠の計算追加）/ S1-D（補助項目）/ S1-E（打込み金物手間）/ S1-1〜S1-7（UI 改善・E2E・デモ準備）
3. **推奨開始順序（私案）**: S1-1（G1 確信度レビュー UI）→ S1-3（G4 計算エラー理由表示）→ S1-6（MVQ E2E 検証）。理由: 檀社長デモ前に「ユーザーがエラーに気づける UI」を優先したい

#### Sprint 1B（Sprint 1A 完了後）

特殊型枠（溝・釜場・人通孔・床段差・ラス型枠 等）+ 補助項目（運搬費・補修費・打継目地棒 等）+ 打込み金物手間 + UI 改善（G1〜G5）+ 開口描画 + DXF 進捗 UI + MVQ E2E 検証。

---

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

## 🔵 Sprint 1（v2 改訂・MVQ クリティカルパス）

### v2 改訂理由（2026-05-12）

檀社長提供の実図面 6 ファイル（UACJ 意匠図 202 ページ + 構造図 + 内訳書 + 春日井製菓 X6 案 + バインダー1 + 内訳書）の **中身を読み取った結果**、現状の `estimation_service.py` では檀社長社内フォーマットを満たせないことが判明。Plan を v2 に改訂。

### 実図面読み取り結果のサマリ

| 現場 | 内訳書 | 意味 |
|---|---|---|
| **UACJ 名古屋製造所 社有寮**（9 階建 RC・意匠図 202 ページ）| 基礎躯体は拾い済み・**地上躯体は未拾い** | **檀社長の作業ターゲット** |
| **春日井製菓 扶桑工場**（鉄骨 3 階建）| **全項目詳細に拾い済み**（合計 8,435.6 m²）| **完成サンプル**（こういう粒度で出力したい）|

### 目的（v2）

**「檀社長の UACJ 案件で、地上躯体の型枠数量を AI で拾い、社内 Excel 内訳書フォーマットで春日井製菓レベルの粒度で出力できる」状態を 2026-07 上旬までに届ける**。

### MVQ v2 完了条件

- **MVQ-1**: UACJ 意匠図（202 ページ）から AI で部材検出・確信度レビューで 60 分以内に修正完了
- **MVQ-2**: 「型枠区分（普通/打放）× 部位（基礎/地上/設備）× 部材型」の多次元集計が出る・精度 ±3% 以内
- **MVQ-3**: **社内 Excel 内訳書フォーマット**（春日井製菓の粒度）で出力（MLIT 様式は副次）
- **MVQ-4**: Audit 根拠を PDF 添付
- **MVQ-5**: 既存 Excel フローと並行運用しても、二重入力にならない

### Sprint 1A タスクリスト（型枠区分・社内フォーマット基盤）

| # | 内容 | 関連実装 |
|---|---|---|
| **S1-A** | **型枠区分の概念をデータモデルに追加**（普通/打放 + 基礎/地上/設備基礎）| `backend/src/db/models.py` + alembic migration |
| **S1-B** | **estimation_service 拡張: 型枠区分別の集計**（既存 8 部材型 × 仕上げ × 部位）| `backend/src/services/estimation_service.py` |
| **S1-F** | **檀社長社内フォーマットの Excel 出力**（UACJ・春日井サンプル参考）| 新規 `internal_breakdown_export_service.py` |
| **S1-G** | **入力 UI: 部材ごとに「型枠区分」を設定できる** | `PropertyPanel.tsx` / `SpreadsheetPanel.tsx` |

### Sprint 1B タスクリスト（特殊型枠・補助項目・UI 改善）

| # | 内容 | 関連実装 |
|---|---|---|
| **S1-C** | **特殊型枠の計算追加**（溝型枠 / 釜場型枠 / 人通孔型枠 / 床段差型枠 / ラス型枠 / 打継止め / スラブ打継）| 新規 `special_formwork_service.py` |
| **S1-D** | **補助項目の自動算出**（運搬費 / 躯体補修費 / 打継目地棒 / 誘発目地棒 / 止水板）| `estimation_service.py` |
| **S1-E** | **打込み金物手間の数量集計**（タラップ / マンホール / 点検口）| 新規モデル or member 拡張 |
| **S1-1** | **G1 — AI Vision 確信度レビュー UI** | `AIVisionImportPanel.tsx` / `WarningList.tsx` |
| **S1-2** | **G3 — 一括修正・フィルタ機能** | `SpreadsheetPanel.tsx` |
| **S1-3** | **G4 — 計算エラー時の理由表示 + 修正ガイダンス** | `calculation.py` / `WarningList.tsx` |
| **S1-4** | **DXF パス実証テスト + 進捗 UI** | `import_pipeline_service.py` |
| **S1-5** | **開口部 2D/3D 描画** | `FabricCanvas.tsx` / `ThreeCanvas.tsx` / `OpeningEditor.tsx` |
| **S1-6** | **MVQ E2E 検証**（UACJ 意匠図で地上躯体を拾って社内フォーマット出力）| 全機能 |
| **S1-7** | **HANDOFF / REPORT 更新 + 檀社長向けデモ準備**（git tag `v0-mvq-2026-07`）| — |

### 檀社長社内フォーマットの型枠工事 積算項目（実図面から確定）

#### コア（部材別 × 部位別 × 仕上げ別）
- 普通型枠 × （基礎部 / 地上部 / 設備基礎）
- 打放型枠 × （基礎部 / 地上部 / 設備基礎）

#### 特殊型枠（細部位）
- 溝型枠（200×100 / 150×150 / W100×H50 / W250×H80 等）
- 釜場型枠（400×400×H400 / 600×600 / 900×900×H900）
- 人通孔型枠（φ600 L600 / L800）
- 床段差型枠 / デッキ床段差型枠（H150）
- ラス型枠

#### 打込み金物手間
- タラップ / マンホール / 床下点検口 / 人通口上部手掛け

#### 補助項目（コア型枠面積から自動算出）
- 運搬費 / 躯体補修費 / 柱・腰壁縁切り / 打継目地棒 / 誘発目地棒 / 止水板 / 打継止め型枠 / スラブ打継型枠 / ピット天井断熱材打込

### 実図面の保管場所

| ファイル | 場所 | サイズ |
|---|---|---|
| UACJ 意匠図 | backend container `/tmp/uacj-ishou.pdf`（要 cp で保存）| 129 MB / 202 ページ |
| UACJ 構造図 | ホスト `/mnt/c/Users/syou/OneDrive/画像/ドキュメント/260401構造図(積算用) 1.pdf` | 15 MB |
| UACJ 内訳書 | backend container `/tmp/uacj-katawaku.xls` | 80 KB |
| 春日井 X6 案図面 | ホスト `/mnt/c/Users/syou/OneDrive/画像/ドキュメント/01_X6案_概算用図面一式(建具修正).pdf` | 5 MB |
| 春日井 構造計算書 | ホスト `/mnt/c/Users/syou/OneDrive/画像/ドキュメント/バインダー1.pdf` | 11 MB |
| 春日井 内訳書 | backend container `/tmp/kasugai-katawaku.xlsx` | 31 KB |

**注**: backend container 内のファイルはコンテナ再起動で消えるため、`data/test-projects/` 配下にも保管予定（次セッション）。

### Dev-Step 進行ルール

- 各 S1-X 着手前に翔さんへ「これから着手します」報告
- 完了後に diff + 動作確認結果を提示 → 翔さん承認 → 次へ
- ブロッカー発生時は判断パッケージとして秘書室経由で翔さんへ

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
- `/export/{format}` catch-all が具体ルートを吸収して `/export/internal-breakdown` 等が 400 を返していた → 末尾移動 + コメントで「具体 → catch-all の順」明示で解消（2026-05-13）
- Excel ダウンロードの `Content-Disposition` ヘッダで日本語ファイル名を生 UTF-8 で乗せて 500 (`latin-1 codec can't encode`) → `urllib.parse.quote` で RFC 5987 URL エンコードして解消（2026-05-13）
- backend サーバープロセスが S1-A 等のコード変更後に再起動されていないと、`python -c` 直接実行は新コードでも HTTP 経路は古いコードで応答する → 開発中はコード変更ごとに `docker compose restart backend` を実行する（2026-05-13 発覚）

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

**次回セッション開始時の手順**（S1-3 着手準備済み）:

### 1. 起動 & 状態確認（3分以内）

```bash
cd ~/Projects/formwork-cad
docker compose -f docker-compose.dev.yml ps           # 全コンテナ稼働確認
docker compose -f docker-compose.dev.yml up -d        # 落ちていれば起動
git log --oneline -8                                  # 直近コミット確認
git status                                            # working tree クリーン確認
```

直近コミット（main）の想定:
```
7c7e1ec feat(frontend): S1-1 AI Vision 確信度レビュー UI（一括承認 + CTA toast）
99c048b docs(handoff): Sprint 1A 4/4 完了反映 + S1-F バグ修正記録
61f16ff feat(frontend): 型枠区分セレクタを PropertyPanel + SpreadsheetPanel に追加（S1-G）
36bfb33 fix(api): export route 順序整理 + 日本語ファイル名 URL エンコード
```

### 2. S1-3 着手（推奨次タスク）

**S1-3 — G4 計算エラー時の理由表示 + 修正ガイダンス**

Plan ファイル（`~/.claude/plans/a1-3-ux-pro-vivid-simon.md`）の記述:
> 計算エラー時に「なぜ失敗したか」「どう直せばよいか」を UI に表示。
> 現状はエラーが出ても理由が不明で、ユーザーが原因に辿り着けない。

#### 着手前の事実確認（このコマンド群を最初に走らせる）

```bash
# 既存の計算エラー保存箇所（calculation_reasons テーブル）
grep -rn "calculation_reason\|CalculationReason" backend/src/ --include='*.py' | head -20

# WarningList の現状（既に裁判官UIあり・integrity_status を見ている）
wc -l frontend/src/components/WarningList.tsx
grep -n "integrity_status\|needs_review\|calculation" frontend/src/components/WarningList.tsx

# 計算エラーがどう投げられているか
grep -rn "raise\|HTTPException" backend/src/api/calculation.py backend/src/services/calculation_service.py | head -10
```

#### S1-3 で達成したい状態

- 計算実行時に部材ごとの失敗理由が DB に保存される（既存仕組み `calculation_reasons` を活用予定）
- WarningList に「計算エラー」カテゴリを追加し、失敗部材の理由文字列を表示
- 各エラーに「修正ガイダンス」（例: 「width が 0 のため計算不能。寸法を入力してください」）

#### Dev-Step 進行ルール（変わらず）

- 着手前に翔さんへ「S1-3 着手します」報告
- 既存ファイル調査 → 設計案を翔さんに提示 → 承認後実装
- 完了後に diff + 動作確認結果を提示 → 翔さん承認 → 次へ
- migration / git push 等の破壊的操作は事前承認

### 3. 環境メモ（次回も同じ前提）

- 開発 URL: `http://localhost:3800/projects/00000000-0000-4000-a000-000000000001`
- 認証: `demo@example.com` / `password`（admin と test は is_active=false のまま）
- seed 済み部材: 柱4・梁(X)2・梁(Y)2・スラブ1・壁1（合計 10 部材・111.66 m²）
- 一部部材は S1-G 検証で `formwork_type=EXPOSED` / `location_type=FOUNDATION` 等に変更済み
- 一部部材は S1-1 検証で `is_confirmed=true` に変更済み（SLB 1 件）

### 4. 翔さんが本セッション末に判断保留した項目

- **git push（26+ コミットの公開）**: 破壊的扱いで保留中
- **ブラウザ目視確認**: 型枠区分セレクタ + AI検査官モード + 一括承認ボタンの実機確認

次回セッション冒頭で「git push する / しない」「目視確認の有無」を翔さんに確認すること。
