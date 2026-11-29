# ファイルを分けて隔離実行する道具（S3）

完成条件4の検証基盤。TRUNCATE の実験は撤回し、conftest・製品・個々の試験・依存は変えない。
S3では既存 `completion-condition-1/run_ci_backend.py` と `c7-deploy-prep/run_all.sh` は変更しなかった。
S8の入力・終了値の修正は末尾に記す。
隣の `run_ci_backend_groups.py` は既定1組。`--groups 2` または `--groups 3` で選ぶ。
S3では2組だけを測定した。S4の追加測定は末尾と報告書を参照。

## 呼び方

リポジトリ直下で実行する。`SPEED_OUTPUT` は未作成の専用ディレクトリを指定する。
鍵待ちは計時に入らず、鍵を持つ親の中で2組が同時に動き、両方の終了と片付けを待つ。

```bash
SPEED_OUTPUT=/home/syou/reports/autorun/formwork-cad/lanes/test-speed/S3-proof/full-1
flock /home/syou/.claude/autorun/heavy.lock \
  python3 docs/verification/completion-condition-1/run_ci_backend_groups.py s3-full-1 \
  --groups 2 \
  --baseline-junit /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S3-proof/baseline-junit.xml \
  --baseline-commit 1d5fb81 --expected-count 6613 --output "$SPEED_OUTPUT"
```

`--baseline-commit` は実行前後の `git diff <commit> -- backend` を検査する。
`--baseline-result` は既存実行器が出したJSONと、backendの写し・文書・構成資料・backendイメージIDを照合する。
これは同じ入力での速度比較用。製品を変えた後の通常検証ではこの2引数は外す。
`--baseline-junit` と、試験の名前・判定の一致は常に必須。
新しい試験が増えた場合などは不一致で止まるので、承認済みの通常試験結果で基準を更新してから使う。
集合や合否の比較を省く引数は設けていない。

S3の基準記録には `.ruff_cache` 4ファイルもソース指紋に含まれていた。
本担当のbackendにはキャッシュが無いため、上の測定命令では `--baseline-result` を使わず、
指示された `--baseline-commit 1d5fb81` のコード一致を検査する。
現在のbackendに基準側のキャッシュだけを加えた指紋が元の記録と完全に一致し、
イメージ・文書・構成も一致した証拠は報告フォルダの `baseline-input-audit.json`。

## 分割・合否・隔離

- 外付けの観測用プラグインで先に収集する。基準XMLの試験ごとの秒をファイル単位で合算し、長い順に、累計時間が一番短い組へ割り当てる。同じ組のファイルは元の収集順、ファイル内も元の順を維持する。
- 基準に無い試験は収集件数×基準の1件平均秒で見積もり、分割記録にも残す。ただし基準との名前の不一致は合格させない。
- 各組は別の内部ネットワーク、PostGIS、Redis、試験コンテナ、書込可能なbackend全体のコピーを持つ。名前に実行の印と組番号を含み、ホストのポートは公開しない。既存公開コンテナには読取専用の一覧確認だけを行う。
- `--pull never` で起動し、開始時に解決した実イメージIDを各組で共用する。起動前にcomposeラベルを拒否する。各組で従来どおり移行、試験用DB作成、`pytest -v --tb=short -x` を行う。
- 片方が失敗しても他方を待ち、全体を非0にする。XML欠落、重複、未実行、収集・準備・後始末の失敗、想定失敗の予期しない成功も不合格にする。
- 集合比較は収集結果・各組の収集結果・統合XMLの3か所。各試験の判定はXMLと実行段階の観測の両方で基準と照合する。各組の収集順も分割計画と一致させる。
- 結果は指定ディレクトリだけに保存する。幹の `test-history.tsv` と `HANDOFF.md` は書かない。出力先が既にあれば再利用を拒否する。
- `--targets` は軽い起動確認向けのファイル／ディレクトリ指定だけ。個別試験名は受け付けない。選んだ範囲と一致する基準XMLを渡す。

## 証拠と計時

- `partition.json`: 割当ファイル・件数・見積もり秒・試験名と順序。
- `collection.json`、`group-N-pytest.json`: 収集した名前と、準備・本体・後始末の結果。
- `group-N.log`、`group-N-junit.xml`、`group-N-result.json`: 組ごとのログ・結果・秒。
- `junit.xml`、`comparison.json`: 統合結果と、名前・判定の一致証拠。不一致は具体名を保存。
- `memory-samples.jsonl`、`result.json`: 原則30秒ごとの `docker stats`、コンテナ別・組別・同時合計の観測最大値、ホストの `MemAvailable` と `MemFree` の最小値。連続測定の真の最大値ではない。各組のDB・Redis・試験コンテナを2回以上観測できなければ不合格。短い起動確認では `--sample-interval 2` などを指定する。
- `result.json.total_seconds`: 入力確認・収集・コピー・起動・試験・集約・片付け・観測の停止までの壁時計。鍵待ちは含めない。組別秒は各組のコピーから片付けまで。
- `history.tsv`: この実行だけの1行。`baseline-*` と `run-input.json` に基準の写し・入力の指紋を保存。

