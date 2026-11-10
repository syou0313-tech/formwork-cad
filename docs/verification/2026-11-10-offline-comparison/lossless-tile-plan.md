# 原図を変えないタイル比較準備（非課金・未接続）

## 結論

現在の巨大PDFは200dpiの数学的ceil寸法12571×13427px。3072px/重なり320pxで5×5=25枚になり、既存上限12を超える。DPIを下げる・端を捨てる・先頭12枚のみ成功扱いにする解決はしない。既存3072入力を送ればモデルも同解像度で処理するという保証はない。

実モデルの版付き入力制限が未確認なので、今回の実入力計画は未承認・未確定。模型capによる幾何試験と本番入力の保証を区別する。pure plannerはAPI、DB、既存runtime、レンダラーに未接続で、全結果にexecutable=Falseを返す。

## 原図・版の確認範囲

既存3PDFをread-onlyのpdfinfo / pdftotext -layout / pdfimages -listとSHA256で確認。原本コピー・保存変更なし。別SHAはバイトが違う証明であり、同じ意味の改訂・図面セットかは判断しない。

- A4基礎候補: 1頁、595.22×842pt、rotation=0、Acrobat生成。文字層あり、埋込画像0。
- 巨大基礎候補と巨大土間候補: 各1頁、4525.5×4833.44pt、rotation=0、Matplotlib生成。各pdftotext出力は改頁1byteのみ、埋込画像0。ベクトル/アウトラインの可能性があるが、文字を持たないことと内容がないことを混同しない。両者の空テキストSHA一致も同じ図面の証明にはならない。
- A4と巨大基礎の意味的版同一性、図中の上方向/軸/縮尺、採用正解は未確認。PDF rotation=0は構造上の回転値であり、建築上の方位ではない。
- 追加確認: 3枚をpdftoppm -scale-to 1800でrepo外の専用/tmpへbounded renderし、view_imageで目視。A4と巨大基礎のL字平面、外側断面、斜め境界線に視覚的対応がある一方、ページ上の向きが約90度異なり、巨大側は下部に大きな表題枠を含む。相似の印象だけで同版とせず、同じpage座標/bbox/向きを共有しない。
- 巨大土間は巨大基礎と同じ外形配置に見えるが内部の線・設備/詳細図が異なる。これは異なる図面の視覚的対応候補であり、改訂セット一致の証明ではない。表題の微細文字・改訂番号・寸法の正解値は未確定。
- 3原本のrender前後SHA256一致。thumbnailは構成確認専用で評価入力や正解原図ではなく、repoへ複製していない。
- PDF注釈オブジェクトは未列挙。既存fitz/PyPDF2/pdfrwとgi Poppler namespaceがなく、追加インストールせず停止。注釈0件とは断定しない。原図の線/文字として焼き込まれた注記とPDF注釈オブジェクトは別概念。

原本hash・内部IDは親のread-only snapshotと結合して管理し、ここでは顧客内容と原文を複製しない。計算だけの公開可能な幾何scenarioを別JSONに保存。

## 正解注釈の所在と不足

既存 `docs/verification/2026-11-07-api-standin/truth_foundation.py` と `hand_calc.py` が過去の独立期待値候補。READMEと `run_scenario.sh` は外部の `pdf/foundation.pdf`、`emu/truth-foundation.json`、`emu/hand-foundation.json` を参照するが、今回の3原図SHAへ結び付く証拠ではない。READMEはモデル読取精度を未検証と明記する。

既存値を新しい正解注釈へ採用しない。対象原図hash/頁/改訂、文字や図形のbbox、項目別の根拠、欠落と判読不能、独立確認者・確認日を持つ正解manifestが必要。保存13件・過去49部材の数量一致・操作13回を新規読取の正解件数へ転用しない。向き/寸法/高さ/適用範囲を推測して埋めない。

## 画質を維持する段階

1. 原図SHA、page index、MediaBox/CropBox、rotation、レンダラ名/版、dpi=200、色/背景/注釈描画設定を固定。200dpiが全細線/小文字を十分保持するか自体は別の視認検査が必要で、PDF→ラスタ化が情報完全保存という意味ではない。
2. ページ全体を巨大RGBAへ展開する代わりに、同一page座標→pixel変換によるクリップを1枚ずつローカル描画。実際のレンダラ端丸めとceilの差を検証し、pageサイズとclip transformを確定する。従来概算13426との1px差を黙って許容しない。
3. 指定DPIの画素を再サンプルせずcrop、PNG等lossless形式で保存。座標ごとの所有coreとoverlapを保持し全頁を被覆する。overviewは案内専用で寸法認識の唯一の入力にしない。
4. モデル側resize回避は別条件。報告された長辺2576/4784 visual tokenはモデル依存であり、token上限からpixel上限への換算規則はこの作業では未検証。2576正方形なら大丈夫、3072ならlossless、と断定しない。画像枚数による制限差も含む公式model/version/画像サイズ/画素またはpatch計算と証拠URLを確定するまでは停止。現plannerのmax_long_edge/max_pixelsはpatch単位のceil数・visual token上限を表現しないため、実cap宣言前に必ず別条件として検証する。
5. 実際のcapより小さいcropへ分割すれば枚数が増える。1792や1536のscenarioも品質保証ではなく予算検討用。12枚上限はそのままなら安全停止。上限拡張または複数batchが必要だが、全体計画・総費用上限・checkpoint/再開・全coverage確認・出典付き重複処理を別途設計し承認する。12枚ずつ黙って無制限実行しない。

## 最小manifest案

- source: 不変原図SHA、ローカル参照キー、source/DB版確認時刻、page index/count、意味的revision_set（不明ならnullと理由）。
- render: page boxes/rotation、renderer/version、dpi、実width/height、page→pixel affine、色/注釈設定、clip整数窓、crop hash、resampled=false。
- tile: 安定tile ID、window_px、半画素単位core_half_px（half-open）、全page被覆数、隣接overlap、batch予定と全体上限。全領域の用途を記録し除外するなら理由/承認。
- model_input: provider/model/version、公式cap根拠と取得日、入力寸法/形式/bytes、pixel/patch算出規則、resize expected/observed/unknown。未検証ならno-resize保証なし。
- truth: 項目ID、source hash/page/bbox、原文/単位/向きの証拠、独立確認者/日時、status=unverified/confirmed/conflict/unreadable、値は不明ならnull。採用数量とAI候補は別物。
- execution: authorization、総token/金額上限、全tile予定、完了/失敗/未実行、モデル応答・出典、coverage一致判定。今回すべて未実行。

## 合成検証

`python3 -B -m unittest -v test_pure_tile_planner`（同directory）で自前8成功、独立test_tile_planner_adversarialと併せて11成功。40寸法組合せ×4overlapで全pixel被覆とcore一意所有、odd overlap半画素、端、未知cap、長辺/面積cap超過、25枚上限超過、bool/非整数/NaN拒否、ceilを確認。既存製品moduleはimportしない。失敗なし。モデル可読性・PDF crop実描画・provider縮小・実図面精度・費用は未検証。

資源境界の追加: 最大pixel extent1,000,000、計画総tile10,000をhard limitとし、数式countで事前判定。cap未確認は列挙前停止。point桁/指数/DPI上限を設け、Decimal.as_integer_ratioによる整数ceilでambient Decimal precision=2でも境界値を維持する。独立側の855 geometry検査も成功。これらは検証toolの資源制約であり実行budgetではない。
