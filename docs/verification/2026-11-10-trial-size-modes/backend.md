# 大・中・小の局所試験計画: backend純粋契約

## 実装
新規 `backend/src/services/trial_size_modes.py` のみ。既存 `local_trial_contract.py`、`disabled_ai_adapter.py`、DB、migration、API route、予算serviceを変更していない。

- 小: 既存4ROIのうち、呼出元が明示した1ROI。未指定・未知ROI・型違いを拒否し、勝手に先頭ROIを採用しない。
- 中: 暫定候補として基礎0と土間0の各1ROI。2図面の同じpixel bbox [4500,5700,6292,7492)を1つずつ用いる。代表性や十分な範囲を証明した選択ではない。
- 大: 準備済み4ROI。全頁や全図面の読取ではない。
- 1/2/4ROIは今回の局所試験量の暫定案であり、正式な図面サイズの自動判定や精度保証ではない。
- 全モードで各ROIの抽出・独立再読・分類を維持し、参考計画は3/6/12試行。独立再読に先行候補を渡さない。原画像・同DPI・bbox・画質条件を維持する。
- これは局所契約の3工程であり、製品の全工程・全図面精度を検証したものではない。

## 費用と実送信
実費、見込みAPI小計、保証API小計上限、請求総額上限は全てnull。未確定を0円や仮の保証額にしない。旧USD6候補や16,384入力仮定から単純按分しない。C=1,000,000入力という条件付き参考値も本契約・UIには表示しない。元契約内の未証明入力上限や適用料金等のblockerはそのまま保持する。

新契約はofflineの未承認候補に限定する。実送信回数の許可は0、実transport/承認API/本番予算/fixture adapter/UI契約取得/不変原本snapshotは未接続。実送信は常時ValueErrorで拒否し、既存gateを迂回できるdispatch手段を作っていない。既存12回fixtureの予算や実行数も変更していない。

## digestの範囲と限界
選択mode、対象ROI、選択根拠、工程、全settings、費用未確定状態、未承認状態に加え、元契約全体のdigestを結合する。小で未選択の原図・ROI参照も元契約経由で結合する。mode/対象/元参照/identity/期限を変更すると旧digestとの一致を拒否する。モデル・prompt・出力cap等は既存契約の固定値を継承し、呼出元による変更は再計算したSHA付きでも拒否する。将来の正式settings変更には新しい有効な契約が必要。

`require_matching_trial_size_plan` は純粋な一致検査だけで、承認ではない。同じ入力へ戻るABAでは同じdigestになる。承認履歴・世代・再承認・取消処理は今回実装しておらず、いかなる一致も実承認を与えない。既存fixture承認も継承しない。

元契約にproject_idはなく、backendで案件切替の認可保証はしない。UIはidentity/案件等の切替で画面の選択を破棄するが、本backend契約と未接続である。UIの大中小は容量の参考選択だけで全ROI未指定、backendの固定4ROI候補をUIで自動選択しない。

## 検証
`backend/tests/test_trial_size_modes.py` に22件。全サイズ、全小ROI、未指定/未知/型違い、3工程/画質維持、費用null、mode/ROI/元契約変更、settings/認可/費用/実行権限の自己整合SHA改変、base差替、immutable/detached、fixture分離、実送信拒否、ローカルファイルI/O無しを検査。

focused runner `run_backend_focused.py` は既存Python、DBなしのunittestを実行し、元契約40件と新大中小テスト（独立担当分も対象）を実行する。実行前後の対象source SHAを比較して結果JSONへ保存する。これは全backend回帰・実browser・UI/backend統合・本番費用制御の検証ではない。

## 未実施
実AI、Models/token-count API、顧客図面送信、課金、credential読取、依存インストール、実案件DB操作、公開サービス変更、稼働反映、commit/pushは行っていない。原図正解・モデル精度・保証済み費用・実送信境界の接続は未完了。