## 道具の検査

```bash
python3 -m unittest discover -s docs/verification/test-speed -p 'test_groups.py' -v
```

測定結果と採否は `/home/syou/reports/autorun/formwork-cad/lanes/test-speed/S3.md`。
ファイル間の順番依存が見つかったら試験の中身は変えず、その名前と根拠を司令塔へ渡す。

## 2026-11-24 の測定結果

`1d5fb81` とbackend差分0、282ファイルを141ずつに分割（3,411件／3,202件）。
全体1回は終了値0、6,610成功・2省略・1想定失敗で、収集名6,613件と判定が基準に完全一致した。
準備・片付け込み1,740.805秒、基準のpytest 3,207.17秒に対し45.72%短縮。
各組は1,691.692秒／1,712.204秒。基準の記録上の開始〜終了3,239.572秒との差では46.26%短縮。
メモリは54回観測し、6コンテナ同時合計の観測最大1,966,582,266 bytes、
ホストの利用可能メモリ最小10,173,997,056 bytes。観測エラー0。
公開6コンテナの前後一覧は一致し、隔離の片付けは成功。

幹の `wall-bands` が鍵を待っていたため、**2回目は未実施**。揺れと3組の実測は未検証。
実行器・観測プラグインの指紋は測定後も一致。16件の道具の単体検査と、
49件の起動確認（46成功・2省略・1想定失敗）も終了値0。
独立した読み直しは報告フォルダの `S3-proof/independent-audit.json`、
元の記録は `S3-proof/full-1/` に保存した。

## S4: 画面検査との同時実行と公開APIの観測（任意）

`completion-condition-1/run_ci_checks.py` は上の実行器を呼ぶ追加の道具。
S4では既存の実行器・`run_all.sh`・既定の組数は変更していない。
既定はbackendのみ。`--frontend-mode parallel` で同時、`sequential` で順番に実行する。
画面は既存の `run_frontend_checks.py` の全7検査をそのまま呼び、
一意の `speed-check-<印>-<commit>` タグへビルドする（公開タグを付け替えない）。
片方の失敗や例外でも他方の終了まで待ち、プロセスの終了値と結果JSONの両方を確かめる。

```bash
flock /home/syou/.claude/autorun/heavy.lock \
  python3 docs/verification/completion-condition-1/run_ci_checks.py \
  --frontend-mode parallel --sample-public-health --output /absolute/path/new-result \
  -- predeploy --groups 2 --baseline-junit /absolute/path/approved-junit.xml \
  --expected-count 6613
```

`--` より後は組分け実行器の引数。`--output` は親の指定先の `backend/` に固定する。
親がすでに鍵を持つ時は `flock` を重ねない。呼び元は非0で止める（`|| exit $?`）。
同時実行を選んだ呼び元では、従来の画面検査を重ねて呼ばない。
反映の予行へ渡す候補タグは `frontend/frontend-result.json` の `frontend_tag` で確認する。
既存の反映手順へ自動接続する変更は含まない。
画面の検査用コピー・候補イメージは従来の画面実行器と同じく残す。
必要な実画面確認・反映の予行・反映後確認の代わりにはならない。

`--sample-public-health` を指定した時だけ、localhost:8800/api/health をGETする。
開始前は5回（1秒間隔）の比較用記録、その後は単調時計で60秒間隔。
応答本文は保存せず、時刻・終了状態・所要秒だけを保存する。
比較用5回は短い観測であり、利用中のAPI全体の応答性能を保証するものではない。
200以外・観測失敗は全体を非0にする。遅延の閾値で自動合格とは判定しない。

- `checks-result.json`: backend・画面それぞれのプロセス時間、同時または順番に流した時間。
  `work_seconds` は開始前の応答観測を除いた両検査の時間、`total_seconds` は観測準備込み。
- `backend/result.json`: S3と同じ定義のbackend総時間・メモリ・全件一致。
- `frontend/frontend-result.json`: 画面7検査の時間・結果・ソース指紋・候補イメージ。
- `health-before.json`・`health-samples.jsonl`: 比較用と実行中の応答。95%点は最近順位法。

追加の道具の検査も含める命令:
`python3 -m unittest discover -s docs/verification/test-speed -p 'test_*.py' -v`。

## S8: 試験入力の凍結と失敗の終了値

完成条件4の検証基盤。`completion-condition-1/ci_backend_inputs.py` に構成・道具の入力一覧を置き、
単独実行器と組分け実行器で共用する。従来の4ファイルに `docker-compose.dev.yml`・`.gitignore`・
`scripts/rotate_encryption_key.sh` を追加した。実際の鍵ファイルは複製しない。

