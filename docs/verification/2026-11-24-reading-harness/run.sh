#!/usr/bin/env bash
# 段 0 の入れ物（使い捨て・DB も Redis も無い・公開側の入れ物と網に触れない）。キーの値は読まない。
#   run.sh <名前> <私有の作業場所> <ask_inner.py の引数…>
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(cd "$HERE/../../.." && pwd); NAME=$1; WORK=$2; shift 2
KEY=${FWRR_AI_ENV_FILE:-/home/syou/Projects/formwork-cad/backend/.env.anthropic}
mkdir -p "$WORK/out"
exec docker run --rm --pull never --name "fwrh-$NAME" --user "$(id -u):$(id -g)" --read-only --tmpfs /tmp --cpus 2 --memory 2g \
  --entrypoint python --env-file "$KEY" -e AI_PROVIDER=anthropic -e DEBUG=true -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  -e JWT_SECRET_KEY=isolated-measurement-only-not-a-real-secret-000000 -e DATABASE_URL=postgresql://x:x@127.0.0.1:1/none \
  -e REDIS_URL=redis://127.0.0.1:1/0 -e ANTHROPIC_MAX_OUTPUT_TOKENS=${FWRH_MAX_OUTPUT:-64000} \
  -v "$ROOT/backend:/app:ro" -v "$HERE:/tool:ro" -v "$WORK/in:/in:ro" -v "$WORK/out:/out" -w /app \
  formwork-cad-backend:latest -B "/tool/${FWRH_TOOL:-ask_inner.py}" "$@"
