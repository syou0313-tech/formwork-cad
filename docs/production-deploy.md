# 本番構成の起動手順（docker-compose.prod.yml）

作成 2026-08-03（製品監査 段階5-2）。この文書と `docker-compose.prod.yml` /
`backend/src/config.py` の `REQUIRED_PRODUCTION_SETTINGS` は
`backend/tests/test_ai_config.py::TestProductionEnvCoverage` で突き合わせている。
片方だけ変えるとテストが落ちる（手順書が黙って古くなるのを防ぐため）。

**公開中の開発構成で鍵を交換する手順は第8節。** 同節では、G6の設定変更用の
反映手順を先に予行し、翔さんが保守時間内に実行する。以下の旧本番構成の一括起動例を
公開中の開発構成へ転用しない。

**WSL 停止を Windows 側から見張る準備・登録・解除・停止訓練は第9節。**
道具の試験と、実際の登録・立ち会い訓練を分けて記録する。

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
| `JWT_SECRET_KEY` | 必須 | ログイントークンの署名鍵。交換すると全員が再ログイン | `openssl rand -hex 32` |
| `SECRET_ENCRYPTION_KEY` | 移行中は任意 | DB内の組織設定の暗号鍵。空の間だけ署名鍵へ戻る。配信方法・移行順は第8節 | 署名とは別に `openssl rand -hex 32` |
| `CORS_ORIGINS` | 必須 | ブラウザからAPIを呼ぶ配信元（カンマ区切り） | ngrok の URL |
| `GEMINI_API_KEY` | 任意 | 組織登録が無い場合のフォールバック。通常は管理画面から組織ごとに登録する | Google AI Studio |
| `LOG_LEVEL` | 任意 | 既定 `INFO` | — |

注意点:

- `POSTGRES_PASSWORD` は **DBボリュームの初回作成時にだけ**反映される。
  既に `postgres_data_prod` がある状態で変えても Postgres 側は変わらず、接続だけ失敗する。
- `SECRET_ENCRYPTION_KEY` が空のまま `JWT_SECRET_KEY` を変更すると、保存済みの
  組織設定を復号できなくなる。先に第8節の分離・照合を行う。再入力で済ませない。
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

## 8. 署名鍵と保存値の暗号鍵を分けて交換する（翔さんの実行用）

G7・W10、完成の条件4の下準備。**鍵の生成・入力・実際の交換は翔さんが行う。**
G7では運用鍵を作成せず、公開環境を操作していない。以下は実行手順であり、交換済みの記録ではない。
G4の失効・更新用通行証のハッシュ保存、G6の本番設定検査を含む版へ統合して使う。
G6のDEBUG切替だけを先に行う場合は、署名鍵を交換せず、G6の手順に従う。

### 8.1 対象と設定

| 設定・保存先 | 役割・移行時の注意 |
|---|---|
| `JWT_SECRET_KEY` | アクセス用・更新用の通行証の署名と検証。現用の1鍵だけを受け付ける。古い鍵を受け付ける猶予は設けない |
| `SECRET_ENCRYPTION_KEY` | `organization_settings.value_encrypted` の暗号化・復号。AIキーだけでなく同じ表のモデル名なども対象。値の導出方法・暗号文の形式は旧版と同じ |
| 暗号用設定が空 | 従来どおり `JWT_SECRET_KEY` を使う。移行期間の互換用。署名を交換する前に必ず分離する |
| 暗号用設定が明示済み | その鍵だけを使う。復号に失敗しても署名鍵は試さない。旧・新が混在する状態で製品を起動しない |
| 開発構成の置き場所 | `backend/.env.keys.local` に上記2設定だけを置く。APIと処理担当へ同じファイルを渡す。ファイル未作成でも旧構成は起動可能。既存の `.gitignore` と `backend/.dockerignore` の対象。権限600 |
| 読込みの優先順位 | Composeの `environment` → `env_file`（後のファイル）→ アプリが読む `/app/.env` → 既定値。鍵ファイルは `.env.anthropic` より後。署名鍵を別の `environment` に重複指定しない |
| 旧本番構成を使う場合 | `.env.prod` の同じ名前で管理し、API・処理担当の `environment` に `SECRET_ENCRYPTION_KEY` を渡す設定を別途用意して予行する。現行の `docker-compose.prod.yml` は追加設定を自動では渡さない。開発構成用の鍵ファイルとも混用しない |

