# Adding a New Public API Datasource

Follow these steps to add a new Public API as a datasource, based on the CSFloat and SkinPort implementations.

The same steps apply when adding a new endpoint to an existing datasource: add the schema and client function to the existing connector folder — only the ETL and job registration differ in name.

## 1. Connector Setup
Create a new directory in `backend/chalicelib/connectors` named after the datasource. Inside this directory, create:
- `schemas.py`: Define the shape of the data coming from the API using pydantic models.
- `client.py`: Implement the logic to call the API and return the raw parsed JSON (dicts/lists of dicts). No parsing or object construction happens in clients — bronze stores the API response verbatim, and silver validates it against the `schemas.py` models.

Conventions:
- Clients should raise on failure (`raise_for_status()`, no swallowing) so that operation logging records truthful `Failed` statuses.
- If the API requires a key, add a getter in `backend/chalicelib/utils/config.py` following the existing pattern (env var with Secrets Manager fallback).

## 2. Bronze Layer (S3)
The bronze layer is raw API responses stored as gzipped JSON in the bronze bucket (`S3_BRONZE_BUCKET`), one object per `bronze_load` operation, via the shared helper `backend/chalicelib/storage/bronze_s3.py`:

- `put_bronze(datasource, feed, op_id, payload) -> str`: serializes, gzips, uploads, and returns the `s3://` URI.
- `get_bronze(uri_or_key) -> dict | list`: downloads, gunzips, parses.
- Key format: `<datasource>/<feed>/<op_id>.json.gz` (e.g. `csfloat/item_listing_details/<op_id>.json.gz`), where `op_id` is the `bronze_load` operation's `operation_log_details.op_id`. Writes are idempotent overwrites, so SQS retries are safe.

