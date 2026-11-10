# Adding a New Public API Datasource

Follow these steps to add a new Public API as a datasource, based on the CSFloat and SkinPort implementations.

The same steps apply when adding a new endpoint to an existing datasource: add the schema and client function to the existing connector folder, add the bronze model, and migrate — only the loader and event registration differ in name.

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

A new endpoint needs only its own `<datasource>`/`<endpoint>` slug strings — no bronze table, no migration. (The legacy Neon bronze tables still exist but are no longer written to; they will be retired separately.)

## 3. Loaders
Create a new directory in `backend/chalicelib/loaders` named after the datasource. For each function defined in `client.py`, create a corresponding file. In each file, define a class that extends `FeedLoader` and implements:
- `extract()`: Use the connector client to fetch the raw API response.
- `bronze_load(raw_data, job_id) -> str`: Store the raw response via `put_bronze(...)` and return the `s3://` URI.
- `silver_transform(bronze_uri, job_id)`: Read the payload back via `get_bronze(...)`, validate each record against the connector's schema (skip + log malformed records with a skip count in the result), resolve `ItemMaster` rows via `bulk_get_or_create_items(..., job_id=...)`, and upsert into the silver table with `conditional_upsert(...)` from `backend/chalicelib/loaders/upsert.py`. Silver models must carry NOT NULL `ins_job_id`/`upd_job_id` lineage columns: inserts stamp both with the loading job's ID; conflicts update `upd_job_id` only when data columns actually changed (`IS DISTINCT FROM` comparison).

## 4. Events
Create a new file in `backend/chalicelib/event_definition` named `{datasource_name}_events.py`. Define a function named `run_{operation}` (e.g. `run_sales_history`) that accepts an `EventLogger`, runs each stage of the loader inside `event_logger.job(action=...)` blocks, and lets the job context manager record `Completed`/`Failed` status for each stage.

Then wire it up:
- Register the event in `EVENT_REGISTRY` (`backend/chalicelib/orchestration/sqs_registry.py`) under an event type named `{datasource}_{operation}` (e.g. `skinport_sales_history`). This is what the SQS consumer and `POST /events/sync` dispatch on.
- If the event should run on a schedule, add its event type to a group in `SCHEDULE_GROUPS` (`backend/chalicelib/orchestration/event_registry.py`).
- Add a row for the datasource to the `datasource` table (silver tables have foreign keys to it).

## 5. Tests
Create `backend/chalicelib/tests/{datasource}/test_{datasource}.py`. Each event gets a test named `test_event_{event_type}()` that:
- Looks up the handler via `EVENT_REGISTRY` and calls it with a fresh `EventLogger(event_type=..., source='test')` after calling `create_event()`.
- Mocks the connector for full pipeline tests (extract -> bronze -> silver) and mocks S3 with moto (the `mock_s3` fixture in `chalicelib/tests/conftest.py`), asserting on the `event_log_details` and `job_log_details` rows — including the job action trail and the bronze S3 object keyed by the loading job's `job_id`.
- Hits the live API for connection-style tests (only if the API allows it; respect rate limits).

Tests run against the test branch database (a copy of main) via `.env.test`. Do not create or truncate tables in tests — the schema comes from the branch copy, and tests must stay rerun-safe by scoping assertions to the IDs they generate (silver writes upsert; bronze accumulates per `job_id`).
