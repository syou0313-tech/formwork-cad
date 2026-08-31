# 実JWW 基礎・基礎柱・地中梁 積算検証（2026-08-26）

対象は「（仮称）LOGIFRONT名古屋守山新築工事 基礎伏図（全体図）」のJWW原本です。
原本は機密図面のためリポジトリへ保存せず、SHA-256
`0ce692259a9acc189b06c5129fea32afc6f9fbf96f917ce25d5103b0d6c5de20`
に固定してread-onlyで解析します。

## 正解データの範囲

CAD内AIの代わりにJWW要素を直接読み、次の364部材を`ground-truth.json`へ出します。

- X1〜X12、Y1〜Y8の通り芯20本
- 独立基礎フーチング（FND）96基
- 基礎柱・柱脚コンクリート（COL）96本
- 全格子辺の地中梁（FGB）172本

各FGBには符号、方向、始終点、中心線長、フカシ込み外形幅・高さ・上下端、
元文字のレイヤー/座標/回転角を保存します。符号別本数と延長、全172本・総延長
1,874,600mmを固定値でassertします。

基礎レベル文字は`h=基礎下端`、`d=基礎高さ`です。したがって基礎天端は`h+d`、
FNDの中心Zは`(h + (h+d))/2`、COL下端は`h+d`です。旧検証の「h=天端」という読取と、
それに基づくCOL高さ・旧合計は採用しません。

## 図形・寸法文字の検証方法

`extract_ground_truth.py`は原本SHA、JWW監査、通り芯寸法、外周総寸法、配置数、
柱脚符号数を受入条件にします。基礎の`42_基礎`外形は、近傍端点のmin/maxだけでなく、
軸平行な四辺の全長被覆、端点連結、単一閉矩形、一意な4辺を96箇所で確認します。
接続部で線が切れる`1-B_ﾌｰﾁﾝｸﾞ`施工外形は、閉合した構造外形より各側10mm外側で
あることを照合します。

FGB断面は符号別定数をそのまま数量へ使いません。各FG符号と同回転の文字から、
符号の法線方向+3.5付近の幅、-3.5付近のせい、法線0付近の上面を各1件選び、式を
機械計算します。交差梁の近傍文字を除外したうえで、独立に手転記した全文字集合・
構造幅・構造成とも一致しなければ停止します。この照合でFG5は高さ2400mmが4本、
2000mmが2本であることを確定しています。

原本には次の4区間で一様な直方体へ直接確定できない表記があります。範囲を失わず、
投入値の選択を`assumption`として保存します。

- FG13A 1区間: 高さ2100〜2150mm。投入は保守的上限2150mm
- FG2 1区間、FG13 1区間: 高さ1950〜2000mm。投入は上限2000mm
- FG3A 1区間: 端部/中央の上面が-1390/-1090mm。面積・体積を変えない単一箱Zとして
  -1090mm側を投入

## 手計算Aと幾何Bの境界

控除前の手計算Aは製品の部材式に合わせます。FND/COLは鉛直4側面、FGBは
`(外形幅 + 2×外形高さ) × 通り芯中心線長`（底面1面+側面2面）です。部材単位で
JIS丸めしてから合算した固定値は次のとおりです。

| 部位 | 型枠面積 (m²) | コンクリート (m³) |
|---|---:|---:|
| FND 96 | 2,337.00 | 2,792.292 |
| COL 96 | 554.28 | 191.020 |
| FGB 172 | 8,715.79 | 2,984.536 |
| 合計364 | 11,607.07 | 5,967.848 |

幾何Bは接触控除後の製品計算経路を検査する値です。専用案件の
`edge_face_policy="exclude"`はFGB小口をA式と同条件に揃えるための検証設定で、
図面から推測した施工条件ではありません。次は未確定のため、幾何Bを実施工netの
独立正解とは扱いません。

- FND/COL内へ食い込む中心線長から実施工clear lengthを決める控除条件
- 地中梁底面に実際に型枠が必要かという施工条件
- 上記4区間の条件境界
- FGB接続面を含むFND/COLの施工net控除

## 生成と投入

`ground-truth.json`は手修正せず、原本と抽出器から再生成します。

```bash
docker run --rm --entrypoint python \
  -e PYTHONPATH=/app \
  -v "$JWW_SOURCE:/work/source.jww:ro" \
  -v "$PWD/docs/verification/2026-08-26-jww-manual-validation:/work/validation" \
  formwork-cad-backend:latest \
  /work/validation/extract_ground_truth.py /work/source.jww \
  --output /work/validation/ground-truth.json
```

投入器は顧客案件へ触れません。組織をIDまたは一意な名前で選び、専用案件
`JWW積算検証 2026-08-26`と専用1Fだけを作成/再利用します。施工外形を使うため
`quantity_basis="shop"`に固定します。

```bash
docker compose -f docker-compose.dev.yml run --rm --entrypoint python \
  -e PYTHONPATH=/app \
  -v "$JWW_SOURCE:/work/source.jww:ro" \
  -v "$PWD/docs/verification/2026-08-26-jww-manual-validation:/work/validation" \
  backend /work/validation/inject_and_validate.py \
  /work/source.jww /work/validation/ground-truth.json \
  --organization-name "Default Org" \
  --output /work/validation/validation-result.json \
  --fail-on-mismatch
```

