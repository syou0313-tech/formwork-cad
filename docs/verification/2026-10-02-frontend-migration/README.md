# Next 15・React 19・Fabric 7への移行検証（2026-10-02）

ユーザーが前回の具体案を「進めて下さい」と承認したため、既存CAD操作を検証しながら実施。
前回の記録は `../2026-10-02-bottom-formwork/README.md`。この記録はメジャー移行に限定する。

## 変更と判断

- Next / eslint-config-nextを15.5.27、React / React DOMを19.3.0、Fabricを7.4.0へ更新（実際のlock解決版）。React型は19、Node型は稼働環境に合わせ22。
- 案件ページの`params`をPromiseとして`use(params)`で読む。案件読込と取込タスクの復帰には解決した案件IDを渡す。
- Fabricの原点既定を左上へ明示設定。矩形・ポリゴン・背景・開口の既存座標系を維持し、編集ハンドルの明示的な中心原点は保つ。
- 右クリック通知とコンテキストメニュー抑制は既存と同じ設定。中央ボタン通知を有効にし、既存の中央ボタンパンハンドラを動かす。移行前の実測では中央ボタン通知が無効でパンできなかった。Altパンも維持する。
- `outputFileTracingRoot`をfrontendへ限定し、親ディレクトリの別lockfileをworkspace rootとして推定しない。
- Next 15の固定PostCSS 8.4.31への通知が残ったため、Nextの子依存だけ`postcss: "$postcss"`でルート指定8.5.28へ差し替える。PostCSS 8内のパッチ更新で、CSS生成・型検査・ビルド・ブラウザを再検証する。全依存へのforce更新やメジャーoverrideは使わない。
- Next 16へ移る代替案も検討したが、承認済みのNext 15移行範囲を維持し、残存PostCSSだけ修正版に揃える。
- 既存lockへのoverride追加だけではnpmが古い子依存を残したため、一時ディレクトリでnpm 11によりlockを生成して`npm ci`。最終`npm ls postcss --all`で8.5.28へ統一されたことを確認。
- CIは`next typegen`後に`tsc`。新規checkoutで`.next/types/routes.d.ts`がない問題を避ける。本番依存の`npm audit --omit=dev --audit-level=moderate`も必須化。

公式資料：
[Next 15移行](https://nextjs.org/docs/app/guides/upgrading/version-15)、
[Fabric 7移行](https://www.fabricjs.com/docs/upgrading/upgrading-to-fabric-70/)、
[PostCSSの修正案内](https://github.com/postcss/postcss/security/advisories/GHSA-r28c-9q8g-f849)、
[PostCSSの追加修正案内](https://github.com/postcss/postcss/security/advisories/GHSA-fxqj-rqcc-2cmp)。

## 検証結果

| 検証 | 結果 |
|---|---|
| `npm ci` | 成功 |
| frontend全体 | 145 passed / 5 skipped、37.36秒 |
| Fabric座標回帰（追加3件） | 矩形/円の中心、ポリゴン全頂点移動、明示的中心原点が合格 |
| 新規checkout相当の型生成・型検査 | `.next`なしの一時コピーで`next typegen`→`tsc`終了0 |
| 対象4ファイルのlint | エラー・警告なし（next lintコマンド自体の非推奨案内あり） |
| 最終ローカル本番ビルド | 成功、ビルド内の型検査有効 |
| 最終Dockerビルド | 成功、Node 22 LTS・型検査有効 |
| 移行前ブラウザ | 合成案件10チェック合格 |
| 移行後ブラウザ | 別ポート候補イメージ・反映後ともCAD 11チェック合格、底受け6チェック合格 |
| 本番依存監査 | 6件→0件、critical/high/moderateすべて0 |
| 開発依存を含む監査 | 2件、moderateのみ（ExcelJS→uuid） |

通知数は脆弱性が通知されたpackage数。全システムの安全性や実際の攻撃可能性を断定する値ではない。
ExcelJS 4.4.0経由のuuid通知は開発用E2E出力確認の依存。互換性を未検証のuuidメジャーoverrideやExcelJSの旧版へのdowngradeは行わない。
既存の5件skip、Vitest configの将来変更案内、jsdom navigation未実装案内は残る。
既存の全体lint負債は維持し、変更対象のlintとビルド型検査を通す。
バックエンドコード・DBスキーマは今回変更しておらず、前回の1622件合格を今回の再実行とは扱わない。

## 合成ブラウザ検証

`canvas-smoke.cjs`は全`/api/`をmock/遮断する。移動1回のPUT、作図1回のPOSTも合成応答のみ。
実DB・保存数量・実ユーザー認証に接続しない。テスト内でReactのrefから現在のFabric canvasを取得し、製品に検証用APIを追加しない。
選択後はプロパティパネル幅の変更でcanvasが再生成されるため、現在のrefと画面表示に追従する。

検証項目：矩形/ポリゴン座標、矩形/円の開口座標と実描画画素、マウス選択、ポリゴン移動の全頂点と保存回数、ホイールズーム、中央ボタンパン、Altパン、右クリック時の更新なし、作図の寸法・中心・保存回数、ページ例外なし。
移行前だけ中央ボタン無効を既存事実として検証する。移行後は中央ボタンパンを要求する。

```sh
OUTPUT_JSON=/tmp/formwork-canvas-after.json \
SCREENSHOT=/tmp/formwork-canvas-after.png \
node docs/verification/2026-10-02-frontend-migration/canvas-smoke.cjs
node docs/verification/2026-10-02-bottom-formwork/browser-smoke.cjs
```

`BASE_URL`、`CHROME_PATH`で接続先とChromiumパスを変更可能。
`BASELINE_JSON`を移行前結果へ指定すると、初期の矩形・ポリゴン・開口の位置/寸法/中心/全頂点を0.0001pxの許容差で比較する。候補イメージ・反映後とも一致した。

Puppeteerは既存の`/home/syou/node_modules/puppeteer`を利用。既存イメージの比較には`BASELINE=1`を指定。

## 反映と復旧

frontendを`up -d --no-deps frontend`で開発環境へ反映。稼働Node v22.23.3、Next 15.5.27 / React 19.3.0 / PostCSS 8.5.28を確認。backend healthはhealthy/db connected。本番配備・pushは行わない。
移行直前のfrontendイメージを`formwork-cad-frontend:before-major-20261002`へ保持。
問題発生時は旧イメージへ戻し、frontendのみ再作成できる。

```sh
docker image tag formwork-cad-frontend:before-major-20261002 formwork-cad-frontend:latest
docker compose -f docker-compose.dev.yml up -d --no-deps frontend
```

実案件の保存数量には前回のstaleと底受け未確定が残る。今回の移行検証は数量再計算や底受け面積の確定を意味しない。

結果：`canvas-before.json` / `canvas-candidate.json` / `canvas-after.json` / `canvas-after.png` / `bottom-browser.json`。監査原票は`dependency-audit.json`、集計は`verification-summary.json`。

検証用の固定3900ポートは使用中だったため候補コンテナの起動に失敗し、そのポートへの初回ブラウザ検証も対象画面待機で失敗した。Dockerの自動ポート割当へ訂正後に候補検証が合格。候補コンテナは最終検証後に停止・削除した。
