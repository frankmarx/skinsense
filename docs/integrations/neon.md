# Neon

Postgres for silver tables and run logs (`skinsense` schema) and user accounts (`accounts` schema). Migrations are Alembic (`backend/migrations/`).

## Branches

| Branch | Used by | `DB_URL` from |
|---|---|---|
| `main` | prod | `skinsense/production/config` secret |
| dev | dev stage, `chalice local`, `dev-scripts/backfill_item_master.py` | `skinsense/dev/config` secret |

Those are the only two. Tests and draft migrations use a throwaway local Postgres instead ([testing.md](../testing.md), [development.md](../development.md#changing-the-database-schema)).

## Connection settings

`chalicelib/db.py` builds one engine per Lambda container (works with the direct or the `-pooler` endpoint in `DB_URL`):

| Setting | Value | Why |
|---|---|---|
| `pool_size`, `max_overflow` | 1, 0 | A Lambda handles one request at a time, so one connection is enough; more would multiply across containers against Neon's connection limit. |
| `pool_pre_ping` | on | Neon closes connections when compute suspends. A warm container checks its connection before use and reconnects instead of failing. |
| `pool_recycle` | 300 s | Matches Neon's default 5-minute suspend, so old connections are replaced before they go stale. |

A pool of one rather than `NullPool` keeps the connection across invocations: a run opens many short sessions (run logs, ETL), and reconnecting for each would add a TLS handshake every time. Code must not open a session while another is open in the same request; it would wait for the one connection and time out after 30 s. Tests use their own connection for `db_session` for the same reason ([testing.md](../testing.md)).

## Production

Only the maintainer applies migrations, with `make update-dev-database` and `make update-prod-database` ([development.md](../development.md#2-apply-pending-migrations)).
