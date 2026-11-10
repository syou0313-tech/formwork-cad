# 全頁タイル座標の算術検証
source-metadata.jsonのSHA結合metadataだけを読み、実PDFを開かず、200dpi / 1792px / overlap320pxで各頁81、計162の全座標を計算した。full-tile-coordinate-plan.jsonを参照。

PDF exact CropBoxは[0,0,4525.50167,4833.44384]pt、Rotate0/UserUnit1。Fractionの有理数演算から期待pixel extent12571×13427をceilで導出。pixel bboxは左上原点の半開区間[x0,y0,x1,y1)、PDF bboxは左下原点でexact CropBoxへclampした有理数文字列。

各軸の先頭0、末尾extent、隣接intervalに穴がないこと、重なり中央で分けたcoreの連続・排他的所有、全core面積=12571×13427、各行/列から四辺を被覆することを検証。右下tileは[11776,11776,12571,13427)、795×1651px。各tileは長辺2576以下、28px patch 4784以下。coverageは**期待幾何だけ**。

実render、画素一致、クリップ全域の内容、全頁actual coverageは未検証。全tile rendered=false、plan executable=false。局所4ROIを全域render証明に代用しない。新規依存なし、原図外部送信なし。
