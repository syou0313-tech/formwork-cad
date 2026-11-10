# 本番構成の起動手順（docker-compose.prod.yml）

作成 2026-08-03（製品監査 段階5-2）。この文書と `docker-compose.prod.yml` /
`backend/src/config.py` の `REQUIRED_PRODUCTION_SETTINGS` は
`backend/tests/test_ai_config.py::TestProductionEnvCoverage` で突き合わせている。
片方だけ変えるとテストが落ちる（手順書が黙って古くなるのを防ぐため）。

---

## 0. 先に読む: この構成で何が変わったか

2026-07-31 の製品監査時点の本番構成は **db / backend / frontend の3つだけ**だった。
積算（再計算）・AI取込・頁分類はすべて Celery の非同期タスクなので、
**redis と celery-worker が無いこの構成では積算ボタンが永久に終わらない**。
さらに `DEBUG=false` なのに JWT のシークレットが未設定で、そもそも起動できなかった。

2026-08-03 に以下を入れて開発構成と機能等価にした。

| 変更 | 理由 |
|---|---|
| `redis` サービス追加 | Celery のブローカーと進捗共有（ProgressService）。無いとタスクが実行されない |
| `celery-worker` サービス追加 | 積算・AI取込・頁分類の実行体。無いとキューに積まれたまま誰も拾わない |
| `uploads_prod` ボリューム追加（backend と celery-worker で共有） | 図面原本の保管先。無いとコンテナ作り直しで原本が消え、取込タスクが実体を読めない |
| backend の healthcheck を `/api/health` に修正 | 旧設定の `/health` は常に404。backend が永久に healthy にならず frontend が起動しなかった |
| 必須の環境変数を `${VAR:?...}` 化 | 未設定なら起動前に**変数名を名指しして**止まる（固定パスワードで黙って起動しない） |
| `config.py` の本番設定検証 | 開発用の既定値のままなら起動時に「どれを・なぜ・何に」設定するかを出して停止 |

**なぜ逆プロキシと TLS がここに無いか**:
2026-07-29 に「固定ドメインは使わない」と決定済みで、外部公開は ngrok トンネル経由。
URL が起動ごとに変わる運用では証明書を固定できないため、逆プロキシ＋TLS と
DBポートの非公開は「公開方針を固定ドメインへ変えたとき」にだけ着手する
（製品監査 段階5-3。方針が変わるまでこの構成に着手しない、という判断）。

---

## 1. 環境変数を用意する

```bash
cd ~/Projects/formwork-cad
cp .env.prod.example .env.prod
```

`.env.prod` に実値を入れる（`.env.prod` は .gitignore 済み。`.env.prod.example` だけ追跡する）。

| 変数 | 必須 | 用途 | 作り方 |
|---|---|---|---|
| `POSTGRES_PASSWORD` | 必須 | DB のパスワード。`DATABASE_URL` は compose 側でこの値から組み立てる | `openssl rand -hex 16` |
| `JWT_SECRET_KEY` | 必須 | ログイントークンの署名鍵。組織別 Gemini APIキーの暗号鍵もこれから導出（`backend/src/core/crypto.py`） | `openssl rand -hex 32` |
| `CORS_ORIGINS` | 必須 | ブラウザからAPIを呼ぶ配信元（カンマ区切り） | ngrok の URL |
| `GEMINI_API_KEY` | 任意 | 組織登録が無い場合のフォールバック。通常は管理画面から組織ごとに登録する | Google AI Studio |
| `LOG_LEVEL` | 任意 | 既定 `INFO` | — |

注意点:

- `POSTGRES_PASSWORD` は **DBボリュームの初回作成時にだけ**反映される。
  既に `postgres_data_prod` がある状態で変えても Postgres 側は変わらず、接続だけ失敗する。
- `JWT_SECRET_KEY` を変更すると、DB に保存済みの Gemini APIキーは**復号できなくなる**。
  管理画面から再入力が必要（秘密情報なので失効＝安全側の挙動）。
- `CORS_ORIGINS` は ngrok を張り直すたびに変わる。更新したら backend と celery-worker を
  両方再起動する（§4 参照）。

