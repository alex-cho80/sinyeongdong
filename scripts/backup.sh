#!/usr/bin/env bash
# Database backup: pg_dump custom format (-Fc) from the compose `db` service into BACKUP_DIR,
# file name consent-<db>-<UTC timestamp>.dump. Nothing is written inside the container.
#
#   scripts/backup.sh                       # dev stack (docker-compose.yml)
#   COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml" scripts/backup.sh
#   BACKUP_DIR=/srv/backups COMPOSE_PROJECT=myproj scripts/backup.sh
#   BACKUP_DB=other_db scripts/backup.sh        # another database of the same server
#
# Reads POSTGRES_USER / POSTGRES_DB from .env (or the environment). Keep backups OUTSIDE the host
# disk too (they contain personal data: owner names, encrypted contacts): encrypt + copy off-site.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -f .env ]; then set -a; . ./.env; set +a; fi
: "${POSTGRES_USER:?POSTGRES_USER not set}"
DB="${BACKUP_DB:-${POSTGRES_DB:?POSTGRES_DB not set}}"
DIR="${BACKUP_DIR:-./backups}"
read -r -a FILES <<< "${COMPOSE_FILES:--f docker-compose.yml}"
DC=(docker compose "${FILES[@]}")
[ -n "${COMPOSE_PROJECT:-}" ] && DC+=(-p "$COMPOSE_PROJECT")

mkdir -p "$DIR"
chmod 700 "$DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="$DIR/consent-${DB}-${STAMP}.dump"
umask 077
"${DC[@]}" exec -T db pg_dump -U "$POSTGRES_USER" -d "$DB" -Fc --no-owner > "$OUT.partial"
mv "$OUT.partial" "$OUT"
# sanity check: the archive must list its contents
"${DC[@]}" exec -T db pg_restore --list < "$OUT" > /dev/null
echo "backup written: $OUT ($(wc -c < "$OUT") bytes)"
