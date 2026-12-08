# Adding a New Public API Datasource

Follow these steps to add a new Public API as a datasource, based on the CSFloat and SkinPort implementations.

The same steps apply when adding a new endpoint to an existing datasource: add the schema and client function to the existing connector folder — only the ETL and pipeline registration differ in name.

## 1. Connector Setup
Create a new directory in `backend/chalicelib/connectors` named after the datasource. Inside this directory, create:
- `schemas.py`: Define the shape of the data coming from the API using pydantic models.
- `client.py`: Implement the logic to call the API and return the raw parsed JSON (dicts/lists of dicts). No parsing or object construction happens in clients — bronze stores the API response verbatim, and silver validates it against the `schemas.py` models.

Conventions:
- Clients should raise on failure (`raise_for_status()`, no swallowing) so that job logging records truthful `Failed` statuses.
- If the API requires a key, add a getter in `backend/chalicelib/utils/config.py` following the existing pattern (env var with Secrets Manager fallback).

## 2. Bronze Layer (S3)
The bronze layer is raw API responses stored as gzipped JSON in the bronze bucket (`S3_BRONZE_BUCKET`), one object per job, via the shared helper `backend/chalicelib/storage/bronze_s3.py`:

- `put_bronze(datasource, feed, job_id, payload) -> str`: serializes, gzips, uploads, and returns the `s3://` URI.
- `get_bronze(uri_or_key) -> dict | list`: downloads, gunzips, parses.
- Key format: `<datasource>/<feed>/<job_id>.json.gz` (e.g. `csfloat/item_listing_details/<job_id>.json.gz`), where `job_id` is the loading job's `job_log_details.job_id`. Writes are idempotent overwrites, so SQS retries are safe.

