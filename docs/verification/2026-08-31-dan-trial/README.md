# 檀社長試用 preflight（2026-08-31）

試用前に機械確認できる条件と、人の確認が必要な条件を混ぜないためのread-only検査です。
`preflight.py`はログイン、Gemini呼び出し、DB更新、アカウント変更を行いません。
結果にもメールアドレス、ユーザー/組織UUID、公開URL、APIキー、暗号文を保存しません。

## 実行

対象メールをshell historyや結果へ残さないよう、対話入力からlower-case SHA-256だけを作ります。

```bash
account_hash="$(python3 -c 'import getpass,hashlib; value=getpass.getpass("account email: ").strip().lower(); print(hashlib.sha256(value.encode()).hexdigest())')"
python3 docs/verification/2026-08-31-dan-trial/preflight.py \
  --account-email-sha256 "$account_hash" \
  --run-focused-tests \
  --run-verifier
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
  --public-url 'https://確認対象のURL/'
```

## 検査内容

- Composeのdb / redis / backend / celery-worker / frontend / ngrok状態とhealth
- ローカルbackend health、Celery pong、Alembic current=head
- 対象アカウントが1件・有効・試用可能roleで、所属組織も有効か
- 対象組織に暗号化Gemini設定が存在するか（値や接続可否は読まない）
- 単価行数と正の単価数。正の単価0なら数量試用はWARN、金額を約束する配布はBLOCKER
- 顧客向けPDFのページ/A4/サイズ/本文/HTML・rendererより新しいか
- 試用ガイドの担当・連絡先・URLがテンプレートのままならBLOCKER
- オプションで大判JWW集中テストと固定364部材のタイル統合verifier

`BLOCKED`は未入力や未確認事項を隠さない判定で、開発作業を止める意味ではありません。
BLOCKERを解消するまで、檀社長への実配布や金額の約束をしないという意味です。

## 自動実行しない項目

次は結果へ`NOT_RUN`として必ず残します。

- live Gemini呼び出し
- 認証browser smoke（`last_login_at`やtokenを変えるため）
- 檀社長の実端末でのExcel保存・開封
- 機密の大判実JWWを使うlive AI精度確認

したがって、`tiled_merge_verifier=PASS`でも「Geminiが実図から364件を認識した」とは言えません。
検証対象は固定正解を入力した後の座標変換・重複統合です。

## CLI契約の回帰テスト

リポジトリをread-only mountしたbackend imageで、verifierのSHA不一致を`python -O`でも
fail-closedにする契約と、preflightの終了コード契約を確認します。Docker、DB、外部APIを
テスト内部から呼びません。

```bash
docker run --rm --entrypoint python \
  -e PYTHONPATH=/workspace/backend \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  formwork-cad-backend:latest \
  -m pytest -q -p no:cacheprovider \
  /workspace/docs/verification/2026-08-31-dan-trial/test_verification_contracts.py
```

## 現在の記録

`preflight-result.json`はこの環境でread-only実行した結果です。担当・連絡先・配布URLが
テンプレートのまま、または正の単価が無い場合は、試用ガイドPDFが生成済みでも配布readyとは
扱いません。本人ログイン、実Gemini、実端末Excelの確認も行っていません。
