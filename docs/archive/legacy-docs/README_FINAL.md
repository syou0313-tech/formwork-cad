# Formwork AI Estimation System (One-Click Digital Takeoff)

**"Advanced Formwork Estimation with AI Vision & CAD-like Precision"**

このシステムは、日本の型枠工事（Formwork）に特化した、AI統合型の次世代積算プラットフォームです。
「AIによる自動検知」と「熟練工による精密修正」を融合させ、積算業務の工数を劇的に削減します。

## 🌟 Key Features

1. **Digital Takeoff (デジタル拾い)**
    * PDF図面を読み込み、ブラウザ上でCADのように直感的に作図・拾い出しが可能。
    * スナップ機能、直交モード、連続描画など、プロ仕様の操作性を実現。
2. **AI Auto-Detection (AI自動検知)**
    * GPT-4o Visionを活用し、図面から「壁」「柱」「梁」を自動認識。
    * 認識結果を即座にCanvas上のオブジェクトとして展開。
3. **Master Data Integration (実勢単価連動)**
    * 材料マスタ・労務単価マスタと連動し、作図と同時に正確な見積金額を算出。
    * CSVインポートによるマスタ一括管理対応。

## 🛠️ Architecture

* **Frontend**: Vanilla JavaScript (ES Modules), Fabric.js (Canvas Engine)
* **Backend**: Python 3.10+, FastAPI, SQLAlchemy, SQLite
* **AI Engine**: OpenAI GPT-4o Vision API

## 🚀 Quick Start (Windows)

**前提条件**: Python 3.10以上がインストールされていること。

1. **Clone / Download**
    このフォルダを任意の場所に配置します。

2. **Run Setup Script**
    PowerShellで以下のコマンドを実行するだけで、環境構築から起動まで自動で行われます。

    ```powershell
    .\reproduce.ps1
    ```

3. **Access**
    ブラウザで `http://localhost:8000` にアクセスしてください。

4. **Configuration (AI)**
    AI機能を使用するには `.env` ファイルに OpenAI API Key を設定してください。

    ```ini
    OPENAI_API_KEY=sk-proj-xxxxxxxx...
    ```

## 🧪 Testing

品質保証のためのE2Eテストが含まれています。

1. **Run Tests**

    ```powershell
    # サーバーをバックグラウンドで起動し、テストを実行します
    .\run_tests.ps1
    ```

## 📂 Directory Structure

```
/
├── frontend/             # SPA Frontend
│   ├── src/
│   │   ├── modules/      # Feature Modules (Canvas, Estimation, etc.)
│   │   └── core/         # Core Logic (Router, Store, UIManager)
│   └── index.html        # Entry Point
├── src/                  # Backend API
│   ├── api/              # Endpoints (materials, pdf_analysis, etc.)
│   ├── services/         # Business Logic (AI Service, etc.)
│   └── db/               # Database Models
├── architecture_decision_record.md # 設計思想ドキュメント
└── reproduce.ps1         # 自動セットアップスクリプト
```

## ⚠️ Notes for Developers

* **CanvasController**: 描画ロジックの中核です。座標変換やスナップ機能はここに集約されています。UIコードを混ぜないでください。
* **AI Service**: 現在は `mock_mode` も搭載しています。API Keyがない場合でも挙動を確認できます。

---
*Created by Antigravity Team*
