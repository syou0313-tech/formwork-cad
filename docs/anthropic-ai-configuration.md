# Claudeによる図面解析（2026-09-30）

現在の公開用devスタックはAnthropicを使用する。

| 処理 | 既定モデル | effort |
|---|---|---|
| 部材・寸法表・全頁通り芯・タイルの読み取り | `claude-fable-5-1` | high |
| 頁分類 | `claude-sonnet-5-5` | medium |

モデル一覧APIで両モデルの利用可能性を確認し、合成図面で実呼出し済み。
一般的な推奨モデルのOpus 5.5も利用可能だが、部材・寸法の抽出では精度を優先して
Fable 5.1を選択した。Anthropicの[モデル一覧](https://platform.claude.com/docs/en/models/overview)参照。

## キーと設定の解決

- 環境設定: `backend/.env.anthropic`（権限600、GitとDockerビルド対象外）。
  dev Composeからbackendとcelery-workerだけに読み込む。
- キー: 組織の`anthropic_api_key`（既存Fernet暗号化保存）→`ANTHROPIC_API_KEY`。
- モデル: 組織の`anthropic_model_pro`/`anthropic_model_flash`→環境変数→上記既定。
- ハードコードされた実キーは追加していない。Geminiの組織別キー・モデルは流用しない。
- 期限: `ANTHROPIC_API_KEY_EXPIRES_AT=2026-10-30T15:43:00+09:00`。
  環境キー使用時に管理画面へ表示し、期限経過後は解析を停止して更新を促す。
  管理画面で登録した別キーに旧期限を持ち越さない。
- 本番Composeを使う場合は専用の本番環境設定に`AI_PROVIDER`と`ANTHROPIC_*`を設定する。
  本セッションの稼働先はdevスタックであり、prodスタックを起動したという意味ではない。

更新は管理画面のAI設定から行うか、秘密設定を更新してbackendとcelery-workerを再作成する。
環境変数変更は`restart`だけでは反映されない:

```sh
docker compose -f docker-compose.dev.yml up -d --no-deps backend celery-worker
```

## 応答と既存の取込検証

応答はstreamingで受け、thinkingブロックを解析データへ混ぜない。
認証エラー、途中終了、トークン切れ、拒否、不正JSON、スキーマ不一致は失敗として返す。
429/529は最大3回再試行し、別の低精度モデルへ自動で切り替えない。
8000pxを超える画像は縦横比を保って縮小する。正規化bboxの座標系は維持する。
複雑な既存部材スキーマはClaudeの構造化出力制限を超えるためプロンプトに指定し、
受信後に必須項目・型・有限数を検証する。取込ゲート、重複統合、DB書込境界は既存処理を使う。

合成画像で実呼出しを確認する（API利用が発生する。実図面・DB更新なし）:

```sh
docker exec formwork-backend-dev python scripts/verify_anthropic_connection.py
```

実案件の全364部材の認識精度は、この疎通確認だけでは保証しない。

## 費用の上限（2026-11-25・W2-b・`services/ai_spend.py`）

通常の取込（頁の判定・断面リスト・伏図の単頁と一括）は、送る前に「その要求の最大の額」を取り置き、応答の使用量で実額に置き換える。
足して上限を超える要求は送らない。結果が分からない要求（途中で切れた等）は最大の額のまま数える。断られた要求・つながらなかった要求は 0。

| 段 | 設定 | 既定（米ドル） | 実測 |
|---|---|---|---|
| 1 回の要求 | `AI_COST_LIMIT_REQUEST_USD` | 12 | 伏図の 1 要求 最大 3.3（最大の額は出力の上限いっぱいと入力で 7〜11） |
| 1 頁 | `AI_COST_LIMIT_PAGE_USD` | 25 | 伏図 1 頁 2〜5（切れた 1 回の後の読み直しまで入る額） |
| 1 回の取込 | `AI_COST_LIMIT_IMPORT_USD` | 70 | 構造図 14 頁 22.2 |
| 1 日（会社全体・日本時間） | `AI_COST_LIMIT_ORG_DAY_USD` | 100 | 2 案件を 1 回ずつ 約 33 |

- 会社ごとの値は管理画面「AI」の「AI の費用と上限」（`/api/admin/ai-cost`・管理者だけ）。「今日の上限を 1 日分増やす」は今日だけ。
- 止めた頁は失敗（`E_AI_COST_LIMIT`・`stop_reason=cost_limit`）として残り、管理者が「止めた頁の続きを読み取る」を押すと、止めた段の上限を 1 回分増やして、止めた頁だけを新しい一括取込で読む（費用は同じ取込の合計として数える。断面リストを止めた時は伏図も読まずに止める。止めた後に図面・階・まだの階の部材が変わった時は、続けずに選び直す。`POST /api/projects/{id}/imports/{task}/continue`）。都度読み込んだ図面（保管していない）は続けられない。
- 記録は `background_tasks` に 1 要求 1 行（名前 `ai-spend-<組織>`）、増やした記録は `ai-spend-grant-<組織>`。案件を消しても残る。額は使用量 × 定価（`RATES`・2026-11-24 の公式の料金）の計算値で、請求書の額ではない。表に無いモデルは一番高い単価で数える。
- 働かない所: Gemini（単価の表が無い。画面に出る）・承認つきの試読（別の台帳）・`docs/verification` の道具が直に呼ぶ時。