暗号鍵交換スクリプトだけは未統合の枝に無くても実行を続ける。その場合は
`repo_input_sha256` の該当値を `null`、`repo_inputs_missing` をそのパスの一覧として記録する。
単独実行器は標準出力にも一覧を出す。試験対象や省略指定は変更しないため、
そのスクリプトを必要とする試験があるのにファイルが無ければ試験は失敗する。
存在する時は権限を保って複製し、指紋を照合する。途中の作成・削除も不一致にする。

| 終了状態 | プロセスと結果の終了値 |
|---|---|
| 試験成功・入力不変 | 0 |
| 単独実行器の試験失敗 | 試験コンテナの非0を維持（`test_exit_code`にも保存） |
| 入力が実行中に変わった | 86。試験成功時は「試験は通ったが、試験入力が実行中に変わった」と記録 |
| その他の実行器エラー | 非0。試験が0でも実行器の成功にはしない |

組分け実行器は各組の入力変化と元の作業ツリーの入力変化を86として返し、
`run_ci_checks.py` はプロセスか結果のどちらかが86なら86を返す。その他の失敗は従来どおり1。
ただし任意の公開応答観測も失敗した時は、従来の優先順位で全体を1にし、backendの記録に86を残す。
単独実行器も `sys.exit(main())` で実際の終了値を返すようになったため、呼び元は非0で止める。
`run_all.sh` の「試験が落ちても0で終わる」という古い注記と、失敗後も続行する扱いは幹で見直す。

`--baseline-result` に渡す旧記録に新しい入力の項目が無い場合は不一致で止まる。
明示された不在（`null`）と、記録そのものの欠落は同じ扱いにしない。
統合時は共通部品も一緒に取り込み、新しい入力一覧で得た承認済み記録を使う。

道具の試験 `test_runner_inputs.py` は、元ファイルと写しの変更・削除、不在からの追加、
必須入力の欠落、後処理の例外、単独・各組・組分け親・呼び元への終了値伝達を検査する。
Dockerを模した試験と実際の子プロセスの終了値検査を使う。実コンテナによる検証は小さい対象1回だけ。
実行命令・件数・証拠と未検証範囲は `/home/syou/reports/autorun/formwork-cad/lanes/test-speed/S8.md`。

2026-11-25の検証: 修正前は道具13試験で失敗、修正後は既存を含む39試験成功。
小さい2ファイル59件を2組で1回実行し、名前・判定一致、終了値0（親の所要65.10秒）。
入力9項目のうち未配置スクリプト1件を明記し、元と写しの照合に成功した。
公開6コンテナの前後一覧は一致、隔離コンテナ・網・一時作業領域の残り0。
全体試験・G7固有の試験・単独実行器の実コンテナ実行は未実施。

## 2026-11-25 の追加測定（S4）

同じbackend・依存イメージ・基準6,613件で、2組1,717.168秒、3組1,353.120秒。
各6,610成功・2省略・1想定失敗、名前と判定が完全一致し、終了値0。
2組はS3比−1.36%。3組は2組比21.20%短いが、公開API応答の95%点が
74.19→152.50ミリ秒となったため、**幹の既定は2組を推奨する**。
メモリ同時合計の観測最大は1.795／2.425 GiB、ホスト利用可能最小10.084／9.711 GiB。

2組と画面の同時実行は1,703.870秒、backendは1,703.784秒（単独比−0.78%）。
画面7段も成功（1,460成功・5省略）。キャッシュが効く画面単独124.972秒と
2組単独を合算した1,842.140秒に対し、138.269秒（7.51%）短い。
画面単独と同時のビルドは両方キャッシュが効く条件。キャッシュの効かなかった
最初の画面単独322.422秒は、この短縮率には使っていない。
今回の1回ではbackend総時間の延長は観測していないが、再現性までは断定しない。
同時実行は選択肢とし、既定は変更しない。3組＋画面は未測定。

最初の2組の再測定は、途中の公開frontend入替を検知して終了値1となった。
試験の6,613件は一致したが成功には数えず、鍵を譲って測り直した。
有効な3回は公開6コンテナが前後・測定間で同じ。道具の検査24件成功。
詳しい報告と原記録: `/home/syou/reports/autorun/formwork-cad/lanes/test-speed/S4.md`。

## S14の比較方法

2組の隔離試験を2回流す。1回目はDockerの通常ボリューム、2回目は試験用
PostgreSQLのデータ領域に限り、各組1 GiBを上限とする一時メモリを使う。
データベースの初期化・移行、トランザクション設定、フィクスチャの構築・破棄、
実行する試験と分割順は共通。既存の実行器を使う通常の検証手順はそのまま使える。

