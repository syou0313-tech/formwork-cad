# 第6段階: 原図由来の提供観測との照合と確認preview

## 限定範囲
実AIを呼ばず、独立に提供された観測と現在候補を照合する内部serviceを作る。originや検査者IDの自己申告は独立性の認証ではなく、合成/未検証の状態を明示する。候補をコピーしてIDだけ変えても原図再読済みとしない。

- 原図・SHA・頁・位置/原文を保持し、欠落/重複/寸法/向き/未解決を比較する。
- 一致しても承認/正式採用へ進めない。検査不足・不明・矛盾は確認待ち。
- dedicated source inspectを前後で呼び、変更/pause/世代差は結果を表示しない。数量previewを付ける場合も未承認で、review問題があれば保留。

## 確認画面
新規development-only + FORMWORK_INDEPENDENT_REVIEW_PREVIEW=1 の二重制限route。既存実Memberの編集/確認/再計算routeを変更しない。contractを受け取るread-onlyコンポーネント、合成図面/原文/未確定理由を表示し、登録・承認ボタンを置かない。
API/Celery未接続を画面に明示。合成routeはlive API/画像GETを呼ばない。既存画像GETが内容検証によりDB更新する可能性もあるため、read-onlyと決めつけない。

## 検証
backendは合成観測・隔離DB、frontendは合成routeを別loopback portで検証。1366x900と1920x900の画面、console/page error、意図しない書込み/外部送信がないことを確認する。
旧結果のrace、空/エラー/不正値/新session/変更世代、source textとURLの扱い、未知を0や確認済みに見せないことを独立試験。型/lint/buildは既存失敗と新規失敗を分けて記録する。

## 保証外
本当の独立原図再読、実AI/OCR精度、既存ReadingReview全体のstale表示問題、既存UI/APIへの公開接続、承認・帳票・提出までのE2Eは今回未完了。

## 保護
既存backend/frontend変更をbaseline.jsonに保存。実案件、稼働container、公開URL、顧客原本、外部AI、commit/pushは変更しない。
