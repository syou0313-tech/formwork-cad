# 大型2頁の実AI試験: 回数・費用の未承認案

## 結論
実API、キー読取、token count endpoint、顧客図面送信、課金は0回。以下は実費でも実行許可でもなく、**入力上限の証明と正式な許可/送信adapter接続を前提とする費用案**。現在すべて executable=false。入力tokensの実数、実請求、実4方式の総額は null。

まず局所4ROIだけを最大12 HTTP試行、API小計上限候補 **USD 6** で試す案を推奨する。全域の漏れ率・総数量精度は評価できない。2頁全域や4方式本格比較は後段の別判断とする。

## 原図・画質・範囲
両PDFは各1頁。metadata担当確認のCropBox [0,0,4525.50167,4833.44384]pt、Rotate=0、UserUnit=1、200dpiで12571×13427px。DPI低下、JPEG化、モデル内部resize、先頭12tileだけの完了扱いをしない。
1792×1792px、重なり320pxの仮定では各9×9=81tile、合計162tile。寸法からの算術であり実renderのextent/coverage検証は別担当資料を正典にする。
最小ROIは各頁の200dpi全頁座標 [4500,5700,6292,7492] と [8300,1300,10092,3092]。合計4領域。局所の基礎符号、寸法、土間詳細の読取確認であり、無作為標本や全頁代表ではない。原本SHAと頁/bboxは source-metadata.json とannotation資料に結合する必要がある。

## 公式料金・モデル制限 (2026-11-09 UTC 再確認)
- Fable 5.1: 入力 USD10、出力 USD50 / 100万tokens。
- Sonnet 5.5: 入力 USD2、出力 USD10 / 100万tokens。
- 出典: https://claude.com/pricing および https://platform.claude.com/docs/en/about-claude/pricing
- 両モデルのhigh-resolution tierは長辺2576pxかつvisual tokens 4784以下。28px patchで ceil(w/28)×ceil(h/28)。1792²は4096。3072²は長辺もtoken数も超えるため不可。出典: https://platform.claude.com/docs/en/build-with-claude/vision と https://platform.claude.com/docs/en/build-with-claude/vision-coordinates
- max_tokensは内部thinkingを含む総出力の上限。画面に見えるJSONだけのtoken数で見積もらない。effortは課金上限ではない。出典: https://platform.claude.com/docs/en/build-with-claude/thinking-steering-and-cost
- モデル確認: https://platform.claude.com/docs/en/models/fable-5-1/overview と https://platform.claude.com/docs/en/models/sonnet-5-5/overview

画像のoversized_image:error指定は公式上の拒否手段だが、現adapterには未接続。実際のpayloadで利用可否・スキーマを検証してから採用。画像1枚/要求、lossless PNG、転送byte上限も送信前に確認する。

## 共通の条件付き算定
入力合計上限16384tokens/要求を**将来の制約案**として置く。full tile4096 visualに対し残り12288はsystem/user/schema/few-shot/history/provider wrapper等をすべて含む。画像tokensだけ、文字数÷4、根拠のない余裕係数で証明したことにしない。正確なpayload、モデル版、provider overheadの上限根拠は未確定。今回はtoken count API禁止のため呼ばない。根拠がない限り送信停止する。

Fable出力上限8192、Sonnet分類2048、effortは現行high/mediumを維持する案。出力不足時は失敗として保留し、勝手な上限引上げ/モデル低下/JSON修復再送をしない。これらの設定変更も今回未実施。

1要求の予約額 = (入力上限×入力単価 + 総出力上限×出力単価)/1000000。
Fable USD0.573440、Sonnet USD0.053248。正式実行時は各attemptの呼出前に全額を永続予約し、失敗・timeout・usage不明・crashも解放しない。並列1、SDK/HTTP/Celeryの自動retry0、repair/continuation0。応答不明なら全run停止。手動retryも別許可と新attempt予算が必要。残額が次の予約額に足りなければ停止する。

## 段階別の案
| 段階 | 条件付き要求数 | 条件付きAPI小計最大 | 未承認のAPI小計上限候補 |
|---|---:|---:|---:|
| 局所4ROI、各抽出1＋独立再読1＋局所分類1 | Fable8＋Sonnet4=12 | USD4.800512 | USD6 |
| 2頁全域、162tile各抽出1＋独立再読1＋分類1 | Fable324＋Sonnet162=486 | USD194.420736 | USD200 |
| 4方式×2反復の仮call graph | Fable2916＋Sonnet1296=4212 | USD1741.160448 | USD1800 |

独立再読は同じ原図ROIだけを見せ、初回候補を渡さない。2頁全域案も正式7工程、面/接触、数量採用、帳票までの料金ではなく抽出・再読・分類の限定案。継続・結合・表対応・照合など新たなAI呼出が必要なら追加計画なしに進めない。

4方式行は各tileに [旧一括1、prompt/schemaのみ1、段階3、段階＋独立再読4] passと、方式/反復ごとの分類1を仮に割り当てた**規模を示す例**。現legacyをtile化すると旧方式そのものではなくなる。一括全頁はモデル内部縮小を回避できず、画質維持条件と衝突する。正当な比較入力を確定し、固定adapter・後段call graph・同条件の反復・独立正解を接続するまではこの額を実4方式の確定上限として承認に出さない。余った予算は追加呼出の許可ではない。

## 現live既定の注意
backend/src/config.py は ANTHROPIC_MAX_OUTPUT_TOKENS=65536。anthropic_service.py は429/529に最大4attempt。Fableは**出力だけでUSD3.2768/attempt**。上記4ROIと同じ論理12callでも、入力16384仮定＋両モデル65536出力＋4attemptの予約額は **USD121.110528**。USD6とは別物。code/jsonのUSD120警告ケースは意図的に不十分なcapを拒否する試験であり推奨案ではない。実provider料金として429/529を必ず請求されるとの主張ではなく、結果不明分まで全額予約する保守的計算。

## 未計上/実行前の停止条件
表示額は標準first-party global、cacheなし、server toolなし、fast/premiumなし、Batch割引なしを条件とする。US-only inferenceやcache write等の追加係数、組織契約差、未知課金仕様があれば再算定し、判明するまで停止。税、為替、カード手数料、前払い残高購入、月額契約、他run/他利用者の消費は含まない。日本円換算や税込最終上限を推測しない。承認前に請求条件を確かめ、API小計上限と税込支払上限を区別して決める。

実行には、原本/版/頁/ROI/SHA、Anthropic送信先、対象組織・モデル、回数・反復・retry0・出力上限、入力上限の根拠、税込を含む費用範囲と期限、取消を明示した許可が必要。組織キーは値を読み出さず正式な権限経路で解決する。現在のfixture許可は実同意ではない。mock/偽HTTPの成功をlive4方式成功へ昇格しない。

## 再現
cost_plan.py はstdlibだけの純算術。入力は公開料金と寸法値のみ。test_cost_plan.py はunittest。live code/DB/サービス変更、install、commit/pushはない。
