# 永続予算・合成後半工程・高解像度clipの隔離検証

## 到達点

実AI通信・原図外部送信・課金・実DB/公開サービス変更なし。4方式の実比較はnot_run。今回の実装は、DB永続予算と固定mockの接続、明示geometryによる後半工程proposal、合成PDFの高解像度clip検証まで。正式なHTTP/AI/承認/課金制御や実図面の精度完成を意味しない。

## 変更

- 新規 persistent_ai_budget.py、新migration20261110_persistent_ai_budget、models.py末尾2table＋Numeric import。ImportSession/org/version/SHA/provider/model/rate/authorization ID/上限を固定。budget行lockで予約・claim・精算を直列化しcommit後に返す。claimed再取得では送信許可を返さず、未知結果・クラッシュで予約を解放しない。推定と実請求nullを区別、超過後停止。
- 新規 offline_comparison_adapters.py。4armの同条件と変更可能差分を固定し、ledgerとのmodel/rate/source/cap一致を検査。reserve→commit済みclaim→固定mock→合成usageへ接続。非winning/repeated claimは応答を返さない。実HTTPなし。
- 合成stage→明示catalog→supplied geometry→既存限定数量proposal→別観測verifyを接続。1.80m2/0.432m3の独立算術例一致。不足/接触/不一致/staleは最終preview保留。facesはsupplied_geometry_onlyで実抽出やCSGではない。正式harness後段進行/DB数量保存/採用はFalse。
- 検証dir内clip prototype。Popplerで同DPIのlossless PNG clip、SHA/affine/crop hash/coverageを記録。memory/timeout/枚数/総pixel上限と右下1px端を検証。製品rendererへ未接続。
- WSL/backendにexact PDF parserが無かったが、Windowsの既存pypdf6.6.0等を発見。追加installなしで合成PDFをSHA結合metadataとしてLinux rendererへ接続。小数CropBox/全回転で寸法・RGB一致、UserUnit≠1は拒否。expected coverageとactual full coverageを分離、未検証ならfull_page_coverage=False。actual全体描画検証は小型1Mpixelまで。巨大実原図は未使用。

## 最終検証

- 隔離PostGIS内部網・AI keys空、前段＋今回 **1401 passed**, 2既知依存警告、source前後一致。final-test-result.json/output。
- 新migrationのheads/upgrade/current/downgrade/reupgrade/finalcurrent **6工程すべてexit0**。使捨てDBだけに適用、実DBは未変更。
- budgetの独立4process予約競合、同時claim、未知保持、再送・精算・scope変更、adapterの4arm条件/非同期入力変更を検証。独立budget11を含む先行26成功は同時source編集のため最終扱いせず、上記1401で再確認。
- renderer最終自己19＋独立を含む **22 passed**、source前後一致。fractional CropBox×各DPI/回転、1px欠落、低Decimal精度、UserUnit/SHA不一致を検査。independent-renderer-final-result.json/output。
- 独立レビューでmodel/budget未結合、比較schema不足、crosscheck抽出差分、await前snapshot、renderer Decimal精度を修正。最終review source SHA一致、未修正blockerなし（限定offline scope）。
- 既存backend変更はmodels.pyへの追加のみ、新規service2/migration1/tests5。AST/diff成功。既存dirtyを保持。frontend依存/ソース/稼働には変更なし。

## 実利用前に残ること

1. 実HTTP/provider SDKは未接続。authorization IDは固定識別子のみで、本当の許可/撤回・actor権限・orgキー解決を証明しない。claimはDB内の一度限りでありHTTP exactly-onceではない。
2. 原本byte/hash再検証・linked source・harness generation/pause・人修正の失効連携は未接続。session DB version/SHAだけを見る。実原図版/独立正解/施工条件を推測しない。
3. 総費用はsession+authorizationのbudget単位。org全体の上限、画像token/出力/cache/tool/retryを含む上限証明、invoice照合、保留解除の手順は未接続。実課金防止完成ではない。
4. 4armは契約＋固定mockであって実legacy抽出adapterではない。複数doc実原図、face推論/接触CSG、正式後段/DB/Celery/API/採用・帳票は未接続。
5. clipは合成限定。巨大原図actual extent、任意PDF numeric precision/inherited boxes/非1UserUnit、Windows process memory sandbox、純planner core所有とclip coverage統合、model内部縮小は未検証。25tile>12の巨大頁を黙って縮小/切捨て/無制限batchしない。
6. deployment migrationは未適用。コード・migration採用と実稼働反映、実原図送信・費用上限は別途判断が必要。commit/pushなし。

## 証跡

persistent-budget.md / adapter-later-stages.md / clipped-renderer-validation.md / independent-review.md / final-backend-source-check.json。顧客原図は今回開かず、合成PDFだけをrepo外tmpで作成。既存Windowsライブラリを利用し新規インストールなし。
