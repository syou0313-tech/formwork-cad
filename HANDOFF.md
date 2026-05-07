# formwork-cad ハンドオフ

**パス**: `/home/syou/Projects/formwork-cad`
**種別**: 自社開発製品（株式会社 Three-Piece の製品。特定クライアント向けではない）
**最終更新**: 2026-05-08（全体治療セッション後）

---

## 現在の状態

Phase 1（手計算照合）/ Phase 2（3D Box 統一）完了済み。中期対応 13 件のうち 4 項目が完了し、9 項目が「部分実装」状態で残存。次の作業の起点は **「中期対応の部分実装項目を 1 つずつクローズしていく」** または **「残り 6 部材型の estimation 実装」**。

直近のクリーンアップ作業（2026-05-08）でリポジトリ構造を整理:
- 同居していた `ai-quantity-takeoff/` `AtomicSFA/` UUID 7 ディレクトリは `~/Projects/_archive/formwork-cad-legacy-2026-05/` に退避
- 過去フェーズ・PoC ドキュメント類は `docs/archive/legacy-docs/`
- ルート散在のテスト用 fixture は `docs/archive/legacy-fixtures/`
- backend/ 直下の一時用補助スクリプト 93 ファイルを削除確定

---

## Phase 1 完了（★合格★）

最小構成（1 スパン × 1 スパン × 1 階）で手計算と完全一致確認済み。

### 最小構成のスペック（検証済み）
- 通り芯: X1=0, X2=7.0 / Y1=0, Y2=4.0
- 階高: 3.0 m, スラブ厚: 150 mm
- 柱 C1 × 4: 600×600, h=2.85 m → 型枠 6.84 m² ✓
- 梁 G1-X × 2: 350×600, L=7.0 m → 型枠 8.75 m² ✓
- 梁 G1-Y × 2: 350×600, L=4.0 m → 型枠 5.00 m² ✓
- 壁 W1 × 1: t=200, 6.4m × 2.25m → 型枠 28.80 m² ✓
- スラブ S1 × 1: 7.0 × 4.0, t=150 mm → 型枠 28.00 m² ✓
- **合計: 111.66 m², コンクリート 15.804 m³**

### 検証済み積算ルール
- 柱: 周長 × 高さ。梁取付部 1.0 m² 以下は控除しない
- 梁: (底面 + 側面 × 2) × スパン。スラブ接続部は控除
- 壁: 両面 × 面積。開口 0.5 m² 以下は控除しない
- スラブ: 底面のみ

---

## Phase 2 完了（★合格★・コミット bed1a51）

### 実装内容
- WKT ExtrudeGeometry を廃止し、BoxGeometry + worldToThree に統一
- `frontend/src/components/ThreeCanvas.tsx` の `createMemberMesh` 関数で全部材を Box で描画
- rebar_size による complex 分岐を簡素化（鉄筋シリンダー追加表示のみ）
- InstancedMesh（BoxMembers）+ Individual Mesh（ComplexMembers）のハイブリッド構成

### 完了条件（実機検証済み）
- [x] 3D で 4 本の柱が立っている
- [x] 柱の上に梁が水平に載っている
- [x] 壁が柱間に垂直に立っている
- [x] スラブが天井として水平にある
- [x] 部材同士が貫通していない

---

## 中期対応 13 件の進捗（2026-05-08 現在）

| # | 項目 | 状態 | 備考 |
|---|------|------|------|
| 1 | 開口部のフロント表示/編集 UI | ✅ 完了 | `frontend/src/components/OpeningEditor.tsx` |
| 2 | 通り芯のフロント表示/編集 UI | ✅ 完了 | `frontend/src/components/GridEditor.tsx` |
| 3 | CalculationReason ログ INSERT 実装 | ✅ 完了 | コミット 1c0c9ce（estimation_service に統合）|
| 4 | インポートの Celery 非同期化 | 🟡 部分 | AI パスは完了（`calculation_tasks.py:233-310` / `import_routes.py:125-158`）。DXF パスは要追確認 |
| 5 | effective_area と formwork_area の区別 | 🟡 部分 | `calculation_service.py:91-93` で 0.0 ハードコード残存 |
| 6 | 複数アンカー時の左下優先ロジック | 🟡 部分 | `coordinate_resolver.py:108` で `ORDER BY (pos_x+pos_y) ASC LIMIT 1`、複数同点時の挙動未定義 |
| 7 | Opening geometry 型統一（POLYGON） | 🟡 部分 | 2D は POLYGON 統一済み（`models.py:384`）、3D は GEOMETRYZ 汎用のまま |
| 8 | エラーハンドリング/レスポンス形式統一 | 🟡 部分 | HTTPException が散在、共通 error_code 不在 |
| 9 | AI 確信度レビュー UI 強化 | 🟡 部分 | `PropertyPanel:159` / `SpreadsheetPanel:436` に個別あり、一括レビュー UI なし |
| 10 | needs_review フラグのフロント連携 | ✅ 完了 | `WarningList.tsx:24` / `useProjectStore:42` |
| 11 | Celery タスク進捗追跡 UI | 🟡 部分 | 計算側完了（`useCalculation.ts:94` SSE）、AI インポート側なし |
| 12 | 2D/3D ビューアーに開口部・通り芯描画 | 🟡 部分 | 通り芯完了（`FabricCanvas:247` / `ThreeCanvas:485`）、開口部描画は要追確認 |
| 13 | 計算根拠レポートの全 14 部材型対応 | 🟢 実質完了 | `calculation_report_service.py:16-31` で 14 型ループ済み。実装済みの 8 部材型分は項目 3 完了で同時クローズ |

