# Neon

Postgres for silver tables and run logs (`skinsense` schema) and user accounts (`accounts` schema). Migrations are Alembic (`backend/migrations/`).

## Branches

| Branch | Used by | `DB_URL` from |
|---|---|---|
| `main` | prod | `skinsense/production/config` secret |
| dev/test | dev stage, `chalice local`, draft migrations, `db` tests against Neon | `skinsense/dev/config` secret, or `chalicelib/tests/.env.test` for tests |

Most tests don't need Neon at all: `make test-local` uses a throwaway local Postgres ([testing.md](../testing.md)).

## Resetting the test branch

When a draft migration needs redoing, reset the test branch from `main` in the Neon dashboard, then regenerate the migration ([development.md](../development.md#changing-the-database-schema)).

## Production

Only the maintainer applies migrations, with `make update-dev-database` and `make update-prod-database` ([development.md](../development.md#2-apply-pending-migrations)).
