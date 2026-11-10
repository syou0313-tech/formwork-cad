# 局所試験のモデル・入力上限・画像条件の公式根拠

調査日: 2026-11-10（日本時間）。本調査担当は公開された公式資料の閲覧と、後から主担当が保存したモデル情報の記録照合を実施。認証値の読取、モデル情報・生成APIの呼出しは本担当では実施していない。主担当は後述のモデル情報取得2件を実行し、画像・プロンプト・生成要求は送っていない。

## 結論

固定した2モデルの実在・識別子・標準料金・思考込み出力上限・無縮小画像条件は公式資料で確認できた。公開資料の `1M` だけでは厳密整数が不足したため、主担当が固定2モデルの情報を各1回取得した。保存された `model-metadata.json` を本担当が読み直し、両モデルの `max_input_tokens=1000000`、`max_tokens=128000`、画像入力・適応型思考対応を照合した。これにより、下記条件下で1箇所22.83968米ドルの保守的API小計上限を具体化できる。実費予想・税込請求総額・実送信承認ではない。

## 追加された実取得記録

- 証跡: [model-metadata.json](model-metadata.json)。主担当が実行した成功応答の公開項目を保存した記録であり、生の応答全文の保存ではない。本担当はこのファイルを照合した。
- 取得日時: `2026-11-09T20:10:33.225137+00:00`。`GET /v1/models/{固定ID}` 各1件、HTTP 200、`anthropic-version: 2023-06-01`（版は主担当報告）。生成要求0。
- 両モデルとも要求IDと一致、入力上限1000000、最大出力128000、画像・構造化出力・適応型思考対応、思考無効化は非対応。
- 公開仕様・料金と取得値を固定した新 `local_trial_policy.py` は、この取得時刻から24時間を内部の再確認期限に設定。これはAnthropicの料金固定保証期間ではない。期限後は再確認するまで準備・承認・実行直前検査を止める運用とする。

## 現コードとの照合

`backend/src/config.py:71-72` と `backend/src/services/local_trial_contract.py:101` は次のモデルを使用する設定であり、実環境の上書き値は今回読んでいない。料金の固定値は `local_trial_contract.py:123-124`。

| 工程 | 固定モデル | 公式の現状 | 標準入力/出力料金（100万トークン当たり、米ドル） | 計画の思考込み最大出力 |
|---|---|---|---|---:|
| 抽出、先行回答を渡さない独立再読 | `claude-fable-5-1` | 稼働中の旧世代モデル | 10 / 50 | 各8192 |
| 分類 | `claude-sonnet-5-5` | 稼働中の現行モデル | 2 / 10 | 2048 |