完了: 4（項目 1, 2, 3, 10）+ 実質完了: 1（項目 13）= **5 / 13**
部分実装: 8（項目 4, 5, 6, 7, 8, 9, 11, 12）

---

## 残作業（次の起点候補）

### 候補 A: 中期対応の部分実装項目をクローズ

優先度の高い順:

1. **項目 12（2D/3D 開口部描画）**: 中期スコープ最後の UI 案件。FabricCanvas に開口部描画追加（既存の通り芯描画パターンを流用可能）。所要 90-120 分
2. **項目 11（AI インポート進捗 UI）**: BackgroundTask 取得 API の有無を要追確認。スコープ膨張リスクあり。所要 120-180 分
3. **項目 5（effective_area の区別）**: ハードコード解消 + 全部材型での区別実装。所要 60-90 分
4. **項目 4（DXF インポート Celery 化）**: AI パスは完了済み。DXF も非同期化するかどうかの方針確認から
5. **項目 6（複数アンカー左下優先・同点時）**: タイブレーカルール定義から
6. **項目 8（エラーハンドリング統一）**: 共通 error_code 体系の定義 + 全 router の置き換え。スコープ大
7. **項目 9（AI 確信度一括レビュー UI）**: 既存個別 UI のリファクタ + 一括版追加

### 候補 B: 残り 6 部材型の estimation 実装

`calculation_report_service.ALL_MEMBER_TYPES` には 14 部材型が定義されているが、`estimation_service.py` の実装は 9 型（COL/GIR/BEM/WAL/SLB/FND/FGB/PAR/STR）+ generic フォールバック 1 つ。残り:

- **RWL** 擁壁
- **PIT** ピット
- **DOM** 土間
- **EVE** 庇
- **HRW** 手摺壁

これらの計算ルールを公共建築数量積算基準（令和 5 年改定）から起こして実装する。実装が完了すると、項目 13 が完全クローズ。所要見積: 各 30-60 分 × 5 = 150-300 分

### 候補 C: 未コミット M 印 27 件 / 未追跡 ?? 印 26 件の整理

本セッション開始時から残っていた未コミット変更（`backend/requirements.txt` / `backend/scripts/seed_and_calculate.py` / `backend/src/api/*.py` 多数 / `docker-compose.dev.yml` 等）と未追跡ファイル群の判断。差分を確認してコミットすべきか・ロールバックすべきか・バックアップすべきかを判断する。

---

## 開発環境

- Project ID: `00000000-0000-4000-a000-000000000001`
- URL: http://localhost:3800/projects/00000000-0000-4000-a000-000000000001
- Login: `demo@example.com`（パスワードは個別管理）/ `admin@example.com` は廃止
- Docker: db (5434), backend (8800), frontend (3800), redis (6379), celery-worker
- 計算エンジン: `backend/src/services/estimation_service.py`
- seed: `backend/scripts/seed_and_calculate.py`
- 起動: `docker compose -f docker-compose.dev.yml up -d`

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

---

## ファイル配置の方針

| 場所 | 役割 |
|---|---|
| `backend/src/` | バックエンド本体（API / services / db / utils） |
| `backend/scripts/` | seed / 運用スクリプト（残すべきもの） |
| `backend/tests/` | テスト |
| `backend/alembic/` | DB マイグレーション |
| `frontend/src/` | フロントエンド本体 |
| `docs/` | ドキュメント |
| `docs/archive/legacy-docs/` | 過去フェーズ・PoC のドキュメント記録 |
| `docs/archive/legacy-fixtures/` | 過去のテスト用 fixture（test_*.json / .sql / .ps1）|
| `docs/archive/alembic_broken_chain/` | 旧 alembic broken chain の保管 |
| `data/` | （git 追跡外）ローカル DB ファイル等 |
| ルート | README.md / CLAUDE.md / AGENTS.md / DOCKER_GUIDE.md / HANDOFF.md / REPORT.md / requirements.txt / docker-compose*.yml のみ |

---

## 関連ドキュメント

- `REPORT.md` — 各セッションの作業記録（秘書室向け）
- `CLAUDE.md` — Claude Code 起動時のプロジェクト固有ルール
- `AGENTS.md` — エージェント設計指針
- `DOCKER_GUIDE.md` — Docker 環境の使い方
- `docs/archive/legacy-docs/SYSTEM_SPECIFICATION.md` — Phase 6 時点の仕様書（参考）
- `docs/archive/legacy-docs/USER_MANUAL.md` — Phase 6 時点のユーザーマニュアル（参考）
