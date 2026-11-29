#!/usr/bin/env bash
# 工区の反映の前の実画面の確かめ（第 183 回）。重い鍵の中で 1 回だけ流す:
#   flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock bash docs/verification/tk0b-deploy-prep/screen.sh <commit> <画面のイメージ>
# 1. visual-quality/shoot.py --hold で岐阜の計算後の写しの隔離環境（fwvq-）を起こす
# 2. AI が工区の図から読んだのと同じ形の「人の答えの無い」工区の決めごと（境 XA7・A＝XA8 側・B＝XA6 側）を写しに足す
# 3. screen.mjs で質問の一覧の最初の 1 問と拾う工区の窓を 1366／1920 で撮り、1920 で A を選んで保存する
# 4. 片付け（shoot.py が自分の入れ物と網だけを消す）
set -u
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
COMMIT=${1:?commit}
IMAGE=${2:?image}
SCRATCH=$HOME/backups/formwork-cad/visual-quality/scratch
OUT=$HOME/reports/autorun/formwork-cad/visual/tk0b-screen
mkdir -p "$OUT"
rm -f "$SCRATCH/job.json" "$SCRATCH/stop"
python3 -I "$ROOT/docs/verification/visual-quality/shoot.py" tk0b-screen "$COMMIT" --image "$IMAGE" --case gifu --hold \
  > "$OUT/shoot.log" 2>&1 &
SHOOT=$!
for _ in $(seq 1 360); do
  [ -f "$SCRATCH/job.json" ] && break
  kill -0 $SHOOT 2>/dev/null || break
  sleep 5
done
RC=1
if [ -f "$SCRATCH/job.json" ]; then
  PID=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["pid"])' "$SCRATCH/job.json")
  docker exec -i fwvq-api python -B - "$PID" > "$OUT/convention.log" 2>&1 <<'PY'
import asyncio, json, sys
from uuid import UUID
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from src.config import settings
from src.db.models import EstimatingConvention, Project
from src.services import work_zones as zones
async def main(pid):
    engine = create_async_engine(settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        project = await db.get(Project, UUID(pid))
        value = {"axis": "X", "grid": "XA7", "zones": [{"name": "A", "toward": "XA8"}, {"name": "B", "toward": "XA6"}],
                 "selected": zones.SELECT_BOTH, "straddle": zones.STRADDLE_PRORATE,
                 "source": {"by": "ai", "reader": "screen-check", "filename": "工区わけ説明.pdf", "page": 1,
                            "agree_pages": 7, "evidence": "赤線が XA7 の上", "on_line": "XA7", "reasons": [], "candidates": []}}
        db.add(EstimatingConvention(organization_id=project.organization_id, scope="project", project_id=project.id,
                                    key=zones.CONVENTION_KEY, value=value, standard_value={"selected": zones.SELECT_BOTH},
                                    reason="AI が 工区わけ説明.pdf の 1 頁の工区の図から読んだ仮の境（人が確かめるまで「両方」）"))
        await db.commit()
    await engine.dispose()
    print(json.dumps({"ok": True}))
asyncio.run(main(sys.argv[1]))
PY
  WIN_JOB=$(wslpath -w "$SCRATCH/job.json")
  WIN_JS=$(wslpath -w "$ROOT/docs/verification/tk0b-deploy-prep/screen.mjs")
  timeout 900 "/mnt/c/Program Files/nodejs/node.exe" "$WIN_JS" "$WIN_JOB" > "$OUT/screen.log" 2>&1
  RC=$?
fi
touch "$SCRATCH/stop"
wait $SHOOT
echo "screen_exit=$RC shoot_exit=$?"
exit $RC
