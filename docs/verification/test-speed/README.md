# 試験用DBの初期化方式の比較（S2）

完成条件4「止まらない・失わない」を守る検証基盤の変更。製品・既存の個別試験・依存を変えない。
既定は **recreate（従来どおり毎回 create_all / drop_all）**。
採用と既定の変更は司令塔が結果を見て決める。

## 切替と保持する挙動

環境変数 `FW_TEST_DB_RESET_MODE=truncate` で新方式、`recreate` で旧方式。
変数を外すと旧方式へ戻る。未知値・空文字はエラー。
隔離実行器の `--reset-mode` はこの変数より優先する。

新方式では通常試験の表を残し、依存するセッション・試験エンジンを閉じた後、専用接続で
全モデル表に `TRUNCATE ... RESTART IDENTITY RESTRICT` を実行する。
別要求・別接続での commit、同時編集、関数ごとのエンジン・イベントループは維持する。
接続を共通の取引へまとめたり、パスワード計算・製品SQLを代役へ置換したりしない。

構造を変更する6ファイル（invitations / active_calculation_task_migration /
calculation_reasons_member_index / human_input_review / explicit_shape_confirmation /
input_evidence_integration）のDB試験は、1件ずつ従来方式で流す。
通常側から入る前にも表を作り直し、終わると再利用状態を無効にする。
新規の構造変更試験では conftest の一覧か `@pytest.mark.db_schema` で明示する。
既存の個別試験に印を追加する必要はない。

専用接続は接続先のDB名・残った接続を確認し、消去時にロックを5秒以上待つと失敗する。
表・列・型・制約・索引・トリガー・採番定義・永続関数の前後を `pg_catalog` で比較する。
通常側の未登録変更やリセット失敗は、証跡へ残して以後の試験を止める。自動修復しない。
物理ID・統計・採番の現在値・一時スキーマ・拡張所属の定義は構造指紋に入れない。
永続関数は従来の `drop_all` でも残る。登録済み構造変更試験が残した関数は記録し、
続く通常試験の基準に含める。試験DB全体が毎回新規になる方式ではない。

## 実行と証拠

標準Pythonだけの道具の検査:

```bash
python3 -m unittest discover -s docs/verification/test-speed -p 'test_*.py' -v
bash -n docs/verification/c7-deploy-prep/run_all.sh
```

実DBの合成検査は `run_probes.py --output <担当の報告フォルダ>/probes`。
実装前のconftestを保存してあれば `--before <ファイル>` で、新方式選択が実装前に落ちることも確認できる。
合成の試験と守りを外したconftestは隔離コピーだけに置く。
確定済み行・失敗した取引・両採番・別接続・一時表・設定・構造変更境界を確認し、
消去や振分けを外した版と、未登録の構造変更・閉じ忘れた接続が失敗することも確認する。
正常4件と意図した失敗は別々の記録になり、製品の比較件数には混ぜない。

`run_locked.py` は1回ごとに `flock /home/syou/.claude/autorun/heavy.lock` を取得し、
鍵を手放して終了する。待機秒数は `timings.heavy_lock_wait` に分離する。
鍵の待ち時間を除く `timings.total` は入力コピー・DBとRedis起動・移行・pytest・片付けを含む。
`pytest_seconds` はpytest設定完了からセッション終了まで、`seconds` は試験コンテナの実行時間。
準備・本体・後始末の相別時間、DB操作別の時間・回数も保存する。
同じ結果ラベルは再利用せず、新しいラベルか出力フォルダを選ぶ。

担当の実行は **`--output` と `--history-output` を両方指定**する。
幹の `docs/verification/test-history.tsv` へは書かない。
`--snapshot` の初回は秘密とuploadsを除いて入力を固定し、後続は検証した同じ写しを使う。
毎回、その写しから別の使い捨てコピーとDBを作り、3イメージの実IDを固定して起動する。
試験コンテナはホストの実行者と同じ利用者番号・グループ番号で動かし、一時コピーを片付けられる所有者にする。
旧新でその番号も一致させる（公開コンテナの設定は変更しない）。
公開コンテナの一覧を各実行の前後で読み取り、一致を記録する。
pytest・準備・後始末の失敗や証拠欠落・公開側の変化は道具の非0終了になり、`run_all.sh` もそこで止まる。

