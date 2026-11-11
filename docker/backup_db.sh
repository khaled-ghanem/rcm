#!/usr/bin/env bash
# Copies of a server's SQLite databases, made before every deploy (make server-deploy / demo-deploy) or on demand
# (make server-backup / demo-backup). Run from the compose folder (docker/ec2 or docker/demo).
#
# SQLite's online backup API, inside the running container: a consistent copy while the API keeps writing (write-ahead
# log included), checked with integrity_check, then kept on the host in ~/teriaq-backups (mode 700), the newest KEEP
# of each. The copies hold what the database holds (hashes, encrypted clinical text): they never leave the machine.
#   BOOKING=1  also the site's booking database (the demo server)
set -euo pipefail
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
DEST="${BACKUP_DIR:-$HOME/teriaq-backups}"  # teriaq-action sets /srv/teriaq/<deployment>/backups
KEEP=${KEEP:-14}
mkdir -p "$DEST"
chmod 700 "$DEST"

backup() {  # service, the database inside its container, the name of the copies
  local svc=$1 path=$2 name=$3
  if ! docker compose ps --status running --services | grep -qx "$svc"; then
    echo "$name: the $svc service is not running; nothing to copy"
    return 0
  fi
  if ! docker compose exec -T "$svc" test -f "$path"; then
    echo "$name: no database yet at $path"
    return 0
  fi
  docker compose exec -T "$svc" python -c '
import sqlite3, sys
src, dst = sqlite3.connect(sys.argv[1]), sqlite3.connect(sys.argv[2])
src.backup(dst)
ok = dst.execute("pragma integrity_check").fetchone()[0]
dst.close(); src.close()
sys.exit(0 if ok == "ok" else "integrity check: " + ok)' "$path" "$path.backup"
  docker compose cp "$svc:$path.backup" "$DEST/$name-$STAMP.db" >/dev/null
  docker compose exec -T "$svc" rm -f "$path.backup"
  chmod 600 "$DEST/$name-$STAMP.db"
  echo "$name: $DEST/$name-$STAMP.db ($(du -h "$DEST/$name-$STAMP.db" | cut -f1))"
  ls -1t "$DEST/$name-"*.db | tail -n +"$((KEEP + 1))" | xargs -r rm -f
}

backup api /app/data/db/rcm.db rcm
if [ -n "${BOOKING:-}" ]; then
  backup booking /app/data/booking/booking.db booking
fi
