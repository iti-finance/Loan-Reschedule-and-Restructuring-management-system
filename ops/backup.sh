#!/bin/sh
# PostgreSQL backup for LRMS.
#   sh backup.sh            -> one backup now
#   sh backup.sh --daemon   -> daily at BACKUP_HOUR (container mode)
# Output: /backups/lrrms_YYYYmmdd_HHMMSS.dump (pg_dump custom format) + .sha256
set -eu
DIR=${BACKUP_DIR:-/backups}
KEEP=${BACKUP_RETENTION_DAYS:-30}

run_backup() {
  ts=$(date +%Y%m%d_%H%M%S)
  f="$DIR/lrrms_$ts.dump"
  mkdir -p "$DIR"
  pg_dump --format=custom --no-owner --file "$f.tmp"
  mv "$f.tmp" "$f"
  sha256sum "$f" > "$f.sha256"
  if [ "${BACKUP_STORAGE_ENABLED:-true}" = "true" ]; then
    storage="$DIR/lrrms_storage_$ts.tar.gz"
    tar -czf "$storage.tmp" -C /storage .
    mv "$storage.tmp" "$storage"
    sha256sum "$storage" > "$storage.sha256"
  fi
  find "$DIR" -name 'lrrms_*.dump*' -mtime +"$KEEP" -delete
  find "$DIR" -name 'lrrms_storage_*.tar.gz*' -mtime +"$KEEP" -delete
  echo "$(date -Iseconds) backup written: $f"
  [ ! -f "${storage:-}" ] || echo "$(date -Iseconds) storage backup written: $storage"
}

if [ "${1:-}" = "--daemon" ]; then
  HOUR=${BACKUP_HOUR:-1}
  while true; do
    if [ "$(date +%H)" -eq "$HOUR" ] && [ ! -f "$DIR/.done_$(date +%Y%m%d)" ]; then
      run_backup && rm -f "$DIR"/.done_* && touch "$DIR/.done_$(date +%Y%m%d)"
    fi
    sleep 300
  done
else
  run_backup
fi