`DEBUG=false` では署名鍵の空・既知の開発用文字列・32文字未満を拒否する。
暗号用設定は空を許し、明示時は空白だけ・既知の開発用文字列・前後の空白を除いて32文字未満を拒否する。
一時的に旧署名鍵を暗号用へ固定するため、同値の検査は行わない。最終状態は独立した2鍵にする。
これらの検査は乱数の質や保存済みの全行の復号を保証しない。後者は交換用の道具で照合する。
現用鍵が弱い場合は、弱い旧鍵を暗号用へ固定したままDEBUG=falseにしない。
停止中に保存値の再暗号化と新しい署名の設定まで済ませてからG6の設定へ切り替える。

### 8.2 鍵の用意（命令の形のみ。この文書の作成時には実行していない）

翔さんの非公開端末で実行する。端末の追跡出力を切り、既存ファイルを上書きしない。
同じ生成結果を2設定へ入れない。値をチャット・報告・スクリーンショットへ載せない。

```bash
set +x
umask 077
install -d -m 700 "$HOME/.config/formwork-cad/key-rotation"
(set -C; openssl rand -hex 32 > "$HOME/.config/formwork-cad/key-rotation/signing.next")
(set -C; openssl rand -hex 32 > "$HOME/.config/formwork-cad/key-rotation/encryption.next")
```

生成した値を表示せず、ローカルの秘密情報の編集手段で `backend/.env.keys.local` の
`JWT_SECRET_KEY` と `SECRET_ENCRYPTION_KEY` にそれぞれ入力する。**稼働中のファイルはまだ変えない。**
新設定の候補は別の非公開ファイルに用意し、停止中に配置する。
現在有効な署名鍵、暗号鍵（未分離なら現在の署名鍵）、設定ファイルも権限600で別途保管する。
設定元が複数ある場合は実効値を内部で照合し、一致・不一致だけを記録する。値を表示する `env`、
環境変数全体の `docker inspect`、展開済みの `docker compose config` の出力は使わない。

交換の道具専用に、リポジトリ外の
`$HOME/.config/formwork-cad/key-rotation/rotation.env`（権限600）へ次の**名前**を用意する。
値は翔さんが入力する。アプリ用の設定ファイルや通常のコンテナへこの3変数を配らない。

| 名前 | 入れる内容 |
|---|---|
| `ROTATION_DATABASE_URL` | 今回の対象DB。初回の予行は必ず隔離DB。アプリのDB設定への自動の戻りは無い |
| `ROTATION_OLD_KEY` | 現在の保存値を読める暗号鍵。未分離なら交換前の署名鍵。弱い旧値も移行元として読める |
| `ROTATION_NEW_KEY` | 新しい暗号鍵。署名用の新鍵とは別。空・開発既定・短い値・旧鍵との同値を拒否する |

### 8.3 予行から切替までの順番

1. 幹でG4・G6・G7を統合して必須試験を通す。G6で指摘したとおり、現在の
   `docs/verification/c7-deploy-prep/c7_deploy.py` は設定変更の再作成に未対応。
   **幹で同じ道具に限定再作成・設定の退避と戻し・以下の暗号交換の段を組み込み、隔離で予行してから実施する。**
   拒否検査を外したり、公開で手動のcompose操作を代用したりしない。
2. 公開の控えを隔離DBへ戻し、承認された運用鍵を非表示で渡して予行する。AIへの通信は不要。
   全行が復号でき、`source_count + target_count = total = verified` であることを確認する。
   旧鍵と新鍵のどちらでも読めない行が1件でもあれば書き込まず終了する。原本と現用の設定を再確認する。
3. 隔離で `--apply --expected-count <予行のtotal>` → 再度予行 → `--rollback` の予行・実行を行い、
   新鍵で全行読めること、もう一度実行すると変更0件になること、旧鍵に戻せることを確認する。
   G7の自動試験は合成データなので、現用DBの件数・値が読めることはこの段で別途確かめる。
4. 直近10分の利用がなく処理担当の実行中・予約・予定が0であることを確認する。
   DB・図面を既存の道具で退避し、暗号鍵との組、現用コード・イメージID・移行版・設定を非公開で控える。
   確認用アカウントの交換前の通行証も、値をログへ出さず、401の確認用に端末内で保持する。
5. 予行済みの反映用の道具でAPIの受付を止め、待ち0を再確認して処理担当を止める。
   **以後、両方を停止したまま**、対象DBでも予行を行い件数を記録する。
   DBの表ロックは道具の取引中だけであり、止めていない処理担当の後からの旧鍵書込みまでは防げない。
