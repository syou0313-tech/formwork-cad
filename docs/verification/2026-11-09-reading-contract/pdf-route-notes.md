# PDF分割読取の限定接続

## 実装
- `prepare_image` と `run_import_pipeline` に `enable_pdf_tiling=False` を追加。明示Trueかつsource=pdfかつ前処理の分割指定がある場合だけ既存タイル抽出へ渡す。メタデータ単独で有効化しない。
- PDF指定頁のPNGは既存の200dpi描画と同一bytes。元PDFを変更せず、分割のために画素を縮小しない。全体文脈のoverview縮小と原寸member cropsは区別する。
- PDF頁/総頁数を保持。回転PDFもpopplerの実描画結果に従う。JWW/画像の既定挙動とJWWの8192px安全上限は維持。
- 12タイルの既存上限を超えればAI呼出し前に停止し、低画質への自動フォールバックはしない。PDFのsummary寸法は既存タイル幾何から導く有限上限内で保持する。

## 検証
ネットワーク無効・read-onlyの一時backendコンテナで **79 passed /11 deselected**。新規14件（PDF生成/回転/頁選択/画素保持/誤型のopt-in/画像互換/route分岐/上限/summary）と既存画像前処理/分割の65件。11件は既存DB/API入口のためこのno-DB suiteから明示除外。
初回はテスト側のTiledExtractionService引数ミス1件と、DBケース混入11エラー。製品に起因する失敗ではなく、fixture修正・除外を明記して再実行した。初回ログは保存。
対象3PythonファイルASTとscoped git diff --check成功。command/output/SHAはpdf-route-*-result.jsonに保存。

## 未完と理由
- API/Celery/UIから新オプションは未公開。既定は従来方式のまま。料金増加（overview＋複数tile呼出し）、実モデル読取精度、実サイズPDFのCPU/memory、HTTP→Celery→頁coverage→SQL保存までの受入が未検証のため。
- 今回は実PDF前処理＋模擬AI境界まで。AI読取自体や全文字認識、実顧客図面の正しさを保証しない。
- tiled contextは通り芯表を必要とし、位置不明の頁は安全停止する。本文/断面だけの頁や通り芯なし図面への万能な切替ではない。
- 元画像とcropの画素保持はこの前処理/分割層の保証。外部モデル固有の画像処理・提供元側の内部縮小を検証したものではない。
- 原本・実案件DB・稼働サービス・環境設定に変更なし。外部AI呼出し、再起動、commit/push、公開反映なし。
