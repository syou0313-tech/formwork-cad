# Project State: Member Master Data Implementation

## Current Phase

**Phase Name**: Member Master Data System
**Objective**: Implement a robust Master Data (Catalog) system for all architectural elements (Structure, Openings, Fittings) to act as the "Single Source of Truth" for quantity takeoff.
**Owner**: Antigravity (Quantity Surveyor Persona)

## Impact Analysis

* **Modified Files**:
  * `backend/app/models/member_master.py` (Potential schema updates)
  * `backend/scripts/seed_verified_data.py` (Update logic to link to Master)
  * `backend/scripts/seed_member_master.py` (New script)
* **Database**:
  * `member_master` table will be populated.
  * `spatial_*` tables will require `member_master_id` linking.

## Status logic

* [x] Locate Window Schedule (建具表) Page (Found AW-1 on Page 41/56)
* [x] Implement `seed_member_master.py` (Created 15 Masters: C1-C3, G*, B*, W*, S1, AW-1, AD-1)
* [x] Verify Master Data Seeding
* [x] Link Spatial Data to Master (All 65 instances linked)
* [x] Verify Estimation Consistency (Validated 0 unlinked records)

## Phase: Graph Architecture Migration (Phase 1)

**Objective**: Transition backend to Node/Edge graph model for "Single Source of Truth" and parametric editing.

* [x] Define `SpatialNode` and `SpatialEdge` models (`backend/app/models/spatial_graph.py`)
* [x] Implement `GraphService` with auto-snap and parametric move logic (`backend/app/services/graph_service.py`)
* [x] Initialize Graph Tables in DB (`backend/scripts/init_graph_db.py`)
* [x] Verify Graph Logic (Create/Snap/Move) via test script

## Phase: Graph Architecture Migration (Phase 2)

**Objective**: Convert existing Polygon data to topological Graph data.

* [x] Implement Migration Script (`backend/scripts/migrate_to_graph.py`)
  * Designed centerline extraction logic for Rectangles.
  * Included Auto-Snap (tolerance 50mm).
* [x] Execute Data Migration
  * Result: Created **33 Nodes** and **79 Edges** from legacy data.
* [x] Verify Topology Connectivity
  * Confirmed high connectivity (Avg Degree ~4.8), ensuring walls are properly joined.

## Verification Log

* 2025-12-30: `find_aw1_text.py` confirmed "AW-1" on Page 41.
* 2025-12-30: `seed_member_master.py` successfully seeded hierarchy (Floor -> Master).
* 2025-12-30: `validate_master_link.py` confirmed 0 NULL `member_master_id`.
* 2025-12-31: Fixed SSR error (window is not defined) in `page.tsx` L683-684.
* 2025-12-31: Added `source_page=120` to all spatial elements in `seed_shinei_mock.py`.
* 2025-12-31: Verified 62 elements displayed in 2D/3D views (columns:28, beams:20, walls:11, slabs:3).
* 2026-01-01: Consolidated environment to port 3000 (Removed 3001 from CORS). Cleaned up temporary dump scripts.
* 2026-01-01: Extracted and Seeded 14 Window/Door types from Page 41-42 into `member_master` table. Verified no duplicates.
* 2026-01-02: **FSD アーキテクチャ再構築 完了** (詳細は下記)

## フェーズ: FSD アーキテクチャ再構築 ✅ 完了

**目的**: FabricCanvasをモジュール化されたFSD（Feature-Sliced Design）アーキテクチャに再構築し、保守性とデバッグ性を向上させる。

### 完了タスク

* [x] Phase 1-3: FSD インフラ構築（shared/entities/features レイヤー）
* [x] Phase 4: FabricCanvas 統合
* [x] Stage 5: 組織図式の役割分担（6つのFeatureフック）
* [x] ブラウザ動作確認: 全機能正常動作

### 作成したFSD構造

```text
frontend/src/
├── shared/lib/fabric/     ← isCanvasAlive, useFabricCanvas
├── shared/hooks/          ← useLatest
├── entities/canvas/       ← canvasSlice, useCanvasLifecycle
├── features/toolbar/      ← toolSlice
├── features/selection/    ← selectionSlice
├── features/canvas-interaction/ ← useCanvasNavigation, useCanvasSelection
├── features/spatial-rendering/  ← useSpatialRenderer
├── features/interference-check/ ← useInterferenceCheck
├── features/canvas-snapshot/    ← useCanvasSnapshot
└── app/store/             ← appStore
```

### 成果指標

* 新規ファイル: 23
* 新規コード: ~2,000行
* FabricCanvas削減: 95行

---

## フェーズ: FabricCanvas役割明確化 ✅ 完了 (2026-01-03)

**目的**: 行数削減ではなく「組織図のような責務分離」を実現し、デバッグ性を向上させる。

### 完了タスク (FabricCanvas役割明確化)

* [x] 6つのFeatureフックへの責務委譲
  * `useInterferenceCheck` - 干渉チェック ✅ 完全統合
  * `useCanvasSnapshot` - スナップショット ✅ 完全統合
  * `useLayerSystem` - レイヤー管理 ✅ 完全統合
  * `useContextMenu` - 右クリックメニュー ✅ 完全統合
  * `useCanvasNavigation/Selection` - ズーム/パン/選択 ✅ 完全統合
  * `useSpatialRenderer` - 空間描画 ✅ 完全統合