6. 暗号鍵を交換する場合は同じ環境変数で `--apply --expected-count <直前のtotal>` を実行する。
   再度予行して `source_count=0`、`target_count=total=verified` を確認する。
   署名だけを先に交換する場合は、旧暗号鍵を `SECRET_ENCRYPTION_KEY` へ固定する。
   既存の暗号文をそのまま読めることを先に確認し、未設定のまま署名を替えない。
7. 暗号交換後は新暗号鍵と新署名鍵の候補設定を配置する。APIと処理担当へ同じ値を渡す。
   `env_file` の変更は `restart` では反映されない。検証済みイメージでAPIだけを再作成し、
   健全性を確認してから処理担当だけを再作成する段を反映用の道具から実行する。
   DB・Redis・画面・中継は作り直さない。新しいDB移行はG7には無い。
8. 第8.5節の確認を行う。成功後、作業用環境変数を解除し、運用の秘密情報は所定の非公開保管先へ戻す。
   旧暗号鍵は、その鍵で暗号化したDBの控えが残る間は保持する。旧署名鍵は運用へ再設定しない。

移行用の命令は、依存が揃い、上記3環境変数が既に渡された隔離実行環境では次の形。
ラッパーは `rotation.env` を自分で読まない。通常は下の `docker --env-file` の例を使い、
ホストへ依存を追加しない。書込みの指定が無い場合は予行。`--rollback` だけの場合も書き込まない。

```bash
bash scripts/rotate_encryption_key.sh --dry-run
bash scripts/rotate_encryption_key.sh --apply --expected-count <予行のtotal>
bash scripts/rotate_encryption_key.sh --dry-run
```

コンテナで実行する場合の形（対象の網・ソース・検証済みイメージIDは反映用の道具が選ぶ）。
接続先と鍵をコマンドラインへ展開しない。`--entrypoint python` によりDB移行などの起動処理は走らせない。
公開への実行は上記の停止・退避・隔離予行を済ませた翔さんの作業に限る。

```bash
docker run --rm --pull never --network "$rotation_network" \
  --env-file "$HOME/.config/formwork-cad/key-rotation/rotation.env" \
  --mount "type=bind,source=$rotation_source/backend,target=/app,readonly" \
  --workdir /app --entrypoint python "$rotation_image" \
  -m src.core.key_rotation --dry-run
```

同じ形の末尾だけを `--apply --expected-count <予行のtotal>` に替える。
出力は処理の種類と件数だけ。成功は終了値0、設定不備・件数不一致・復号失敗・DB失敗は2、
手動中断は130。表の書込みロックを5秒以内に取れなければ終了する。エラーの詳細を鍵やSQL値と一緒に出さない。

### 8.4 中断と戻し方

交換は全行の検査・書込み・読み直しを1つの取引で行う。確定前の強制終了はDBが巻き戻す。
確定した直後に結果を受け取れなくても、同じ向きで予行すると交換済み件数が分かる。
新鍵で読める行は書き換えないので、同じ命令を再実行しても二重暗号化しない。
旧・新どちらでも読めない行や件数不一致は、全体を変更せず停止する。

暗号の交換を戻す場合は、APIと処理担当を停止したまま、同じ3環境変数で次を実行する。
新・旧鍵の値を入れ替えて入力し直す必要はない。

```bash
bash scripts/rotate_encryption_key.sh --rollback --dry-run
bash scripts/rotate_encryption_key.sh --rollback --apply --expected-count <予行のtotal>
bash scripts/rotate_encryption_key.sh --rollback --dry-run
```

戻した向きでも `source_count=0`、`target_count=total=verified` を確認する。
`SECRET_ENCRYPTION_KEY` を旧暗号鍵へ戻し、分離対応済みのコードと新しい署名鍵を維持して再作成する。
旧暗号鍵が弱くDEBUG=falseの検査に通らない場合は、無理に起動せず、新暗号鍵へ再交換して復旧する。
**署名鍵を古い値へ戻すと、期限とG4の世代が有効な古い通行証が再び通るため、自動で戻さない。**
G7より前のコードへの降格はこの暗号交換の戻しとは別の判断になる。
暗号文破損等で逆交換できない場合は、[復元の手順](backup-restore.md)でDBの控えと対応する暗号鍵を組で戻す。
保守後の書込みがあれば失われるので、復元の影響と利用者の作業を確認してから判断する。

### 8.5 利用者に見える変化・事後確認・時間

