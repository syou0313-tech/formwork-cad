# CAD 表示修正の反映完了

**今回の表示2箇所を稼働中のフロントエンドへ反映しました。** 入口は http://localhost:3800 。既存タブは再読み込みしてください。

## 限定反映を可能にした根拠

1. 10/06の全ソース指紋と10/08の最終変更記録を合わせ、今回修正前の全142ファイルが一致。既存45項目の内訳も、実行時31・試験13・生成キャッシュ1と確定しました。
2. 固定Node digestと既存npm lockfileを使用し、別フォルダで修正前の基準を再ビルド。依存指定・lockfile更新なし。
3. 稼働版との比較で配信ファイル45件、サーバーJavaScript45件が一致。ビルドID、自動生成キー、稼働キャッシュを区別し、他のサーバー生成物も整合を確認しました。
4. 基準ソースの表示2箇所だけを変更して再ビルド。候補148成果物の比較で、指定文字列・関連chunk名・生成メタデータ以外の差は0。生成bundleの直接書換えはしていません。
5. 外部通信・公開ポートなしの候補HTTP試験を通し、既存Composeの `up -d --no-deps --no-build frontend` でフロントエンドだけを交換しました。

## 反映後の確認

- Windows/WSLともログインHTML・画面用公開JSはHTTP 200。新しい出力説明と提出先様式の照合案内を配信し、旧JACIC対応・提出保証文言は0箇所。
- 新chunkは `page-eea2f9045f23f6f0.js`。旧chunkとはファイル名が変わるため、旧immutableキャッシュへ上書きしていません。
- APIは `healthy / connected`。他の稼働コンテナID・image・起動時刻は不変。
- 既存未コミット154項目は保持。顧客DB、backend、worker、AWS、外部AI、他案件を変更していません。全体再テストはしていません。
- **実画面の描画・操作確認は未実施**。今回確認したのはHTTP配信内容と候補の起動であり、目視確認済みとは扱いません。

稼働image: `sha256:fa13b930f2e5c1fa5e0e1ef9af313d0702036aff26c242c08c7481120af3176b`
Build ID: `cEuw9kvw_v9E1tllMjITF`
修正コミット: `a38d254`（今回の表示修正と最初の検証記録）

## 復旧

旧イメージを `formwork-cad-frontend:before-copy-fix-20261015` として保持しています。必要な場合だけ、WSLのプロジェクト内で次を実行します。

```bash
docker tag formwork-cad-frontend:before-copy-fix-20261015 formwork-cad-frontend:latest
docker compose -f docker-compose.dev.yml up -d --no-deps --no-build frontend
```

今回、復旧操作は実行していません。通常の既存起動方法で使う `formwork-cad-frontend:latest` は修正版に更新済みです。

証跡: `cad-runtime-check/frontend-scope-evidence.json`、`baseline-equivalence.json`、`candidate-comparison.json`、`deployment-result.json`、`windows-postcheck.json`。前回の保留記録は、その時点の経緯として保存しています。
