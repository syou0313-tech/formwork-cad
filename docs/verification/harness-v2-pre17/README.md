# 人工知能への照会と人の入力の差分

監査 T-V2-AIPORT1-A の指摘番号に合わせた補足修正。作業枝には先行修正 `fa784d0c` と、失敗予定の印を外した再現試験が入っている。この差分は、その上で再現した問題を直す。

## 取り込み

対象は作業枝 `feat/wall-bands` の作業ツリー直下。再現試験は `backend/tests/test_harness_v2_pre11_ports.py` と `backend/tests/test_harness_v2_pre11_resume.py`。両方が未収録の控えで元の試験が必要な場合は、コミット `4497fcf9` から取り込める。先行修正後の作業枝では、失敗予定の印を外して更新済みの二ファイルを使う。

```bash
# 再現試験がまだない控えで元の版を参照する場合
git restore --source=4497fcf9 --worktree -- \
  backend/tests/test_harness_v2_pre11_ports.py \
  backend/tests/test_harness_v2_pre11_resume.py
```

先行修正を含む作業枝の先端 `2be88c88` から、下の順に当てる。各差分の対象試験を次の表で引ける。

```bash
(
  patch_dir=/home/syou/worktrees/formwork-cad/v2-prep/docs/verification/harness-v2-pre17
  for number in 11 14 15 12 13; do
    git apply --3way "$patch_dir/${number}.patch" || exit 1
  done
)
```

## 修正と再現試験

| 差分 | 変更した場所 | 再現試験と確認点 |
| --- | --- | --- |
| 11 | `provider.py` の `HarnessAnthropicService.analyze_with_prompt` と `_unique_object` | `test_provider_rejects_invalid_answers_after_two_sends` と `test_provider_keeps_raw_text_for_each_rejected_answer` に重複欄、閉じていないコード囲み、囲みの外の文字を追加。拒否した二回とも原文が読み戻せる。旧形式の空一覧は既存試験で一回の送信を確認。 |
| 14 | `provider.py` の受信、`attempt_journal.py` の `AttemptJournal`、`question_flow.py` の `_ReservedAttempt`、`pipeline_ai.py` の `_CapturedTransport.call` と `_TracingLedger` | `test_uncertain_send_is_not_repeated_on_restart`。応答の本文を断片ごとに保存し、途中の使用量を同じ試行に残す。中断時の終了処理が走る例と、走らない例で、費用枠が残っていても再送せず、予約額を一回だけ実額不明分に移す。 |
| 15 | `pipeline_ai.py` の `PipelineAI.for_stage`、`s6_stage.py` の `_door_ledger` | `test_joinery_judges_work_in_parallel_and_keep_each_reply`。建具三問を設定どおり最大二問並行で送り、二問目が先に返っても記号と試行の原文を取り違えない。部分計算を先に判定できる既存の建具処理を使う。 |
| 12 | `s7_stage.py` の `_Stage.cached` と `run_stage`、`s6_stage.py` の `_door_ledger` と `run_stage` | `test_only_the_answered_floor_and_its_edges_are_recalculated`、`test_joinery_answer_remeasures_only_the_symbol_with_the_changed_answer`。無関係な床と建具は保存値を使い、存在しない依存番号があれば測り直す。同じ段で作った共有辺、開口、原図の証拠を依存番号で引く。 |
| 13 | `pipeline.py` の `_replacement_intake`、`_execute`、`run_stage`、`s0_intake.py` の `answer_replacement`、`answer_record`、`s6_stage.py` の `_read_joinery` | `test_pipeline_accepts_scan_page_replacement_and_tracks_both_file_hashes` で回答者・時刻・元の対象を照合。 `test_non_file_replacement_leaves_the_question_open`、`test_second_page_replacement_references_original_page_numbers`、`test_page_replacement_preserves_independent_foundation_figure` で誤入力、二度目の差し替え、別頁の土台の再利用を確認。 |

指摘12の試験ファイルは `backend/tests/test_harness_v2_s7_pipeline.py` と `backend/tests/test_harness_v2_pre6b_joinery.py`。他は最初に挙げた二ファイル。全試験は次の命令で流す。

```bash
bash ~/.claude/autorun/heavy-yield.sh env \
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend \
  DATABASE_URL=postgresql+asyncpg://test:test@127.0.0.1:1/formwork_test \
  python3 -m pytest -p no:cacheprovider backend/tests/test_harness_v2_*.py -q
```

## 実図面で照合する点

- 提供元が原文を返してから段の保存までで中断した場合、同じ問いの試行に使用量と実額が残り、再開時に同じ送信を数えない。受信途中で止まった場合は保存済みの原文と使用量を残し、実額不明として確認に回る。費用枠不足で未送信だった問いを、停止理由が解消した後に送れるかも確認する。
- 建具が複数ある段で、判断する役の設定上限、元の台帳順、記号ごとの原文と回答、照合後の採否がそろう。訂正した建具と無関係な建具で、再測定の回数と照会の回数を確認する。
- 人が高さに答えたあと、変更した値を使う床と共有辺が更新される。別の床の値と差し替え時刻、依存が読めない記録の扱いを確認する。
- 画像頁の修正版を二度足した場合は、原図内と通しの頁番号、前後の指紋、回答者、原図から新頁へたどれる記録を照合する。壊れたファイルの丸ごと差し替えも受付から確認する。別頁は問い番号と土台の再測定回数を照合する。

図面の一棟を使った流し直し、実際の人工知能の応答と費用、正解の数量との差は未測定。

## 試験結果

| 順番 | 追加・強化した再現ケース | 写しの第2版の全試験 | 終了値 |
| --- | ---: | ---: | ---: |
| 11 | 6 | 1,121件通過 | 0 |
| 14 | 2 | 1,123件通過 | 0 |
| 15 | 1 | 1,124件通過 | 0 |
| 12 | 2 | 1,126件通過 | 0 |
| 13 | 4 | 1,129件通過 | 0 |
| 最新先端への適用後 | 15／15 | 1130件通過 | 0 |

段ごとの試験は `9d03a18f` を基点とし、注記の既存試験一件の代役だけを写しで調整した。作業枝の `2be88c88` が原文と梁種別の照合を追加し、元の注記試験がそのまま通ることを確かめた。納品する五つの差分を独立した写しに `git apply --check` と `git apply --3way` で順に当て、全試験を流し直した。
