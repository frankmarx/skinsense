# Testing

How to run the backend tests and how to write new ones. Commands run from `backend/` with the venv set up ([development.md](development.md#1-backend)).

## Markers

- `db`: uses the `db_session` fixture and needs Postgres.
- `live`: calls a real marketplace API and needs keys. Skip unless you mean to hit the API.

S3 is always mocked with moto.

## Running

### Local Postgres (default)

Needs PostgreSQL installed (`brew install postgresql@16` or `apt install postgresql`).

```bash
make test-local                    # starts Postgres on port 5433, runs the migrations, runs every non-live test
make test-local ARGS='-k <name>'   # narrow it
make test-local-stop               # stop it; dev-scripts/local-test-db.sh reset deletes its data
```

This also checks that the migrations build the schema from scratch. No Neon, AWS or `.env.test` needed.

### Neon test branch (needed for live tests)

```bash
cp chalicelib/tests/.env.test.example chalicelib/tests/.env.test
```

Set `DB_URL` in `.env.test` to the Neon test branch (and `CSFLOAT_API_KEY` for the live CSFloat tests), then:

```bash
./venv/bin/python -m pytest chalicelib/tests -v
```

### No database or network

```bash
./venv/bin/python -m pytest chalicelib/tests -m "not db and not live"
```

## Rules

- Tests never create or truncate tables. The schema comes from the migrations.
- Assert only on IDs the test created, so tests are rerun-safe on a shared database.
- Live API tests only where the rate limit allows.

## Writing a feed test

Each feed has `tests/<slug>/test_<slug>.py` (under `backend/chalicelib/`):

- One `test_job_<job_name>()` per job, running it through the real dispatch and consumer with `run_test_job(job_name, **params)` (`tests/pipeline_test_utils.py`), which returns `(result, operations)`.
- Mock the connector, and S3 with the `mock_s3` fixture (`tests/conftest.py`).
- Assert the operation trail (`extract`, `bronze_load`, `silver_transform` with `record_count`) and the bronze key under the `bronze_load` `op_id`.

Which test files to touch for other changes is in [reference/checklists.md](reference/checklists.md).
