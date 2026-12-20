# Neon

Postgres for silver tables and run logs (`skinsense` schema) and user accounts (`accounts` schema). Migrations are Alembic (`backend/migrations/`).

## Branches

| Branch | Used by | `DB_URL` from |
|---|---|---|
| `main` | prod | `skinsense/production/config` secret |
| dev | dev stage, `chalice local`, `dev-scripts/backfill_item_master.py` | `skinsense/dev/config` secret |

Those are the only two. Tests and draft migrations use a throwaway local Postgres instead ([testing.md](../testing.md), [development.md](../development.md#changing-the-database-schema)).

## Production

Only the maintainer applies migrations, with `make update-dev-database` and `make update-prod-database` ([development.md](../development.md#2-apply-pending-migrations)).
