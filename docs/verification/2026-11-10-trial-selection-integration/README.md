# 原図上の対象指定と読み取り専用プレビュー

## 今回進めたこと

2026-11-10、利用者が「原図上で場所を指定する」を選択。既存の大・中・小プレビューを、実際の読取確認画面で指定した範囲と、認証済み利用者の読み取り専用検査へ接続した。

- 小・中・大は最大1・2・4箇所の暫定設定。空の領域は自動補充しない。各箇所3工程の計画として、実際の選択数から回数を表示する。
- 表示中の1頁をドラッグ、または左・上・右・下の割合をキーボード入力して矩形を指定する。原図左上が0、右下が1の座標。空、逆転、範囲外、重複、上限超過を拒否する。
- 「対象と原図の版を検査」で共通APIクライアントから `POST /api/floors/{floor_id}/local-trial-preview` を呼ぶ。サイズの選択だけでは要求しない。同じ画面の検査を並行実行しない。
- サーバーは利用者・組織・階への認可、図面の案件所属、保存済み原本の指紋・頁・検証版、実ファイルの内容を照合する。既存の原本検査器を使い、図面情報の自動更新はしない。
- サイズ・矩形・案件・階・入力・利用者・組織・図面・画像状態が変わると結果を解除する。同じ選択に戻っても以前の処理の応答は採用しない。相関番号はブラウザ内の要求照合用で、承認履歴ではない。
- 結果には料金未確定、実承認なし、実送信許可0、切出画像未保存、描画条件未検証を保持する。内部保存先は返却しない。

## 変更箇所

- `frontend/src/features/reading-review/TrialRegionSelector.tsx`（新規）、`LocalTrialPreparation.tsx`、`ReadingReview.tsx`。
- `frontend/src/services/api.ts` の要求・応答型と共通クライアント。
- `frontend/src/features/reading-review/LocalTrialSelection.independent.test.tsx`（新規）。
- `backend/src/services/local_trial_preview.py`（新規）、`backend/src/api/reading_review.py` の新しい検査ルート。
- `backend/tests/test_local_trial_preview.py`（新規）、`backend/tests/test_projects.py` の書込み経路検査に、書込みゼロを試験する読取処理として例外を1件追加。
- 本文、検証スクリプトと証跡、HANDOFF.md、REPORT.md。既存の未コミット差分を含むファイルは部分編集し、復元・破棄していない。

## 検証方法

稼働中の開発スタックは顧客の試用環境のため、案件AGENTS.mdの対象pytestを独自ネットワーク・DB・読取専用のソースコピーへ移して実施する。元のスタックでcreate_all/drop_allを行わない。既存のイメージ・Node・依存のみ使用し、インストールしない。

```bash
python3 -B docs/verification/2026-11-10-trial-selection-integration/backend/run.py final
python3 -B docs/verification/2026-11-10-trial-selection-integration/run_ui.py
/home/syou/.nvm/versions/node/v22.23.4/bin/node docs/verification/2026-11-10-trial-selection-integration/browser/check.cjs
python3 -B docs/verification/2026-11-10-trial-selection-integration/verify_evidence.py
git diff --check
```

ブラウザは実コンポーネントと合成service/storeを用いる。ドラッグ座標・キーボード・範囲上限・選び直し・遅い応答・不正応答・画像失敗を1366×900と1920×900で確認。APIの認証とSQLは別の隔離HTTP試験で検査する。ブラウザから実バックエンドまで一貫して接続した受入試験とは区別する。

結果は `ui-verification.json`、`backend/final-result.json`、`browser/results.json` と各ログに保存し、`verify_evidence.py` で現在コードとの指紋一致を主担当が再照合する。

## 最終結果

- サーバー対象回帰: **254成功、終了0**。隔離HTTPで認可、原本変更、数値入力、SQL SELECTのみ・原本不変を検査。最終のsecond実行をfinalとして保存した同一証跡で、重複加算しない。
- 画面: **対象104成功、全体922成功・5スキップ**。型生成・全体型検査・静的検査・ビルドはすべて終了0。既存の静的検査警告は残る。
- ブラウザ: **2幅58確認成功、終了0**。ページエラー0、外部要求0、書込み要求0。主担当が1366幅の矩形指定・検査結果画像も目視した。
- 主担当による `verify_evidence.py`: **8項目一致、終了0**。画面全ソース・サーバー全Pythonソース/試験・ブラウザ対象8ファイルが証跡と一致。`git diff --check` も終了0。
- 初回ブラウザは検証中の実装変更で指紋不一致、サーバー初回は新規試験の案件保存順による16準備エラー。どちらも初回記録を残し、最終ソースで再実行済み。独立画面試験の初回初期化ミスも修正後に全体試験へ含めた。

## 残る制約・次の作業

表示画像上の矩形は対象候補であり、原図の高解像度切り出し・不変画像の保存・モデル入力条件は未実装。選択数を増やしても全頁読取や精度の保証にはならない。1・2・4箇所の正式な閾値は未決定。

このプレビューは送信契約・実承認・予算予約を生成しない。既存の固定4領域契約、合成データ専用の送信無効アダプター、永続予算は変更していない。実承認の取消・永続履歴・複数処理間の失効は今後の接続が必要。原本の確認後に外部で内容が変わることは防止しない。

次は選択範囲を元の頁の描画条件へ変換し、縮小せずに切り出す画像を固定保存する設計と隔離検証。その後、確定したモデル・入力上限・料金・対象・回数を実承認と予算へ結合する。古い仮定価格を保証上限として使わない。

実AI・画像外部送信・課金・顧客の原図/数量/DB変更・稼働反映・既存サービス再起動・commit/pushは行っていない。公開CADと管理画面、実行キュー、実際の送信経路は今回の検証対象外。
