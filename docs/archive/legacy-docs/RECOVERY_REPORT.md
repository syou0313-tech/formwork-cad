# formwork-cad 復旧レポート

**復旧日時:** 2026-03-26
**復旧元:** Antigravity Editor 自動保存履歴
**復旧先:** `/mnt/c/Users/syou/Projects/liquidform/formwork-cad-recovered/`

---

## 復旧結果サマリ

| 項目 | 値 |
|------|------|
| 復旧ファイル数 | 1,464 |
| 総サイズ | 7.0 MB |
| 空/破損ファイル | 0 |
| 履歴フォルダ走査数 | 2,760 |

---

## ディレクトリ構造と内容

### backend/ (452ファイル, 1.8 MB) - FastAPI バックエンド
主要コンポーネント:
- `backend/src/main.py` - FastAPI エントリポイント (slowapi, CORS等)
- `backend/src/db/models.py` - SQLAlchemy + GeoAlchemy2 モデル定義 (PostGIS対応)
- `backend/src/db/queries/spatial_queries.py` - PostGIS空間クエリ
- `backend/src/db/session.py` - DB接続セッション管理
- `backend/src/config.py` - 設定管理

**API層 (backend/src/api/):**
- `auth.py` - 認証API
- `projects.py` - プロジェクトCRUD
- `analysis.py` - 分析API
- `calculation_stream.py` - 積算ストリーミング
- `spatial_calc.py` - PostGIS空間計算API
- `import_routes.py` - インポートAPI
- `export.py` - エクスポートAPI
- `neuro_analysis.py` - AI分析API
- 他 (admin, audit, health, invitations, master_data, members, organizations, snapshots, operation_log)

**AIエージェント層 (backend/src/agents/):**
- `orchestrator.py` / `enhanced_orchestrator.py` / `langgraph_orchestrator.py` - オーケストレータ
- `decomposer_agent.py` - 分解エージェント
- `synthesizer_agent.py` - 統合エージェント (SynthesizerAgent)
- `verifier_agent.py` - 検証エージェント (Verifier)
- `executor_agent.py` - 実行エージェント
- `grid_scout.py` - グリッド探索エージェント (grid_label)
- `wall_agent.py` / `column_agent.py` / `beam_agent.py` / `slab_agent.py` - 部材別エージェント
- `foundation_agent.py` / `foundation_beam_agent.py` - 基礎エージェント
- `stair_agent.py` / `pit_agent.py` / `parapet_agent.py` / `eave_agent.py` / `girder_agent.py` - 特殊部材
- `wall_opening_agent.py` / `slab_opening_agent.py` - 開口部エージェント
- `legend_agent.py` / `visual_analyst.py` / `shape_hunter.py` - 図面分析エージェント
- `state.py` - エージェント状態管理
- `standards.py` - 建築基準
- `base_agent.py` - 基底エージェント

**サービス層 (backend/src/services/):**
- `spatial_calculation_service.py` / `spatial_calculation_service_v2.py` - PostGIS空間計算 (最大52KB)
- `calculation_service.py` - 積算計算サービス
- `coordinate_resolver.py` / `coordinate_resolver_service.py` - 座標解決 (coordinate_resolver)
- `opening_service.py` - 開口部控除サービス
- `orientation_service.py` - 方位サービス
- `export_service.py` / `mlit_export_service.py` - エクスポート (国交省書式対応)
- `ai_vision_service.py` / `vision_service.py` / `ai_service.py` - AI/Vision サービス
- `gemini_service.py` - Gemini API連携
- `import_pipeline_service.py` - インポートパイプライン (pipeline)
- `confidence_scorer.py` - 信頼度スコアリング
- `image_service.py` / `image_preprocessor.py` / `opencv_service.py` / `ocr_service.py` - 画像処理
- `structural_validator.py` - 構造検証
- `audit_service.py` / `tenant_service.py` / `master_data_service.py` - 業務サービス

**プロンプト層 (backend/src/prompts/):**
- `common.py` / `decomposer.py` / `executor.py` / `synthesizer.py` / `verifier.py` - エージェントプロンプト
- `legend.py` / `visual_prompt.py` / `executor_personas.py`

**マイグレーション (backend/alembic/versions/):**
- 8つのマイグレーションファイル (初期スキーマ, 認証, 開口部, 整合性, SFCGAL等)

