# ファイルを分けて隔離実行する道具（S3）

完成条件4の検証基盤。TRUNCATE の実験は撤回し、conftest・製品・個々の試験・依存は変えない。
既存 `completion-condition-1/run_ci_backend.py` と `c7-deploy-prep/run_all.sh` は変更しない。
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
既存の実行器・`run_all.sh`・既定の組数は変更していない。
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
