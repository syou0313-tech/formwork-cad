# 寸法・計算・確定条件の精度修正（2026-10-06）

ユーザーの「精密に修正し、基準外は認識して選択する製品へ」に対する継続作業。既存の製品受入計画を引き継ぎ、基準案件未定という回答を維持する。実案件の照合や実務者の操作を実施したとは扱わない。

## 検証結果

凍結した最終ソースでbackend全体 **1,945 passed /1 skipped /1 warning、1,178.33秒、終了0**。254ファイルの開始・終了SHA256が一致。skipは空の専用primary DBに実案件baselineがないため、warningは既存Gemini SDKの廃止通知。全体結果は局所試験の合算ではない。

frontend最終 **197 passed /5 skipped**、通常lint・型検査を含むDocker buildが成功。skipは既存の外部API結合試験。最終ソースの開始・終了SHAが一致。1366/1920幅の候補ブラウザ24判定も合格した。これは合成APIでの操作であり、実ログイン・実務者受入ではない。

新しい面集約で検出した検証DBのnative crashは、多重collectionの蓄積を平坦化して同一入力で解消。凹面法線とTRIANGLEの点経路も是正した。途中の失敗記録を保持し、最終の全体試験とは分離している。

2026-10-06 15:30 JSTにローカル開発環境へ反映。事前のworker active/reserved/scheduled各0を確認し、backend/Celery両方を再起動。`geometry-v7-stable-faces-reviewed-input`、API healthy/DB connected、worker応答、配信後ブラウザ24判定が成功した。frontend Build ID `sqViT1p-ktJv91Tzdy8Zc`、image `sha256:73fbc33a78ef792f4d248341369d02f7efb5fa5492bbbdf8c84e77806089afc3` を `verified-precision-20261006` タグで保持。過去の復旧タグも保持する。

最終全体開始後の検証DB native異常終了は0件。15:31 JSTに今回専用のDB・候補UI・networkだけ除去した。実案件の再計算・承認解除・原図の外部送信・DB migration・commit/push・本番配備はしていない。

片付け後の追確認でローカル関連サービスの再起動を検出した。15:34 JSTの復帰後も同じfrontend imageとbackend/Celeryのgeometry-v7、API healthy/DB connected、worker応答1を確認（`runtime-after-host-restart.json`。ファイル名はhostだが、確認した事実はサービスの再起動でありホストOS再起動とは断定しない）。この確認のactive応答はnullであり0とは扱わない。DockerのNRestarts=0、ActiveEnterTimestamp=15:34:12 JST、WSLカーネル起動14:17:26 JSTを限定確認したが、再起動原因は未特定。常時稼働の運用受入は未完了であり、本番安定稼働を証明した結果ではない。共有設定の変更・常駐回避策の導入はしていない。

## 今回の修正

- PDF抽出結果の同定で高さ・向き・通り芯・寸法・本数を無視していた誤削除を修正。位置不明を原点とみなして統合しない。
- 位置不明はNULLと原読取を保持し、要確認・確信度0.5以下にする。明示anchorと既知の原点は区別する。符号表が一致しても位置未確認を解除しない。
- 伏図の原読取、適用断面表、計算用寸法を分けて保存。表が一致しただけで低い読取確信度を0.9へ引き上げない。異種部材の表を引き当てない。
- 不正数値は保存前に拒否。伏図のm、表のmm→mという単位契約を維持。文字や非有限値を0などへ推測置換しない。
- 本数だけの複数梁は配置未展開と明示。座標解決を取込対象へ限定し、通常再計算で既存の保存位置を再解決しない。
- 計算対応範囲を共通判定し、未確認入力・個別計算失敗・旧計算方式の値は確定不可。範囲外の採用には、対象・入力状態・数量・根拠に結び付いた確認を記録する。
- 版未記録の保存B値は形状がなくても確認対象。画面からの承認は問題一覧が空でも状態指紋を照合し、確認後に値が変わったら再確認を要求する。
- 小開口・勾配閾値の非有限値を拒否。勾配閾値変更時も要再計算にする。
- 図面照合画面に伏図の原読取と断面表の寸法・階・頁・確信度を表示。細かな数値を表示丸めで隠さず、手動確定値を含む採用系統を帳票とそろえる。

微小開口の面分割依存は、元が軸平行の箱形で開口を持つ壁について、同じ平面の領域を穴付きで結合して測ることで是正。計算結果を一時proofや接続の有無で変えない。法線方向による面選択の契約は残り、NETを全開口見込・実施工面積とは表示しない。

## 精度と適用範囲