* [x] Dockerビルド成功
* [x] ブラウザ動作確認: 153要素描画、ズーム/パン/選択正常
* [x] **機能統合完了** (2026-01-03 01:30)
* [x] **初期化ロジック統合 (useCanvasLifecycle)** (2026-01-03 14:00)
  * FabricCanvas.tsxの不要なuseEffect/useRefを削除し、useCanvasLifecycleに統一
  * TypeScript/Lintエラーの完全解消

### 継続的リファクタリング (2026-01-03)

* [x] `useEstimationActions` 統合 - 積算アクションの委譲
* [x] `measurementService.ts` 切り出し - 幾何計算ロジックの分離
* [x] `FabricCanvas.tsx` クリーンアップ - 不要コード削除、型修正

### 組織図構造（達成）

```text
FabricCanvas (コーディネーター)
├── 📋 Canvas管理部門 → useCanvasLifecycle
├── 🎮 入力処理部門 → useCanvasNavigation/Selection
├── 🎨 描画部門 → useSpatialRenderer
├── 📊 計算部門 → useInterferenceCheck
├── 📚 データ管理部門 → useLayerSystem/CanvasSnapshot
└── 🖥️ UI部門 → useContextMenu
```

---

## 方針決定の参照元ドキュメント

| ファイル | 役割 | パス |
|----------|------|------|
| **開発憲法** | AIガバナンス・FSD/Canvas統合ルール | `frontend/.cursorrules` |
| **アーキテクチャ** | FSDレイヤー構造・依存ルール | `frontend/docs/ARCHITECTURE.md` |
| **技術スタック** | ライブラリバージョン・使用パターン | `frontend/docs/TECH_STACK.md` |
| **ユーザールール** | 全体方針・翔理論 | `.gemini/MEMORY/user_global` |

---

## 次のステップ（計画）

* [x] React18/Fabric.js v6レポート完全実装 (2026-01-03完了)
  * useThrottledEvent, useRenderLoop, useObjectCaching, useCanvasVirtualization追加

## フェーズ: Perfect Project Structure Scaffolding (Clean Architecture) ✅ 完了 (2026-01-03)

**目的**: "Clean Architecture" + "12-Factor App" に基づく、堅牢でスケーラブルなディレクトリ構造（100点満点構成）を物理的に構築する。

### 完了タスク

* [x] **Backend Scaffolding** (`backend/src/`)
  * `domain/`: 純粋なビジネスロジック (Geometry, Estimation, Modeling)
  * `usecases/`: アプリケーション固有ロジック (Commands, Queries)
  * `adapters/`: 外部インターフェース (Gateways, Controllers, Presenters)
  * `config/`: 構成・DI
* [x] **Frontend Scaffolding** (`frontend/src/features/`)
  * `cad_viewer/`: 新設 (Fabric.js View Logic)
  * `estimation_sheet/`: 新設 (Grid/Table Logic)
* [x] **Docs & DevOps**
  * `docs/adr`, `docs/specs`, `docs/api` 作成
  * `__init__.py` および `index.ts` の配置完了

### 次のステップ (Migration Phase)

* [x] **Proof of Concept**: Infinite Loop Fix
  * `backend/src/domain/geometry` 実装完了。
  * `verify_imports.py` にてDIとルーティングの正常動作を確認済み。
  * エンドポイント: `GET /api/projects/{id}/spatial/deductions`
* [x] **Frontend Integration**: `FabricCanvas.tsx` からこの新しいAPIを呼び出すように変更する。
  * 生成された `sdk.gen.ts` を使用して `fetchanDrawDeductions` をリファクタリング。
  * 計算負荷をクライアントからサーバーへ移譲。無限ループの原因となっていた複雑なJSロジックを排除。
  * フロントエンドビルド成功確認済み。
* [x] **Codegen Integration**: OpenAPIから `client.gen.ts` を生成するフローを確立する。
  * `tools/generate_openapi_json.py` 作成（OpenAPIスキーマ抽出）
  * `npm run generate-api` で `src/shared/api/sdk.gen.ts` 生成成功。
  * 関数 `getDeductionsApiProjectsProjectIdSpatialDeductionsGet` を確認済み。

## フェーズ: Architecture Prototype 検証 ✅ 完了 (2026-01-04)

**目的**: 「Thick Client + PostGIS Operations」アーキテクチャ戦略のプロトタイプを検証する。

### 完了タスク

* [x] `ArchitecturePrototype.tsx` のAPIエンドポイントURL修正
  * ハードコード `localhost:8000` → 環境変数 `NEXT_PUBLIC_API_URL`
* [x] 動的ルートスラグ名の統一
  * `(dashboard)/projects/[projectId]` → `projects/[id]` に移動
* [x] ブラウザ動作検証
  * URL: `http://localhost:3000/prototype-test`
  * Add Target / Add Tool ボタン: 正常動作
  * Calculate Difference: PostGIS ST_Difference計算成功 (460.90ms)
  * 結果: 緑色の差分図形がFabric.jsキャンバスに描画

## フェーズ: プロダクションビルド修正 ✅ 完了 (2026-01-04)

**目的**: `npm run build` 時のエラーを解消し、本番ビルドを成功させる。

### 問題の原因

- 空の `(dashboard)` ルートグループディレクトリがNext.jsビルドプロセスで問題を引き起こしていた

### 完了タスク

* [x] 空の `(dashboard)` ディレクトリを削除
* [x] `.next` キャッシュをクリア
* [x] `npm run build` 成功
  * 12ページの静的ページ生成完了
  * 全ルート正常にビルド