- 署名を交換すると全員がログインし直す。次のAPI要求が401になり、更新用の通行証も401になる。
  既存の共通クライアントは「セッションが切れました。再ログインしてください。」を表示して
  `/login?redirect=...` へ移る。通信しないまま開いている画面への即時通知は行わない。
- 新しいログインが成功し、案件一覧が開けること、交換前のアクセス用・更新用の両方が401であることを確認する。
  通行証のハッシュ保存やログアウト時のG4の世代確認は維持する。通行証の値は記録しない。
- APIの健全性・処理担当の応答・同じ設定ファイルの使用・移行版が不変であることを確認する。
  新暗号鍵での `target_count=total=verified` と旧鍵の `source_count=0` を事後予行の記録に残す。
  AIキーの文字列をAPIから取得したり、外部AIを呼んだりする必要はない。
- G6も同じ窓で適用する場合は、両方のDEBUG=false、CookieのSecure、資料3経路が404、
  設定した配信元だけを許すことも確認する。公開HTTPS画面で再ログイン案内を実確認する段は幹へ引き継ぐ。
- 停止時間は暫定で3〜5分に、実DBの予行で測った交換時間を加える（推測）。G6の以前の記録では
  隔離の再起動から認証確認まで約16〜17秒。G7では公開の再作成時間や実DBの暗号交換時間を測っていない。
  合成4行の自動試験の所要時間を公開の停止時間には使わず、幹の隔離予行で保守枠を確定する。

## 9. WSL 停止を Windows 側から見張る（登録は翔さん・秘書室の実行用）

`scripts/windows_watch.ps1` は1回確認して終了する Windows PowerShell 5.1 用の道具。
この手順の作成時にはタスクを登録していない。実行試験と残る制約は
[検証記録](verification/c7-deploy-prep/windows-watch/README.md)を参照する。
WSL 内の既存の `scripts/ngrok_url_check.sh`（15分毎・処理担当も確認）は残す。

### 9.1 どこまで気づけるか

| 止まり方 | WSL 内の既存の見張り | 今回の Windows 側の道具 |
|---|---|---|
| WSL が停止、Windows は動作中・対象利用者はログイン中 | 見張り自身も止まる | WSL の稼働一覧と公開先への応答で検知 |
| PC の電源断・スリープ中 | 実行できない | 実行できない。復帰・対象利用者のログイン後から確認 |
| Windows 再起動後、対象利用者が未ログイン | 実行できない場合がある | この登録方法では実行しない |
| 中継だけ、画面だけ、API・DB のいずれかが停止 | 公開先の失敗を検知 | 公開先の画面 HTTP 200 と `/api/health` の正常な本文で検知 |
| 処理担当・仲介だけ停止、画面と健康確認は正常 | 処理担当への応答確認で検知 | 判定できない。既存の見張りで補う |

間隔の推奨は5分、不調が連続2回で通知。Windows とタスクが動いている前提で、
停止から概ね5〜10分と通信の待ち時間がかかる（設計値。実際の停止では未測定）。
PC ごとの停止を停止中に知るには別の機械が必要で、今回の対象に含めない。

### 9.2 Windows のローカルドライブに置いて設定する

**道具・設定・状態は `C:\Users\…` のような Windows のローカルドライブに置く。**
`\\wsl.localhost\…`・`\\wsl$\…` をタスクの参照先・作業フォルダにしない。
WSL の共有へのアクセス自体が WSL を起こし得るうえ、今回の PC の
`CurrentUser = RemoteSigned` では、共有上の署名なしスクリプトが実行を拒否された。
ローカルの一時フォルダで試験するのも同じ理由。日本語を含む `.ps1` は
**BOM 付き UTF-8** を保つ。実行ポリシーの変更・`-ExecutionPolicy Bypass`・
`Unblock-File` はこの手順では使わない。ローカルでも拒否されたら登録せず記録する。

対象の WSL を所有する利用者の **Windows PowerShell** で、承認された登録時に実行する。
管理者への昇格、SYSTEM での実行、パスワードの保存は不要な構成とする。
以下の `$source` は、承認された版を Windows ローカルへ受け渡したフォルダに置き換える。
既存の配置は上書きしない。更新時は先に第9.4節でタスクを無効にし、設定と状態を控える。

