#!/usr/bin/env bash
# formwork-cad DB の日次バックアップ（2026-07-28 フェーズ0-7 で新設）
#
# 登録先: syou の crontab（起動時 + 毎日12:00 の2本。WSL は常時起動でないため）
#   @reboot sleep 180 && ~/Projects/formwork-cad/scripts/db_backup.sh >> ~/backups/formwork-cad/backup.log 2>&1
#   0 12 * * * ~/Projects/formwork-cad/scripts/db_backup.sh >> ~/backups/formwork-cad/backup.log 2>&1
# 保持: 14世代（それ以前は自動削除）
# 復元例: gunzip -c <file>.sql.gz | docker compose -f docker-compose.dev.yml exec -T db psql -U postgres formwork_dev
set -euo pipefail

BACKUP_DIR="${HOME}/backups/formwork-cad"
COMPOSE_FILE="${HOME}/Projects/formwork-cad/docker-compose.dev.yml"
mkdir -p "${BACKUP_DIR}"

# 同日実行済みならスキップ（@reboot と 12:00 の二重発火対策）
TODAY=$(date +%Y%m%d)
if ls "${BACKUP_DIR}"/formwork_dev_"${TODAY}"_*.sql.gz >/dev/null 2>&1; then
    echo "$(date '+%F %T') skip: 本日分は取得済み"
    exit 0
fi

STAMP=$(date +%Y%m%d_%H%M%S)
OUT="${BACKUP_DIR}/formwork_dev_${STAMP}.sql.gz"

docker compose -f "${COMPOSE_FILE}" exec -T db pg_dump -U postgres formwork_dev | gzip > "${OUT}"

# 空ダンプ（DBコンテナ停止など）をバックアップ成功と誤認しない
if [ ! -s "${OUT}" ]; then
    rm -f "${OUT}"
    echo "$(date '+%F %T') backup FAILED: empty dump（dbコンテナ停止の可能性）" >&2
    exit 1
fi

# 14世代を超えた分を削除
ls -1t "${BACKUP_DIR}"/formwork_dev_*.sql.gz | tail -n +15 | xargs -r rm -f

echo "$(date '+%F %T') backup ok: $(basename "${OUT}") ($(du -h "${OUT}" | cut -f1))"
