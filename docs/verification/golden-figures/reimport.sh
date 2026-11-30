#!/usr/bin/env bash
# 板 T-G0 の (4): 今の製品（HTTP → Redis → 処理担当・実際の AI）で、イエローハットと岐阜を 1 つの隔離環境の別々の案件へ
# 取り込み直し、取り込んだままの状態と DB の退避を非公開の場所へ残す（2026-11-29）。
#   reimport.sh <commit> <非公開の置き場>    （flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock の中で流す）
# 取り込み方は前の回と同じ（比べられるように）:
#   イエローハット … 2026-11-24 の import_runs.sh と同じ（階を足さない新しい案件・基礎伏図 1 頁を 1F の伏図として）
#   岐阜           … 2026-11-21 の読み直しと同じ（階 6 つ・構造図 14 頁を 1 回の一括取込で。断面リスト → 柱芯線図 → 伏図）
# 図面のページ画像が外部の AI へ送られ費用が出る（目安 イエローハット 2.7・岐阜 22 米ドル）。送ってよいと判断された図面だけ。
# 途中の 1 つが失敗したら、そこで止める（環境は必ず片付ける）。
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); RR=$HERE/../2026-11-11-real-reading; RH=$HERE/../2026-11-24-reading-harness
COMMIT=$1; OUT=$2
YH_PDF=${YH_PDF:-$HOME/backups/formwork-cad/answer-shelf/drawings/yellowhat/基礎伏図.pdf}
GIFU_PDF=${GIFU_PDF:-$HOME/backups/formwork-cad/intake-20261111/src/02_構造図_260916.pdf}
GIFU_PAGES=${GIFU_PAGES:-"48:SCHEDULE 50:SCHEDULE 52:SCHEDULE 53:SCHEDULE 54:SCHEDULE 58:SCHEDULE 59:SCHEDULE 49:COLUMN_KEY
 37:FLOOR_PLAN:基礎 38:FLOOR_PLAN:1F 39:FLOOR_PLAN:2F 40:FLOOR_PLAN:3F 41:FLOOR_PLAN:4F 42:FLOOR_PLAN:RF"}
# 板 T-K0 の (6)（2026-11-29）: 工区わけの資料を測る時の 3 つの指定（どれも空なら今までと同じ取り込み方）
#   ZONE_PDF      … 岐阜の案件へ、取り込む前に足す資料（名前で工区の図と分かる物。取込の最初に AI が読む）
#   SECOND_PAGES  … 1 回目の後に同じ案件へ append で取り込む頁（通り芯が読めた後の、工区の図の 1 回だけの読み直しを測る）
#   SKIP_CLASSIFY … 1 なら頁の判定（全頁を AI に送る）を飛ばす（頁の役割は GIFU_PAGES で渡すので取り込みには要らない）
#   ZONE_SELECT   … 取り込んだ後に人の答えとして拾う工区（例 A）を選び、GIFU_PAGES を replace で取り込み直す
#                   （板 T-K0 の (6) の後半・選ぶ前と後の AI の要求の数と額と、工区ごとの部材の数を比べる）
ZONE_PDF=${ZONE_PDF:-}; SECOND_PAGES=${SECOND_PAGES:-}; SKIP_CLASSIFY=${SKIP_CLASSIFY:-}; ZONE_SELECT=${ZONE_SELECT:-}
mkdir -p "$OUT"; chmod 700 "$OUT"
export FWQO_STATE_DIR=$OUT/stack; mkdir -p "$FWQO_STATE_DIR"; chmod 700 "$FWQO_STATE_DIR"
finish() { python3 "$RR/live_stack.py" down --record "$OUT/stack-down.json" > "$OUT/down.out" 2>&1; echo "down=$?"; }
trap finish EXIT
date -Is; python3 "$RR/live_stack.py" up "$COMMIT" --record "$OUT/stack-up.json" > "$OUT/up.out" 2>&1 || { echo "up 失敗"; exit 1; }

dump_db() {  # dump_db <出力>: 製品の DB（live_stack.py の iso.DB_NAME＝formwork_rr）を退避し、部材の表が入っているかを確かめる
  # 2026-11-29: 前の版は "$POSTGRES_DB"（容器の既定の postgres）を写し、3.7KB の空の退避になった。片付けで DB は消えるので、
  # 退避が正しいことは片付けの前に確かめる（2026-11-24 の import_runs.sh も同じ行だった）。
  local db
  db=$(docker ps --format '{{.Names}}' | grep -E '^fwrr-stack-[0-9a-f]{8}-db$') || { echo "DB の容器が無い"; return 1; }
  # 2026-11-30 第 193 回: 取込の後に処理担当が続けて動かす裏の処理（図面の文字を読む等）が「実行中」のまま退避に写ると、
  # 退避から 61 分（drawing_words.STUCK_MINUTES）の間は、棚の流しの「図面の文字を読む」がその止まった行を返して 30 分待ち、
  # 失敗する。退避の前に待ち・実行中の行が 0 になるまで最大 20 分待つ（0 にならなければ件数を出して退避は続ける）
  local waited=0 busy
  while :; do
    busy=$(docker exec "$db" psql -U postgres -d formwork_rr -tAc \
      "select count(*) from background_tasks where status in ('PENDING','RUNNING')" 2>/dev/null | tr -d '[:space:]')
    { [ "$busy" = 0 ] || [ $waited -ge 1200 ]; } && break
    sleep 10; waited=$((waited + 10))
  done
  echo "退避の前の裏の処理の待ち ${waited} 秒・待ち／実行中の行 ${busy:-?}"
  docker exec "$db" pg_dump -U postgres formwork_rr | gzip > "$1" || { echo "pg_dump 失敗"; return 1; }
  local tables; tables=$(zcat "$1" | grep -cE '^COPY public\.(members|projects|drawings) ')
  [ "$tables" = 3 ] || { echo "退避に部材・案件・図面の表が無い（$tables／3）"; return 1; }
  echo "退避の確かめ 部材・案件・図面の表 3／3・部材の行 $(zcat "$1" | awk '/^COPY public\.members /{f=1;next} f&&/^\\\.$/{exit} f{n++} END{print n+0}')"
}
if [ "${REIMPORT_DUMP_ONLY:-}" = 1 ]; then dump_db "$OUT/dump-check.sql.gz"; exit $?; fi   # AI を使わずに退避の手順だけを確かめる

add_drawing() {  # add_drawing <pdf>: 今の案件へ図面をもう 1 つ登録する（read_trial.py の API の入口を使う・隔離環境だけ）
  python3 - "$RR" "$1" <<'PY2'
import json, sys, uuid
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import read_trial as rt
api, state, pdf = rt.Api(), rt.load_state(), Path(sys.argv[2])
boundary = uuid.uuid4().hex
raw = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{pdf.name}"\r\n'
       "Content-Type: application/octet-stream\r\n\r\n").encode() + pdf.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
drawing = api.must("POST", f"/api/projects/{state['project_id']}/drawings", raw=raw,
                   ctype=f"multipart/form-data; boundary={boundary}")
print(json.dumps({"drawing": drawing["id"][:8], "pages": drawing.get("page_count")}, ensure_ascii=False))
PY2
}
work_zones() {  # work_zones: 今の案件の工区の決めごと（GET /work-zones）を出す
  python3 - "$RR" <<'PY2'
import json, sys
sys.path.insert(0, sys.argv[1])
import read_trial as rt
api, state = rt.Api(), rt.load_state()
print(json.dumps(api.must("GET", f"/api/projects/{state['project_id']}/work-zones"), ensure_ascii=False, indent=1))
PY2
}
select_zone() {  # select_zone <工区>: AI が読んだ境のまま、拾う工区を人の答えとして選ぶ（PUT /work-zones）
  python3 - "$RR" "$1" <<'PY2'
import json, sys
sys.path.insert(0, sys.argv[1])
import read_trial as rt
api, state = rt.Api(), rt.load_state()
path = f"/api/projects/{state['project_id']}/work-zones"
spec = api.must("GET", path).get("spec") or {}
body = {key: spec[key] for key in ("axis", "grid", "zones", "straddle") if key in spec}
body.update(selected=sys.argv[2], reason="隔離環境の測り（板 T-K0 の (6)）: 人の答えとして拾う工区を選んだ")
print(json.dumps(api.must("PUT", path, body=body), ensure_ascii=False, indent=1))
PY2
}
zone_summary() {  # zone_summary <置き場>: 選ぶ前と後の AI の要求と額、工区ごとの部材の数、聞かなかった符号と柱を 1 つにまとめる
  python3 - "$1" <<'PY2'
import json, sys
from pathlib import Path
d = Path(sys.argv[1])
def usage(name):
    rows = [line for line in (d / name).read_text().splitlines() if line.startswith("{")]
    return json.loads(rows[-1]) if rows else {}
def split(name):
    s = (json.loads((d / name).read_text()).get("split") or {})
    return {"both": (s.get("both") or {}).get("members"), "straddle": (s.get("straddle") or {}).get("members"),
            "unplaced": (s.get("unplaced") or {}).get("members"),
            **{z["name"]: {"members": z.get("members"), "inside": z.get("inside_members")} for z in s.get("zones") or []}}
before, after = usage("usage-1.out"), usage("usage.out")
settings = (json.loads((d / "project.json").read_text()).get("payload") or {}).get("settings") or {}
skipped = [{"page": e.get("page"), **(e.get("work_zone_skipped") or {})}
           for e in settings.get("import_discards") or [] if e.get("work_zone_skipped")]
out = {"before_select": {"requests": before.get("requests"), "usd": before.get("usd_estimate_total"),
                         "zones": split("work-zones-1.json")},
       "after_select_import": {"requests": (after.get("requests") or 0) - (before.get("requests") or 0),
                               "usd": round((after.get("usd_estimate_total") or 0) - (before.get("usd_estimate_total") or 0), 4),
                               "zones": split("work-zones-3.json")},
       "work_zone_skipped": skipped}
(d / "zone-summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
print(json.dumps(out, ensure_ascii=False))
PY2
}

one() {  # one <名前> <setup の引数…> -- <import の引数…>
  local name=$1; shift
  export FWRR_PRIVATE_DIR=$OUT/$name; mkdir -p "$FWRR_PRIVATE_DIR"; chmod 700 "$FWRR_PRIVATE_DIR"
  local setup=(); while [ "$1" != "--" ]; do setup+=("$1"); shift; done; shift
  python3 "$RR/read_trial.py" setup "${setup[@]}" > "$FWRR_PRIVATE_DIR/setup.out" 2>&1 || { echo "$name setup 失敗"; return 2; }
  if [ "$name" = gifu ] && [ -n "$ZONE_PDF" ]; then add_drawing "$ZONE_PDF" > "$FWRR_PRIVATE_DIR/zone-upload.out" 2>&1 \
      || { echo "$name 工区の資料の登録 失敗"; return 2; }; echo "$name 工区の資料の登録=0"; fi
  [ "$SKIP_CLASSIFY" = 1 ] || { python3 "$RR/read_trial.py" classify > "$FWRR_PRIVATE_DIR/classify.out" 2>&1; echo "$name classify=$?"; }
  local t0=$SECONDS
  python3 "$RR/read_trial.py" import "$@" > "$FWRR_PRIVATE_DIR/import.out" 2>&1; local rc=$?
  echo "$name import=$rc 秒=$((SECONDS - t0))"
  [ "$name" = gifu ] && [ -n "$ZONE_PDF" ] && { work_zones > "$FWRR_PRIVATE_DIR/work-zones-1.json" 2>&1; echo "$name 工区の読み 1=$?"; }
  if [ "$rc" = 0 ] && [ "$name" = gifu ] && [ -n "$SECOND_PAGES" ]; then
    t0=$SECONDS
    # shellcheck disable=SC2086
    python3 "$RR/read_trial.py" import --mode append --pages $SECOND_PAGES > "$FWRR_PRIVATE_DIR/import-2.out" 2>&1; rc=$?
    echo "$name import 2=$rc 秒=$((SECONDS - t0))"
    [ -n "$ZONE_PDF" ] && { work_zones > "$FWRR_PRIVATE_DIR/work-zones-2.json" 2>&1; echo "$name 工区の読み 2=$?"; }
  fi
  if [ "$rc" = 0 ] && [ "$name" = gifu ] && [ -n "$ZONE_PDF" ] && [ -n "$ZONE_SELECT" ]; then
    python3 "$RR/read_trial.py" usage > "$FWRR_PRIVATE_DIR/usage-1.out" 2>&1; echo "$name 選ぶ前の使用量=$?"
    select_zone "$ZONE_SELECT" > "$FWRR_PRIVATE_DIR/work-zones-selected.json" 2>&1 || { echo "$name 工区を選ぶ 失敗"; return 2; }
    echo "$name 工区を選ぶ=0（$ZONE_SELECT）"
    t0=$SECONDS
    # shellcheck disable=SC2086
    python3 "$RR/read_trial.py" import --mode replace --pages $GIFU_PAGES > "$FWRR_PRIVATE_DIR/import-zone.out" 2>&1; rc=$?
    echo "$name 選んだ後の取込=$rc 秒=$((SECONDS - t0))"
    work_zones > "$FWRR_PRIVATE_DIR/work-zones-3.json" 2>&1; echo "$name 工区の読み 3=$?"
  fi
  python3 "$RH/collect_state.py" "$FWRR_PRIVATE_DIR" > "$FWRR_PRIVATE_DIR/collect.out" 2>&1; echo "$name collect=$?"
  python3 "$RR/read_trial.py" usage > "$FWRR_PRIVATE_DIR/usage.out" 2>&1; tail -1 "$FWRR_PRIVATE_DIR/usage.out"
  [ -f "$FWRR_PRIVATE_DIR/work-zones-3.json" ] && { zone_summary "$FWRR_PRIVATE_DIR"; echo "$name 選ぶ前後のまとめ=$?"; }
  return $rc
}

ONLY=${REIMPORT_ONLY:-both}   # both・yellowhat・gifu（1 回の時間に収めるため 1 案件ずつも流せる）
[ "$ONLY" = gifu ] || one yellowhat --plain --name "T-G0 イエローハット取り直し" --pdf "$YH_PDF" -- --page 1 --role FLOOR_PLAN --floor 1F || exit 3
[ "$ONLY" = gifu ] || dump_db "$OUT/after-yellowhat.sql.gz" || exit 5   # 岐阜で止まってもイエローハットを失わない
# shellcheck disable=SC2086
[ "$ONLY" = yellowhat ] || one gifu --name "T-G0 岐阜取り直し" --pdf "$GIFU_PDF" -- --mode replace --pages $GIFU_PAGES || exit 4

dump_db "$OUT/after-import.sql.gz" || exit 5
sha256sum "$OUT/after-import.sql.gz"; date -Is
