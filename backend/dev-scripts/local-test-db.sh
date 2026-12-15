#!/usr/bin/env bash
# Throwaway local Postgres for the test suite: no Neon branch, AWS or network.
#
#   dev-scripts/local-test-db.sh start   # init (first time), start, migrate; prints DB_URL
#   dev-scripts/local-test-db.sh stop    # stop the server
#   dev-scripts/local-test-db.sh reset   # stop and delete the data, for a clean schema
#
# Run from backend/. Needs PostgreSQL server binaries (initdb, pg_ctl): on
# macOS `brew install postgresql@16`, on Ubuntu `apt install postgresql`.
# Schema comes from `alembic upgrade head`, so this also checks that the
# migrations build the schema from scratch. `make test-local` wraps it.
set -euo pipefail

PORT="${LOCAL_TEST_DB_PORT:-5433}"
DIR="${LOCAL_TEST_DB_DIR:-${TMPDIR:-/tmp}/skinsense-test-db}"
DB=skinsense_test
URL="postgresql://postgres@localhost:${PORT}/${DB}"
ALEMBIC="${ALEMBIC:-./venv/bin/alembic}"

# Find the server binaries: on PATH (Homebrew) or Debian/Ubuntu's versioned dir.
BIN="$(dirname "$(command -v initdb 2>/dev/null || ls -d /usr/lib/postgresql/*/bin/initdb 2>/dev/null | sort -V | tail -1)")"
if [ ! -x "$BIN/initdb" ]; then
  echo "PostgreSQL server binaries (initdb, pg_ctl) not found." >&2
  exit 1
fi

# initdb refuses to run as root; use the postgres OS user there (cloud containers).
as_pg() {
  if [ "$(id -u)" = 0 ]; then su postgres -s /bin/sh -c "$*"; else sh -c "$*"; fi
}

running() { as_pg "'$BIN/pg_ctl' -D '$DIR/data' status" >/dev/null 2>&1; }

start() {
  mkdir -p "$DIR"
  [ "$(id -u)" = 0 ] && chown postgres "$DIR"
  if [ ! -f "$DIR/data/PG_VERSION" ]; then
    as_pg "'$BIN/initdb' -D '$DIR/data' -U postgres -A trust" >/dev/null
  fi
  if ! running; then
    as_pg "'$BIN/pg_ctl' -D '$DIR/data' -l '$DIR/server.log' -w \
      -o \"-p $PORT -k '$DIR' -c listen_addresses=localhost -c fsync=off\" start" >/dev/null
  fi
  as_pg "'$BIN/psql' -h localhost -p $PORT -U postgres -tAc \"SELECT 1 FROM pg_database WHERE datname = '$DB'\"" | grep -q 1 \
    || as_pg "'$BIN/createdb' -h localhost -p $PORT -U postgres $DB"
  # Alembic keeps its version table in the skinsense schema, so it must exist first.
  as_pg "'$BIN/psql' -h localhost -p $PORT -U postgres -d $DB -qc 'SET client_min_messages = warning; CREATE SCHEMA IF NOT EXISTS skinsense'"
  if ! out="$(DB_URL="$URL" "$ALEMBIC" upgrade head 2>&1)"; then
    echo "$out" >&2
    exit 1
  fi
  echo "$URL"
}

case "${1:-start}" in
  start) start ;;
  stop) running && as_pg "'$BIN/pg_ctl' -D '$DIR/data' -w stop" >/dev/null; echo "stopped" ;;
  reset) running && as_pg "'$BIN/pg_ctl' -D '$DIR/data' -w stop" >/dev/null; rm -rf "$DIR"; echo "deleted $DIR" ;;
  *) echo "usage: $0 [start|stop|reset]" >&2; exit 2 ;;
esac
