# 非課金の実図面比較準備

## 到達点

実AI・原図外部送信・課金・稼働反映なし。4方式の実図面比較は依然not_run。今回完成したのは、比較条件設計、原図の版確認材料、停止可能な幾何タイル計画、合成usage/予算ゲート、明示catalogでの合成工程接続である。

## 実装・確認

1. **原図・正解**: 3PDFをread-only調査し、repo外tmpの1800px thumbnailで目視。原本SHA前後一致。A4基礎と巨大基礎は似たL字平面でも図の向きが約90度異なり、表題枠も違う。rotation=0同士でも座標/向きを流用しない。同版/改訂/微細文字は未確定。過去truthは今回SHA/頁/bboxとの結合不足で採用しない。PDF注釈object数もreader不足で未確認、0扱いしない。
2. **4方式設計**: 同一不変原図・独立正解・モデル条件・予算・反復・確認手順を比較manifestに固定する仕様。旧一括とprompt/schemaのみ改善の差分を混ぜず、都合のよい試行だけ採用しない。実方式はunsupported/not_run、精度/実費/人確認時間null。
3. **タイル計画**: 巨大頁200dpiは数学的ceil12571×13427px。3072/320で25枚となり既存12枚上限超。DPI低下/先頭12枚のみの成功扱いをせず停止。全域被覆とcore所有を記録。モデル版付きcap不明は停止し、モデル内部縮小回避を保証しない。最大extent/総tile上限で資源暴走防止、整数ceilでDecimal環境依存回避。レンダラclip・モデル入力・runtimeへの接続なし、全計画executable=False。
4. **usage/予算**: 新規ai_usage_budget.py。呼出前予約、試行毎上限、未知結果の予約保持、二重計上防止、超過後停止。既知推定小計・未知総額null・実請求nullを分離。未知stream eventは拒否。Decimalの精度/非有限値を検査。予約は推定精算後も解放しない。単一process揮発台帳で、実HTTP・永続化・複数worker・一度だけ送信・予約時model/rate拘束は未接続。
5. **合成工程接続**: 新規offline_comparison.py。固定JSON mockのみでprepare→schedule/plan→match、呼出前予算予約→合成usage記録を接続。明示stage-ID/観測/物理ID/source/page/4artifact digest/catalogを照合しcorrespondence→独立観測比較へ接続。不足や意味不一致で拒否、推測補完しない。一致しても未承認・採用不可。単一SHAの固定合成演習であり異なる実原図への一般化・真の独立原図再読ではない。顔/数量stage以降、DB/Celery/APIは未接続。

## 最終検証

- 前段1252＋今回53の隔離統合: **1305 passed**, 2既知依存警告、source前後一致。final-test-result.json/output。使捨てPostGIS内部網・AIキー空・実案件なし。
- 固定mock runner: **114 passed**とprobe成功、network none/read-only、原図/uploads/.env非mount、前後SHA一致。これは上記と重複するため加算しない。
- タイル自前8＋独立5: **13 passed**（855小型geometry検査を含む）、final-tile-result.json/output、source一致。
- 独立レビュー25件（bridge16/budget4/tile5）成功。未知費用0化、未知event、Decimal精度、巨大列挙を修正して再確認。independent-review.md。
- 既存backend source変更0、新規2service＋3test、AST/git diff --check成功。final-source-check.json。画面コード/依存/本番は変更していない。

## 次に必要な条件

- 原図3版の採用対象・対応関係、独立正解のSHA/page/bbox/向き/根拠を確定。自動生成catalogや保存件数を正解扱いしない。
- 実モデルの版付き画像制限、実レンダラclip座標/画素、PNG転送時とモデル内resizeを検証。画質維持を優先すると25枚以上になり得るため、全体枚数・費用上限と再開/coverage計画が必要。
- 実運用前に永続budget予約/クラッシュ復旧/複数worker競合/HTTP試行識別/usage記録と上限証明を接続。今回の揮発台帳だけで課金を止められるとは言わない。
- 独立原図再読と実AI handlers、実catalogの根拠検証、4armの固定比較adapterが未実装。送信許可だけでは4方式比較は実行できない。
- 対象原図/頁/領域、送信先・モデル・組織キー、反復回数・総費用上限を明示した判断後に限定live実験を検討。今回実行なし。

## 詳細

RUNNER.md / comparison_manifest.json / usage-budget.md / lossless-tile-plan.md / local-visual-audit.json / independent-review.mdを参照。顧客thumbnailはrepoへ複製していない。commit/push/配備なし。第7段階全体完了・読取精度向上・無誤りは主張しない。
