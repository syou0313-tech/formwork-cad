# バックアップと復旧手順（DB＋図面原本）

対象: `scripts/db_backup.sh`（cron で日次実行）
最終実 DB 復元確認は 2026-11-28 の隔離実演（§3-0）。§4 は過去の実走記録。
2026-11-24 に Windows 側への写しを追加。Windows への写しを追加した際の試験では、合成入力と退避本体の代役を使用した（§2-1）。

WSL 自体が止まると日次退避と WSL 内の見張りも動きません。
Windows 側の見張りの配置・登録・解除・立ち会い停止訓練は
[起動手順の第9節](production-deploy.md#9-wsl-停止を-windows-側から見張る登録は翔さん秘書室の実行用)を参照してください。
道具と設定は Windows のローカルドライブへ置き、実行ポリシーは変更しません。
見張りは退避の取得・復元を行わず、PC の電源断・スリープ中の検知もできません。

対象構成の切り替え（**本番の `down -v` 前に取るときは必ず `FORMWORK_ENV=prod`**）:

| 実行 | compose | DB | 既定の保存先 |
|---|---|---|---|
| `scripts/db_backup.sh`（既定） | `docker-compose.dev.yml` | `formwork_dev` | `~/backups/formwork-cad/` |
| `FORMWORK_ENV=prod scripts/db_backup.sh` | `docker-compose.prod.yml`（`--env-file .env.prod`） | `formwork_prod` | `~/backups/formwork-cad-prod/` |

2026-08-04 以前は dev 固定で、本番に対して実行しても **開発DBを退避して
`backup ok(DB): formwork_dev_...` と成功報告**していた（本番データを消す直前の
唯一の関門が空振りしていた）。本文の復元コマンドも同じ切り替えが要る（§3 冒頭）。

---

## 1. 何を守っているか

| 対象 | 中身 | バックアップ物 |
|---|---|---|
| DB | 部材・数量・承認スナップショット・図面台帳（`drawings`） | `formwork_dev_<日時>.sql.gz` |
| 図面原本 | アップロードされた PDF / PNG / JPEG の実体 | `formwork_uploads_<日時>.tar.gz` |

**この2つは組で1つの証跡**です。部材には `source_drawing_id` / `source_page` / `source_bbox`
（図面ID・頁・座標）が入っており、DB だけ戻して図面を失うと
「どの図面のどこから来た数量か」というリンクだけが残り、視覚検算（照合表示）が
`410 図面の実体ファイルが見つかりません` になります。数量の一次証拠が消えるということです。

図面は `.gitignore:85`（`backend/uploads/`）で git 管理からも外れているため、
**このバックアップが唯一の複製**です。

### 保管場所（推測しないこと）

保管場所はコードが決めています。パスを覚えずに、必要になったらコードに聞いてください。

```bash
docker compose -f docker-compose.dev.yml exec -T backend \
  python -c 'from src.services.drawing_service import _upload_root; print(_upload_root())'
# → /app/uploads
```

`db_backup.sh` も同じ方法で毎回問い合わせています。スクリプト内にパスを決め打ちすると、
保管先を変えた日に「空のバックアップを成功と報告する」事故になるためです。

開発構成（`docker-compose.dev.yml`）では `./backend:/app` の bind mount なので、
ホスト側の実体は `backend/uploads/` です。ただし **バックアップも復元もコンテナ側の
`/app/uploads` を経由**するので、マウント構成が変わっても手順はそのまま使えます。

### 対象外（意図的）

`*.thumb.png`（サムネイル）と `*.view.png`（照合表示用ページ画像）はアーカイブに含めません。
どちらも原本 PDF から再生成されるキャッシュだからです。
復元後に照合表示を開くと自動で作り直されます（下の実走ログで、復元後のページ画像が
復元前と **md5 まで一致**することを確認済み）。

---

## 2. 日次バックアップの運用

crontab（syou）:

```
@reboot sleep 180 && bash ~/Projects/formwork-cad/scripts/db_backup.sh >> ~/backups/formwork-cad/backup.log 2>&1
0 12 * * *        bash ~/Projects/formwork-cad/scripts/db_backup.sh >> ~/backups/formwork-cad/backup.log 2>&1
*/15 * * * *      bash ~/Projects/formwork-cad/scripts/ngrok_url_check.sh
```

- 保存先: `~/backups/formwork-cad/`
- 保持: DB・図面それぞれ 14 世代
- 同日2回目は **部位ごとに** スキップ（片方だけ失敗した日は再実行でその部位だけ取り直せる）
- 手動実行（別の場所へ取りたいとき）:
  `FORMWORK_BACKUP_DIR=/path/to/dir ~/Projects/formwork-cad/scripts/db_backup.sh`

### ログの読み方（これが一番大事）

```
2026-08-04 00:03:10 backup ok(DB): formwork_dev_20260804_000309.sql.gz (1.7M)
2026-08-04 00:03:12 backup ok(図面): formwork_uploads_20260804_000309.tar.gz (980K / 原本4件 / 台帳2件すべて収録)
```

| 出力 | 意味 | やること |
|---|---|---|
| `backup ok(DB)` / `backup ok(図面)` | 正常。DB は中身を検査済み（下記）、図面は台帳 `drawings` の**全件がアーカイブに入っていること**を1件ずつ照合済み | なし |
| `backup FAILED(DB): pg_dump が異常終了 rc=N` | pg_dump 自体が落ちた（db コンテナ停止など）。生メッセージを併記する | コンテナ起動後に再実行 |
| `backup FAILED(DB): ダンプの中身が不正: …` | ファイルはできたが中身が使えない（空／途中で切れた／別DBを掴んだ） | メッセージの理由に従う。**この世代では復旧できない** |
| `backup FAILED(図面): アーカイブを読み出せません rc=N` | tar.gz が壊れている（書き込みが途中で切れた／ディスク不足） | 空き容量を確認して再実行 |
| `backup FAILED(図面): 台帳の一覧を取得できません（件数 N 件に対し M 行）` | 照合用の `select path from drawings` が失敗。**照合していないので成功とは言わない** | db を確認して再実行 |
| `backup FAILED(図面): 台帳に N 件あるのに原本0件` | **台帳にはあるのに実体が消えている**。保管場所の取り違えかディスク喪失 | 直前の世代から §3 で復元。原因を潰すまで放置しない |
| `backup FAILED(図面): 原本0件（台帳も0件）` | 図面が1件も無い。新規環境なら想定内だが、**成功とは言わない** | 図面を保管済みのはずなら喪失を疑う |
| `欠落: <path>` ＋ `backup INCOMPLETE(図面): 台帳 N 件のうち M 件の実体が欠落` | 一部の実体が欠けている | 欠落パスの図面を旧世代から戻すか再アップロード |
| `→ 隔離: …/quarantine/…` | 不良物を `quarantine/` へ退けた（消してはいない） | 下記「隔離の意味」を読む |
| `backup ERROR(図面): tar が異常終了` | tar の生メッセージをそのまま出す | メッセージに従う |

本体の退避の終了コードは正常 0 / 異常 1。cron のログに `FAILED` `INCOMPLETE` が出たら確認が必要です。
写しの失敗は `backup mirror FAILED` と区別し、本体が成功した場合の終了値 0 を変えません。

### 2-1. WSL の外への写し（任意設定・cron の行は変更不要）

ホストの Python 3（標準ライブラリのみ）で `scripts/backup_mirror.py` を動かします。
DB と図面の両方の退避が成功した後、本日分の二つを一組にして写します。
同日再実行で本体の取得がスキップされても、写しは再試行します。
退避内容の検査に通った直後、コピー元へ `.<DB名>-db-mirror-ready` と
`.<DB名>-uploads-mirror-ready` の2つの成功確認の印（名前とSHA-256）を残します。
同日スキップ時もこの印と照合し、途中停止で残ったファイルを成功済みと扱いません。
この変更より前の退避には印が無いため、初日は写せない場合があります。**次に本体を正常取得した後から写します**。

設定担当が、cron を実行する WSL 利用者の **`~/.config/formwork-cad/backup.env`** を作り、次の1行を追加します
（この環境では `/home/syou/.config/formwork-cad/backup.env`。Windows の利用者名を実際の名前へ置換）:

```text
FORMWORK_BACKUP_MIRROR_DIR="/mnt/c/Users/<Windows の利用者>/formwork-cad-backups"
```

フォルダ名に空白がある場合も引用符を残します。親の Windows 利用者フォルダは既に存在する必要があります。
`XDG_CONFIG_HOME` が設定されていれば、その下の `formwork-cad/backup.env` を読みます。
このファイルはシェルとして実行せず、上記と `FORMWORK_ALERT_DIR` の `名前=値` だけを読みます。
実行プロセスの同名環境変数を優先し、空文字なら写しを止めます。未指定なら **`写し先が未設定` を1行記録**します。
`.bashrc` や compose の `.env` への追加では cron に渡りません。設定ファイルは利用者だけが読める権限にします。

- 保存形: `formwork_mirror_dev_<YYYYMMDD_HHMMSS>/`（本番構成は `prod`）。中は元の名前の DB ダンプ、図面アーカイブ、`SHA256SUMS`。
- まず一時フォルダへ書き、二つの SHA-256 がコピー元と一致してから世代名を確定します。不一致・書込失敗の一時フォルダは片付け、既存の世代は削りません。
- 成功後、同じ種類の完成した組を14世代残します。厳密な世代名・この道具の印・二つの名前と一覧が合う組だけを消します。別ファイル、余分なファイルを含む組、リンク、不明な組は削除しません。残る不明な物は手動確認の対象です。
- 失敗の理由は日次の `backup.log` に記録し、`ngrok_url_check.sh` と同じ形式の **`【要対応】型枠CADの退避の写しを作れません.txt`** を置きます。`FORMWORK_ALERT_DIR` がなければ、写し先の `/mnt/c/Users/<利用者>/` から `Downloads` を求めます。利用者名は固定しません。別の場所を写し先にする時は `FORMWORK_ALERT_DIR` も設定します。
- 容量不足・書込権限・照合不一致は本体の退避を失敗にしません。通知先にも書けなければ、その理由もログに残します。成功した再試行で、この写し用の通知だけを消します。

**同じ PC の中の別の場所であり、PC ごと失う場合の守りではありません。**
WSL の仮想ディスクを失った場合に Windows 側の写しが残る範囲の対策です。
別の機械や外部保管先への複製は、顧客側の環境を決める時に扱います。

#### 写しから戻す時

1. 戻す世代を選び、その組の中で `sha256sum -c SHA256SUMS` を実行します。DB と図面の **2行とも `OK`** になることが必須です。失敗した組は使いません。
2. 照合済みの組を WSL の作業用フォルダへコピーし、そこで同じ照合をもう一度行います。例えば `cp -a -- "$mirror_generation" "$restore_parent/"`（両変数は今回選んだ実際のパスを設定）。
3. §3 の `BK` をその組のフォルダにし、**中にある実際の二つのファイル名**を指定します。部分的な再取得では DB と原本の時刻が異なる場合があるので、同じ時刻だと決めつけません。
4. 最初は専用の隔離 DB と図面フォルダへ戻し、§3-3 の台帳件数・原本の欠落・部材数・数量を照合します。公開 DB を予行先にしません。公開への復元は司令塔の反映手順で別途行います。

2026-11-24 のこの枝では、本物の退避・公開 DB・`/mnt/c` への書込みを禁止しているため、
**写しから実 DB へ戻す予行と所要時間は未検証**です。設定後に司令塔が隔離環境で実施し、件数と時間をここへ追記します。

### DB ダンプの中身の検査（「空でない」では足りない）

2026-08-04 の敵対検証で、`[ -s ]`（空でないか）は **2つの失敗モードのどちらも
捕まえない**ことが実測されました。

- pg_dump が異常終了 → `set -e` がスクリプトごと殺すので `FAILED` が一度も出ず、
  20バイトのゴミが残り、**同日2回目が「本日分は取得済み」で全面グリーン**になる
- pg_dump が rc=0 で空を吐く → gzip の 20 バイトは「空でない」ので
  **`backup ok(DB): …(4.0K)` と成功報告**する（`du -h` の丸めでログからも見分けられない）

そこで現在は次の3つを毎回確認しています（1つでも欠ければ `FAILED`）。

1. gzip として最後まで読めるか（`gunzip -t`）
2. 展開後 1024 バイト以上あるか
3. 終端行 `-- PostgreSQL database dump complete` と `CREATE TABLE public.members` があるか
   （＝出力が最後まで書けており、別DB・未移行DBを掴んでいない）

### 隔離（quarantine）の意味

不良物は **消さずに `<保存先>/quarantine/` へ退けます**。理由は3つです。

- 部分アーカイブは復旧に使えることがあるので消さない
- 正常世代と同じ棚に置くと **14世代の枠を食って正常な最古世代を押し出す**
- 保存先に残すと `has_today` が「本日分は取得済み」と誤判定し、**その日は取り直されない**

隔離すると同日の次の実行が取り直しに入ります（実測: INCOMPLETE の翌実行で再取得）。
`quarantine/` にファイルが増えている＝**その日のバックアップは信用できない**という合図です。
こちらも14世代で頭打ちにしています。

### なぜ「件数」でなく「1件ずつ照合」なのか（2つの落とし穴）

1. **「空でないこと」は検査にならない。** 実測: 保管ディレクトリが消えた状態で tar を走らせると
   20 バイト前後の“中身ゼロの正常な gzip”ができ、サイズ検査（`[ -s ]`）は通過します。
2. **件数の一致も検査にならない。** 保管ディレクトリには台帳に無い残骸ファイルが実在します
   （2026-08-04 時点で原本4件のうち2件が台帳外）。件数比較だと残骸が数を埋めてしまい、
   「台帳にある肝心の1件が欠けている」を見逃します。

そのためスクリプトは `select path from drawings` の各パスがアーカイブ内に存在するかを
1件ずつ照合し、1件でも欠ければ `INCOMPLETE` にします。

---

## 3. 復旧手順

**DB → 図面の順**で戻します。世代は **タイムスタンプが秒まで一致するものを組**にしてください。

### 3-0. 公開環境へ接続せずに復元を実演する

作業ツリーのルートで実行します。退避時刻は保管先から同じ時刻の組を選びます。
ホストに Python 3.12 以上と Docker、ローカルに `postgis/postgis:17-3.5`、
`redis:7-alpine`、`formwork-cad-backend:latest` が必要です。

```bash
flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock \
  bash docs/verification/restore-drill/run.sh 20261128_120001
```

権限を絞った一時領域へ退避をコピーし、外へ接続できない専用ネットワーク内で復元します。
`template0` から空のデータベースを作り、展開・復元のどちらが失敗しても停止します。
ダンプの `COPY` にある行数を表ごとに照合し、原本を展開してアーカイブとの内容一致と台帳との対応を確認します。
続いて作業ツリーのコミットの API を起動し、データベースの版、検証専用アカウントのログイン、
発行された Cookie で本人情報を取得できることを確認します。終了時に隔離環境と一時ファイルを片付けます。
実測結果は [2026-11-28 の復元実演](verification/restore-drill/README.md) を参照してください。

以下の §3-1 以降は障害時に対象環境を戻すための運用手順です。

```bash
cd ~/Projects/formwork-cad

# 開発を戻すとき
DC="docker compose -f docker-compose.dev.yml"; DB=formwork_dev; BK=~/backups/formwork-cad
# 本番を戻すとき
# DC="docker compose --env-file .env.prod -f docker-compose.prod.yml"; DB=formwork_prod; BK=~/backups/formwork-cad-prod

ls -1t $BK/${DB}_*.sql.gz | head -3
ls -1t $BK/formwork_uploads_*.tar.gz | head -3
```

### 3-1. DB

> ⚠ **既存のDBにそのまま流し込んではいけません。**
> `pg_dump` は `--clean` 無しで取っており、ダンプに `DROP` 文は1つも入っていません。
> テーブルが残っているDBへ流すと `CREATE` は「already exists」、`COPY` は主キー衝突で
> 中断します。`psql` は既定で読み飛ばして **終了コード 0** を返すため、
> **1件も戻っていないのに成功に見えます**（2026-08-04 実測: ERROR 149行 / exit 0 /
> データは1行も入れ替わらず）。
> 実際の障害は「DBは生きているがデータが壊れた／消えた」が普通なので、この手順は
> **必ず作り直してから流す**、そして **`-v ON_ERROR_STOP=1` を必ず付ける**。

```bash
# (1) 今のDBを念のため退避（壊れていても取っておく。戻す判断は後でできる）
$DC exec -T db pg_dump -U postgres $DB | gzip > /tmp/${DB}_before_restore_$(date +%Y%m%d_%H%M%S).sql.gz

# (2) アプリを止める（接続が残っていると DROP DATABASE ができない）
$DC stop backend celery-worker frontend

# (3) 復元先を作り直す
$DC exec -T db psql -U postgres -c "DROP DATABASE IF EXISTS $DB"
$DC exec -T db psql -U postgres -c "CREATE DATABASE $DB TEMPLATE template0"

# (4) 展開と書き込みの両方を検査する
set -o pipefail
gunzip -c $BK/${DB}_<日時>.sql.gz \
  | $DC exec -T db psql -X -v ON_ERROR_STOP=1 --single-transaction -U postgres -d "$DB" -f -
# パイプラインの終了値が 0 以外なら、ここで止まって原因を調べる。

# (5) 起こす
$DC start backend celery-worker frontend
```

DROP できない（`database is being accessed by other users`）ときは、残っている接続を切ります:

```bash
$DC exec -T db psql -U postgres -c \
  "select pg_terminate_backend(pid) from pg_stat_activity where datname='$DB' and pid<>pg_backend_pid()"
```

> 別DBへ試し復元してから入れ替えたい場合は、`CREATE DATABASE formwork_restore_verify` を
> 作ってそちらへ流し、§3-3(d) の照合が通ってから本番DBを入れ替える方法もあります
> （2026-08-04 の実走はこの方法で行いました）。

### 3-2. 図面原本

```bash
# 保管先を作る（既にあれば何もしない）
$DC exec -T backend mkdir -p /app/uploads

# アーカイブを流し込む（-z を付けるのでホスト側で gunzip しないこと）
$DC exec -T backend tar -xzf - -C /app/uploads < $BK/formwork_uploads_<日時>.tar.gz
```

> よくある失敗: `gunzip -c ... | docker ... tar -xzf -` は二重展開になり
> `gzip: stdin: not in gzip format` で落ちます（実走で踏みました）。リダイレクトを使ってください。

### 3-3. 復旧できたことの確認

ファイルが並んだだけでは終わりません。**DBの数量が戻っていること**と
**業務機能（視覚トレース）が動くこと**の両方を見ます。

```bash
# (a) 実体が戻っているか
$DC exec -T backend find /app/uploads/drawings -type f -name '*.pdf' | wc -l

# (b) 台帳と実体が食い違っていないか（0件であること）
$DC exec -T backend python -c "
import asyncio, os
from sqlalchemy import text
from src.db.session import async_session_maker
async def m():
    async with async_session_maker() as db:
        rows = (await db.execute(text('select filename, path from drawings'))).all()
    miss = [r for r in rows if not os.path.exists(r[1])]
    print(f'台帳{len(rows)}件 / 実体欠落{len(miss)}件')
    for r in miss: print('  欠落:', r[0], r[1])
asyncio.run(m())" 2>&1 | tail -5   # dev は SQL ログが出るので末尾だけ見る
# → 台帳2件 / 実体欠落0件

# (c) 照合表示（視覚トレース）が実際に画像を返すか
#     認証は HttpOnly Cookie。ブラウザで内訳書から図面照合を開くのが本筋だが、
#     コマンドで確かめるなら access_token Cookie を付けて叩く
curl -s -o /tmp/page.png -w '%{http_code} %{size_download}\n' \
  -b "access_token=<ログイン済みブラウザの Cookie>" \
  "http://localhost:8800/api/projects/<project_id>/drawings/<drawing_id>/pages/1/image"
file /tmp/page.png   # → PNG image data ... であること
```

(c) が `410 図面の実体ファイルが見つかりません` を返すなら、その図面の原本はまだ戻っていません。

```bash
# (d) ★DBの数量が戻っているか（ここを見ないと「戻った気がする」で終わる）
#     基準プロジェクトは 157部材 / 採用値合計 3460.96 m² で固定されている。
#     SQL で書いてあるのは **本番イメージには scripts/ が入っていない**ため
#     （Dockerfile は COPY src ./src だけ。dev は bind mount なので python 版も動くが、
#      本番で使えない手順を復旧手順に置くと、一番使いたい場面で詰む）
$DC exec -T db psql -U postgres -d $DB -t -A -F' | ' -c "
SELECT count(*) AS members, round(sum(round(adopted::numeric,2)),2) AS adopted_total
FROM (
  SELECT CASE
    WHEN COALESCE(m.is_locked,false) THEN COALESCE(m.formwork_area,0.0)
    WHEN m.type::text IN ('COL','GIR','BEM','WAL','SLB','SLA','FND','FGB','PAR','HRW','DOM')
      THEN COALESCE(m.formwork_area_sfcgal, m.formwork_area, 0.0)
    ELSE COALESCE(m.formwork_area,0.0) END AS adopted
  FROM members m JOIN floors f ON m.floor_id=f.id
  WHERE f.project_id='45e3180f-0de0-46a4-9c49-8ee8b5026b5d'
    AND COALESCE(m.is_deleted,false)=false) t;"
# → 157 | 3460.96
#
# 採用規則（locked→A / 上記11種→B優先 / それ以外→A、部材ごとに2桁丸めてから合計）は
# backend/scripts/quantity_snapshot.py と同一。正典はそちらで、ここはその写し。
# 開発機なら python 版でも同じ値が出る:
#   $DC exec -T backend python -c "..." （scripts.quantity_snapshot.fetch_quantities）

# (e) 開発構成なら自動テストでも確認する（保存値がベースラインCSVと1件ずつ一致するか）
docker compose -f docker-compose.dev.yml exec -T backend pytest tests/test_baseline_snapshot.py -q
# → 7 passed
```

**(d) が 157 / 3460.96 にならない、または (e) が赤いなら DB は復元できていません。**
「ファイルは並んだ」「psql が 0 を返した」だけで復旧完了と判断しないでください
（§3-1 の警告のとおり、何も戻っていなくても psql は 0 を返し得ます）。

---

## 4. 実走記録（2026-08-03〜04・段階5-4）

**消さずに退避 → 復元 → 元に戻す**の順で実際に走らせた結果です。

```
# 1. バックアップ取得
$ FORMWORK_BACKUP_DIR=.../bk_run2 scripts/db_backup.sh
2026-08-03 23:54:10 backup ok(DB): formwork_dev_20260803_235409.sql.gz (1.7M)
2026-08-03 23:54:12 backup ok(図面): formwork_uploads_20260803_235409.tar.gz (980K / 原本4件 / 台帳2件)
EXIT=0

# 2. uploads を退避（削除ではなく rename）
$ mv backend/uploads backend/uploads.RETIRED_20260803
$ curl .../drawings/ce5cc8e4-.../pages/1/image
{"error":{"code":"INTERNAL_ERROR","message":"図面の実体ファイルが見つかりません（e2e_multi.pdf）。再アップロードしてください"}}
HTTP=410                       ← 原本喪失が黙って通らないことの確認

# 3. この状態でバックアップを走らせる（成功と言わないこと）
$ FORMWORK_BACKUP_DIR=.../bk_empty scripts/db_backup.sh
2026-08-03 23:55:21 backup ok(DB): formwork_dev_20260803_235520.sql.gz (1.7M)
2026-08-03 23:55:23 backup ERROR(図面): tar が異常終了 rc=2（./uploads）: tar: uploads: Cannot open: No such file or directory ...
2026-08-03 23:55:23 backup FAILED(図面): 台帳に 2 件あるのに原本0件（./uploads が空／保管場所の取り違え）
EXIT=1                         ← 中身ゼロの tar.gz は残さない

# 4. 復元
$ docker compose ... exec -T backend tar -xzf - -C /app/uploads < .../formwork_uploads_20260803_235409.tar.gz
$ find /app/uploads/drawings -type f
/app/uploads/drawings/45e3180f-.../19b189ad-....pdf     ← 基準プロジェクトの図面
/app/uploads/drawings/38e28175-.../ce5cc8e4-....pdf
/app/uploads/drawings/ad84baf4-.../64f3b4f5-....pdf
/app/uploads/drawings/ad84baf4-.../98d98648-....pdf

# 5. 視覚トレースが復活したか（source_bbox を持つ部材10件すべて）
  C1   p1 bbox=[0.133, 0.722, 0.176, 0.776] -> HTTP 200 75148B OK
  ...（10件すべて 200 / 75KB の PNG）
視覚トレース可能: 10/10
  ページ画像 md5: 復元前 7fb7705bffe18ff315c5fc86e4472889
                  復元後 7fb7705bffe18ff315c5fc86e4472889   ← キャッシュ除外でも同一画像が再生成される

# 6. 退避したものを戻す（原本4件は md5 一致を確認済み）
$ mv backend/uploads backend/uploads.RESTORED_CHECK && mv backend/uploads.RETIRED_20260803 backend/uploads
$ FORMWORK_BACKUP_DIR=.../bk_final scripts/db_backup.sh
2026-08-03 23:57:23 backup ok(図面): formwork_uploads_20260803_235719.tar.gz (980K / 原本4件 / 台帳2件)
EXIT=0

# 7. 部分欠落の検知（台帳2件のうち1件だけコンテナ内で退避して実行）
$ docker compose ... exec -T backend mv /app/uploads/drawings/38e28175-.../ce5cc8e4-....pdf /app/retire_test/
$ FORMWORK_BACKUP_DIR=.../bk_partial scripts/db_backup.sh
2026-08-04 00:02:58   欠落: /app/uploads/drawings/38e28175-.../ce5cc8e4-....pdf
2026-08-04 00:02:58 backup INCOMPLETE(図面): 台帳 2 件のうち 1 件の実体が欠落: formwork_uploads_20260804_000254.tar.gz
EXIT=1                         ← 残骸ファイルで原本4件あっても「成功」と言わない
$ docker compose ... exec -T backend mv /app/retire_test/ce5cc8e4-....pdf /app/uploads/drawings/38e28175-.../
   md5 0e635d71e972fa8ef50e00917b208af8（退避前と同一）
$ FORMWORK_BACKUP_DIR=.../bk_after scripts/db_backup.sh
2026-08-04 00:03:12 backup ok(図面): formwork_uploads_20260804_000309.tar.gz (980K / 原本4件 / 台帳2件すべて収録)
EXIT=0
```

基準プロジェクト `45e3180f-0de0-46a4-9c49-8ee8b5026b5d` は前後で **157部材 / 採用値合計 3460.96 m²** のまま。

### 4-2. DB 復元の実走（2026-08-04・段階5-確定）

上の 1〜7 はすべて図面側で、**DB を実際に戻した記録が1本も無い**という指摘を受けて
実走したものです（`formwork_dev` には触れず、検証用DBを作って戻しました）。

```
# 新手順（作り直し + ON_ERROR_STOP=1）→ 成功
$ docker compose ... exec -T db psql -U postgres -c "CREATE DATABASE formwork_restore_verify"
$ gunzip -c .../formwork_dev_20260804_064531.sql.gz \
    | docker compose ... exec -T db psql -v ON_ERROR_STOP=1 -U postgres formwork_restore_verify
psql EXIT=0   ERROR行数: 0

# §3-3(d) の照合（復元先DBを指して実行）
復元先DB: formwork_restore_verify
members: 157
adopted_total: 3460.96          ← 基準と一致

# 元DBとの突き合わせ（members | projects | drawings）
formwork_restore_verify → 157 | 15 | 2
formwork_dev            → 157 | 15 | 2

# 旧手順の再現（既存DBへ ON_ERROR_STOP 無しで流す）→ 何も戻らないのに成功に見える
$ gunzip -c ... | docker compose ... exec -T db psql -q -U postgres formwork_restore_verify
psql EXIT=0   ERROR行数=149      ← ここが §3-1 で警告している落とし穴

# 新手順（既存DBへ ON_ERROR_STOP=1）→ 黙って通らない
psql EXIT=3   ERROR: schema "tiger" already exists

$ docker compose ... exec -T db psql -U postgres -c "DROP DATABASE formwork_restore_verify"   # 後片付け
```

### 4-3. 失敗経路の実走（2026-08-04・段階5-確定）

`docker` を PATH シムで差し替え、実コンテナを止めずに6通りの障害を再現しました
（すべて `FORMWORK_BACKUP_DIR` でスクラッチへ隔離。運用世代は触っていません）。

| 注入した障害 | 出力 | EXIT | 不良物 | 同日2回目 |
|---|---|---|---|---|
| pg_dump 異常終了 | `backup FAILED(DB): pg_dump が異常終了 rc=1` | 1 | quarantine へ | **取り直しに入る**（図面側は正常に取得済み） |
| pg_dump が rc=0 で空出力 | `backup FAILED(DB): ダンプの中身が不正: 展開後 0 バイトしかない` | 1 | quarantine へ | 取り直し |
| ダンプが途中で切れる | `… 終端行 'PostgreSQL database dump complete' が無い` | 1 | quarantine へ | 取り直し |
| tar 出力が壊れる | `backup FAILED(図面): アーカイブを読み出せません rc=2` | 1 | quarantine へ | 取り直し |
| 台帳 path 照会だけ失敗 | `backup FAILED(図面): 台帳の一覧を取得できません（件数 2 件に対し 0 行 / rc=2）` | 1 | quarantine へ | 取り直し |
| 台帳の1件が実体欠落 | `欠落: …` ＋ `backup INCOMPLETE(図面): 台帳 3 件のうち 1 件の実体が欠落` | 1 | quarantine へ | 取り直し |
| 障害なし（対照） | `backup ok(DB) … / backup ok(図面) …` | 0 | — | `skip(DB)` / `skip(図面)` |

修正前はこのうち **4通りが緑（EXIT=0 か、メッセージ無しの exit 2）** になっていました。

---

## 5. まだ塞がっていない穴（正直に書く）

1. **本番の図面ボリューム自体は複製されていない**（2026-08-03 に前提が変わった）
   ~~`docker-compose.prod.yml` に uploads の永続ボリュームが無い~~ → **解消済み**。
   `uploads_prod` を定義し、backend と celery-worker の両方が `/app/uploads` として
   共有しています（`docker-compose.prod.yml:70,106,158`）。
   残っている穴はその先で、**`uploads_prod` ボリューム自体の複製がまだ無い**ことです。
   本番を守るには `FORMWORK_ENV=prod scripts/db_backup.sh` を本番ホストの cron に
   登録する必要があります（現在の cron 2本は dev だけを見ています）。
2. **バックアップ先がホストの同一ディスク**
   `~/backups/formwork-cad` は WSL 内です。§2-1 の設定後は Windows 側にも写せますが、
   同じ PC の中の別の場所であり、PC ごと失う場合の守りではありません。
   外部保管は顧客側の環境を決める時に扱います（今回の実装・設定の対象外）。
3. **図面の消失検知は日次バックアップ時のみ**
   台帳と実体の突き合わせは §3-3(b) のコマンドで随時実行できます。常時監視はしていません。
