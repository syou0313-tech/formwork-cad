# 棟 B の表の役目・境界への開発用回答

完成の条件 1 のうち、頁や表の確認待ちから断面の照合へ進む経路を確かめる。既存の開発用回答を引き継いだ。回答は開発用の代役で、翔さんの承認は未確認。[回答ファイル](B.json)・[追加した回答の根拠](evidence.md)

## 実測

| 棟 B の実行 | 断面が決まった符号 | リスト段の開いた問い |
| --- | ---: | ---: |
| 取り込み時の保存記録 | 531／1,473 | 539 |
| 59 頁の役目の回答だけ追加 | 1,176／1,473 | 537 |
| 頁の役目・表の役目・表の境界の回答を追加 | 1,199／1,473 | 511 |

59 頁の回答が 645 件、48 頁の表の境界の回答が 23 件の断面確定につながった。追加で流した二つの実行とも、頁の役目・土台・リストの終了値は順に 0、0、0。各段の門は「仮で進める」。

59 頁への回答だけを足した時、ほかの 70 頁の頁・図の記録と、59 頁に頼らない符号 662 件の照合記録は同じだった。ほかの頁の断面台帳では差し替え記録の時刻が 56 行で変わり、値と状態の差分は 0 行だった。

追加した 18 件のうち、頁の役目 1 件と表の境界 4 件を受理した。リスト段では表の役目 12 件に回答の受け口がなく、48 頁の残る境界 1 件は、指した範囲から新しい升目を回収できず開いたままだった。71 頁では確定した升目 2 表に対して、同頁を出典とする断面台帳の行は 0。受理した 5 件の保存回答に開発用の印が残った。[測定結果](measurement.json)

## 棟 B を流し直す

作業ツリーの直下で実行する。受付の記録と圧縮した写しを、新しく作った出力先へ写す。頁の役目から順に、一段ずつ既存の入口へ渡す。実際の人工知能の呼び出しは 0。

```bash
(
  set -eu
  baseline=/tmp/formwork-flow2b/final/B
  original="$(cat /tmp/formwork-sol-s2-20261201/B.source)"
  fixture=${PRE15_ANSWERS:-docs/verification/harness-v2-pre15/B.json}
  out=$(mktemp -d /tmp/formwork-v2pre15-B.XXXXXX)
  intake=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["受付の写し"])' "$baseline/S0.json")
  cp "$baseline/S0.json" "$baseline/$intake" "$out/"
  printf '出力先 %s\n' "$out"
  for stage in S1 S2 S3; do
    rc=0
    bash ~/.claude/autorun/heavy-yield.sh env \
      PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend \
      python3 docs/verification/harness-v2-e2e/run_answers.py \
      "$original" "$baseline/$intake" "$out" --stage "$stage" --answers "$fixture" || rc=$?
    printf '%s\n' "$rc" >"$out/$stage.status"
    if [ "$rc" -ne 0 ]; then exit "$rc"; fi
  done
)
```

保存済みの頁・リストの記録から問いを抽出した。各行の件数は、台帳でその番号を待っている断面行と、照合でその番号を直接参照する伏図の符号の数。ほかに残る確認や答えの受け口の有無によって、実際に確定する件数は異なる。[問い一覧](questions.md)

```bash
bash ~/.claude/autorun/heavy-yield.sh python3 \
  docs/verification/harness-v2-pre15/inspect_run.py /tmp/formwork-flow2b/final/B
```

一つの答えの影響を調べる時は、既存の回答ファイルに、今回の 59 頁への回答 1 件だけを追加した写しを作る。`PRE15_ANSWERS` にその写しを設定し、上の手順を別の出力先で実行する。

```bash
PRE15_ANSWERS=$(mktemp /tmp/formwork-pre15-single.XXXXXX.json)
export PRE15_ANSWERS
python3 - "$PRE15_ANSWERS" <<'PY'
import json
import sys
from pathlib import Path

base = json.loads(Path("docs/verification/harness-v2-e2e/answers/B.json").read_text())
combined = json.loads(Path("docs/verification/harness-v2-pre15/B.json").read_text())
number = "Q-S1-16605dbac5d9-p59-role"
base["人への問い"][number] = combined["人への問い"][number]
Path(sys.argv[1]).write_text(json.dumps(base, ensure_ascii=False, indent=2) + "\n")
PY
```

`single` に単独回答の出力先を設定し、次の命令で比較する。59 頁の問いを参照するか、59 頁の断面台帳を前後いずれかで参照する符号を、その答えに頼る符号と数える。伏図の符号の照合記録を記録番号で突き合わせ、値・状態・理由・根拠・問いの参照の差分を調べる。

```bash
for stage in S1 S3; do
  bash ~/.claude/autorun/heavy-yield.sh python3 \
    docs/verification/harness-v2-pre15/inspect_run.py /tmp/formwork-flow2b/final/B \
    --after "$single" --stage "$stage"
done
```
