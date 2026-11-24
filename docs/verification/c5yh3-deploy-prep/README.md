# 反省の台帳 47（読み違いを直した部材が積算を止める）の反映の 1 枚（2026-11-24・第 107 回・完成の条件 1・2・6）

許可: priorities.md の翔さんの決定（2026-11-24 00:3x「全部載せて問題ないです。本番環境に載せて下さい」・04:3x「区切りの直しが試験で緑になったら溜めずに反映する」）。全体試験 1 回が緑・予行が合格なら反映してよい。ループの実行の権限では公開環境の入れ物を止められない（第 104 回）ので、実行は問 C-012 で秘書室に渡す。

## 反映する物

- 枝 `feat/wall-bands` の、この README を含む commit。製品のコードは `8f2afc2` と同じ（以後は記録だけ。道具の `--check` が差 0 を確かめる）。
- 公開中は本体の `main` の `2d70e6b`（2026-11-24 08:33・問 C-011）。`2d70e6b` は枝の祖先なので早送りで統合できる。
- 差の要点（`git diff --stat cac307f..8f2afc2 -- backend/src frontend/src`・3 ファイル・+53 −7）:
  - **DB の移行 0・依存 0・compose の定義 0・画面のコード 0・計算の版 v22 のまま・積算式の変更 0**。API・処理担当のイメージは替えない（コードは作業ツリーの bind mount）。画面のイメージも替えない（`NEW_FRONT_ID`＝公開中の `sha256:c9f87246…`）。
  - 取込の時に付く印「AI が書いた値が自分の読みと合わない」（`field_readings.<幅|奥行|高さ>.declared_value_mismatch`）を、今の値がその項目の AI の読みのどれか、または見張りの「直す」で入れた値と合う時は、1 件ずつの原図の根拠の登録でなく、読取確認の「まとめて確認」（人の照合の印）で解けるようにした。合わない・読みの記録が無い時は今までどおり。
  - 見張りの「直す」（独立基礎の縦横・梁のせいの和・高さの無い柱の下の基礎柱）が、直した値を `input_review.watch_fixed_values` に残す（取り消しで消える）。
- 顧客の画面で変わる所: イエローハットのように、AI の読み違いを人が直した独立基礎が、読取確認の「まとめて確認」で通る（今は「原図の根拠を登録する項目がある」と外され、部材ごとに根拠を登録するまで階の積算が止まる）。既に根拠を登録した部材・確認済みの部材の扱いと数量は変わらない。

## 止まる時間

- 予行の起動: 道具の記録どおり（`rehearsal-result.json` の steps）。前回の反映の API の停止は 32.0 秒。画面は入れ替えない。

## 手順（道具 `docs/verification/c7-deploy-prep/c7_deploy.py` を段の値で使う）

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/c5yh3-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --check  --plan docs/verification/c5yh3-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/c5yh3-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 戻し方

- コード: 本体の作業ツリーを `2d70e6b` に戻し、API・処理担当を起動し直す（道具の `rollback_code`・予行で 1 回流した）。DB の移行が無いので DB はそのまま。画面は替えていないので戻す物なし。
- 戻した後、新しい版で「まとめて確認」した部材は確認済みのまま残る（確認の印は部材の行にある）。数量は変わらない。

## 証拠（全部ここ 1 か所・鍵 1 回の `run_all.sh 2d70e6b 8f2afc2 … c5yh3`）

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・`c5yh3full`） | **6,510 passed・2 skipped・1 xfailed・終了値 0**（2,836 秒・`docs/verification/test-history.tsv`） |
| 画面: 依存の入れ・型の生成・型検査・依存の監査・静的検査・全試験・ビルド | 7 段すべて終了値 0（画面のコードは `cac307f` から変わらない） |
| 予行（公開の退避 `formwork_dev_20261124_013447.sql.gz`・15 案件・3,398 部材） | **合格**: 移行の版不変・移行 0・起動と帳票で表の変化 0・帳票すべて 200・処理担当の応答・**反映しただけでは帳票の数量が変わらない（自動の判定も合格）**・戻すと帳票が同じ・処理担当の往復 合格（`rehearsal-result.json`） |
| 片付け | 容器・網の残り 0・公開の 6 つの容器が同じ・公開側の不変 |
| 直しの効き目（製品の判定の関数を、第 106 回の実画面の DB の写しの部材に当てた） | 印の付いた独立基礎 8 個のうち、新しい作りでは 8 個とも照合の印で解ける（F1 5 個は今の値が読みと合う。F2・F2A 3 個は見張りの答えの印を写しの根拠の文から再現した模擬） |