投入はPostgreSQL advisory lock下で実行します。空状態なら364部材を作成し、安全な旧
192部材だけが全フィールド一致する場合はh/dを修正してFGB172本を追加します。現行364部材は
全入力フィールド一致時だけ再利用します。同名案件の検証ID、source SHA、寸法、通り芯、位置、
出所、図面のいずれかが異なる場合は上書きせず停止します。

X/Y位置は各部材の`relative_x/relative_y`とX1-Y1のFND 1基だけをanchorとして保存し、
製品の`CoordinateResolverService`で`pos_x/pos_y`を生成します。現DBには旧
`trg_sync_member_position`が無く、`triggers.sql`も現Alembic/entrypointから適用されないため、
global triggerは追加しません。Zは現製品に`offset_z`から`pos_z`を生成するresolverがなく、
import/APIも直接設定する既存契約です。この制約を結果へ
`no_offset_z_resolver_in_current_product`として記録します。

最適化pipelineは2D `geometry`を取込済みとして扱うため、座標解決後に専用案件だけを
対象として製品の`SpatialCalculationServiceV2.generate_polygons_from_params`を呼び、
続いて同serviceのoptimized pipelineで`solid_geometry`、`net_geometry`、幾何B面積を
生成します。検証scriptからこれらの導出列を直接書き込みません。

`passed`は、手計算Aとの364部材別一致、幾何B採用値の別経路一致、pipelineのsuccess・
geometry verification、`geometry/solid/net/B面積`各364件、B採用元364件、新規積算履歴、
非丸め入力寸法体積と各3Dソリッド体積の部材別一致、stale解除がすべて成立した時だけ
trueになります。非丸め合計・部材ごとの3桁丸め和・3Dソリッド和は別々に保存し、
丸め差とgeometry生成誤差を混同しません。
実施工netの確定を意味しません。

## 2026-08-27 実行結果

- `passed=true`、専用案件の既存364部材を全フィールド一致で再利用（追加0、更新0）
- 手計算A: 11,607.07m² / 5,967.848m³（固定正解との差0）
- 幾何B採用値: 11,462.59m² / 5,967.848m³（全364件が`geometry_b`）
- AからBへ変化した部材42件、型枠差は-144.48m²
- `geometry/solid/net/B面積`は各364件、無効geometry 0件
- 非丸め入力体積と3Dソリッド体積はともに5,967.845144m³で全364件一致
- A/B帳票の5,967.848m³との差+0.002856m³は、各部材を0.001m³単位へ丸めてから
  合算する製品契約によるもの
- 積算履歴へ364件の内訳を新規保存し、集計値一致
- stale解除済み、再実行も`reused_exact_364`かつ同一数量で合格

幾何Bの差は製品の接触控除処理を通した結果であり、前節の施工条件が未確定のため、
この値を実施工netの独立正解としては採用しません。

## 2026-08-31 重複タイル統合の決定論的受入

`verify_tiled_merge.py`は固定済みの`ground-truth.json`だけを読み、8192×5786pxの
ページへ364部材の`source_bbox`を投影します。productionと同じ3072px・overlap 320px・
最大12タイルの計画を使い、正面積で交差する全タイルへclipしたtile-local bboxを
`TiledExtractionService.merge_tile_results()`へ渡します。原本JWW、DB、Gemini APIには
アクセスしません。

受入結果は次のとおりです。

- 6タイルの観測数: `[90, 119, 63, 56, 75, 39]`
- raw観測442件 → 重複78件を統合 → FND 96 / COL 96 / FGB 172、合計364件
- strong locator identityと数量tupleが固定正解へ一致、競合・finding 0
- clipしたbboxを統合後、原bboxとの最大絶対誤差1e-12以下
- anchorはX12-Y1のCOLだけ、pickup順は1〜364
- tile順と各tile内観測順を逆転してもnormalized結果が同一

FGBの`source_bbox`は梁全長の外形ではなく符号文字の証拠領域です。そのため同じ符号の
物理梁を、符号にground beam idを混ぜず、方向・順不同の始終点・直交通り芯を加えた
strong locatorで区別する検証です。

リポジトリをread-only mountし、結果を一時ディレクトリへ2回生成してbyte一致を確認します。

```bash
result_dir="$(mktemp -d)"
for run in 1 2; do
  docker run --rm --entrypoint python \
    -e PYTHONPATH=/workspace/backend \
    -v "$PWD:/workspace:ro" \
    -v "$result_dir:/output" \
    formwork-cad-backend:latest \
    /workspace/docs/verification/2026-08-26-jww-manual-validation/verify_tiled_merge.py \
    --output "/output/tiled-merge-result-$run.json"
done
sha256sum "$result_dir"/tiled-merge-result-*.json
cmp "$result_dir/tiled-merge-result-1.json" "$result_dir/tiled-merge-result-2.json"
```

コミット済み`./tiled-merge-result.json`は上記の1回目と同じ決定論的JSONです。productionの
`ImageTilingService`と`TiledExtractionService`のsource SHAも記録するため、実装変更後は
再実行が必要です。

verifierは全受入条件が成立した時だけ終了コード0を返します。ground-truth SHAを含む受入条件の
不一致、または結果構築失敗ではfalseを含むJSONを書いて終了コード1、JSONを書けない場合は
終了コード2です。Pythonの最適化実行（`python -O`）でも同じ契約です。

この受入が証明するのは**bbox座標変換・重複統合・数量保持**です。Geminiが図面から
364部材を認識できること、過去の単一要求504がlive環境で解消したこと、プロンプト精度、
機密原本を使うlive全図取込は証明していません。
