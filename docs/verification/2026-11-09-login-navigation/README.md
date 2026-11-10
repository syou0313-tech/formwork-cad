# ログイン成功後に画面が切り替わらない問題（2026-11-09）

- 作業先: `~/worktrees/formwork-cad/fix-editing`、branch `fix/editing-stability`、開始時 `3ef8316`。今回の修正は未コミット。
- 利用者から「画面は開くがログインでエラーになる」と連絡。その後「現在はログインできた」と回答あり。
- 利用者の承認を受け、11/9 9:17 JST に画面のみ公開反映済み。アカウント・パスワード・数量は変更していない。

## 確認した事実

反映前は公開 `/login` が 200、画面経由 `/api/health` が `healthy` / `connected`。稼働画面の image は `sha256:7465d54532bec8ed86acdc4fed0648d1aa92afb6d7cf0267d003038bdc280061`、build ID は `lAbtGieMoBnwTkf93NAxA` だった。

公開経路の 11/9 8:29〜8:30、8:55 の失敗は 401。登録アカウントは 1 件で有効、送信されたパスワードと保存ハッシュは不一致だった。読取専用トランザクションで照合し、認証情報・ハッシュ・トークンは証跡へ保存していない。

同じブラウザーの 8:55:56、8:55:58、8:56:02、8:56:09 は 200。応答の JSON と Cookie 属性は正常。ただしこの成功だけでは画面遷移まで成功したとは判断できない。

## 再現と修正

トップ画面の `/projects` リンク → 未認証なので `/login?redirect=%2Fprojects` → ログイン成功、の順で操作すると、Next.js の画面キャッシュにある未認証時の転送が再利用される。認証が成功してもログイン画面に留まり、案件一覧への新しい要求が出ない。

稼働画面に対して API を合成応答に差し替えて再現した。`before.json` は 1366×900 / 1920×900 の双方でトップ経由が失敗し、ログイン画面へ直接入った場合は成功（2 成功 / 2 失敗、終了 1）。画像の入力値は検証用の架空値のみ。

`frontend/src/app/login/page.tsx` の成功後の移動を `router.replace` から `window.location.replace` へ変更。Cookie を付けた新しい画面要求を送り、認証前の転送を再利用しない。既存の `safeRedirectPath` は保持し、外部サイトやログイン画面自身への戻り先を採用しない。

製品コードの変更はこの 1 ファイルのみ。認証判定を緩める変更やパスワードの変更はない。

## 検証

`frontend/`、Node 22 で実行。

| コマンド・経路 | 結果 |
|---|---|
| `npm test -- --run src/app/login/page.test.tsx src/__tests__/useAuthStore.test.ts src/lib/safeRedirect.test.ts src/__tests__/middleware.test.ts` | 終了 0、4 ファイル / 60 passed |
| `npx next typegen && npx tsc --noEmit` | 終了 0 |
| `npm run lint` | 終了 0、既存警告あり |
| 開発画面 `http://localhost:3839` のブラウザー検証 | 終了 0、4 / 4 成功、画面エラー 0、意図しない API 書込 0（`development.json`） |
| Docker 内 `npm run build` と候補 image のビルド | 終了 0（`build.log`） |
| 最終 image のブラウザー検証 | 終了 0、4 / 4 成功、画面エラー 0、意図しない API 書込 0（`browser-results/results.json`） |
| 公開反映後のローカル画面 | 終了 0、4 / 4 成功、画面エラー 0、意図しない API 書込 0（`deployed-local/results.json`） |
| 公開反映後の公開 URL | 終了 0、4 / 4 成功、画面エラー 0、意図しない API 書込 0（`deployed-public/results.json`） |

最終候補は `formwork-cad-frontend:login-fix-20261109`、image ID `sha256:88125808b8e45be177f50bd6ccdd9c22ca3774823b17d56bf317bfe9eb703822`、build ID `Rk8KY4QgJHBVuoqKbwNoh`（Node 22.23.4）。独立したコンテナ `formwork-login-check-20261109` を 127.0.0.1:3840 で起動し、実際のビルド済み画面を確認した。稼働のネットワーク・DB・volume は共有していない。検証後にこのコンテナと開発サーバーを停止し、候補 image と証跡は保持した。

ブラウザーでは、トップ経由 / 直接アクセス × 1366 / 1920 の 4 通りで、誤パスワードの案内 → 正しい応答で案件一覧へ遷移 → 一覧の読込を確認する。API はブラウザーの通信境界で合成応答に差し替え、実アカウントや実案件を使わない。Cookie には検証専用の架空値を使う。

再実行例（`frontend/` で実行）:

```bash
LOGIN_TEST_URL=http://127.0.0.1:3840 \
LOGIN_TEST_CHROMIUM=/home/syou/.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell \
node ../docs/verification/2026-11-09-login-navigation/browser.cjs
```

開発サーバーでは中継によってホストが `localhost` へ正規化されるため、開発時の入口も `localhost` に統一した。127.0.0.1 を入口にした最初の開発確認は Cookie のホストが一致せず失敗しており、修正版の成功として数えていない。公開環境と最終 image は別に確認する。

## 公開反映

利用者の「承認します」を受けて 11/9 9:17 JST に反映した。テスト済みソースの SHA と候補 image の ID が一致し、作業先間の追跡対象 frontend ファイルに差がないことを照合して、既存の 60 件のテスト・型検査・lint・build の結果を再利用。再ビルドせず、検証済み image `88125808...` を公開した。

稼働側 `~/Projects/formwork-cad` に修正した page とそのテスト、検証証跡をコピーし、次のコマンドで frontend だけを再作成した（終了 0）。

```bash
docker compose -p formwork-cad -f docker-compose.dev.yml up -d --no-deps --no-build --force-recreate frontend
```

事前の worker active / reserved / scheduled、DB 上の処理待ち・処理中、Redis 待機は各 0。反映後の image と build ID は候補に一致。backend / worker / DB / Redis / ngrok のコンテナ ID・image・起動日時は前後で一致し、DB 版も `20260831_staged_import_sessions` のまま。API キー更新済みの backend と worker は再起動していない。

ローカルと公開経路の `/login` / `/terms` / `/privacy` / `/api/health` は 8 要求とも 200、health は `healthy` / `connected`。実際の公開画面で、トップ経由 / 直接アクセス × 1366 / 1920 の 4 通りが成功。ローカルも同じ 4 通りが成功した。合計 8 / 8、画面エラー 0、意図しない API 書込 0。

詳細は `deployment-before.json`、`deployment-health.json`、`deployment-final.json`、`deployed-local/`、`deployed-public/`。反映前の `final-check.json` と `before.json` は履歴として保持する。

戻し先は `formwork-cad-frontend:before-login-fix-20261109-091721`（反映前の `7465d545...`）。必要時は稼働側で以下を実行する。

```bash
docker image tag formwork-cad-frontend:before-login-fix-20261109-091721 formwork-cad-frontend:latest
docker compose -p formwork-cad -f docker-compose.dev.yml up -d --no-deps --no-build --force-recreate frontend
```

## 残る確認

利用者の Windows ブラウザーでの修正後確認は未実施。公開経路の画面テストは認証・案件 API を合成応答で遮断した確認であり、実アカウントでの正常ログイン操作は今回行っていない。実際のパスワード不一致による 401 を今回の画面遷移修正が解消するわけではない。

変更範囲に合わせてログイン経路を検証した。backend の試験、CAD 編集画面・管理画面の操作試験は今回実行していない。
