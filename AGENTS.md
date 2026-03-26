# AGENTS.md: プロジェクトコンテキスト定義

## 1. プロジェクト概要

このプロジェクトは、Python (FastAPI) と Vanilla JavaScript を用いた**型枠積算システム (Formwork Estimation System)**です。
主な目的は、PDF図面からのデジタル拾い出し（Digital Takeoff）、AIによる部材自動検出、および正確な見積書作成を効率化・自動化することです。

## 2. アーキテクチャガイド

- **Backend**: `src/` ディレクトリ。FastAPI (Python 3.11)を使用。DBはSQLite (`/data/formwork_estimation.db`)、ORMはSQLAlchemy。
- **Frontend**: `frontend/` ディレクトリ。HTML5 + Vanilla JavaScript (ES Modules)。レンダリングはFabric.jsとPDF.js。
- **Infra**: `docker-compose.yml` で全サービスを管理。Windowsホスト上のLinuxコンテナ環境。

## 3. 主要な設計ルール

- **モジュール構成**: フロントエンドは `frontend/src/modules/` 以下に機能単位で分割すること。
- **データフロー**: Frontend -> API -> Service -> DB のフローを厳守。状態管理は `Store.js` をSSOTとする。
- **コード規約**:
  - Python: Type Hintingを推奨。
  - JS: JSDocによるドキュメント化。
  - コミットメッセージ: feat:, fix: 等のプレフィックスを使用。
- **環境**: Windows環境特有の改行コード(CRLF)やパス区切りに注意し、Linuxパス形式(`/app/...`)で統一すること。

## 4. 開発フロー

- **テスト実行**: `tests/` ディレクトリ内の検証スクリプトを使用 (e.g., `python tests/verification_quotation.py`)
- **サーバー起動**: `docker-compose up` (Hot Reload有効)
- **状態管理**: タスク完了時に `project_state.md` を更新すること。
