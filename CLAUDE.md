# formwork-cad（型枠積算CADシステム）

## 案件識別
- **種別**: 自社開発製品（Three-Piece社）
- **用途**: 建設型枠積算CAD。丸山建設案件とは無関係

## 起動方法
必ずこのディレクトリから起動:
```
cd ~/Projects/formwork-cad && claude
```

## 技術スタック
- Backend: FastAPI + PostgreSQL + PostGIS + Celery
- Frontend: Next.js + TypeScript + Three.js + Fabric.js
- Infrastructure: Docker Compose

## 主要ファイル
- `HANDOFF.md` — フェーズ進捗・次アクション・品質ロードマップ
- `backend/src/services/estimation_service.py` — 計算エンジン
- `backend/scripts/seed_and_calculate.py` — seedスクリプト
- `frontend/src/components/ThreeCanvas.tsx` — 3D表示（Phase 2で修正予定）

## 開発環境
- URL: http://localhost:3800/projects/00000000-0000-4000-a000-000000000001
- Login: demo@example.com（⚠ 2026-07-31 実測で `password` は 401。パスワードは翔さんに確認。admin@example.com / test@example.com は無効化済み）
- Docker: db(5434), backend(8800), frontend(3800), redis(6379), celery-worker
- ⚠ コード変更後は **`docker compose -f docker-compose.dev.yml restart backend celery-worker`**。
  celery-worker を忘れると取込・頁分類・積算だけ旧コードで動く（pytest は通るので気づけない）

## 🚫 コンテキスト隔離ルール
このセッションは formwork-cad 専用です。
以下を自発的に読み込まない・参照しない:
- 他案件のコード（liquidform / petair-ai / AtomicSFA / STM / DAN 等）
- `~/.claude/projects/-home-syou/memory/` 内の他案件記憶
このプロジェクトに関係ない情報が必要な場合はオーナーに確認する。
