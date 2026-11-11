# 完成の条件 5（枝が 1 本）の証拠

完成の線（`docs/COMPLETION_LINE.md`）の条件 5: main に統合され、自動検査（CI）が通ること。この README が条件 5 の証拠の置き場所（線を守る決まりの 4）。計画は `docs/plans/2026-11-11-real-reading-plan.md` の追記 5 の確認 G（2026-11-12 翔さん承認）。

## 統合の前の状態（2026-11-12 06:00 JST に確かめた）

- origin/main は `85f26ee`（2026-10-02・PR #1 の統合。CI の成功はこれが最後）。
- 公開中の枝 `codex/cad-preflight-bottom-audit` は origin/main より 155 件先・後ろ 0 件（main は公開中の枝に含まれる）なので、早送りで統合できる。
- ほかの枝（ローカル 10 本・GitHub 9 本）は、どれも公開中の枝に含まれる。この後に作った作業の枝 `feat/base-slab-order`（確認 F・反映していない・push していない）だけは含まれない。
- CI（`.github/workflows/ci.yml`）は main・develop への push と PR で動く。リポジトリは非公開で、main の保護は無い（無料の枠）。

## 手元で CI と同じ手順を通した（2026-11-12・公開中の版 `61a8e90`）

| 段 | 手順（CI と同じ） | 結果 |
|---|---|---|
| バックエンド | 空の DB（PostGIS 17-3.5）に `alembic upgrade head` → 試験用の DB `formwork_test_ci` を作る → `pytest tests/ -v --tb=short -x`（Python 3.11・固定の依存・Redis 7・CI と同じ環境変数） | 移行 39 段が通過。**5,360 件通過・18 件スキップ・失敗 0**（27 分 49 秒）。記録 `test-runs/ci-live61a8e90-result.json`、道具 `run_ci_backend.py` |
| 画面 | きれいな作業ツリーで `npm ci` → `npx next typegen` → `npx tsc --noEmit` → `npm audit --omit=dev --audit-level=moderate` → `npm run lint` → `npm test -- --run` → `npm run build`（Node 22） | 型の生成・型検査 0・**依存の監査 0 件**・lint エラー 0（警告 59 は前から）・**試験 1,297 件通過・5 件スキップ**（85 ファイル）・build 成功 |

- 1 回目のバックエンドの下見は、別の再計算と同時に流してメモリが足りず、試験の途中で止まった（終了 137）。ほかの重い処理を止めて流し直した結果が上の表。

## GitHub の CI と統合（この後に追記する）

- PR: （作ったら番号を書く）
- PR の CI:
- main の早送り: `85f26ee` → 
- main への push の CI:
- 消した枝と、その commit（どれも main に含まれる）:
