#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
export PYTHONDONTWRITEBYTECODE=1
repo=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
stamp=${1:?Specify the backup timestamp}
[[ $stamp =~ ^[0-9]{8}_[0-9]{6}$ ]]
backup="$HOME/backups/formwork-cad"
public() {
    docker ps --format '{{.Names}} {{.ID}} {{.Image}}' |
        awk '$1 ~ /^formwork-.*-dev$/' | sort
}
before=$(public)
[[ $(wc -l <<< "$before") == 6 ]]
scratch=$(mktemp -d)
prefix="fw-restore-${scratch##*.}"
network="$prefix-net"
db="$prefix-db"
api="$prefix-api"
redis="$prefix-redis"
cleanup() {
    local rc=$?
    trap - EXIT
    set +e
    local resource
    for resource in "$api" "$redis" "$db"; do
        if docker container inspect "$resource" >/dev/null 2>&1; then
            docker rm -fv "$resource" >/dev/null || rc=1
        fi
    done
    if docker network inspect "$network" >/dev/null 2>&1; then
        docker network rm "$network" >/dev/null || rc=1
    fi
    local after
    after=$(public) && [[ $after == "$before" ]] && echo 'public_containers_unchanged=6' || rc=1
    rm -rf -- "$scratch" || rc=1
    if (( rc == 0 )); then echo 'isolated_cleanup=ok'; fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'echo "Drill failed at run.sh line $LINENO" >&2' ERR
cd "$scratch"
cp -- "$backup/formwork_dev_$stamp.sql.gz" dump.gz
cp -- "$backup/formwork_uploads_$stamp.tar.gz" uploads.tar.gz
gzip -t dump.gz uploads.tar.gz
mkdir code uploads
git -C "$repo" archive HEAD backend | tar -x -C code
mkdir -p code/backend/uploads
echo "backup_timestamp=$stamp"
echo "backend_commit=$(git -C "$repo" rev-parse HEAD)"
docker network create --internal "$network" >/dev/null
[[ $(docker network inspect --format '{{.Internal}}' "$network") == true ]]
docker run --pull never -d --name "$db" --network "$network" \
    -e POSTGRES_HOST_AUTH_METHOD=trust postgis/postgis:17-3.5 >/dev/null
docker run --pull never -d --name "$redis" --network "$network" \
    redis:7-alpine redis-server --save '' --appendonly no >/dev/null
for ((attempt=0; attempt<60; attempt++)); do
    if docker exec "$db" psql -X -h 127.0.0.1 -U postgres -d postgres -Atc 'select 1' >/dev/null 2>&1; then
        break
    fi
    sleep 1
done
docker exec "$db" createdb -U postgres -T template0 restore_drill
gzip -dc dump.gz | docker exec -i "$db" psql -X -q -v ON_ERROR_STOP=1 \
    --single-transaction -U postgres -d restore_drill -f - >/dev/null 2>&1
echo 'restore_pipeline_exit=0'
python3 "$repo/docs/verification/restore-drill/verify.py" "$db"
schema_version() {
    docker exec "$db" psql -X -At -v ON_ERROR_STOP=1 -U postgres -d restore_drill \
        -c 'select version_num from alembic_version order by 1'
}
restored_version=$(schema_version)
api_image=$(docker image inspect --format '{{.Id}}' formwork-cad-backend:latest)
echo "backend_dependency_image=$api_image"
docker run --pull never -d --name "$api" --network "$network" \
    --mount "type=bind,source=$scratch/code/backend,target=/app,readonly" \
    --mount "type=bind,source=$scratch/uploads,target=/app/uploads,readonly" \
    -e "DATABASE_URL=postgresql://postgres@$db:5432/restore_drill" \
    -e "REDIS_URL=redis://$redis:6379/0" -e PYTHONDONTWRITEBYTECODE=1 -e DEBUG=true \
    -e ANTHROPIC_API_KEY= -e GEMINI_API_KEY= -e OPENAI_API_KEY= -e SENTRY_DSN= \
    --entrypoint bash "$api_image" -c '
        export JWT_SECRET_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(48))")
        exec bash /app/entrypoint.sh uvicorn src.main:app --host 127.0.0.1 --port 8000
    ' >/dev/null
docker exec -i "$api" python - < "$repo/docs/verification/restore-drill/login.py"
started_version=$(schema_version)
[[ -n $restored_version && $started_version == "$restored_version" ]]
echo "alembic_after_start=$started_version"
