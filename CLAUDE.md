# Skinsense

CS2 skin market data aggregator: scheduled Lambdas pull marketplace APIs, store the raw response in S3 (bronze) and upsert normalized tables in Neon Postgres (silver). Chalice backend in `backend/`, Vite + React frontend in `frontend/`.

## Commands

From `backend/` (venv at `backend/venv`):

- DB-free tests (no `.env.test`, no network): `./venv/bin/python -m pytest chalicelib/tests -m "not db and not live"`
- Full suite (needs `DB_URL` for the Neon test branch in `chalicelib/tests/.env.test`): `./venv/bin/python -m pytest chalicelib/tests`
- One test: `./venv/bin/python -m pytest chalicelib/tests/test_runner.py -k <name>`
- Local API: `chalice local --port 8000`
- Draft migration on the test branch: `make update-test-database`

From `frontend/`: `npm run dev` (port 3000), `npm run lint`, `npm run build`.

## Where things are (`backend/chalicelib/`)

- `orchestration/definitions.py`: every job, manager and schedule (data only). `runner.py` runs them; `run_logger.py` writes the run logs.
- `etl/<datasource>/<feed>.py`: one `FeedETL` subclass per feed. Shared helpers in `etl/shared/` (`upsert.py`, `day_listing.py`, `item_master.py`).
- `connectors/<datasource>/`: API clients (return raw JSON) and pydantic schemas.
- `storage/`: bronze S3 (JSON) and Parquet helpers. `models/`: SQLAlchemy. `routes/`: API and `ROUTE_ACCESS`.

## Read before

- Adding a feed or marketplace: `docs/adding_datasource.md`
- Changing a schema, route or env var: `docs/checklists.md`
- Pipeline behaviour (statuses, ordering, lineage): `docs/pipeline.md`
- Editing docs or the README: keep them short and readable; Development setup and Deployment stay step-by-step.

## Rules

- Never apply a migration to production; the maintainer does. Edit models or generate a migration only when asked. Never stack draft migrations: delete the draft, reset the test branch and regenerate one clean migration.
- Terminology is fixed: Event > Manager > Job > Operation. Don't rename.
- Silver prices are USD dollars; bronze keeps native units. Silver reads its input from bronze by `op_id`, never from the extract payload.
- Clients raise on HTTP errors and always pass `REQUEST_TIMEOUT`.
- Absolute imports in Python. `pyarrow` is imported inside functions (only the consumer Lambda has it).
- No emojis anywhere: code, UI, docs, commits.
- Frontend: small reusable components; follow the existing look in `frontend/src/index.css`.
- Tests never create or truncate tables; assert only on IDs the test created.
