#!/bin/sh
# Daily backup: PostgreSQL dump + uploaded files. Keeps 30 days.
# Cron example (host): 30 3 * * * cd /opt/cyneprod && ./backup.sh >> backups/backup.log 2>&1
set -eu
cd "$(dirname "$0")"
stamp=$(date +%Y%m%d-%H%M)
mkdir -p backups
docker compose exec -T db pg_dump -U cyneprod -Fc cyneprod > "backups/db-$stamp.dump"
tar -czf "backups/media-$stamp.tar.gz" -C data media
find backups -name 'db-*.dump' -mtime +30 -delete
find backups -name 'media-*.tar.gz' -mtime +30 -delete
echo "backup $stamp ok"
