# 2026-12-07 main への統合（17532bbc）と、このパソコンへの反映・E2E

## 統合

- `dev/local-loop` を main へ早送り（e08181b2 → 17532bbc・PR #3 は自動で MERGED）。手元の CI の結果は `../completion-condition-5/README.md` の 2026-12-07 の節。
- このパソコンの CAD（`-p formwork-local`）へ反映: DB を退避（`~/formwork-local/backups/formwork_dev-20261207-2139-before-main.sql.gz`・案件 0 件）→ 画面のイメージを作り直し → API → 処理担当 → 画面の順に `up -d --no-deps --no-build`。`/api/health` healthy、処理担当 `inspect ping` pong、画面 200、alembic の版は前後とも `20261129_confirmations`（移行なし）。

## E2E（隔離環境 `-p fwe2e`・合成データだけ）

- 環境: `docker-compose.dev.yml` に `docker-compose.e2e.yml` を重ねる（`E2E_WORKTREE` は main を出した作業ツリー）。API 127.0.0.1:8821・画面 127.0.0.1:3821・AI のキーは空。`RATE_LIMIT_TRUSTED_PROXY_HOST` を空にして、試験が送る X-Forwarded-For を回数制限の鍵に使う（隔離だけの設定）。利用者は `scripts/manage_users.py create-superuser`。
- Playwright は `mcr.microsoft.com/playwright:v1.63.0-noble`（package-lock と同じ版）を `--network host` で。

| spec | 結果 | 備考 |
|---|---|---|
| cell-editing（1366・1920） | **68 passed** | 孤立した柱の積算は 11.20㎡・2.24m³、高さ変更後 12.80㎡ で手計算と一致 |
| data-grid・export・release・scenarios・sse | 5 passed・5 failed・2 did not run | 落ちた 5 件は英語の「Sign In」ボタンと 2026-05 の種データ「新栄1丁目 (AI Analysis)」を前提にした古い試験。統合と無関係（第 2 版の一覧へ） |

cell-editing の最初の流しは 68 件中 68 件が落ちた。原因は試験の側の 2 つ。製品は変えていない:
1. 画面を開くと出る、案内のチャットの「使えるか」の確かめ（会話が空の POST `/api/support/chat`・2026-12-04 から・何も保存せず AI も呼ばない）を、試験が「部材の保存以外の書込」と数えていた。会話が空の時だけ数えないようにした。続く 429 は、失敗のたびに実行役が作り直されて 1 分 10 回のログイン上限を超えた連鎖。
2. 変更後の面積の説明文と見出しの印が 2026-11-15（d16632bc）に「要再計算」へ揃えられたのに、試験が古い文（「変更前の保存値です…」「変更前の値」）のままだった。

## 別に見つけたこと

- `backend/scripts/seed_and_calculate.py` の期待値（梁 8.75㎡・床 28.00㎡）は 2026-07 から「更新待ち」と記録された古い値で、今の計算（梁 9.57/10.85・床 25.55）と合わない。今回の統合で積算の式は変わっていない（差分は壁の厚さの受け渡し 6 行だけ）。正は答えの棚。
