#!/bin/sh
# Restore an LRMS backup into the running db container.
# Usage (from project root):  sh ops/restore.sh backups/lrrms_20261202_010000.dump
# WARNING: replaces the current database contents. Stop the backend first:
#   docker compose stop backend
set -eu
FILE=${1:?usage: restore.sh <dump file>}
if [ -f "$FILE.sha256" ]; then
  (cd "$(dirname "$FILE")" && sha256sum -c "$(basename "$FILE").sha256")
fi
docker compose exec -T db sh -c 'pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$FILE"
echo "Restore complete. Start the backend: docker compose start backend"
