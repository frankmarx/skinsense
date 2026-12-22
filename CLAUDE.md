# Skinsense

CS2 skin market data aggregator: scheduled Lambdas pull marketplace APIs, store the raw response in S3 (bronze) and upsert normalized tables in Neon Postgres (silver). Chalice backend in `backend/`, Vite + React frontend in `frontend/`.

## Commands

From `backend/` (venv at `backend/venv`):

- Tests: `make test-local` runs every non-live test against a throwaway local Postgres built from the migrations (no Neon or AWS). Narrow with `make test-local ARGS='-k <name>'`. In a cloud session, create the venv first (`python3 -m venv venv && ./venv/bin/pip install -r requirements-dev.txt`).
- No database at all: `./venv/bin/python -m pytest chalicelib/tests -m "not db and not live"`
- `live` tests call real marketplace APIs and need keys; skip them unless asked.
- Local API: `chalice local --port 8000`
- Draft a migration (against the local Postgres, no Neon): `make new-migration`. Apply: `make update-dev-database`, then `make update-prod-database` (maintainer only).

From `frontend/`: `npm run dev` (port 3000), `npm run lint`, `npm test`, `npm run build`.

## Where things are (`backend/chalicelib/`)

- `orchestration/definitions.py`: every job, manager and schedule (data only). `runner.py` runs them; `run_logger.py` writes the run logs.
- `etl/<datasource>/<feed>.py`: one `FeedETL` subclass per feed. Shared helpers in `etl/shared/` (`upsert.py`, `day_listing.py`, `item_master.py`).
- `connectors/<datasource>/`: API clients (return raw JSON) and pydantic schemas.
- `storage/`: bronze S3 (JSON) and Parquet helpers. `models/`: SQLAlchemy. `routes/`: API and `ROUTE_ACCESS`.

## Read before

- Adding a feed or marketplace: `docs/development.md` (Adding a data source or feed)
- Changing a schema, route, env var or AWS permission: `docs/reference/checklists.md`
- Pipeline behaviour (statuses, ordering, lineage): `docs/flows/pipeline-run.md`
- A marketplace's endpoints, units and quirks: `docs/integrations/<datasource>.md`
- Editing docs: see Docs below.

## Docs

- Each doc has one reader and one job; each fact lives in one place and other docs link to it.
- Layout: README (big picture), `docs/development.md` (full step-by-step detail), `docs/testing.md`, `docs/integrations/` (AWS including Cognito, Neon, each marketplace), `docs/flows/` (a process traced step by step), `docs/reference/` (API, schema, jobs, configuration, checklists, glossary), `docs/business/` (for non-programmers, no code).
- Short and plain, except `development.md`. Diagrams are self-contained HTML files next to their doc.
- Update docs in the same PR as the code. Delete outdated info; don't mark it as old.

## Rules

- Only Alembic migrations create or change tables; app code never calls `create_all`/`drop_all` (`tests/test_schema_ownership.py`).
- Never apply a migration to production; the maintainer does. Edit models or generate a migration only when asked. Never stack draft migrations: delete the draft and run `make new-migration` again for one clean migration.
- Terminology is fixed: Event > Manager > Job > Operation. Don't rename.
- Silver prices are USD dollars; bronze keeps native units. Silver reads its input from bronze by `op_id`, never from the extract payload.
- Clients raise on HTTP errors and always pass `REQUEST_TIMEOUT`.
- Log through `logging.getLogger('chalice')` (or `FeedETL.log`), never `print`, so lines reach CloudWatch and local runs alike; `print` only in a module's `__main__` CLI. Wrap work finer than an operation in `log_step` (`utils/log_context.py`).
- One function, one job. When changing a function, don't stretch it past its original scope (no flag that makes it start a second process): return what the caller needs and let the caller run the next step.
- Absolute imports in Python. `pyarrow` is imported inside functions (only the consumer Lambda has it).
- No emojis anywhere: code, UI, docs, commits.
- Frontend: small reusable components; follow the existing look in `frontend/src/index.css`.
- Tests never create or truncate tables; assert only on IDs the test created. They never touch Neon: `db` tests need `make test-local`.