## 2. 起動する

```bash
cd ~/Projects/formwork-cad
docker compose --env-file .env.prod -f docker-compose.prod.yml up -d --build
```

`--env-file .env.prod` を忘れると、compose が**変数名を名指しして**起動前に止まる:

```
required variable POSTGRES_PASSWORD is missing a value: POSTGRES_PASSWORD が未設定です。...
```

起動順は compose が制御する（db / redis が healthy → backend が alembic を流して healthy →
celery-worker と frontend）。celery-worker を backend の後に起動するのは、
`alembic upgrade head` の並行実行で `alembic_version` の作成が競合するのを避けるため。

## 3. 起動できたことの確認（5サービスすべて healthy）

```bash
docker compose --env-file .env.prod -f docker-compose.prod.yml ps
```

`db / redis / backend / celery-worker / frontend` の5つが `Up (healthy)` になること。

積算が実際に流れるか（**ここまで見て初めて「動いた」と言える**）:

```bash
# ワーカーが応答するか
docker compose --env-file .env.prod -f docker-compose.prod.yml \
  exec -T celery-worker celery -A src.celery_app:celery_app inspect ping

# 積算タスクを1件投げて完了まで見る（<project_id> は対象プロジェクト）
docker compose --env-file .env.prod -f docker-compose.prod.yml exec -T backend python -c "
from src.tasks.calculation_tasks import calculate_project_geometries
r = calculate_project_geometries.delay('<project_id>')
print(r.get(timeout=600))"
```

`ps` が healthy でも、ここが返ってこないなら redis / celery-worker の設定を疑う。

## 4. ⚠ コード変更を本番へ反映するときは `up -d --build`（`restart` では入らない）

```bash
docker compose --env-file .env.prod -f docker-compose.prod.yml up -d --build backend celery-worker
```

`--build` で入る Python の依存は、`backend/constraints.txt` が間接依存まで版を固定している
（2026-11-10 追加。固定が無かった時は、再ビルドで入った kombu 5.7.0 が redis-py 5.0.1 を拒否し、
処理担当が起動できなくなった）。依存を上げる手順は同ファイルの冒頭を参照。ビルド後は
`/api/health` だけでなく、処理担当が応答することも確かめる（`/api/health` は DB しか見ない）:

```bash
docker compose --env-file .env.prod -f docker-compose.prod.yml exec backend \
  celery -A src.celery_app:celery_app inspect ping --timeout 5
```

**本番で `restart` を使ってはいけない。ソース修正が1文字も反映されない。**
本番の backend / celery-worker はソースを bind mount しておらず、`backend/Dockerfile` の
`COPY src ./src` で**イメージに焼き込んでいる**（`docker inspect formwork-backend-prod` の
Mounts は `uploads_prod → /app/uploads` の1件だけ）。
`restart` はコンテナを作り直すだけなので、動くのは**古いイメージの中の古いコード**のまま。
「直した・再起動した・直ったはず」で旧コードが動き続ける、という最悪の形になる。

2026-08-04 以前のこの節は「コード変更後は restart」「ビルドが要るのは
requirements.txt / Dockerfile を変えたときだけ」と書いており、**この節自身が
防ごうとしている事故を本番で再生産する誤誘導**だった。

| 構成 | ソースの入り方 | 反映コマンド |
|---|---|---|
| 本番（`docker-compose.prod.yml`） | イメージに `COPY`（bind mount 無し） | `up -d --build backend celery-worker` |
| 開発（`docker-compose.dev.yml`） | `./backend:/app` の bind mount | `restart backend celery-worker` |

```bash
# 開発構成はこちら（bind mount なので restart で入る）
docker compose -f docker-compose.dev.yml restart backend celery-worker
```

**backend だけ反映すると、積算・AI取込・頁分類だけが旧コードのまま動き続ける。**
このプロジェクトで実際に事故った落とし穴で、しかも
**pytest は backend コンテナで直接 import するため全部緑になり、テストでは気づけない**
（2026-07-31 に発生）。