Endpoints whose payload is naturally a set of files (e.g. market.csgo.com's full-export chunks) use the multi-object variant instead — one object per API file under a per-operation prefix, so any part of the payload can be re-read independently:

- `put_bronze_file(datasource, feed, op_id, filename, payload) -> str` and `list_bronze_files(datasource, feed, op_id) -> list[str]`, with key format `<datasource>/<feed>/<op_id>/<filename>.json.gz` (e.g. `market_csgo/item_listing_details/<op_id>/<chunk_name>.json.gz`). `get_bronze` reads each file back by key or URI.

A new feed needs only its own `<datasource>`/`<feed>` strings (the feed name, e.g. `item_listings`) — no bronze table, no migration.

**Silver price units:** every datasource's silver rows store prices in **dollars**; ETLs convert from the source's native units (CSFloat cents, market.csgo.com mills, Skinport dollars) at transform time. Bronze keeps raw native units verbatim.

## 3. ETLs
Create a new directory in `backend/chalicelib/etl` named after the datasource. For each function defined in `client.py`, create a corresponding file. In each file, define an ETL class (named `<Datasource><Endpoint>ETL`) that extends `FeedETL` and implements the standardized contract (see `FeedETL`'s docstring in `backend/chalicelib/etl/feed_etl.py`):
- `extract(**params)`: Use the connector client to fetch the raw API response. Declare only the params this stage needs.
- `bronze_load(raw_data, op_id) -> int`: Store the raw response via `put_bronze(...)` keyed by the operation's ID and return the number of records written (becomes the operation's `record_count`).
- `silver_transform(op_id, **params) -> int`: Read the payload back from bronze **by the `bronze_load` operation's ID** (`get_bronze(bronze_key(datasource, feed, op_id))` or the operation prefix for multi-file endpoints) — never from the in-memory extract payload. Validate each record against the connector's schema (skip + log malformed records), resolve `ItemMaster` rows via `bulk_get_or_create_items(..., op_id=...)`, and upsert into the silver table with `conditional_upsert(...)` from `backend/chalicelib/etl/shared/upsert.py`. Return the number of silver rows inserted or updated. Silver models must carry NOT NULL `ins_op_id`/`upd_op_id` lineage columns: inserts stamp both with the `bronze_load` operation's ID; conflicts update `upd_op_id` only when data columns actually changed (`IS DISTINCT FROM` comparison).

Name each file after its feed name and the class after the data it produces (e.g. `item_listings.py` → `CSFloatListingETL`, `item_listing_details.py` → `MarketCsgoListingDetailETL`). Only `extract` is required; implement the stages the job runs.

## 4. Job, manager and schedule registration
See `docs/pipeline.md` for the event → manager → job → operation model.

**Naming:** every job is `{datasource}_{feed_name}` (lowercase snake_case), and the feed name is also the ETL's file name and its S3 bronze folder (`<datasource>/<feed_name>/`). Feed names describe the data: `item_master`, `item_listings`, `item_listing_details`, `item_sales`, `item_sales_history`. Connection tests use `{datasource}_test_connection`. Startup fails if a job, manager or schedule name isn't snake_case.

Adding a job means adding the ETL (step 3) plus **one `JobDefinition` entry** in `JOB_DEFINITIONS` (`backend/chalicelib/orchestration/definitions.py` — declarations only, no logic):

```python
'my_datasource_item_sales_history': JobDefinition(
    datasource_id=4,
    etl_cls=MyDatasourceSalesHistoryETL,
    stages=('extract', 'bronze_load', 'silver_transform'),  # the default
    required_params=(),           # e.g. ('market_hash_names',) for manual-only by-item jobs
    description='One human-readable line for the admin page.',
),
```

That entry is all the wiring a job needs: the SQS consumer and
`POST /events/sync` look jobs up in `JOB_DEFINITIONS`, and param validation for `POST /events/sync` is derived from
`required_params`. Do **not** write a hand-written handler — the
generic runner `run_job` (`backend/chalicelib/orchestration/runner.py`) executes the listed `stages`, logging one operation per stage. `stages` must be a prefix of extract → bronze_load →
silver_transform (each stage needs the previous one's output), and import of `runner.py`
fails if the ETL class doesn't implement a listed stage. A connection test
needs no class of its own: register one of the datasource's data ETLs with
`stages=('extract',)` — a successful extract proves the connection.

To run the job on a schedule:
- Add it to a **manager** in `MANAGERS` (same file) — usually the datasource's own `load_<datasource>` manager, creating it if needed. Jobs run in list order and a failed job skips the rest, so put jobs that others read from first, and comment why. A job with `required_params` can't be in a manager.
- Make sure the manager is in a **schedule** in `SCHEDULES` (e.g. `once_daily`). A schedule becomes an EventBridge rule on the next `chalice deploy` of each stage whose `ENABLED_SCHEDULES` (`.chalice/config.json`) lists it; elsewhere it stays manual-only.

Also add a row for the datasource to the `datasource` table (silver tables have foreign keys to it), and a button for any new manager in `frontend/src/admin/AdminConsole.jsx` (`RUN_ACTIONS`).

## 5. Tests
Create `backend/chalicelib/tests/{datasource}/test_{datasource}.py`. Each job gets a test named `test_job_{job_name}()` that:
- Runs the job through the real dispatch + SQS consumer flow with `run_test_job(job_name, **params)` (`backend/chalicelib/tests/pipeline_test_utils.py`), which returns `(result, operations)`: `result` holds the job's `status` (`'success'`/`'failed'`), `stages` (record count per completed stage), `error_message` and the event/manager/job IDs.
- Mocks the connector for full pipeline tests (extract -> bronze -> silver) and mocks S3 with moto (the `mock_s3` fixture in `chalicelib/tests/conftest.py`), asserting on the operation trail (`extract` / `bronze_load` / `silver_transform` in order, with `record_count`) and the bronze S3 object keyed by the `bronze_load` operation's `op_id`.
- Hits the live API for connection-style tests (only if the API allows it; respect rate limits).

See `docs/pipeline.md` for the full event/manager/job/operation model (statuses, stages, lineage) the tests should assert against.

Tests run against the test branch database (a copy of main) via `.env.test`. Do not create or truncate tables in tests — the schema comes from the branch copy, and tests must stay rerun-safe by scoping assertions to the IDs they generate (silver writes upsert; bronze accumulates per `op_id`).
