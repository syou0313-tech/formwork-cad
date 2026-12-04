#!/usr/bin/env bash
# 重い処理の鍵を通し、一棟・一段を測る。restore は失われた比較用の記録を復元する。
set -euo pipefail
umask 077
perf_dir=/tmp/formwork-perf1
branch_copy=$1
building=$2
stage=$3
case "$branch_copy/$building/$stage" in
    base/[AB]/S[1-6]|work-flow4/[AB]/S[1-6]|restore/[AB]/S[0-6]) ;;
    *) echo '版（base・work-flow4・restore）、棟（A・B）、段を指定してください' >&2; exit 2 ;;
esac
tools_dir=$(cd -- "$(dirname -- "$0")" && pwd)
source_file="$perf_dir/source/$building.path"
if [[ ! -s "$source_file" ]]; then
    printf '原本のパスを %s に保存してください\n' "$source_file" >&2
    exit 2
fi
prefix="$perf_dir/logs/$branch_copy-$building-$stage"
if [[ "$branch_copy" == restore ]]; then
    output="$perf_dir/input/$building"
    mkdir -p "$output"
    if [[ -e "$output/$stage.json" ]]; then
        echo '比較用の記録は既にあります' >&2
        exit 2
    fi
    cd "$perf_dir/base"
else
    output="$perf_dir/run/$branch_copy-$building-$stage"
    mkdir "$output"
    for (( prior=0; prior < ${stage#S}; prior++ )); do
        cp --reflink=auto "$perf_dir/input/$building/S$prior.json" "$output/"
    done
    cp --reflink=auto "$perf_dir/input/$building/"s0-truth-*.json.gz "$output/"
    cd "$perf_dir/$branch_copy"
fi
runner=(docs/verification/harness-v2-e2e/run_answers.py)
if [[ ${PERF1_PROFILE:-1} == 1 ]]; then
    runner=("$tools_dir/profile_stage.py" "$prefix" "${runner[0]}")
fi
while true; do
    status=0
    bash ~/.claude/autorun/heavy-yield.sh /usr/bin/time -v -o "$prefix.time" env \
        PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend \
        python3 "${runner[@]}" \
        "$(cat "$source_file")" - "$output" --from-pdf --stage "$stage" \
        --answers "docs/verification/harness-v2-e2e/answers/$building.json" \
        >>"$prefix.stdout" 2>>"$prefix.stderr" || status=$?
    printf '%s\n' "$status" >"$prefix.status"
    if [[ "$status" != 75 ]]; then
        exit "$status"
    fi
    sleep 30
done