判断に迷ったら「タスク側のコードを触ったか」ではなく **常に両方反映する**。
片方だけ反映して得られる時間より、旧コードで積算が回る損害のほうが大きい。

なお本番は `--build` のたびに backend / celery-worker が同時に起動するが、
`depends_on: backend: service_healthy` が効くのは**初回起動時だけ**で、
`up -d --build` で両方を同時に作り直すと alembic が競合し得る。
新しい migration を含む更新は backend を先に上げてから worker を上げる:

```bash
docker compose --env-file .env.prod -f docker-compose.prod.yml up -d --build backend
docker compose --env-file .env.prod -f docker-compose.prod.yml up -d --build celery-worker
```

## 4-2. 外部へ公開する（ngrok トンネル）

本番構成のサービスは db / redis / backend / celery-worker / frontend の5つで、
**この5つだけでは社外から到達できない**（ホストの 3000 番に出ているだけ）。
公開方針は §0 のとおり ngrok なので、トンネルは別に張る。

開発構成には ngrok サービスが同梱されているが、本番構成では
**`tunnel` プロファイル付きの任意サービス**にしてある。既定の `up -d` では起動せず、
§3 の「5サービスすべて healthy」の判定に影響しない。

```bash
# 1) 認証トークンを .env.prod に入れる（ngrok のダッシュボードで取得）
echo 'NGROK_AUTHTOKEN=<your token>' >> .env.prod

# 2) トンネルを起動する
docker compose --env-file .env.prod -f docker-compose.prod.yml --profile tunnel up -d ngrok

# 3) 払い出された公開URLを取得する
curl -s http://localhost:4040/api/tunnels | python3 -c \
  "import json,sys; print([t['public_url'] for t in json.load(sys.stdin)['tunnels']])"

# 4) その URL を CORS_ORIGINS に入れて backend / celery-worker を作り直す
#    （URL は張り直すたびに変わる。ここを忘れると「ログインはできるのに一部APIがCORSで拒否」）
sed -i "s|^CORS_ORIGINS=.*|CORS_ORIGINS=https://xxxx.ngrok-free.app|" .env.prod
docker compose --env-file .env.prod -f docker-compose.prod.yml up -d backend celery-worker
```

`ngrok.yml`（リポジトリ直下）が転送先を決めている。読み取り専用でマウントするだけなので、
dev と prod で同じ設定を使う。

**2026-08-16 追記: 公開URLは固定済み**（`ngrok.yml` の `domain:` で明示）。
無料アカウントに1本付く予約ドメイン `regular-varsity-reverend.ngrok-free.dev` を使う。
上の「3) 払い出された公開URLを取得する」「URL は張り直すたびに変わる」は
固定前の記述で、今は毎回同じURLになる（`.env.prod` の `CORS_ORIGINS` /
`INVITATION_BASE_URL` も一度入れれば張り替え不要）。
指定したドメインが使えない場合、ngrok は別URLで勝手に上がらず**起動時にエラーで落ちる**。

なお `ngrok.yml` は `.gitignore` 済み（トンネル設定＝端末ローカル）。
端末を移すときは手で作り直す必要がある。

> Origin ヘッダの付かない呼び出し（curl・サーバー間）で発行される招待リンクは
> `INVITATION_BASE_URL` に従う。既定は `http://localhost:3000/invite` で**開けないリンク**に
> なるため、公開URLが決まったら `.env.prod` の `INVITATION_BASE_URL` も合わせて更新する
> （ブラウザからの通常操作では Origin が優先されるので実害は出にくいが、
> 「黙って壊れたリンクを返す」経路なので塞いでおく）。

## 5. 止める・片付ける

```bash
# 止めるだけ（データは残る）
docker compose --env-file .env.prod -f docker-compose.prod.yml down

# ボリュームごと消す（DBと図面原本が消える。復旧はバックアップから）
docker compose --env-file .env.prod -f docker-compose.prod.yml down -v
```

`down -v` は `postgres_data_prod`（部材・数量）と `uploads_prod`（図面原本）を消す。
実行前に **必ず `FORMWORK_ENV=prod` を付けて**バックアップを取ること:

```bash
FORMWORK_ENV=prod ~/Projects/formwork-cad/scripts/db_backup.sh
# → ~/backups/formwork-cad-prod/formwork_prod_<日時>.sql.gz
#   ~/backups/formwork-cad-prod/formwork_uploads_<日時>.tar.gz
echo "EXIT=$?"   # 0 以外なら退避できていない。down -v に進まないこと
```

⚠ **`FORMWORK_ENV` を付けずに実行すると開発DBを退避して
`backup ok(DB): formwork_dev_...` と成功報告する**（2026-08-04 以前はこれしか無く、
本番データを消す直前の唯一の関門が空振りしていた）。
出力されたファイル名が `formwork_prod_` で始まっていることを目で確認する。

復旧手順は `docs/backup-restore.md` §3（同じく本番向けの `$DC` / `$DB` / `$BK` を選ぶ）。
DB は**作り直してから `psql -v ON_ERROR_STOP=1` で流す**。既存DBへそのまま流すと
1件も戻らないのに `exit 0` になる（実測済み・同文書 §3-1 の警告）。

本番を常用するなら、本番ホストの cron にも1本入れる:

```
0 12 * * * FORMWORK_ENV=prod bash ~/Projects/formwork-cad/scripts/db_backup.sh >> ~/backups/formwork-cad-prod/backup.log 2>&1
```

## 6. 開発構成と同時に動かすとき（ポートの衝突）

本番構成は db=5432 / backend=8000 / frontend=3000 をホストへ公開する。
開発構成（5434 / 8800 / 3800）とは衝突しないが、**同じホストで他製品が
5432・8000・3000 を使っていると衝突する**。検証目的で一時的に同居させるときは、
compose ファイルを書き換えず、プロジェクト名を分けたうえで override ファイルで
ポートと**コンテナ名**をずらす。

⚠ 2つの落とし穴（2026-08-04 実測。どちらも「手順どおりにやると詰まる」）:

1. **`ports:` は追記マージされる。** override に `["15432:5432"]` と書いても
   元の `5432:5432` は残り、`Bind for 0.0.0.0:5432 failed: port is already allocated`
   で起動しない。**`!override` タグが要る**。
2. **`container_name` は固定値。** `-p` でプロジェクト名を分けても
   `formwork-db-prod` 等は衝突する。override で明示的に上書きする。

```yaml
# /path/to/override.yml
services:
  db:
    container_name: fwv-db
    ports: !override ["15432:5432"]
  redis:
    container_name: fwv-redis
  backend:
    container_name: fwv-backend
    ports: !override ["18000:8000"]
  celery-worker:
    container_name: fwv-celery
  frontend:
    container_name: fwv-frontend
    ports: !override ["13000:3000"]
```

```bash
docker compose -p fwv --env-file .env.prod \
  -f docker-compose.prod.yml -f /path/to/override.yml up -d --build
# 片付け（-p を必ず付ける）
docker compose -p fwv --env-file .env.prod \
  -f docker-compose.prod.yml -f /path/to/override.yml down -v
```

`-p` を付けずに `down -v` すると**本番側のボリュームを巻き込む**ので、
一時検証では必ずプロジェクト名を指定する。

## 7. 起動しないときの読み方

| 症状 | 原因 | 対処 |
|---|---|---|
| `required variable X is missing a value` | `.env.prod` 未指定 or 変数未設定 | §1・§2 |
| backend が起動直後に落ちる／`[起動中止] 設定の検証に失敗しました` | 本番設定が既定値のまま | ログに出る変数名をすべて設定して再起動 |
| backend が `starting` のまま healthy にならない | DB 未起動・alembic 失敗 | `logs backend` で alembic の出力を見る |
| 積算ボタンが終わらない | celery-worker が居ない／`REDIS_URL` 不一致 | `ps` で celery-worker、`inspect ping` で応答を確認 |
| 図面が「実体ファイルが見つかりません」 | uploads ボリューム未共有 | backend と celery-worker が同じ `uploads_prod` を見ているか確認 |
| ログインできるのに一部APIが CORS で拒否 | ngrok の URL 変更 | `CORS_ORIGINS` を更新して §4 の再起動 |