基準のXMLは現行枝の全収集名を含む必要がある。S14ではS3の承認済み6,613件に、
追加ファイルだけを同じ依存イメージで動かした23件のXMLを併合した。
各回で全試験を実行し、基準と試験名・判定を照合する。
次の2命令は順番に呼び、各出力には未作成のディレクトリを指定する。

```bash
bash ~/.claude/autorun/heavy-yield.sh python3 docs/verification/test-speed/measure_db_storage.py volume "$BASELINE" "$VOLUME" "$COMMIT"
bash ~/.claude/autorun/heavy-yield.sh python3 docs/verification/test-speed/measure_db_storage.py tmpfs "$BASELINE" "$TMPFS" "$COMMIT"
python3 docs/verification/test-speed/compare_db_storage.py "$VOLUME" "$TMPFS"
```

比較器は入力指紋、試験の割当と順序、全試験の名前・判定、隔離環境の片付けを確認する。
総時間は鍵待ちを除く。準備、試験コンテナ起動・移行・終了の合計、試験内の準備・
本体・後始末を記録する。試験内の準備と後始末にはデータベース以外の処理も含まれる。
各組の計時は並行するので、合算値は全体の壁時計にならない。

S14の実測では通常ボリューム1,932.90秒、一時メモリ1,558.19秒で、
374.71秒短縮（19.39%）。両回とも6,610成功、2省略、24想定失敗で終了値0。
6,636件の名前・判定・試験段階ごとの結果が一致した。観測した隔離コンテナの
同時メモリ最大は1.95→2.96 GiB、ホストの利用可能メモリ最小は12.31→11.27 GiB。
各条件1回の実測なので、繰り返した場合の揺れと公開応答への影響は未測定。

## 答えの棚の全部の再計算を計測する

同じリポジトリ版、案件、元の棚で次の順に流す。出力先は未作成の非公開ディレクトリを指定する。
各回は同じ入力の写しを読み、別の作業場所、履歴、手計算キャッシュと計算後の写しを持つ。
既定の棚にある過去の個別結果は取り込まず、両回とも案件定義の比較基準を使う。
帳票と手計算を含む棚の判定を各回で実行し、鍵待ちを除いた壁時計を `timing.json` に保存する。

```bash
bash ~/.claude/autorun/heavy-yield.sh python3 -B docs/verification/test-speed/measure_shelf.py "$CASE" "$COMMIT" "$BASELINE"
bash ~/.claude/autorun/heavy-yield.sh python3 -B docs/verification/test-speed/measure_shelf.py "$CASE" "$COMMIT" "$CANDIDATE" --db-jit-off
python3 -B docs/verification/test-speed/compare_shelf.py "$BASELINE" "$CANDIDATE"
```

候補のフラグは棚の `run` にも指定できる。

- `--db-jit-off` は隔離データベースの機械語生成を無効にする。
- `--parallel-checks` は帳票と根拠の照合、質問集計を並行する。
- `--parallel-api-workers` は最後の検査を並行し、隔離サーバーを2プロセスで動かす。
- `--db-tmpfs` は隔離データベースの保存先を上限2 GiBの一時メモリにする。

比較器は各回の結果を読み、再計算の完了、数量・割合・印の一致と総時間の短縮を照合する。
結果の時刻、帳票のファイルサイズ、写しの指紋、生成した部材識別子の揺れを除いて照合し、
比較の指紋と差のある欄名を出力する。接触の全件数と面積は照合し、
最大10件の接触例の選ばれ方と床板図面への座標当てはめの残差は診断に記録する。

### 同じ版と入力で再計算を繰り返す

次の1回目は準備だけを計測する。元の退避を隔離データベースに戻し、図面の文字読み、
人の回答の適用、積算設定の照合まで通した写しを非公開の出力先に作る。
別の呼び出しで写しを復元し、全件の再計算と結果の照合を実行する。

```bash
bash ~/.claude/autorun/heavy-yield.sh python3 -B docs/verification/test-speed/measure_shelf.py "$CASE" "$COMMIT" "$PREPARATION" --save-prepared
bash ~/.claude/autorun/heavy-yield.sh python3 -B docs/verification/test-speed/measure_shelf.py "$CASE" "$COMMIT" "$CANDIDATE" --prepared "$PREPARATION/checkpoint"
python3 -B docs/verification/test-speed/compare_shelf.py "$BASELINE" "$CANDIDATE"
```

`shelf.py run "$CASE" --commit "$COMMIT" --prepared "$PREPARATION/checkpoint"` でも使える。
照合する対象は元の退避、案件定義、回答ファイル、図面の一覧とその内容、棚と準備の道具、
製品コミット、依存イメージと再計算前の写し。変化があれば通常の流しから準備し直す。
準備時間は最初に別途かかるため、初回を含む通算と2回目以降の単独時間を分けて評価する。
