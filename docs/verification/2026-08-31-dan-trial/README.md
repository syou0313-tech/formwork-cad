# 檀社長試用 preflight（2026-08-31）

試用前に機械確認できる条件と、人の確認が必要な条件を混ぜないためのread-only検査です。
`preflight.py`はログイン、外部AI呼び出し、DB更新、アカウント変更を行いません。
結果にもメールアドレス、ユーザー/組織UUID、公開URL、APIキー、暗号文を保存しません。

## 実行

対象メールをshell historyや結果へ残さないよう、対話入力からlower-case SHA-256だけを作ります。

```bash
account_hash="$(python3 -c 'import getpass,hashlib; value=getpass.getpass("account email: ").strip().lower(); print(hashlib.sha256(value.encode()).hexdigest())')"
python3 docs/verification/2026-08-31-dan-trial/preflight.py \
  --account-email-sha256 "$account_hash" \
  --run-focused-tests \
  --run-verifier \
  --output docs/verification/2026-08-31-dan-trial/preflight-latest.json
unset account_hash
```

結果JSONは判定にかかわらず先に保存します。終了コードは`READY`または
`READY_WITH_WARNINGS`なら0、`BLOCKED`なら1です。したがって自動実行側は、終了コード1を
script障害と決めつけず、保存された`overall_status`と各checkを確認してください。

外部公開URLは既定ではアクセスしません。確認する時だけ`--public-url`を付けます。URL値は
結果JSONへ保存しません。

```bash
python3 docs/verification/2026-08-31-dan-trial/preflight.py \
  --account-email-sha256 "$account_hash" \
  --public-url 'https://確認対象のURL/' \
  --output docs/verification/2026-08-31-dan-trial/preflight-latest.json
```

## 検査内容

- Composeのdb / redis / backend / celery-worker / frontend / ngrok状態とhealth
- ローカルbackend health、Celery pong、Alembic current=head
- 対象アカウントが1件・有効・試用可能roleで、所属組織も有効か
- backend/workerの選択中AI提供元（Gemini/Anthropic）と、対象組織の対応する暗号化設定の有無
- 組織設定がない場合は、両コンテナの環境設定の存在とAnthropic環境設定の有効期限
- 単価行数と正の単価数。正の単価0なら数量試用はWARN、金額を約束する配布はBLOCKER
- 顧客向けPDFのページ/A4/サイズ/本文/HTML・rendererより新しいか
- 試用ガイドの担当・連絡先・URLがテンプレートのままならBLOCKER
- オプションで大判JWW集中テストと固定364部材のタイル統合verifier

`BLOCKED`は未入力や未確認事項を隠さない判定で、開発作業を止める意味ではありません。
BLOCKERを解消するまで、檀社長への実配布や金額の約束をしないという意味です。

### AI設定の判定（2026-10-04更新）

結果形式は`schema_version: 2`です。旧`gemini_key_configured`は`ai_configuration`へ、
旧`live_gemini`は`live_ai`へ変更しました。保存済みの8月31日のJSONは当時の証跡として保持します。
既定出力は`preflight-latest.json`へ変更しています。過去の`preflight-result.json`へ出力しないでください。

- 組織・アカウントが特定できない、提供元を取得できない、backendとworkerで提供元が違う、
  選択中の提供元の組織設定が複数件ある場合はBLOCKERです。
- 組織の暗号化設定が1件ある場合は`source: organization_unverified`・WARNです。
  復号は行わないため、組織キーが使用できるか、復号不能で環境設定へfallbackするかは未確認です。
  使われるか分からない環境キーの期限を組織キーへ適用しません。
- 組織設定がない場合は環境設定を確認します。いずれかのコンテナでキーが未設定、
  Anthropicの環境キーが期限切れ、期限の形式が不正（タイムゾーンなしを含む）ならBLOCKERです。
  Anthropicの期限未設定はWARN、GeminiにはAnthropicの期限を適用しません。
- コンテナ内で既存`settings`を新たに読み込み、提供元・存在の真偽・期限状態だけを返します。
  キー本体・キー断片・暗号文は出力せず、組織設定の復号も行いません。
  既存backend/workerプロセスの保持値、両者のキーの同一性、キーの有効性・接続可否は証明しません。
- `READY_WITH_WARNINGS`・終了0は自動確認範囲の判定です。AI接続や実図面での試用完走を保証しません。

組織情報と単価の照会は、`READ ONLY`トランザクションで件数・状態だけを返します。

## 自動実行しない項目

次は結果へ`NOT_RUN`として必ず残します。

- live AI呼び出し（Gemini/Anthropic）
- 認証browser smoke（`last_login_at`やtokenを変えるため）
- 檀社長の実端末でのExcel保存・開封
- 機密の大判実JWWを使うlive AI精度確認

したがって、`tiled_merge_verifier=PASS`でも「AIが実図から364件を認識した」とは言えません。
検証対象は固定正解を入力した後の座標変換・重複統合です。

## CLI契約の回帰テスト

リポジトリをread-only mountしたbackend imageで、verifierのSHA不一致を`python -O`でも
fail-closedにする契約と、preflightの終了コード契約を確認します。Docker、DB、外部APIを
テスト内部から呼びません。

```bash
docker run --rm --network none --read-only --tmpfs /tmp:rw,nosuid,nodev,size=64m --entrypoint python \
  -e PYTHONPATH=/workspace/backend \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  formwork-cad-backend:latest \
  -m pytest -q -p no:cacheprovider \
  /workspace/docs/verification/2026-08-31-dan-trial/test_verification_contracts.py \
  /workspace/docs/verification/2026-08-31-dan-trial/test_preflight_ai.py
```

## 現在の記録

`preflight-result.json`はこの環境でread-only実行した結果です。担当・連絡先・配布URLが
テンプレートのまま、または正の単価が無い場合は、試用ガイドPDFが生成済みでも配布readyとは
扱いません。本人ログイン、実AI、実端末Excelの確認も行っていません。