モデルページは両方とも文脈容量 `1M`、出力最大 `128K` と記載する。Fable 5.1は2026-11-09のFable 5.2追加後も稼働中。最新版へ自動変更しない。[Fable 5.1公式仕様](https://platform.claude.com/docs/en/models/fable-5-1/overview)、[Sonnet 5.5公式仕様](https://platform.claude.com/docs/en/models/sonnet-5-5/overview)、[現行モデル一覧](https://platform.claude.com/docs/en/models/overview)

4.6世代以降の日付のない識別子は、特定モデルを固定する正式な識別子であり、最新重みに随時切り替わる別名ではない。ただし周囲の配信基盤は変更され得る。[識別子と版の公式説明](https://platform.claude.com/docs/en/about-claude/models/model-ids-and-versions)

## 思考と費用

Fable 5.1は適応型思考が常時有効。Sonnet 5.5も適応型が既定で、最小設定は `between_tools`。したがって「思考なし」をこの2モデルの共通仕様として記載しない。品質を省略せず、思考と回答を合算した出力上限を固定する。

公式の費用制御説明では `max_tokens` は思考と回答を合算した1要求の厳密な生成上限であり、思考は出力として課金される。`effort` は配分の指示であり厳密なトークン数保証ではない。8192/8192/2048へ思考分を別加算する必要はないが、上限到達で回答が未完の場合は停止し、自動継続・修復・再試行を行わない。[思考の費用制御](https://platform.claude.com/docs/en/build-with-claude/thinking-steering-and-cost#cost-control)

標準の米ドル単価は上表と一致し、対象モデルの長文入力も標準単価。地域限定・高速処理・キャッシュ書込等の追加条件は別料金になり得るため、送信契約は標準処理・地域global・キャッシュなし・ツールなし・バッチなし・追加モデルなしへ固定する。税・為替・請求手数料はAPI小計に含めない。[公式料金表](https://platform.claude.com/docs/en/about-claude/pricing)

## 画像を縮小させない条件

現行の公式Vision資料では、画像は28×28画素単位で計上し、視覚トークン数は `ceil(width / 28) * ceil(height / 28)`。4.7以降のモデルは長辺2576画素・最大4784視覚トークンの高解像度枠を使う。従来モデルは長辺1568画素・最大1568視覚トークン。

1792×1792画像は64×64＝4096視覚トークンで、対象2モデルの長辺・視覚トークン数の条件内にある。これは公式の算式に基づく判断であり、実送信検証ではない。1568画素・約1.15百万画素へ落とす必要はない。従来枠へ対応する場合も概算面積ではなく長辺と切上げ後の視覚トークン数を両方検査する。[公式Vision仕様](https://platform.claude.com/docs/en/build-with-claude/vision#resolution-and-token-cost)

送信時の画像ブロックには次を固定し、将来のサイズ変更も無断縮小させずエラーにする。

```json
{"transformations": {"oversized_image": "error"}}
```

この指定では縮小が必要な画像を拒否する。余白追加・向き補正・形式変換までは禁止しないため、「同一画素の全内部処理を保証」とは記載しない。元PNGの画素を保持した領域切出し、向き、頁、保存指紋、領域座標を別途照合する。[画像変換の公式仕様](https://platform.claude.com/docs/en/build-with-claude/vision-coordinates#turn-resizing-into-an-error-with-transformations)

## 公開資料で不足した入力上限と追加確認の手順

公式Models参照には `max_input_tokens` と `max_tokens` がある。しかし閲覧時の生成例は別モデル `claude-opus-5-5` の両値が0で、実測値の根拠にならない。Google CloudのFable 5.1仕様には厳密整数があるが、別提供経路の値をClaude APIの保証へ転用していない。第三者カタログの数値も採用していない。[公式Modelsの型](https://platform.claude.com/docs/en/api/http/models)、[公式モデル情報取得](https://platform.claude.com/docs/en/api/http/models/retrieve)

公開調査時点で提示した最短手順（その後、主担当がモデル情報取得を実行。上記記録参照）:

1. 案件内で既に使うClaude APIキーの解決経路だけを使用。キー値を出力・引数・ログ・証跡に残さない。
2. `GET https://api.anthropic.com/v1/models/claude-fable-5-1` と `GET https://api.anthropic.com/v1/models/claude-sonnet-5-5` を各1回、再試行0、固定ホスト、リダイレクト禁止、短いタイムアウトで取得。要求本文・画像・プロンプトなし。
3. 応答のモデル識別子が要求と一致すること、`max_input_tokens` が真偽値ではない正整数、`max_tokens` が各計画出力以上、画像入力対応、思考設定の対応を検査。0・null・欠落・文字列・別ID・取得失敗は不足のまま停止。
4. 取得日時、要求したAPI版、必要な公開モデル項目と応答の指紋だけ保存。現在の参照ページはAPI版2026-10-21、旧契約は2023-06-01なので、実送信に使用する版との対応も確定する。既存稼働設定をこの調査で変更しない。
5. 成功しても図面送信・課金の承認にはならない。原本・領域画像・モデル・設定・最大回数・適用単価・小計上限を一つの具体的契約へ結合して提示する。

## 保守的API小計上限の式

厳密に検査済みの入力上限をFable側 `C_F`、Sonnet側 `C_S` とする。1箇所につき抽出1回・独立再読1回・分類1回、各試行1回のみ。入力は画像・固定system/prompt/schemaを含む全入力、出力上限は思考込み。

```text
1箇所の保守的API小計上限（米ドル）
  = 2 * (10 * C_F + 50 * 8192) / 1000000
    + (2 * C_S + 10 * 2048) / 1000000
  = (20 * C_F + 2 * C_S) / 1000000 + 0.83968

n箇所 = n * 上記（nは明示選択した1～4箇所）
```

これは入力と出力を別々に上限化する保守的な式。公式では入力だけで文脈容量を超える要求は拒否される。一方、入力＋指定出力上限が容量を超える要求は新モデルでも受理され得て、生成途中で容量上限停止するため、単純に `C - max_tokens` を入力上限とみなさない。[文脈容量と超過時の挙動](https://platform.claude.com/docs/en/build-with-claude/context-windows#context-window-overflow-behavior)

追加されたモデル情報の入力上限1000000を用いると、1/2/4箇所は22.83968/45.67936/91.35872米ドルとなる。これは入力全容量を毎回使う保守的API小計上限であり実費予想ではない。実行時にはこの固定単価・モデル・思考込み出力上限・追加料金機能なし・試行数を守ることが条件。入力16384を仮定した旧6米ドル上限は依然未証明で採用しない。

統合後の状態: 原本からの不変切出画像、送信直前の認可・取消、応答不明時の予約維持は、[今回の隔離検証](README.md)で確認した。残る確認は実AIへの送信互換性・実図面の読取精度、税等を含む請求総額、対象・回数・費用についての実承認。

## 固定ポリシーの実装と検証

### 送信するJSON Schemaの修正（2026-11-10追加照合）

公式の[Structured Outputs制約](https://platform.claude.com/docs/en/build-with-claude/structured-outputs#json-schema-limitations)を改めて確認。配列の `minItems` は0/1だけに対応し、`maxItems` 等は未対応で、使用すると400となる。元のローカル仕様には座標数を4へ固定する `minItems=4` / `maxItems=4` があるため、そのまま送らない。

`local_trial_policy.py` は送信用schemaからこの2制約だけを外し、4個の整数座標であることを説明文に含める。元のローカルschemaと送信用schemaの両方を固定ポリシーの指紋へ結合。受信後の独立検証では4座標・整数・正の面積・画像内の範囲という制約を維持する。実生成要求での互換性確認は実施していない。

`backend/src/services/local_trial_policy.py` と `backend/tests/test_local_trial_policy.py` を追加。既存の参照専用 `local_trial_contract.py` と大中小計画は変更していない。

- 固定設定全体と期限・モデル取得記録・小計上限を指紋へ結合し、自己再計算した指紋による設定改変も拒否。
- PNGをメモリ内で検証して元bytesのまま要求本文へ直列化。縮小・再符号化・ネットワーク処理なし。1792を超える寸法、動画PNG、非PNG、画像破損、向き補正が必要な画像は拒否。
- 抽出・独立再読・分類ごとに別の固定要求を作る。過去回答を受け取る引数なし。思考込み上限、追加要求なし、標準処理・地域global・構造化出力を固定。
- 応答未完・拒否・追加ツール・重複JSONキー・範囲外の文字位置を拒否。原文・不確かさ・警告を保持し、独立2読の相違を別々の観測のまま返す。数量や人の確認には自動昇格しない。

送信schema追加照合前の実行記録: 以下は外向きネットワークなし、元ソース読み取り専用、既存backend imageによる隔離試験。**92件成功、終了値0、試験部分0.593秒**（当時の新14件を含む）。現在の変更を含む最終検証は、このディレクトリーのREADMEと `independentfinal-result.json` を参照する。

```sh
docker run --rm --network none --read-only --tmpfs /tmp \
  -v /home/syou/Projects/formwork-cad/backend:/app:ro -w /app \
  --entrypoint python formwork-cad-backend:latest -B -m unittest \
  tests.test_local_trial_policy tests.test_local_trial_contract \
  tests.test_local_trial_contract_independent tests.test_trial_size_modes \
  tests.test_trial_size_independent -v
```

初回はPNG検証の順序がPillowの仕様に合わず3件失敗。`verify` 後に再度開いて画素・向きを検査する順序へ修正し、新14件と上記92件が成功した。新ポリシーはAPI・認可・永続予算・送信処理への接続を本担当では変更していない。実応答のモデル一致・usageの課金照合は送信担当側で別に必要。
