#!/usr/bin/env bash
# Proves a dump restores: loads it into a throwaway database and compares row counts. Changes nothing live.
# Usage: ./restore-check.sh backups/uyren-YYYYMMDD-HHMM.dump [compose file]
set -euo pipefail
dump="$1"; compose="${2:-docker-compose.prod.yml}"
cd "$(dirname "$0")"
psql() { docker compose -f "$compose" exec -T postgres psql -U uyren -v ON_ERROR_STOP=1 "$@"; }
psql -d postgres -c "DROP DATABASE IF EXISTS uyren_restore_check" -c "CREATE DATABASE uyren_restore_check"
docker compose -f "$compose" exec -T postgres pg_restore -U uyren -d uyren_restore_check --no-owner < "$dump"
for table in users mission_runs mission_turns assessments tilmate_tasks; do
  live=$(psql -d uyren -Atc "select count(*) from $table")
  restored=$(psql -d uyren_restore_check -Atc "select count(*) from $table")
  echo "$table: live=$live restored=$restored"
done
psql -d postgres -c "DROP DATABASE uyren_restore_check"
