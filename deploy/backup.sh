#!/usr/bin/env bash
# Nightly: a compressed Postgres dump, kept 14 days. Run from cron on the VM:
#   15 3 * * * cd /opt/uyren/deploy && ./backup.sh >> backups/backup.log 2>&1
set -euo pipefail
umask 077  # dumps hold learners' personal data: owner-only
cd "$(dirname "$0")"
stamp=$(date -u +%Y%m%d-%H%M)
out="backups/uyren-$stamp.dump"
# Write to a temporary name and rename only when complete, so a failed dump never looks like a backup.
trap 'rm -f "$out.tmp"' EXIT
docker compose -f docker-compose.prod.yml exec -T postgres pg_dump -U uyren -Fc uyren > "$out.tmp"
test -s "$out.tmp"
mv "$out.tmp" "$out"
find backups -name 'uyren-*.dump' -mtime +14 -delete
echo "$(date -u +%FT%TZ) backup ok: uyren-$stamp.dump ($(du -h "backups/uyren-$stamp.dump" | cut -f1))"
