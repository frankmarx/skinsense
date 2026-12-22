# Testing

How to run the tests and how to write new ones. Commands run from `backend/` with the venv set up ([development.md](development.md#1-backend)), except the [frontend tests](#frontend).

## Markers

- `db`: uses the `db_session` fixture and needs the local test Postgres. Without `make test-local` these are skipped. `db_session` has its own connection, separate from the app's, so commit test data before calling the code under test.
- `live`: calls a real marketplace API and needs keys. Skip unless you mean to hit the API.

S3 is always mocked with moto.

## Running

Tests never use a Neon database. The `db` tests run against a throwaway Postgres on your machine, rebuilt from the migrations.

### Local Postgres (default)

Needs PostgreSQL installed (`brew install postgresql@16` or `apt install postgresql`).

```bash
make test-local                    # starts Postgres on port 5433, runs the migrations, runs every non-live test
make test-local ARGS='-k <name>'   # narrow it
make test-local ARGS='chalicelib/tests/test_account_routes.py::test_me_reports_admin_group'   # one test
make test-local-stop               # stop it; dev-scripts/local-test-db.sh reset deletes its data
```

This also checks that the migrations build the schema from scratch. No Neon or AWS needed.

### Live API tests

Set `CSFLOAT_API_KEY` (in your shell or `backend/.env`), then:

```bash
make test-local ARGS='-m live'
```

### No database or network

```bash
./venv/bin/python -m pytest chalicelib/tests -m "not db and not live"
```

Plain `pytest` works for any single test that doesn't touch the database; `db` tests are skipped with a pointer to `make test-local`.

## Rules

- Tests never create or truncate tables. The schema comes from the migrations.
- Assert only on IDs the test created, so tests are rerun-safe without a reset.
- Live API tests only where the rate limit allows.

## Writing a feed test

Each feed has `tests/<slug>/test_<slug>.py` (under `backend/chalicelib/`):

- One `test_job_<job_name>()` per job, running it through the real dispatch and consumer with `run_test_job(job_name, **params)` (`tests/pipeline_test_utils.py`), which returns `(result, operations)`.
- Mock the connector, and S3 with the `mock_s3` fixture (`tests/conftest.py`).
- Assert the operation trail (`extract`, `bronze_load`, `silver_transform` with `record_count`) and the bronze key under the `bronze_load` `op_id`.

Which test files to touch for other changes is in [reference/checklists.md](reference/checklists.md).

## Frontend

From `frontend/`, after `npm install`:

```bash
npm test                      # runs every test once
npm test -- filterSelection   # only the test files with this in their name
npx vitest                    # keeps running, and reruns on every save
```

The tests use [Vitest](https://vitest.dev) and cover the filter and breakdown rules ([reference/inventory.md](reference/inventory.md#filters)). They need no browser, backend or sign-in.

- A test file sits next to the file it tests: `filterSelection.js` has `filterSelection.test.js`.
- Test plain functions. Keep a rule out of its component, in a file of its own, so it can be tested without drawing the page.
