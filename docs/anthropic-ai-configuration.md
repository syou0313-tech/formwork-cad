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