Endpoints whose payload is naturally a set of files (e.g. market.csgo.com's full-export chunks) use the multi-object variant instead — one object per API file under a per-job prefix, so any part of the payload can be re-read independently:

- `put_bronze_file(datasource, feed, job_id, filename, payload) -> str` and `list_bronze_files(datasource, feed, job_id) -> list[str]`, with key format `<datasource>/<feed>/<job_id>/<filename>.json.gz` (e.g. `market_csgo/item_listing_details/<job_id>/<chunk_name>.json.gz`). `get_bronze` reads each file back by key or URI.

A new feed needs only its own `<datasource>`/`<feed>` strings (the feed name, e.g. `item_listings`) — no bronze table, no migration. (The legacy Neon bronze tables still exist but are no longer written to; they will be retired separately.)

**Silver price units:** every datasource's silver rows store prices in **dollars**; ETLs convert from the source's native units (CSFloat cents, market.csgo.com mills, Skinport dollars) at transform time. Bronze keeps raw native units verbatim.

## 3. ETLs
Create a new directory in `backend/chalicelib/etl` named after the datasource. For each function defined in `client.py`, create a corresponding file. In each file, define an ETL class (named `<Datasource><Endpoint>ETL`) that extends `FeedETL` and implements the standardized contract (see `FeedETL`'s docstring in `backend/chalicelib/etl/feed_etl.py`):
- `extract(**params)`: Use the connector client to fetch the raw API response. Declare only the params this stage needs.
- `bronze_load(raw_data, job_id) -> int`: Store the raw response via `put_bronze(...)` keyed by the loading job's ID and return the number of records written (becomes the job's `record_count`).
- `silver_transform(job_id, **params) -> int`: Read the payload back from bronze **by the loading job's ID** (`get_bronze(bronze_key(datasource, feed, job_id))` or the job prefix for multi-file endpoints) — never from the in-memory extract payload. Validate each record against the connector's schema (skip + log malformed records), resolve `ItemMaster` rows via `bulk_get_or_create_items(..., job_id=...)`, and upsert into the silver table with `conditional_upsert(...)` from `backend/chalicelib/etl/shared/upsert.py`. Return the number of silver rows inserted or updated. Silver models must carry NOT NULL `ins_job_id`/`upd_job_id` lineage columns: inserts stamp both with the loading job's ID; conflicts update `upd_job_id` only when data columns actually changed (`IS DISTINCT FROM` comparison).

Name each file after its feed name and the class after the data it produces (e.g. `item_listings.py` → `CSFloatListingETL`, `item_listing_details.py` → `MarketCsgoListingDetailETL`). Only `extract` is required; implement the stages the pipeline runs.

## 4. Pipeline registration
**Naming:** every event type is `etl_{datasource}_{feed_name}`, and the feed name is also the ETL's file name and its S3 bronze folder (`<datasource>/<feed_name>/`). Feed names describe the data: `item_master`, `item_listings`, `item_listing_details`, `item_sales`, `item_sales_history`. Connection tests use `etl_{datasource}_test_connection`. Startup fails if an event type doesn't start with `etl_`.

Adding an event means adding the ETL (step 3) plus **one `EventDefinition` entry** in `EVENT_DEFINITIONS` (`backend/chalicelib/orchestration/event_definitions.py` — declarations only, no logic):

```python
'etl_my_datasource_item_sales_history': EventDefinition(
    event_type='etl_my_datasource_item_sales_history',
    datasource_id=4,
    etl_cls=MyDatasourceSalesHistoryETL,
    stages=('extract', 'bronze_load', 'silver_transform'),  # the default
    required_params=(),           # e.g. ('market_hash_names',) for by-item events
    description='One human-readable line for the health page.',
),
```

That single entry is the whole wiring: the SQS consumer and
`POST /events/sync` look events up in `EVENT_DEFINITIONS`, and param validation for `POST /events/sync` is derived from
`required_params`. Do **not** write a hand-written `run_*` handler — the
generic runner `run_etl_event` (`backend/chalicelib/orchestration/runner.py`) executes the listed `stages` with job
logging. `stages` must be a prefix of extract → bronze_load →
silver_transform (each stage needs the previous one's output), and import of `runner.py`
fails if the ETL class doesn't implement a listed stage. A connection test
needs no class of its own: register one of the datasource's data ETLs with
`stages=('extract',)` — a successful extract proves the connection.
- If the event should run on a schedule, add its event type to a group in `SCHEDULE_GROUPS` (same file, `event_definitions.py`). Startup validation fails loudly if a scheduled event type has no `EventDefinition`.
- Add a row for the datasource to the `datasource` table (silver tables have foreign keys to it).

## 5. Tests
Create `backend/chalicelib/tests/{datasource}/test_{datasource}.py`. Each event gets a test named `test_event_{event_type}()` that:
- Runs the event with `run_event(event_logger, event_type, **params)` (`chalicelib.orchestration.runner`) using a fresh `EventLogger(event_type=..., source='test')` after calling `create_event()`, or — for lifecycle coverage (event status, stage ordering, failure paths) — drives it through the SQS consumer with the helpers in `backend/chalicelib/tests/pipeline_test_utils.py`.
- Mocks the connector for full pipeline tests (extract -> bronze -> silver) and mocks S3 with moto (the `mock_s3` fixture in `chalicelib/tests/conftest.py`), asserting on the `event_log_details` and `job_log_details` rows — including the job stage trail (`extract` / `bronze_load` / `silver_transform` in order, with `record_count`) and the bronze S3 object keyed by the loading job's `job_id`.
- Hits the live API for connection-style tests (only if the API allows it; respect rate limits).

See `docs/pipeline.md` for the full event/job model (statuses, stages, lineage) the tests should assert against.

Tests run against the test branch database (a copy of main) via `.env.test`. Do not create or truncate tables in tests — the schema comes from the branch copy, and tests must stay rerun-safe by scoping assertions to the IDs they generate (silver writes upsert; bronze accumulates per `job_id`).