```powershell
$ErrorActionPreference = 'Stop'
$source = 'C:\PATH\TO\APPROVED\scripts'
$watchRoot = Join-Path $env:LOCALAPPDATA 'formwork-cad-watch'
if (Test-Path -LiteralPath $watchRoot) { throw '既存の配置を確認してください。自動では上書きしません。' }
New-Item -ItemType Directory -Path $watchRoot | Out-Null
Copy-Item -LiteralPath (Join-Path $source 'windows_watch.ps1') -Destination $watchRoot
Copy-Item -LiteralPath (Join-Path $source 'windows_watch.example.json') -Destination (Join-Path $watchRoot 'config.json')
notepad.exe (Join-Path $watchRoot 'config.json')
```

[設定例](../scripts/windows_watch.example.json)の仮の値を実際の値へ替える。
実際の公開 URL をリポジトリ、タスクの引数、報告書へ書かない。

| 設定 | 意味・既定 |
|---|---|
| `PublicUrl` | 公開先の `https://ホスト名`。認証情報・パス・問い合わせ文字列を入れない。試験だけ `http://127.0.0.1:ポート` を許す |
| `Distribution` | `wsl.exe --list --quiet` で確かめた登録名。例の `Ubuntu` が自分の登録名と同じか確認 |
| `AlertDirectory` | 実際のダウンロードフォルダの絶対パス。既存のローカルフォルダを指定。移動済みならその場所を指定 |
| `StateDirectory` | 見張り専用の状態保存先。ローカルの `formwork-cad-watch\state` を推奨。別の設定と共有しない |
| `AutoStartWsl` | `false` が既定。`true` は、停止を確かめた時だけ一連の不調につき1回起動を試す |
| `FailureThreshold` | 既定2、整数1〜12。WSL・画面・健康確認のどれかの不調が連続した回数 |
| `TimeoutSeconds` | HTTP 1要求の待ち時間。既定10、整数1〜30。画面と健康確認の2要求 |

JSON のパス区切りは `\\` と書く。環境変数は展開しない。
WSL やネットワークへのリンク・割り当てドライブは置き場に使わない。
自動起動は最初は `false` のままにする。WSL の登録名が無い・照会できない時は「不明」とし、
`true` でも起動しない。意図的な保守停止では先にタスクを無効にする。

任意起動が行うのは `wsl.exe --distribution <登録名> --exec /bin/true` だけ。
`docker compose up` やコンテナの作り直しは行わない。
G8 の読取では systemd と Docker 自動起動が有効で、6サービスは `restart: unless-stopped`。
実際の WSL 再起動後の稼働継続・順序は第9.5節の訓練で確認する。
意図して止めたコンテナは自動で戻るとみなさない。起動命令の成功だけでは通知を消さない。

### 9.3 手動で確認してから登録する

公開先への手動確認は、登録が承認された時に実施する。このステップの開発試験では行わない。
設定を保存後、同じ Windows PowerShell で次を実行する。

```powershell
$watchRoot = Join-Path $env:LOCALAPPDATA 'formwork-cad-watch'
$watchScript = Join-Path $watchRoot 'windows_watch.ps1'
$watchConfig = Join-Path $watchRoot 'config.json'
$powerShell = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
& $powerShell -NoProfile -NonInteractive -File $watchScript -ConfigPath $watchConfig
$LASTEXITCODE
```

終了値 **0＝正常、1＝不調（通知の連続回数に達する前も1）、2＝見張り自体を実行できない**。
標準出力の JSON に `WslState`・HTTP応答・`AlertAction`・`WakeResult` を出す。
2の場合は設定、状態ファイル、通知先の書込権限、二重実行を調べる。
状態が壊れた時は通知を消さず停止する。控えを取って原因を確認してから状態を作り直す。
状態を消すと通知履歴と自動起動の1回制限もリセットされるので、無断で消さない。

正常に確認できてから次を実行する。5分毎とログオン時に同じ1回確認を行う。
他のタスクと同名なら停止し、`-Force` で上書きしない。

```powershell
$ErrorActionPreference = 'Stop'
$taskName = 'FormworkCadWindowsWatch'
$watchRoot = Join-Path $env:LOCALAPPDATA 'formwork-cad-watch'
$watchScript = Join-Path $watchRoot 'windows_watch.ps1'
$watchConfig = Join-Path $watchRoot 'config.json'
$powerShell = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
if (Get-ScheduledTask | Where-Object { $_.TaskPath -eq '\' -and $_.TaskName -eq $taskName }) {
    throw '同名のタスクがあります。内容を確認してください。'
}
$arguments = '-NoProfile -NonInteractive -File "{0}" -ConfigPath "{1}"' -f $watchScript, $watchConfig
$action = New-ScheduledTaskAction -Execute $powerShell -Argument $arguments -WorkingDirectory $watchRoot
$repeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$definition = New-ScheduledTask -Action $action -Trigger @($repeat, $logon) -Principal $principal -Settings $settings
Register-ScheduledTask -TaskName $taskName -TaskPath '\' -InputObject $definition | Out-Null
Get-ScheduledTaskInfo -TaskName $taskName -TaskPath '\' | Select-Object LastRunTime,LastTaskResult,NextRunTime
```

