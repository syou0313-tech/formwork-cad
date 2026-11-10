# 原図指定から結果確認までのブラウザ検証

## 合成サービスによる画面の状態確認

`check.cjs` は製品の `ReadingReview` / `ReadingDrawing` / `LocalTrialPreparation` / `LocalTrialWorkflow` を凍結して実ブラウザで描画する。認証・案件ストアとサービスを合成実装へ置換し、外部通信・HTTP書込みを遮断する。原図と保存画像はブラウザ内の合成SVG。部材・数量を書き換える操作は呼び出すと失敗する。

```sh
/home/syou/.nvm/versions/node/v22.23.4/bin/node docs/verification/2026-11-10-trial-workflow/browser/check.cjs
```

1366×900・1920×900で大中小・ドラッグ/数値指定・範囲数上限・原図の版検査・遅い応答・選択の往復・利用者/案件/原図/入力変更による失効を確認する。今回、保存画像と費用、送信停止、明示承認、実行、取消、独立2読の相違/不確かさ、不明時の再送停止を追加した。

`results.json` が最終記録。2幅74確認、終了0、ページエラー0、遮断対象の外部/HTTP書込み要求0。対象9ファイルの元ソースと凍結コピーの指紋を照合する。旧 `initial-results.json` は前段階の参考記録で、今回の最終結果に数えない。

## 実APIと処理キューを通す受入

`check-http.cjs` は実際の `LocalTrialPreparation` と `services/api.ts` を利用する。主担当が作成した使い捨てのAPI・Redis・Celery・DBと原図保存領域へ接続し、AI提供元への通信だけを合成応答へ置換する。外向き通信は禁止したDockerネットワークで実行し、顧客原本や稼働DBを使用しない。

```sh
/home/syou/.nvm/versions/node/v22.23.4/bin/node docs/verification/2026-11-10-trial-workflow/browser/check-http.cjs /tmp/<当該試験>/state-private.json http://<当該隔離API>:8000
```

一時状態ファイルから合成セッションを読む。Cookieを出力・ソース・証跡へ転記しない。ブラウザはlocalhostの一時サーバーだけへ接続し、同サーバーが `/api` を隔離APIへ中継する。許可するHTTP書込みは当該合成階の対象検査・画像保存・承認・実行・取消だけ。

2幅で原図の読込み、数値指定、版検査、320×240画素の保存画像、22.83968米ドルの上限、明示承認、処理キューから返る結果、二重実行防止、横はみ出しなしを確認する。最終記録は `http-results.json`。**2幅14確認、終了0、ページエラー0、遮断対象0、API失敗応答0、元ソース/凍結コピー一致**。2試験のDB記録は各3件の使用量記録済み試行、正式部材0件・数量採用false。最後6件の合成HTTP要求と試験に保存した要求本文の指紋が一致した。

今回の送信ログは主担当が先に実施した6件から12件になった。開始前6件は主担当の確認値で、本担当の最初のログ取得時点では1幅目の3件が終了し9件だった。差分だけに依存せず、ブラウザの2つの実行IDに対応するDB試行6件と要求本文の指紋も照合した。再現スクリプトには開始前後の件数・同じDB照合を追加した。

`http-prepared-1920.png` と `http-results-1366.png` を画像ツールで確認し、保存された合成文字の切出し・費用と承認・独立2読・人の未確認状態を目視した。合成サービス側の `independent-results-1920.png` でも異なる読取文字を別列で確認した。

## 最終NextビルドのCAD・管理画面

`check-next.cjs` は同じ合成セッションを使い、最終Nextビルドの `/projects/<id>`、底受けタブ、図面取込画面の表示と取消、読取確認リンク、`/admin` の統計とAI設定を2幅で操作する。ブラウザ要求はGETだけを許可し、部材登録・入力確認の保存・図面の送信・設定変更は行わない。部材0件の案件では入力確認が無効であることを確認する。

```sh
/home/syou/.nvm/versions/node/v22.23.4/bin/node docs/verification/2026-11-10-trial-workflow/browser/check-next.cjs /tmp/<当該試験>/state-private.json http://127.0.0.1:<Nextのport> /tmp/<最終ビルド>/frontend
```

実際のNextバージョンと元lockの指定、ビルド/元lockの指紋、対象ソースの指紋を照合する。`next-results.json` が実行記録。実行中の取込や部材値の編集・保存はこの読取専用確認の対象外。

最終Next 15.5.29で**2幅14確認、終了0、ページエラー0、意図しない書込み0、遮断対象0**。API応答38件はすべて200で、400以上は0件。製品側のGoogle Fontsのスタイルシート要求4件だけを試験側で空のCSSへ置換し、外向き通信を発生させていない。製品のソースは変更していない。対象10ソース・package-lock・実行中ビルドの一致を確認した。

初回の案件名セレクターの重複、2回目の管理画面初期タブの見込み違いは `next-first-results.json` / `next-second-results.json` に残した。試験側で見出しを特定し統計タブを明示選択した後に成功。CAD画像は起動表示の終了を待って再取得し、`next-cad-1366.png`、`next-bottom-1366.png`、`next-review-1920.png`、`next-admin-1366.png`、`next-admin-ai-1920.png` を画像ツールで確認した。

合成案件は部材0件なので、読取確認への遷移では準備欄と原図未関連付けの表示までを確認する。元画像からの指定・保存・承認・実行は上記の実API・実コンポーネントの受入で確認し、Next画面で部材や原図の関連付けを新規作成したとは扱わない。

## 範囲

既存Node22・Vite・React・Tailwind・Playwright・Chromiumを使い、依存のインストールは行わない。一時サーバーとブラウザは試験終了時に閉じる。これらは稼働CAD/管理画面の確認、実AI精度、実図面送信、請求額、公開環境への反映を代替しない。
