# 読取の再実行の測定と修正差分

作業票 T-V2-PERF1。実図面の比較基準は、作り役が保存記録を作ったコミット `9ba0a16c`。差分は `932bf299` を基に作り、作業枝 `867d3cca` の写しにも適用した。両棟とも開発用の回答で一段ずつ実行する。

段別の時間・最大常駐メモリ、上流ファイル別の読込時間、欄と記録の種類別の内訳、前後の比較結果は [測定記録](measurement.json) にある。棟 B の修正前は [関数別の集計](profile-before-B.md) に累積時間と関数単独の時間を上位 30 件ずつ載せた。

棟 B の修正前後は、再起動前に保存した測定結果を使った。S2 の元の実行ファイルは一時保存先から失われた。同じ結果を両方の保存処理で書き出し、バイト一致を確かめた。S4 の照会の記録は、配列の順で比べると 13 件の位置が違う。記録番号ごとに照合すると内容は一致した。棟 A の比較元は `9ba0a16c` と同じ原本・開発用回答で復元した。

## 差分の適用

作業ツリーの直下から順番に実行する。1 本目は保存と上流の版の照合に使う文字列を、記録や頁ごとに変換する。2 本目は上流の照合で計算済みの指紋を使い回す。試験は各差分に含めた。

```bash
git apply --3way docs/verification/harness-v2-perf1/01-json-chunks.patch
git apply --3way docs/verification/harness-v2-perf1/02-reuse-upstream-versions.patch
```

## 測定の再現

`/tmp/formwork-perf1/source/A.path` と `B.path` にそれぞれ原本の絶対パスを 1 行で置く。開発用回答と原本の指紋の一致は `run_answers.py` が確かめる。

```bash
umask 077
perf_dir=/tmp/formwork-perf1
tools_dir="$PWD/docs/verification/harness-v2-perf1"
mkdir -p "$perf_dir"/{input/{A,B},run,logs,source,base,work,work-flow4}
git archive 9ba0a16c | tar -x -C "$perf_dir/base"
git archive 9ba0a16c | tar -x -C "$perf_dir/work-flow4"
git archive feat/wall-bands | tar -x -C "$perf_dir/work"
for patch in "$tools_dir"/*.patch; do
    git -C "$perf_dir/work-flow4" apply "$patch" || break
    git -C "$perf_dir/work" apply "$patch" || break
done
```

保存済みの記録があるときは、受付の写しと各段の出力を複製してから測る。

```bash
for building in A B; do
    cp --reflink=auto /tmp/formwork-flow4/final/"$building"/S*.json \
        /tmp/formwork-flow4/final/"$building"/s0-truth-*.json.gz "$perf_dir/input/$building/"
done
for stage in S2 S4 S5 S6 S3 S1; do
    bash "$tools_dir/run_stage.sh" base B "$stage" || break
done
```

保存済みの記録を失ったときは、比較基準のコミットで受付から順に復元する。このときは `restore` の測定値を修正前に使い、復元した記録との比較と明記する。

```bash
building=B
for stage in S0 S1 S2 S3 S4 S5 S6; do
    bash "$tools_dir/run_stage.sh" restore "$building" "$stage" || break
done
```

修正後の測定と比較の例。同じ手順で対象の棟と段を切り替える。

```bash
building=B
stage=S2
bash "$tools_dir/run_stage.sh" work-flow4 "$building" "$stage"
bash ~/.claude/autorun/heavy-yield.sh python3 "$tools_dir/inspect_output.py" size \
    "$perf_dir/input/$building/$stage.json"
for suffix in '' '-測定' '-照会条件'; do
    baseline="$perf_dir/input/$building/$stage$suffix.json"
    candidate="$perf_dir/run/work-flow4-$building-$stage/$stage$suffix.json"
    if [[ -e "$baseline" || -e "$candidate" ]]; then
        bash ~/.claude/autorun/heavy-yield.sh python3 "$tools_dir/inspect_output.py" compare \
            "$baseline" "$candidate" || break
    fi
done
```

修正後の実行先には上流の記録だけを写し、対象段を新規に実行する。実行先は版・棟・段ごとに分け、複製には書き込みを共有しないコピーを使う。

`/usr/bin/time -v` は鍵を取った後の実時間と最大常駐メモリを測る。両版に同じ関数別計測をかける。親と子の関数の累積時間、最大常駐メモリの増分はそれぞれ重複する。段の計算時間には原図からの再抽出や照会の待ち時間も含む。別プロセスと別スレッドの実行時間は呼び出し元の待ち時間に含まれ、その中の関数別時間は未測定。

比較では一致したバイト列をそのまま通す。バイト列が違う場合は配列の順序、欄の有無、値と型を比較する。実行ごとに変わる差し替え欄の時刻と、照会を試みたときの所要秒は経路と件数を記録して比較から除く。

照会の配列に差があるときは、記録番号が両方に一度ずつあり、番号別の値がすべて一致する場合に、順序が異なる件数も表示する。順序差は比較の結果に残す。

大きさの内訳は各欄と記録の種類ごとに再符号化したバイト数と件数を測り、区切りを足した合計と元のファイル長を照合する。図面ごとに変わる対象名は集約する。資料の繰り返しは、対象の欄名に現れる同一内容の初出以外を数える。入れ子の資料も数えるため、種類をまたいでバイト数を合計しない。
