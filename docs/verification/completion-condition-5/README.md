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

## GitHub の CI と統合（2026-11-12）

- PR: #2「完成の条件 5: 公開中の版を main へ統合する」（head `92f2373`）。
- PR の CI: run 43110661367 **success**（Backend Tests・Frontend Quality Checks とも success）。
- main の早送り: `85f26ee` → `92f2373`（07:40 JST・`git push origin 92f2373:main`）。PR #2 は merged になった。
- 本体の作業ツリー（公開中のコードの元）を `codex/cad-preflight-bottom-audit` から main へ切り替えた。同じ commit なので backend のファイルは同じ。公開中の 6 つのコンテナの起動時刻とイメージは前後で同じ、API 200。
- main への push の CI: run 43113683026 **success**（Backend Tests・Frontend Quality Checks とも success・07:58 JST）。→ **条件 5 済**。

## 枝と作業ツリーの整理（2026-11-12 08:00 JST）

- 消す前の全部の枝の commit は `/home/syou/backups/formwork-cad/worktree-leftovers-20261112/refs-before-cleanup.txt` に残した。どれも main に含まれる（消す前に `git merge-base --is-ancestor` で確かめた）ので、main から戻せる。
- GitHub から消した枝（9 本）: `codex/cad-preflight-bottom-audit`・`feat/jww-tiled-import`・`feat/quantity-options`・`feat/real-reading`・`feat/real-reading-2`〜`-5`・`fix/editing-stability`。GitHub に残る枝は main だけ。
- 手元で消した枝（10 本）: 上の 9 本と `worktree-wf_fdd7bac3-c7a-1`（`git branch -d`・統合されていない枝は消えない形）。手元に残る枝は main と、作業中の `feat/base-slab-order`（確認 F・push していない）。
- 消した作業ツリー: 未コミットの差分の無い 6 つ（`quantity-options`・`real-reading`・`-2`〜`-5`）と、CI の下見に使った一時のもの。
- 未コミットの差分があった 2 つ（`fix-editing`・07-30 の `.claude/worktrees/wf_fdd7bac3-c7a-1`）は、差分を `/home/syou/backups/formwork-cad/worktree-leftovers-20261112/` に保存してから消した。
  - 保存したもの: 追跡ファイルのパッチ・追跡外のファイルのアーカイブ・元の commit。パッチは元の作業ツリーにそのまま当たることを `git apply --check -R` で確かめた。
  - `fix-editing` のフォルダには、root の持ち物の試験の一時ファイル（`backend/.pytest_cache` の 6 個）だけが残る。消すには sudo が要るので残した。
- 古い stash 1 件（8 月・main の上）は残した。

## 2026-12-07 檀さんのパソコンで、dev/local-loop を main へ統合する前の確かめ

- GitHub の CI は 2026-11-28 から「支払いの失敗または使用上限」で job が始まらない（run 46385140402 などの注記。試験の失敗ではない）。そのため手元で CI と同じ手順を通した物を証拠にする。
- 枝の形: `dev/local-loop` は origin/main（`e08181b2`）より 264 件先・後ろ 0 件。早送りで統合できる。
- バックエンド（`b99c1494`・`ci_backend_docker.sh`。ホストに python が無いので `run_ci_backend.py` の代わり）: 網を閉じた使い捨ての postgis/postgis:17-3.5 と redis:7-alpine → 空の DB へ `alembic upgrade head` → `formwork_test_ci` を作る → `pytest tests/ -v --tb=short -x`（CI と同じ環境変数）。**9,623 passed・2 skipped・16 xfailed・終了値 0**（52 分）。イメージは formwork-local-backend:latest（Python 3.11.18・pdftoppm あり）。CI が入れる fonts-noto-cjk はイメージに無い。
- 画面: 最初の `b99c1494` で `npm audit --omit=dev --audit-level=moderate` が high 1 件（ws 8.22.0・GHSA-37g9-w4hg-h9qr）で終了値 1。`5dd3a769` で ws を 8.23.1 に上げ（ロックファイルの 3 行だけ）、きれいな作業ツリーで CI と同じ 7 段（npm ci → next typegen → tsc → audit 0 件 → lint → test 1,586 passed・5 skipped → build）がすべて終了値 0。`5dd3a769` の backend はロックファイルだけの差なので `b99c1494` の結果で代える。
- main への統合は、翔さんの確認の後に行う（実図面での一巡と判断待ちの 28 行が未）。PR は下に記す。
