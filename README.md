# formwork-cad — 型枠積算 CAD（株式会社 Three-Piece 自社製品）

公共建築数量積算基準（令和 5 年改定）を参照する **AI 支援つき型枠工事積算 SaaS**。
JWW / PDF / 画像 / DXF 図面から部材・寸法の候補を抽出し、人が原図と照合して訂正・確認した入力から、対応する積算規則と明示的な条件で型枠面積・コンクリート体積を計算する。原読取、採用入力、確認記録、計算根拠を区別して残す。

対応規則・形状には範囲があります。[AI候補の訂正・確認と最新の検証](docs/verification/2026-10-08-human-input-review/README.md)、[精度・丸め・確定条件](docs/verification/2026-10-06-precision-contract/README.md)を確認してください。
AIの確信度は正答率ではありません。原図の数値・部材との対応・施工条件を照合し、未解決の入力や計算失敗を解消してから確定します。

## 主な機能

- マルチテナント認証・組織管理（JWT + RefreshToken + Invitation）
- プロジェクト / 階 / 通り芯（Grid）管理
- 部材（柱・梁・壁・スラブ・基礎・地中梁・パラペット・階段 ほか）の 2D / 3D 編集
- 開口部・鉄筋・アンカー（基準寸法線）管理
- AI ビジョン（Gemini）による図面からの部材自動検出 + 確信度スコア
- 原図・寸法候補との照合、天端/下端/中心・偏心・採用基準の訂正、入力変更時の再確認
- 図面全体の拾い範囲確認、不足寸法の計算除外、未確定数量の画面・帳票表示
- DXF直接取込 / JWW・PDF・PNG・JPEG・WebP・BMP・TIFFのAI取込（Celery 非同期）
- 公共建築数量積算基準を参照した実装済み規則と案件設定による自動計算（estimation_service）
- 計算根拠ログ（calculation_reasons）による監査証跡
- 構造整合性検証（IntegrityStatus）
- MLIT 様式 Excel エクスポート
- 操作ログ + スナップショット（バージョン管理）
- クォータ管理（SaaS マルチテナント）

## 技術スタック

| レイヤ | 技術 |
|---|---|
| Backend | FastAPI + SQLAlchemy 2.0 async + Alembic + Celery + Slowapi |
| DB | PostgreSQL 17 + PostGIS 3.5 + SFCGAL（2D POLYGON / 3D PolyhedralSurfaceZ） |
| Cache / Queue | Redis 7 |
| AI | Gemini API + OpenCV + OCR + Neuro-Symbolic（独自）|
| Frontend | Next.js + TypeScript + React + Three.js（3D）+ Fabric.js（2D）+ Zustand + TanStack Table / Virtual |
| Infra | Docker Compose（WSL ネイティブ docker-ce）+ ngrok（開発時トンネル） |

## クイックスタート（開発環境）

前提: WSL ネイティブ `docker-ce`（Docker Desktop は使用しません）

```bash
# 1. リポジトリへ移動
cd ~/Projects/formwork-cad

# 2. 起動（初回は build に数分かかる）
docker compose -f docker-compose.dev.yml up -d --build

# 3. ヘルスチェック
curl http://localhost:8800/api/health   # backend: 200
curl http://localhost:3800              # frontend: 200

# 4. アクセス
# Frontend: http://localhost:3800
# Backend Docs: http://localhost:8800/docs
# Login: 作成済みの利用者アカウントを使用
# Sample Project ID: 00000000-0000-4000-a000-000000000001
```

### ポート

| サービス | ポート | 内部ポート |
|---|---|---|
| frontend | 3800 | 3000 |
| backend | 8800 | 8000 |
| db (PostgreSQL + PostGIS) | 5434 | 5432 |
| redis | 6379 | 6379 |
| ngrok（開発時のみ） | 4041 | 4040 |
| celery-worker | (internal) | 8000 |

## ディレクトリ構成

```
formwork-cad/
├── backend/
│   ├── alembic/versions/        # DB マイグレーション
│   ├── src/
│   │   ├── api/                 # FastAPI ルーター（auth/projects/members/openings/grids/calculation/...）
│   │   ├── services/            # ビジネスロジック（estimation/import/ai_vision/...）
│   │   ├── db/                  # SQLAlchemy モデル・セッション
│   │   ├── core/                # 例外・エラーハンドラ・ロガー
│   │   ├── utils/               # JIS 丸め等
│   │   └── main.py              # FastAPI エントリーポイント
│   ├── scripts/                 # seed・運用スクリプト
│   └── tests/                   # pytest
├── frontend/
│   └── src/
│       ├── app/                 # Next.js App Router
│       ├── components/          # UI コンポーネント
│       ├── hooks/               # カスタム hooks
│       ├── store/               # Zustand 状態管理
│       └── services/            # API クライアント
├── docs/                        # 仕様書・運用ガイド
│   └── archive/                 # 過去フェーズの記録
├── data/                        # ローカル DB ボリューム（git 追跡外）
├── uploads/                     # アップロードファイル（git 追跡外）
├── HANDOFF.md                   # 現状とフェーズ進捗（**作業開始時の必読**）
├── CLAUDE.md                    # Claude Code 用プロジェクトルール
├── AGENTS.md                    # AI エージェント向けプロジェクトコンテキスト
└── REPORT.md                    # セッション記録（秘書室連携用）
```

## 計算エンジン

`backend/src/services/estimation_service.py` — 公共建築数量積算基準（令和 5 年改定）を参照

下表は積算式が存在することを示します。各種別の任意形状・全条文の受入完了を表すものではありません。

| 部材コード | 種別 | 実装 |
|---|---|---|
| COL | 柱 | ✅ |
| GIR / BEM | 大梁・小梁 | ✅ |
| WAL | 壁 | ✅ |
| SLB | スラブ | ✅ |
| FND | 基礎 | ✅ |
| FGB | 地中梁 | ✅ |
| PAR | パラペット | ✅ |
| STR | 階段 | ✅ |
| RWL | 擁壁 | ✅ |
| PIT | ピット | ✅ |
| DOM | 土間 | ✅ |
| EVE | 庇 | ✅ |
| HRW | 手摺壁 | ✅ |

計算ルールの詳細は `docs/formwork_calculation_explanation.md` を参照。

## ドキュメントの読む順序

1. `HANDOFF.md` — 現状・フェーズ進捗・次アクション（**必読**）
2. `CLAUDE.md` — Claude Code 起動時のプロジェクト固有ルール
3. `docs/SYSTEM_OVERVIEW.md` — システム全体像（実態反映版）
4. `docs/formwork_calculation_explanation.md` — 計算ルールの詳細
5. `docs/anchor-system-design.md` — Anchor（基準寸法線）設計
6. `AGENTS.md` — AI エージェント向けコンテキスト
7. `AGENTS.md`「起動と環境」 — Docker 環境（必ず `-f docker-compose.dev.yml` を付ける・公開中の反映の注意）

## 開発時の注意

- **コンテキスト隔離**: 他案件（liquidform / petair-ai / AtomicSFA 等）のコード・記憶を自発的に参照しない（`CLAUDE.md` 準拠）
- **Docker は WSL ネイティブ docker-ce**: Docker Desktop は使用しません
- **コミットメッセージ**: Conventional Commits（feat / fix / refactor / chore / docs / test）+ プロジェクト独自のスコープ表記
- **テスト**: `backend/tests/` 配下に pytest。`pytest backend/tests/` で実行
- **積算精度**: 確定入力・適用規則・採用系統・丸め条件をそろえ、部材別の独立正解と照合する。面積0.01㎡・体積0.001m³の保存契約における一致を確認し、総量だけの相殺一致や旧±3%目標で計算の不一致を容認しない。実案件の独立正解による受入は未了。

## ライセンス

このリポジトリは株式会社 Three-Piece の自社製品コードです。
ライセンス条件は別途定めるまでは All Rights Reserved。

---

**最終更新**: 2026-10-06（精度の適用範囲・受入条件を更新）
