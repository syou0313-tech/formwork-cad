# 開口編集の画面検証

## 製品変更

開口一覧から寸法・形状・位置を編集できる。0・空欄・非有限の寸法や位置、1〜200の整数でない個数を既定値へ黙って補正しない。編集中の二重送信を防止し、削除・編集後は残る開口の配置警告も読み直す。壁の一括追加は同位置へ登録されるため、個別に実位置へ直す説明を表示する。

開口の控除判定はサーバーの保存状態を表示し、案件の実効下限も併記する。一覧の取得失敗を「0件」と表示せず、再読み込みで復帰できる。計算画面・詳細・管理画面の固定0.5㎡という説明も、案件設定と既定値を区別した表記へ合わせた。

## 自動試験・ビルド

- `OpeningEditor.test.tsx`: 新規16件成功。入力不正、編集payload、閾値0.2㎡と0.49㎡控除、取得失敗、削除後の警告更新、編集cancel、二重送信、対象外部材を含む。
- 最終frontend全体: **187 passed /5 skipped、27.38秒**。`frontend-tests.log`。5件は既存の外部API統合試験のskip。
- 通常の `next lint`: 終了0、既存60警告。`frontend-lint.log`。最初に通常設定より広い `eslint .` を実行した記録は `frontend-eslint-all-paths.log` に残した（既存root scripts等を含む7 errors /120 warnings）。通常lintの対象を変更して回避したわけではない。
- 開口変更後のローカル本番build: 終了0。`frontend-build.log`。
- 追加の説明文修正後のDocker本番build: 終了0。`frontend-docker-build-final.log`。内部の型検査・lint・静的生成を含む。
- 最終candidate image: `sha256:d1188938f96d4c74dfeb405a82a7753fe9677449601299fe7fed296fdd81440c`、Build ID `3M5kaaF_uA8MhyIr_MiSK`。
- 前回の検証済み image `verified-refinement-20261006` は保持。復元試験で別container起動と旧Build IDを確認済み。

## ブラウザ試験

`opening-browser.cjs` は1366×900、1920×900の2幅で各8判定、合計16判定を実行する。編集ボタンを実際に操作し、更新の送信先・値、更新後の位置と警告、0入力で送信されないこと、右パネル内の入力幅、読込失敗と再試行を確認する。

API応答はすべて合成。外部通信は遮断し、許可した合成の開口PUT以外の書込要求を失敗にする。実アカウントの認証値・実図面・DBは使用せず、初見実務者の人数や実取込の受入数には含めない。バックエンドの実API保存・再計算・承認は `opening-input-contract.md` の独立した試験で確認する。

| 実行 | 結果 | 証跡 |
|---|---|---|
| ローカル候補build | 16判定成功、page error 0、不明書込0 | `candidate/opening-browser-result.json`、2枚のPNG |
| Docker候補（説明文追加前、Build ID `ct8qz3UDD9nJzIJlw8Dma`） | 同じ16判定成功 | `docker-candidate/opening-browser-result.json` |
| 最終ローカル反映後（Build ID `3M5kaaF_uA8MhyIr_MiSK`） | 16判定成功、page error0、不明書込0。1366幅の画像を目視確認 | `deployed/opening-browser-result.json`、`frontend-deployed-browser.log`、2枚のPNG |

最初のbrowser実行では既存の「全て選択」がcheckboxではなくbuttonだったためlocatorを訂正した。Docker候補の最初の起動はInternal networkでportが公開されず接続に失敗し、別bridgeのloopback公開に変更した。これらを製品の機能成功として数えない。候補container・候補Next serverは終了し、imageは保持している。

2026-10-06 08:42 JSTに開発frontendへ反映し、実稼働のimage/Build IDが候補と一致することを確認した。`runtime-deploy.json`に記録。新imageは`verified-completion-20261006`、今回直前版は`verified-refinement-20261006`として保持している。