登録後に実行日時が進むこと、結果が0であることを確認する。
ログアウト中は実行せず、スリープを解除する設定も付けない。
起動時の PowerShell のウィンドウ表示や通知への気づきやすさは実機訓練で確かめる。

通知はダウンロードフォルダの **`【要対応】型枠CADのWindows見張り.txt`** 1枚。
WSL の状態、画面・健康確認の応答、連続回数、自動起動の有無、検知日時を書く。
ネットワーク障害とサービス停止はこの確認だけでは区別できない。
同じ不調の組合せは復旧まで書き直さず、新しい組合せを検知した時だけ同じ1枚を更新する。
手で通知を削除しても同じ不調では再作成しない。通知は最新の観測一覧ではなく検知の記録。
WSL・画面・健康確認の全てが正常になった回に、この通知だけを削除する。
既存の公開先・処理担当の通知は消さない。

### 9.4 無効化・解除

保守で WSL を止める前は、Windows PowerShell でこのタスクだけを無効にする。
実行中なら終了まで待つ（設定上は最長3分）。無効化は動いている回を中断しない。

```powershell
Disable-ScheduledTask -TaskName 'FormworkCadWindowsWatch' -TaskPath '\' | Out-Null
Get-ScheduledTask -TaskName 'FormworkCadWindowsWatch' -TaskPath '\' | Select-Object TaskName,State
```

保守が終わり、手動確認が正常になった時にだけ再開する。

```powershell
Enable-ScheduledTask -TaskName 'FormworkCadWindowsWatch' -TaskPath '\' | Out-Null
```

恒久的に外す場合は、無効化して実行中でないことを確かめてから登録だけを解除する。

```powershell
Unregister-ScheduledTask -TaskName 'FormworkCadWindowsWatch' -TaskPath '\' -Confirm:$false
```

設定・状態・この通知は残る。必要な記録を控えてから、専用フォルダ
`$env:LOCALAPPDATA\formwork-cad-watch` とこの道具の通知1枚だけを手動で片付ける。
ほかの監視ファイル・タスク・WSL 内の cron は削除しない。

### 9.5 翔さん立ち会いの停止訓練（ここには手順だけを置く）

1. 翔さん・秘書室が保守時間、公開停止と復旧方法を承認する。利用者の直近操作と処理担当の
   実行中・予約・予定が0であること、復旧に必要な退避を担当者が確認する。
   他の WSL 作業も止まるため、他担当を含めて停止を告知する。
2. 自動起動は `false`、通知回数は2のままにする。Windows ローカルの道具・設定・作業場所と
   タスクが正常なことを確かめ、開始時刻、通知の有無、公開先の状態を記録する。
3. **Windows の PowerShell から** `wsl.exe --shutdown` を実行する。
   WSL ターミナル、エディタの WSL 接続、エクスプローラの WSL 共有参照を閉じたままにする。
   観測は `wsl.exe --list --running --quiet` だけ。共有を読んで自分で起こさない。
4. 2回の定期確認後、対象の登録名が停止中として通知1枚に出ることを確認する。
   次の回でもその内容と更新日時が変わらないことを記録する。Windows 側の通信失敗も併記される。
5. 翔さんが対象 WSL を通常の方法で起動する。WSL 内の担当者が Docker・6サービスの状態、
   公開先、処理担当の応答を確認する。意図して停止した物や起動失敗は既存の復旧手順で扱い、
   安易に `up -d` で作り直さない。
6. 次の Windows 側の確認が正常となり、この通知だけが消えることを記録する。
   起動に要した時間、処理担当も戻ったこと、残った通知、タスクの終了値を残す。
7. 自動起動を使いたい場合だけ、別の承認された訓練で `AutoStartWsl=true` として同じ停止を試す。
   1回の起動要求、サービスの稼働継続、次回確認での復旧を区別して記録する。
   戻らない時は反復起動しない。原因を調べ、通常は `false` に戻す。

訓練が済むまでは「WSL 停止を含む条件4が済」としない。
PC の電源断・スリープ・ログアウトの間は知らせられない制約と、
Windows 再起動後の対象利用者ログインから実際に動くかの未確認を残す。