「PDFの数字が正しい」ことに加え、その数字がどの部材・階・本数・高さ・開口・寸法基準に対応するかが数量を決める。これを未確認のまま精度保証へ置き換えない。自動認識段階と、人が照合した確定入力の計算精度は別々に評価する。

保存契約は部材別面積0.01㎡、体積0.001m³の四捨五入。内部の浮動小数誤差が数学的にゼロであるとは主張しない。幾何形状の寸法1mm・位置0.5mmの精度外、128辺で近似する壁の円形開口、未受入形状、汎用式、未反映の開口は個別の確認対象として表示する。選択・根拠記入は数量を補正する機能ではない。

標準保存値を承認し、NET/差分の比較表示を承認値にすり替えない。承認には未解決エラーを飛ばす選択肢を設けず、基準外を採用するときだけ根拠を要求する。根拠・対象・確認者・時刻は提出版と監査記録へ保存する。

国交省の[公共建築数量積算基準の公式掲載ページ](https://www.mlit.go.jp/gobuild/kijun_touitukijyun_s_a_suuryou_sekisan_kijyun.htm)は2026-10-06の確認で令和5年3月29日改定を掲載している。単価基準の改定年と数量基準の改定年を混同しない。今回の数値処理修正だけで全条文準拠を証明したとはしない。

## 証跡

- [入力と出典の契約](import-lineage.md)
- [確定条件と基準外採用](scope-contract.md)
- [微小開口・平面領域の計測](micro-planar-quantity.md)
- `import-position-final.log`: 最終入力・座標41件。`import-position-gate.log`: 既存ゲート12件。
- `scope-final-recheck.log`: 承認・取消・帳票・組織分離等199件。
- `micro-planar-native-fix.log` / `micro-planar-related-final.log`: 最終幾何24件＋関連49件。
- `settings-final.log`: 不正設定・手入力数値の30件。
- `settings-slope.log`: 設定と既存勾配試験の41件（手入力追加前）。
- `fixed-oracle-result.json` / `fixed-oracle-run.json`: 364部材・11判定、A11,607.07㎡、B11,462.59㎡、体積5,967.848m³。部材別A/体積不一致0、142ファイルの前後SHA一致。手動ロック・不明な下面合計nullを保持。外部実務者の正解との照合ではない。
- `backend-full.log` / `backend-full-run.json` / `backend-full-source-*.json`: 最終全体の1,945件合格とソース固定の証拠。
- `frontend-verification.json` / `frontend-source.json` / `frontend-*.log`: 最終197件・lint・ビルド。
- `candidate-verified/opening-browser-result.json`: 最終候補ブラウザ24判定、取得失敗→再試行、開口訂正、根拠と選択の必須化、未解決時の拒否。Build ID `sqViT1p-ktJv91Tzdy8Zc`。
- `runtime-pre-restart.json` / `runtime-after.json` / `runtime-deploy.json`: 更新前の仕事0件、更新後のhealth/版/イメージ。更新直後のactive応答1回はnullであり、0とは記録しない。
- `runtime-final.json`: 更新・片付け後の再確認。active/reserved/scheduled各0、worker応答1、API healthy/DB connected。
- `deployed/opening-browser-result.json`: ローカル配信後の24判定。実案件APIへの書込みなし。
- `native-stability-final.json` / `cleanup.json`: 最終全体期間のnative異常終了0件と専用資源のみの片付け。
- `approval-frontend-*`: 確定画面までの中間UI試験192 passed /5 skippedとビルド。
- `trace-frontend-*` / `fingerprint-frontend-*`: 出典表示・確認後競合の中間UI試験197 passed /5 skippedとビルド。
- `candidate/opening-browser-result.json`: 中間UI候補の24判定。合成APIのみ。

各検証の実行時点を分け、途中失敗・DB回復中エラーを成功へ数えない。internal network `cad-precision-20261006` とtmpfsの専用PostGISを使用し、実案件DB・原図面・外部AI認証を検証へ持ち込まない。

## 製品受入に残る条件

既存の[合格条件と実務者受入票](../2026-10-06-product-completion/user-acceptance.md)を維持する。基準案件と実務者確認済み部材別数量が未定のため、実図面の現行AI認識、初見利用者の取込から提出までの操作、実際の提出書式、実配置の復元は未受入。これらは架空の正解や合成操作で合格にしない。

本変更でソフト内部の再現可能な欠陥を修正し、未確定条件を見える形で止めるが、全PDF・全形状の無誤差保証や100点の受入判定ではない。確認した入力・対応規則・保存桁での数量一致と、自動読取の漏れ・対応付けの正しさを別々に判定する。
