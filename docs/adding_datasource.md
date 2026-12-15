# Adding a data source or feed

A new marketplace is a connector, one ETL per feed, and a few declarations. A new feed on an existing marketplace skips step 1 except for the new client function. See [pipeline.md](pipeline.md) for the event, manager, job and operation model.

Paths are relative to `backend/chalicelib/`.

## 1. Connector: `connectors/<slug>/`

- `client.py`: one function per endpoint, returning the parsed JSON untouched (no parsing; bronze stores it verbatim). Pass `timeout=REQUEST_TIMEOUT` (`connectors/__init__.py`) and call `raise_for_status()`: never swallow errors, or the job is logged as succeeding with no data. Respect the API's rate limit in the client.
- `schemas.py`: pydantic models that silver validates each record against.
- Keyed API: add a getter to `utils/config.py` (env var with Secrets Manager fallback, like `get_csfloat_api_key`), and add the key to both stage secrets (`skinsense/dev/config`, `skinsense/production/config`).

## 2. ETL: `etl/<slug>/<feed>.py`

One class per feed, named after the data it produces (e.g. `item_listings.py` holds `CSFloatListingETL`), subclassing `FeedETL` (`etl/feed_etl.py`, whose docstring is the full contract):

- `extract(**params)`: call the client; declare only the params it uses.
- `bronze_load(raw_data, op_id) -> int`: `put_bronze(<slug>, <feed>, op_id, raw_data)` (`storage/bronze_s3.py`); return the record count. Multi-file payloads use `put_bronze_file` under an `<op_id>/` prefix.
- `silver_transform(op_id, **params) -> int`, decorated with `@db_transaction`:
  1. Read input back with `get_bronze(bronze_key(<slug>, <feed>, op_id))`, never from the extract payload, so silver can be re-run.
  2. Validate each record against the schema; skip and count bad ones.
  3. Call `ensure_datasource_row(...)` so the silver foreign key holds.
  4. Resolve items with `bulk_get_or_create_items(..., op_id=...)`.
  5. Upsert with `conditional_upsert(...)` (`etl/shared/upsert.py`), or `upsert_item_day_listings(...)` (`etl/shared/day_listing.py`) for daily summaries.
  6. Call `self.note_bad_rows(n, {...})`, and return rows inserted plus updated.

Convert prices to dollars in silver (bronze keeps native units). Implement only the stages the job runs; only `extract` is required.

## 3. Declarations: `orchestration/definitions.py`

- Add a `JobDefinition` to `JOB_DEFINITIONS`, named `<slug>_<feed>` (lowercase snake_case; it is also the bronze folder). Renaming a job later orphans its log history.

  ```python
  'my_source_item_listings': JobDefinition(
      datasource_id=4,
      etl_cls=MySourceListingETL,
      stages=('extract', 'bronze_load', 'silver_transform'),  # the default; a prefix of these
      required_params=(),  # a job with required params can only run manually
      description='One line for the admin page.',
  ),
  ```

- To schedule it, add it to the datasource's `load_<slug>` manager in `MANAGERS` (create one for a new marketplace, and comment why the order matters), and make sure that manager is in a `SCHEDULES` entry such as `once_daily`.
- A connection test needs no new class: register a data ETL with `stages=('extract',)` as `<slug>_test_connection`.

Nothing else is wired by hand: the consumer and `POST /events/sync` look jobs up in `JOB_DEFINITIONS`. Import fails if a name isn't snake_case, a listed stage isn't implemented, or a manager or schedule names something unknown.

## 4. Admin button (new manager only)

Add the manager to `RUN_ACTIONS` in `frontend/src/admin/AdminConsole.jsx`.

## 5. Tests: `tests/<slug>/test_<slug>.py`

- One `test_job_<job_name>()` per job, running it through the real dispatch and consumer with `run_test_job(job_name, **params)` (`tests/pipeline_test_utils.py`), which returns `(result, operations)`.
- Mock the connector, and S3 with the `mock_s3` fixture (`tests/conftest.py`). Assert the operation trail (`extract`, `bronze_load`, `silver_transform` with `record_count`) and the bronze key under the `bronze_load` `op_id`.
- Tests run against the Neon test branch and never create or truncate tables. Keep them rerun-safe by asserting only on the IDs they create. Live API tests only where the rate limit allows.

## 6. Docs

Update [skinsense_datasources.md](skinsense_datasources.md): sections 2 and 3 for a new marketplace, section 3 for a new feed, section 4 if a silver table changes.
