# Adding a New Public API Datasource

Follow these steps to add a new Public API as a datasource, based on the CSFloat and SkinPort implementations.

The same steps apply when adding a new endpoint to an existing datasource: add the schema and client function to the existing connector folder — only the loader and pipeline registration differ in name.

## 1. Connector Setup
Create a new directory in `backend/chalicelib/connectors` named after the datasource. Inside this directory, create:
- `schemas.py`: Define the shape of the data coming from the API using pydantic models.
- `client.py`: Implement the logic to call the API and return the raw parsed JSON (dicts/lists of dicts). No parsing or object construction happens in clients — bronze stores the API response verbatim, and silver validates it against the `schemas.py` models.

Conventions:
- Clients should raise on failure (`raise_for_status()`, no swallowing) so that job logging records truthful `Failed` statuses.
- If the API requires a key, add a getter in `backend/chalicelib/utils/config.py` following the existing pattern (env var with Secrets Manager fallback).

## 2. Bronze Layer (S3)
The bronze layer is raw API responses stored as gzipped JSON in the bronze bucket (`S3_BRONZE_BUCKET`), one object per job, via the shared helper `backend/chalicelib/storage/bronze_s3.py`:

- `put_bronze(datasource, endpoint, job_id, payload) -> str`: serializes, gzips, uploads, and returns the `s3://` URI.
- `get_bronze(uri_or_key) -> dict | list`: downloads, gunzips, parses.
- Key format: `<datasource>/<endpoint>/<job_id>.json.gz` (e.g. `csfloat/listing_detail/<job_id>.json.gz`), where `job_id` is the loading job's `job_log_details.job_id`. Writes are idempotent overwrites, so SQS retries are safe.

Endpoints whose payload is naturally a set of files (e.g. market.csgo.com's full-export chunks) use the multi-object variant instead — one object per API file under a per-job prefix, so any part of the payload can be re-read independently:

- `put_bronze_file(datasource, endpoint, job_id, filename, payload) -> str` and `list_bronze_files(datasource, endpoint, job_id) -> list[str]`, with key format `<datasource>/<endpoint>/<job_id>/<filename>.json.gz` (e.g. `market_csgo/full_export/<job_id>/<chunk_name>.json.gz`). `get_bronze` reads each file back by key or URI.

A new endpoint needs only its own `<datasource>`/`<endpoint>` slug strings — no bronze table, no migration. (The legacy Neon bronze tables still exist but are no longer written to; they will be retired separately.)

**Silver price units:** every datasource's silver rows store prices in **dollars**; loaders convert from the source's native units (CSFloat cents, market.csgo.com mills, Skinport dollars) at transform time. Bronze keeps raw native units verbatim.

## 3. Loaders
Create a new directory in `backend/chalicelib/loaders` named after the datasource. For each function defined in `client.py`, create a corresponding file. In each file, define a class that extends `FeedLoader` and implements the standardized contract (see `FeedLoader`'s docstring in `backend/chalicelib/loaders/feed_loader.py`):
- `extract(**params)`: Use the connector client to fetch the raw API response. Declare only the params this stage needs.
- `bronze_load(raw_data, job_id) -> int`: Store the raw response via `put_bronze(...)` keyed by the loading job's ID and return the number of records written (becomes the job's `record_count`).
- `silver_transform(job_id, **params) -> int`: Read the payload back from bronze **by the loading job's ID** (`get_bronze(bronze_key(datasource, endpoint, job_id))` or the job prefix for multi-file endpoints) — never from the in-memory extract payload. Validate each record against the connector's schema (skip + log malformed records), resolve `ItemMaster` rows via `bulk_get_or_create_items(..., job_id=...)`, and upsert into the silver table with `conditional_upsert(...)` from `backend/chalicelib/loaders/upsert.py`. Return the number of silver rows inserted or updated. Silver models must carry NOT NULL `ins_job_id`/`upd_job_id` lineage columns: inserts stamp both with the loading job's ID; conflicts update `upd_job_id` only when data columns actually changed (`IS DISTINCT FROM` comparison).

## 4. Pipeline registration
Adding a pipeline means adding the loader (step 3) plus **one `PipelineDefinition` entry** in `backend/chalicelib/orchestration/pipeline_registry.py`:

```python
'my_datasource_sales_history': PipelineDefinition(
    event_type='my_datasource_sales_history',
    datasource_id=4,
    kind='feed',
    loader_cls=MyDatasourceSalesHistoryLoader,
    required_params=(),           # e.g. ('market_hash_names',) for by-item events
    description='One human-readable line for the health page.',
),
```

That single entry is the whole wiring: `EVENT_REGISTRY` (what the SQS
consumer and `POST /events/sync` dispatch on) is derived from `PIPELINES`,
and param validation for `POST /events/sync` is derived from
`required_params`. Do **not** write a hand-written `run_*` handler — the
generic runners (`run_feed_event` / `run_check_event`) execute every
pipeline's extract → bronze_load → silver_transform stages with job
logging. Check-style events (e.g. a connection test) use
`kind='check'` with a `check_fn(event_logger, **params)` that creates its
own `check` jobs via `event_logger.job(stage='check', ...)`.
- If the event should run on a schedule, add its event type to a group in `SCHEDULE_GROUPS` (`backend/chalicelib/orchestration/event_registry.py`). Startup validation fails loudly if a scheduled event type has no `PipelineDefinition`.
- Add a row for the datasource to the `datasource` table (silver tables have foreign keys to it).

## 5. Tests
Create `backend/chalicelib/tests/{datasource}/test_{datasource}.py`. Each event gets a test named `test_event_{event_type}()` that:
- Looks up the handler via `EVENT_REGISTRY` and calls it with a fresh `EventLogger(event_type=..., source='test')` after calling `create_event()`, or — for lifecycle coverage (event status, stage ordering, failure paths) — drives it through the SQS consumer with the helpers in `backend/chalicelib/tests/pipeline_test_utils.py`.
- Mocks the connector for full pipeline tests (extract -> bronze -> silver) and mocks S3 with moto (the `mock_s3` fixture in `chalicelib/tests/conftest.py`), asserting on the `event_log_details` and `job_log_details` rows — including the job stage trail (`extract` / `bronze_load` / `silver_transform` in order, with `record_count`) and the bronze S3 object keyed by the loading job's `job_id`.
- Hits the live API for connection-style tests (only if the API allows it; respect rate limits).

See `docs/pipeline.md` for the full event/job model (statuses, stages, lineage) the tests should assert against.

Tests run against the test branch database (a copy of main) via `.env.test`. Do not create or truncate tables in tests — the schema comes from the branch copy, and tests must stay rerun-safe by scoping assertions to the IDs they generate (silver writes upsert; bronze accumulates per `job_id`).
