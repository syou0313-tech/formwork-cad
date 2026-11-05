# フロント最終検証（2026-10-04）

## 結果

- 全体 Vitest: **169 passed / 5 skipped**（21 files passed / 1 skipped）。`frontend-tests.log`。
- Next.js 本番 build: **exit 0**。型検証と静的ページ生成を含む。`frontend-build.log`。
- プロジェクトの通常 lint（`next lint`）: **exit 0、既存 60 warnings**。`frontend-lint.log`。
- 補足の `eslint .`: 古い JS、旧 E2E などを含む範囲で **既存 7 errors / 120 warnings**。通常 lint と対象が違う。`frontend-extended-eslint.log`。この監査では修正対象に広げていない。
- 合成ブラウザ: **13 checks passed**。`import-monitor-result.json` に build ID と対象ソースの SHA-256、判定、スクリーンショット名を保存。
- 変更対象の `git diff --check`: exit 0。

## 修正した操作上の問題

1. 取込進捗の通信失敗が無期限の正常進行表示になる問題。最後に確認できた進捗を保ち、取得不能・自動復帰・同じ図面を再取込しない案内を表示する。
2. 2 秒の監視間隔より応答が遅いと GET が重なる問題と、旧タスクの遅延完了が新タスクの追跡を消す競合。単一進行リクエストと監視世代の照合で防ぐ。
3. 進捗の復旧案内に加えて毎回 `System Error` トーストが出る問題。監視に限って共通トーストを抑制する。401 の更新・認証切れ通知は従来どおり。
4. 同じ案件の取込を追跡中に入口を開き直すと再投入できる問題。標準ウィザードは既存進捗へ戻し、従来 1 頁パネルは新規取込ボタンを無効化する。通信断中も維持し、終端後は解除する。
5. 個々の計算結果の検証証拠を確認せず常時表示していた `SFCGAL Verified` を `数量と計算根拠` に変更した。
6. 単一監視リクエストが応答待ちのまま終わらない場合に再試行へ移れない問題。進捗状態 GET のみ 15000 ms の HTTP timeout を設定し、失敗後に最後の進捗を保持して次の監視間隔で再試行する。API 設定の回帰テストで AI 取込・積算開始の timeout 0、図面アップロードの 600000 ms は維持を確認した。

対象の異常系は変更前の失敗を確認してから修正した。特に通信失敗・遅延応答・監視切替、API トースト、二つの取込入口を回帰テストで確認している。

## ブラウザの条件と証跡

`import-monitor-smoke.cjs` は今回の本番 build をローカルポート 3914 で起動し、独立した Chromium の合成認証 cookie と合成 task ID で実行した。全 `/api/` 応答を置換し、外部 origin と想定外の書込要求を遮断した。実ユーザーのログイン、実 DB、外部 AI、顧客図面にはアクセスしていない。ローカル検証サーバは終了後に停止した。

- `import-monitor-offline.png`: 取得不能の表示。汎用エラートーストなし。
- `import-monitor-wizard-resumed.png`: 標準入口を開き直しても既存の進捗を表示し、ファイル投入欄を出さない。
- `import-monitor-duplicate-blocked.png`: 合成保管図面を選んでも従来入口の取込ボタンが無効で、クリックによる API 書込なし。
- `import-monitor-recovered.png`: 同じ task ID の応答が戻ると警告を解除。3.5 秒応答を遅延しても同時監視要求は最大 1。
- `import-monitor-timeout.png`: 実 XHR の応答を保留し、timeout 後にも最後の解析進捗と取得不能の案内を保持。その後に同じ task ID の再試行・復帰も確認。
- `import-monitor-completed.png`: 完了状態を表示し、追跡用の合成 bookmark を解除。

最後の実行は task GET 5 回、想定外書込 0 回、ページ例外 0 件。保留 XHR の `net::ERR_ABORTED` を 16452 ms 後に観測し、同時監視要求は最大 1 のまま再試行・復帰した。ブラウザイベントの観測時間は負荷の影響を含み、設定値は 15000 ms。画像 6 枚を目視確認した。legacy パネルのサムネイルは図面画像を持たない合成 fixture であり、実図面の表示検査ではない。

## この証跡から言えないこと

この検証は通信断時のフロントの挙動と再投入の抑止を確認する。実バックエンドでの取込成功、認証統合、Celery の完了、AI 抽出精度、実保存・帳票数量の正しさ、別ブラウザ間の同時投入防止を証明しない。初回送信とサーバ側の冪等性は別の検証範囲。

401 後の共通認証 refresh は別の axios リクエストで、既存実装に timeout がない。refresh 自体が永久 pending となる場合は今回の進捗 GET timeout では解消しない。この既存制限は変更範囲に含めていない。

既存の `frontend/e2e` は今回の Vitest include 対象ではない。旧 SSE テストにはエラートーストでも成功扱いにする条件や案件なしの早期終了があり、旧出力テストの丸め確認は小数桁数の確認に留まる。今回の全体テスト成功だけを実業務の一気通貫成功や数値精度の証明として扱わない。

操作する実ユーザーが図面取込から Excel 保存まで補助なしで完了したか、迷った箇所と所要時間は未実測。`docs/trial-observation.md` の観測手順に従う実試用が引き続き必要。

## 再実行

Node.js 22.22.2 を使用。プロジェクト frontend 内で `node node_modules/vitest/vitest.mjs --run`、`node node_modules/next/dist/bin/next lint`、`node node_modules/next/dist/bin/next build` を実行する。

今回のブラウザ検証では build 後に `node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3914` で一時サーバを起動し、リポジトリルートから `node docs/verification/2026-10-04-product-readiness/import-monitor-smoke.cjs` を実行した。`output: standalone` 構成のため起動時に standalone server を推奨する警告が出る。この一時起動は配備検証ではない。
