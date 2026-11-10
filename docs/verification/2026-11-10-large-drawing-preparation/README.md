# イエローハット大型版: 非課金の検証準備

## 今回できたこと
- 基礎・土間の大型PDF各1頁を原本SHA固定で確認。exact CropBox 4525.50167×4833.44384pt、Rotate0、UserUnit1。版の新旧や業務上の正式原本を推測していない。
- 200dpi、1792×1792の4局所ROIを既存ツールで描画し独立目視。8件の文字転記に原図・crop hashと座標を付与した。意味・単位・数量・正式正解の承認はnull/false。各頁の約3.805%のみで全域精度を評価できない。画像はrepo外ローカルTempに置き、外部送信しない。
- exact寸法から12571×13427px、1792tile/320overlapの各頁81枚、計162枚の全座標と重複しないcoreを計算。独立検証で計画の全面coverageとPDF端clampを確認。全頁実render/モデル内無縮小は未確認。
- 新規prepared_fake_requestは固定synthetic bytesのみを受け入れ、原本SHA/size、render/tile、モデルcap、合成費用manifestを4arm契約→synthetic許可→永続予算→固定fake recorderへ結合。実ROI/実料金は意図的に受理しない。実承認や実HTTP接続ではない。

## 費用の選択肢はまだ実行不可
送信先候補 https://api.anthropic.com/v1/messages。Fable 5.1抽出・候補を渡さない独立再読、Sonnet 5.5局所分類を想定。
- 局所4ROI: Fable8＋Sonnet4=最大12試行、条件付きAPI小計USD4.800512、上限候補USD6。
- 2頁全域: Fable324＋Sonnet162=最大486試行、条件付きUSD194.420736、候補USD200。後半7工程や正式数量採用の全額ではない。
- 現行65536出力・最大4attemptの設定では局所案もUSD121.110528の保守的予約になる。安価な案と混同しない。
- 上記安価な案は入力16384token/要求の上限証明、出力8192/2048、自動retry0、追加呼出0等が前提。入力上限証明も実許可も未取得で実行不可。税・為替・手数料は未計上。4方式の実総額はnull、別記の仮call graph金額を承認用上限にしない。

## 検証記録
初回1470pass/1failはテストがbytesにencode()を呼んだ記述ミス。テスト1行のみ修正、実装は不変。独立テスト追加と実行が重なり初回source一致falseのため初回を最終保証に用いない。修正前にcollection済みのreviewed回も1487pass/同1fail、source一致false。修正後凍結した最終統合はfrozen-test-result.jsonに記録する。
独立画像/費用/全座標結果、純算術12件・座標5件の結果も同フォルダ参照。既存Pythonソース差分なし、新規service1/test2のみ（source-diff.json）。

## 残る条件
1. 正式原図版・完全な部材/数量正解・施工条件は人の確認が必要。文字転記を数量正解へ昇格しない。
2. 実provider payloadと入力token上限証明、実画像bytesの準備と改変防止、実承認API/identity/費用範囲/期限/取消、実HTTP adapterは未接続。
3. 既存claim後の取消・期限・原本差替をrecallできない窓は残る。immutable fixture snapshotだけでこの窓を解消したと扱わない。
4. 全頁render・実AI・実4方式比較・実数量精度は未実施。real metrics/billed costはnull、採用false。

## 安全範囲
原図不変、実図面外部送信/実AI/API課金0、インストール/稼働変更/本番DB変更/commit/pushなし。既存顧客向けサービスを再起動していない。テストはreadonly source・空AIキー・外向き通信不可の使い捨てDBで実行。

最終凍結統合: **1488 passed**、source SHA全件一致、exit0。独立17件を含む。警告2件は既存Python/Google SDK非推奨で実AI呼出なし。AST3件成功、git diff --check成功。