### frontend/ (125ファイル, 965 KB) - React/Next.js フロントエンド
主要コンポーネント:
- `frontend/src/components/FabricCanvas.tsx` - Fabric.js 2Dキャンバス (FabricCanvas)
- `frontend/src/components/ThreeCanvas.tsx` - Three.js 3Dキャンバス (38KB)
- `frontend/src/components/Canvas2D.tsx` / `Canvas3D.tsx` / `CanvasContainer.tsx`
- `frontend/src/components/SpreadsheetPanel.tsx` - スプレッドシート表示 (34KB)
- `frontend/src/components/CalculationModal.tsx` - 積算モーダル (38KB)
- `frontend/src/components/CalculationDetailPanel.tsx` - 積算詳細
- `frontend/src/components/PropertyPanel.tsx` / `Sidebar.tsx` - プロパティ/サイドバー
- `frontend/src/components/MemberEditor.tsx` / `MemberGroup.tsx` - 部材編集 (member_type)
- `frontend/src/components/AIVisionImportPanel.tsx` - AIビジョンインポート
- `frontend/src/components/MLITExportPanel.tsx` - 国交省エクスポート
- `frontend/src/components/AnalysisModal.tsx` - 分析モーダル
- `frontend/src/store/useProjectStore.ts` - プロジェクトストア (24KB)
- `frontend/src/store/useAuthStore.ts` - 認証ストア
- `frontend/src/services/api.ts` - APIクライアント
- `frontend/src/services/CoordinateService.ts` - 座標サービス
- `frontend/src/services/CalculationService.ts` - 積算サービス
- `frontend/src/types/index.ts` - 型定義

### ai-quantity-takeoff/ (636ファイル, 3.5 MB) - AI積算サブシステム
- `backend/app/models/spatial.py` - 空間モデル (36KB)
- `backend/app/api/spatial.py` - 空間API (32KB)
- `backend/app/services/ai_detection_pipeline.py` - AI検出パイプライン (29KB)
- `backend/app/services/formwork_integration_service.py` - 型枠統合サービス (26KB)
- `backend/app/services/llm_engine.py` - LLMエンジン (26KB)
- `backend/data/mock_detections/shinei_*.json` - 新栄テストデータ (shinei)
- `frontend/src/components/FabricCanvas.tsx` - 121KB (最大ファイル)
- `frontend/src/hooks/useSpatialData.ts` - 空間データフック (40KB)

### インフラ設定
- `docker-compose.yml` - 開発用Docker構成 (formwork_estimation_app)
- `docker-compose.prod.yml` - 本番用Docker構成
- `backend/Dockerfile` / `frontend/Dockerfile` - Dockerイメージ定義
- `.env.example` - 環境変数テンプレート
- `requirements.txt` / `backend/requirements.txt` - Python依存関係
- `frontend/package.json` - Node.js依存関係

### ドキュメント・設計資料
- Antigravity brain からの設計文書:
  - `SFCGAL_implementation_plan.md` - SFCGAL実装計画
  - `fabriccanvas_refactoring_plan.md` - FabricCanvasリファクタ計画
  - `formwork_logic_verification.md` - 型枠ロジック検証
  - `formwork_features_plan.md` - 機能計画
  - `postgis_implementation_report.md` - PostGIS実装レポート

---

## 欠落ファイル（復旧不可）

Antigravityで編集されなかったファイルは履歴に残らないため、以下が欠落しています:

### 確実に欠落
- `frontend/tsconfig.json` - TypeScript設定
- `frontend/tailwind.config.ts` (or .js) - Tailwind CSS設定
- `frontend/postcss.config.mjs` - PostCSS設定
- `frontend/package-lock.json` - npm lockfile
- `alembic.ini` (root/backend) - Alembic設定
- `.env` (本番シークレット - 復旧不要)
- `node_modules/`, `__pycache__/`, `.next/` - 生成物 (再生成可能)

### 復旧は不要だが注意
- `package-lock.json` は `npm install` で再生成可能
- `tsconfig.json` / `tailwind.config` は `package.json` と Next.js 設定から再構築可能
- `alembic.ini` は標準テンプレートから再作成可能
- Docker imageは `docker-compose build` で再ビルド可能

---

## 復旧品質評価

**確信度: 高**

- 全1,464ファイルの内容が非空であることを確認済み
- 各ファイルはAntigravity履歴の最新版（最終タイムスタンプ）を使用
- コアアーキテクチャ（FastAPI + PostGIS + React/Next.js + Fabric.js + AI Agent）の全層が復旧済み
- 新栄(shinei)テストデータ、SynthesizerAgent、Verifier、coordinate_resolver、FabricCanvas、grid_label等、指定キーワードの全ファイルが復旧済み

---

## 次のステップ

1. 欠落設定ファイル (tsconfig.json, tailwind.config等) の再作成
2. `npm install` / `pip install` で依存関係復元
3. `docker-compose build && docker-compose up` で動作確認
4. DBマイグレーション実行
5. Git リポジトリ初期化とコミット
