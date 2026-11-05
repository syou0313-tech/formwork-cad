# 2026-10-06 フロント検証

## 修正と確認結果

下部のタブ・検索・選択操作・出力操作を、文字を縮めず操作群ごとに折り返す形へ変更した。中央 `main` の `min-w-0` により、1366 / 1440 幅で右側プロパティパネルが画面外へ押し出される問題も解消した。2D / 3D / 左右パネルの構成は維持している。

その過程で、表の列幅定義が描画に適用されておらず、見出しと値が異なる幅へ縮む問題を再現した。`SpreadsheetTable` では既存 TanStack 列幅を見出し・セルへ共通適用し、本体の横スクロールに見出しの X を同期するようにした。縦方向は既存の virtualizer を維持する。型枠面積列は単位と並べ替え印のため 100 → 140 px とした。

| 検証 | 結果 | 証跡 |
|---|---|---|
| 全 Vitest | 171 passed / 5 skipped、exit 0 | `frontend-tests.log` |
| 通常 `next lint` | exit 0、既存 60 warnings | `frontend-lint.log` |
| 最終 production build | 型検査・静的生成を含め exit 0 | `frontend-build.log` |
| 候補 production の合成ブラウザ | 21 状態 + scroll 3 状態成功 | `candidate/toolbar-result.json` |
| 反映後 localhost:3800 の合成ブラウザ | 同じ 21 状態 + scroll 3 状態成功 | `deployed/toolbar-result.json` |
| 代表画像の目視 | 操作名の横書き、右側パネル、列対応、3D を確認 | `candidate/*.png`（24 枚） |

候補 build ID: `CViGHHHIqORoEmUC1X78x`。JSON の `source_sha256` は検証時のフロント変更ファイルと親担当 `api.ts` の内容を記録している。auth refresh の timeout / 再試行回帰も上記 171 件に含むが、実セッションの期限切れ試験ではない。

反映後は親担当が稼働コンテナから確認した build ID `o74fX0MXYGp9DpFStnS2G` を指定して同じ fixture を実行した。`deployed/` に別の JSON と 24 枚の画像を保存し、候補との source SHA-256 一致、page error 0、予期しない mutation 0、15 列の位置一致を確認した。1366 選択 + AI と右端 scroll の反映後画像も目視で確認した。ここでも API 応答は全て合成であり、反映後の実 DB / 認証疎通を証明する試験ではない。

## 画面の条件

`toolbar-smoke.cjs` は Chromium headless で localhost の候補ビルドを開き、全 `/api/` を合成応答へ差し替える。GET / OPTIONS 以外は遮断し、他 origin も遮断する。新規ブラウザの認証 Cookie は fixture 固定文字列で、実ログイン・実 DB・外部 AI・実図面を利用しない。

1366 × 768、1440 × 900、1920 × 1080 のそれぞれで以下の 7 状態を取得した。

1. 2D 通常
2. 部材選択
3. 部材選択 + AI 検査官
4. 表を広げる + 選択 + AI 検査官
5. 表を広げる + AI 検査官
6. 表を広げる
7. 3D 通常

各状態で操作の矩形、ラベルの折り返し、画面・パネルの切れ、操作同士の重なり、中心点 hit-test、表の表示高を assert した。底受けタブ、選択解除、AI 切替、表拡大と図面復帰、2D / 3D 復帰も実ブラウザでクリックした。出力リンクは到達性の hit-test であり、帳票内容やダウンロード完了の検証ではない。

| 幅 | 選択 + AI 時の表 clientHeight | 表拡大 + 選択 + AI 時 |
|---|---:|---:|
| 1366 | 44 px | 512 px |
| 1440 | 90 px | 644 px |
| 1920 | 217 px | 888 px |

1366 幅の通常分割では表の表示は約 1 行で、連続照合には「表を広げる」を用いる。操作名が読めること・操作へ到達できることを確認しており、初見ユーザーの発見しやすさや長時間作業の快適さまで実証したものではない。

## 列ずれの回帰

`table-scroll-before.json` は列修正前の失敗を保全している。40 行 fixture で「幅 (m)」見出しの X は 494、値の X は 538.45（別行では 545.09）で、表本体は幅 790 へ縮み横スクロールも発生しなかった。

最終候補では表幅 1270 / 表示幅 790、横位置 0 → 480 → 0 を実ブラウザで変更し、各段階で 15 列すべての見出し・値の X と幅が 1 px 未満で一致した。縦位置 0 → 1336 → 0 では末尾 index 39 が描画され、先頭 index 0 が仮想化範囲外となり、復帰後は先頭が再描画された。証跡は JSON の `scroll_cases` と `candidate/table-scroll-*.png`。

`toolbar-before-main-width.json` は右側パネル切れの修正前結果。フォルダ直下の `toolbar-result.json` と `toolbar-*.png` / `table-scroll-*.png` は開発中の補助記録で、最終候補の判定には `candidate/` を参照する。10/4 の証跡は変更していない。

## 再現

Node 22 で `frontend` の `vitest --run`、`next lint`、`next build` を実行した。候補は `next start --hostname 127.0.0.1 --port 3916` で起動し、リポジトリルートから次を実行する。

```bash
/home/syou/.nvm/versions/node/v22.22.2/bin/node \
  docs/verification/2026-10-06-product-refinement/toolbar-smoke.cjs
```

反映後の同一 fixture は `BASE_URL=http://localhost:3800 RUN_LABEL=deployed` で別ディレクトリへ保存できる。`SERVED_BUILD_ID` を渡すと対象 runtime の build ID を記録する。未指定時は deployed の build ID を推測しない。

実ユーザーの一連の作業、実際の認証切れ、外部 AI 精度、取込・出力の実データ整合は、この UI 合成試験の対象外。5 件の spatial API 統合テストは既存 skip のままである。
