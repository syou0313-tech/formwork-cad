#!/bin/bash
# 使い方: run_scenario.sh <回答> <モード> <案件名>。取込、画面操作、手計算との比較まで通す
S=.; A=$S/../audit; E=$S/emu
$E/run_import.sh pdf/foundation.pdf "$1" "$3" 基礎 0 基礎伏図 $E/drive-$2.log | tail -1 | cut -c1-90
L=$(grep -a IDS $E/drive-$2.log)
PID=$(echo "$L" | python3 -c "import sys,json;l=sys.stdin.read();print(json.loads(l[l.index('{'):])['pid'])")
FID=$(echo "$L" | python3 -c "import sys,json;l=sys.stdin.read();print(json.loads(l[l.index('{'):])['fid'])")
cd /home/syou/worktrees/formwork-cad/fix-editing/frontend
OUT=$S/verify/review PLAYWRIGHT_BROWSERS_PATH=$A/pw-browsers NODE_PATH=$PWD/node_modules timeout 360 node $S/verify/review/scenario.cjs $PID $FID $2 $S/verify/review 2>&1 | cut -c1-2600
python3 $E/recalc.py $PID $E/calc-$2.json 2>&1 | sed -n 4p | cut -c1-120
python3 $E/compare.py $E/calc-$2.json $E/hand-foundation.json $E/truth-foundation.json > $E/cmp-$2.txt
awk 'NR>1 && NF>8 && ($5+0!=0 || $9+0!=0)' $E/cmp-$2.txt | cut -c1-110
tail -1 $E/cmp-$2.txt | cut -c1-120
echo "一致 $(awk 'NR>1 && NF>8 && $5+0==0 && $9+0==0' $E/cmp-$2.txt | wc -l) / $(awk 'NR>1 && NF>8' $E/cmp-$2.txt | wc -l)"
