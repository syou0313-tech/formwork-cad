# Architecture Decision Record (ADR) - Formwork AI Estimation System

## 1. Context & Objective

ユーザー（Product Manager）は、日本の建設業界向けに「型枠積算」を自動化・効率化するシステムの構築を要望。
市場には汎用的な積算ソフトはあるが、「日本の型枠工事」に特化した、職人のルール（マスタ）と最新のAI技術（GPT-4o Vision）を融合させたプロダクトは存在しない。
目標は、人間を置き換える完全自動化ではなく、**「人間とAIが協働する最強の支援ツール」**を作成すること。

## 2. Technical Stack Selection

### 2.1 Backend: Python & FastAPI

* **Decision**: Python (FastAPI) を採用。
* **Why**:
    1. **AI Integration**: OpenAI SDK, PyPDF2, pdf2image など、AI・画像処理ライブラリのエコシステムが最強であるため。
    2. **Performance**: FastAPIは非同期処理に強く、重い画像解析リクエストを並列で捌ける。
    3. **Schema Validation**: Pydanticによる型定義が強固で、AIからのJSON出力を厳格に検証できる。

### 2.2 Frontend: Vanilla JS (Module-based)

* **Decision**: フレームワーク（React/Vue）を使わず、ES Modules + Vanilla JS で構築。
* **Why**:
    1. **Longevity**: フレームワークの流行り廃りに左右されず、10年後でもブラウザさえあれば動くコードにするため（"車輪の再発明"を避ける哲学）。
    2. **Simplicity**: Fabric.js との連携において、Reactの仮想DOMはかえって複雑さを招く（CanvasはDOM外の世界）。直接Canvasを操作する方が合理的。

### 2.3 Drawing Engine: Fabric.js

* **Decision**: HTML5 Canvas操作に `Fabric.js` を採用。
* **Why**:
    1. **Object Model**: Canvas上の図形を「オブジェクト」として扱えるため、「この四角形は柱C1」といったデータ紐付けが容易。
    2. **Performance**: 拡大縮小、パン、イベントハンドリングが標準装備されており、CADライクなUXを低コストで実装可能。
    3. **Extensibility**: 独自クラスやプロパティの拡張が容易。

### 2.4 Database: SQLite (SQLAlchemy)

* **Decision**: SQLite (File-based DB) を採用。
* **Why**:
    1. **Portability**: ファイル一つで完結し、デプロイやバックアップが極めて簡単。
    2. **Scale**: 初期のプロジェクト数・マスタ数ならRDBMSサーバー構築はオーバーヘッド過多。必要になればPostgreSQLへ移行も容易（ORM使用のため）。

## 3. Core Architecture Logic

### 3.1 The "Hybrid" Estimation Logic (Phase 5-6)

* 積算ロジックはバックエンドではなく、あえてフロントエンドで行う場合もあるが、本システムでは**「マスタデータはバックエンド、計算はフロントエンド（即時反映）」**のハイブリッド構成を採用。
* **理由**: ユーザーがCanvas上で線を修正した瞬間、リアルタイムで金額が変わるUXを実現するため。サーバー通信のラグを排除。

### 3.2 AI Integration Strategy (Phase 8)

* **Concept**: "Intervention UX" (介入型UX)
* **Flow**:
    1. AIが図面を読み、確信度付きでオブジェクト候補（JSON）を生成。
    2. システムはそれを「仮確定オブジェクト」としてCanvasに描画。
    3. 人間がスナップ機能を使って微修正・確定。
* **理由**: AIの幻覚（Hallucination）や座標ズレは不可避であるという前提に立ち、AIを「完璧な機械」ではなく「優秀だが大雑把なアシスタント」として位置付けた。これにより実用性を担保。

## 4. Future Roadmap & Scalability

* **Auth**: 現在はシングルユーザー運用。認証機能の追加が必要。
* **Containerization**: `Dockerfile` は作成済みだが、本番運用のための `docker-compose` 構成が必要。
* **Frontend**: UIが複雑化してきた場合、この段階で初めて React/Vue への移行を検討する（ロジックは `CanvasController` 等に分離済みなので移行容易）。

---
*Created by Antigravity AI Agent - 2025-12-09*