## 代表の比較と全体へ進む条件

`representative.txt` は実測前に固定する14モジュールとその順序。
S1指定の13モジュールに案件操作を加えた。静的見込みは350件・DB289件で、実測の正は
収集一覧と `db_modes`。構造変更側140件を厚く含み、通常→構造変更→通常の境界も通る。
全体の構造変更割合とは異なる標本なので、短縮率を全体へ外挿しない。

コードをcommitし、作業ツリーの差分が0であることを確認してから、同じ入力を旧→新で1回ずつ流す。
報告用の変数 `SPEED_PROOF` と `SPEED_HISTORY` はリポジトリ外を指定する。

```bash
mapfile -t speed_targets < docs/verification/test-speed/representative.txt
python3 docs/verification/test-speed/run_locked.py rep-old --reset-mode recreate \
  --snapshot "$SPEED_PROOF/input" --output "$SPEED_PROOF" --history-output "$SPEED_HISTORY" "${speed_targets[@]}"
python3 docs/verification/test-speed/run_locked.py rep-new --reset-mode truncate \
  --snapshot "$SPEED_PROOF/input" --output "$SPEED_PROOF" --history-output "$SPEED_HISTORY" "${speed_targets[@]}"
python3 docs/verification/test-speed/compare_results.py \
  "$SPEED_PROOF/ci-rep-old-result.json" "$SPEED_PROOF/ci-rep-new-result.json" \
  --output "$SPEED_PROOF/representative-comparison.json" --minimum-speedup 30
```

比較の終了値は0＝同等で短縮条件も成立、1＝不一致・失敗・証拠不足、2＝同等だが短縮不足。
**30%未満なら全体を実行せず、数字と理由を報告して止める。標本や候補を替えて再判定しない。**
全体比較は、代表の終了値0の場合だけ、同じcommit・同じsnapshotの `tests/` を
旧1回（`full-old`）、新1回（`full-new`）、新2回目（`full-repeat`）で実行する。
上の `run_locked.py` の対象を `tests/` に替える。各回の間に鍵は必ず返す。
幹が長く待っている時は、次を取得する前に待って幹へ譲る。

旧→新は全件の収集順・合否・skip/xfail理由と名前を完全照合する。
S1の全体採用目安は鍵待ちを除いた総時間20%以上短縮（`--minimum-speedup 20`）。
新→新は `compare_results.py` で速度閾値を指定せず、一致だけを確認する。
1件でも異なる場合、非0終了、または途中終了は採用しない。
1組と再実行1回での確認であり、散発的失敗が将来も起きない統計的保証ではない。

## 幹で切り替える手順と今回の記録

1. S2報告と代表・全体・新方式再実行の比較証拠を確認して採否を決める。
2. 採用時は、幹の試験起動環境に `FW_TEST_DB_RESET_MODE=truncate` を設定する。
   `run_ci_backend.py` と直接pytestの両方が読む。製品の環境変数や公開コンテナへ設定する必要はない。
3. 旧方式へ戻す時は同じ変数を `recreate` にするか外す。
   CIの既定を新しくする場合は司令塔の別判断でCIの試験環境にも設定する。
4. 幹へ統合したcommitでは必要な検証を幹の履歴へ記録する。

S2の実測・終了値・採用保留の理由とcommitは、
`/home/syou/reports/autorun/formwork-cad/lanes/test-speed/S2.md` に記録する。
今回の担当は `HANDOFF.md`・幹の履歴・完成条件の達成状況を更新しない。


## 候補を固定する前の確認（2026-11-24）

- 道具の検査56件成功。新規の守りは実装前の不合格を確認してから実装した。
- 実DBの正常系は旧4件・新4件とも成功。実装前、消去なし、振分けなし、8種類の未登録構造変更、
  接続の閉じ忘れはそれぞれ想定箇所で失敗。14種類の合成検査を主担当が結果・構造差・失敗理由で照合した。
- 採番の1回は検査中に公開画面コンテナのIDが変わったため採らず、その検査だけを再実行した。
  採用した14回は公開側の一覧が前後一致、隔離領域の片付けも成功。
- 証拠は担当の `S2-proof/probes-accepted.json`。代表と全体の速度・同等性は、この候補をcommitしてから測る。
  既定の旧方式と30%の条件は維持する。
