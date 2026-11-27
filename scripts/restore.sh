#!/usr/bin/env bash
# Restore a pg_dump custom-format backup (from scripts/backup.sh) into the compose `db` service.
#
#   scripts/restore.sh backups/consent-consent-20261127T010203Z.dump            # into POSTGRES_DB
#   TARGET_DB=consent_restore_check scripts/restore.sh <file>                   # into another DB
#
# Restoring into the live database REPLACES its contents (--clean --if-exists): stop the backend
# first (docker compose stop backend) and type the database name to confirm (or CONFIRM=<db>).
# The restore runs in ONE transaction: on any error nothing is changed (a new target DB stays empty).
# After a restore run `docker compose exec backend alembic upgrade head` (if the dump is older)
# and `docker compose exec backend python -m app.cli recalc`.
set -euo pipefail
cd "$(dirname "$0")/.."
FILE="${1:?usage: scripts/restore.sh <backup.dump>}"
[ -f "$FILE" ] || { echo "no such file: $FILE" >&2; exit 2; }
if [ -f .env ]; then set -a; . ./.env; set +a; fi
: "${POSTGRES_USER:?POSTGRES_USER not set}"
TARGET="${TARGET_DB:-${POSTGRES_DB:?POSTGRES_DB not set}}"
read -r -a FILES <<< "${COMPOSE_FILES:--f docker-compose.yml}"
DC=(docker compose "${FILES[@]}")
[ -n "${COMPOSE_PROJECT:-}" ] && DC+=(-p "$COMPOSE_PROJECT")

if [ "${CONFIRM:-}" != "$TARGET" ]; then
  read -r -p "Restore into database '$TARGET' (its current contents are replaced)? Type the name: " ans
  [ "$ans" = "$TARGET" ] || { echo "aborted"; exit 1; }
fi
"${DC[@]}" exec -T db psql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 -tAc \
  "SELECT 1 FROM pg_database WHERE datname = '$TARGET'" | grep -q 1 \
  || "${DC[@]}" exec -T db createdb -U "$POSTGRES_USER" "$TARGET"
# --single-transaction: a truncated/corrupt archive (or any error) rolls the whole restore back, so the
# target keeps its previous contents. Without it a dump cut off in its data section left the target
# with --clean's drops applied, half the rows, no PK/FK/indexes and alembic_version = head (docs/17 §V.1).
"${DC[@]}" exec -T db pg_restore -U "$POSTGRES_USER" -d "$TARGET" --clean --if-exists --no-owner \
  --exit-on-error --single-transaction < "$FILE"
echo "restored $FILE into $TARGET"
