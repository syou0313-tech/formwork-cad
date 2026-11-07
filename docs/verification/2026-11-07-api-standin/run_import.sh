#!/bin/bash
# 使い方: run_import.sh <pdf> <回答json> <案件名> <階> <標高> <表題> <ログ>
E=./emu
cd $E
rm -f req/*.txt req/*.png req/*.done res/*.json
python3 autoanswer.py $E "$2" "$6" "$4" 200 > "$7.auto" 2>&1 &
A=$!
timeout 200 python3 drive.py "$1" "$3" "$4" "$5" > "$7" 2>&1
kill $A 2>/dev/null
grep -a "取込" "$7" | cut -c1-260
grep -a "IDS" "$7"
