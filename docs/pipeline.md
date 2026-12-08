# Pipeline Architecture

How a skinsense pipeline event flows from schedule to silver, and how every
step is logged. The single source of truth for what can run is
`backend/chalicelib/orchestration/event_definitions.py` (`EVENT_DEFINITIONS`).

## Orchestration modules

All in `backend/chalicelib/orchestration/`:

| module | role |
|---|---|
| `event_definitions.py` | Declarations only: `EventDefinition`, `ETL_STAGES`, `EVENT_DEFINITIONS`, `SCHEDULE_GROUPS`. The one file to edit to add or schedule an event. |
| `runner.py` | Executes a definition (`run_event`, `run_etl_event`) and validates `EVENT_DEFINITIONS` / `SCHEDULE_GROUPS` at import time. |
| `enqueue.py` | Producer: `enqueue_event`, `trigger_events`, `send_to_queue`, EventBridge schedule wiring. |
| `sqs_consumption.py` | Consumer: `sqs_consumer_logic`, run by the `sqs-consumer` Lambda. |
| `event_logger.py` | `EventLogger`: event and job rows (`event_log_details`, `job_log_details`). |

## Terminology

- **Schedule group**: a named schedule (e.g. `once_daily`) that enqueues a
  set of event types. Defined in `SCHEDULE_GROUPS`
  (`backend/chalicelib/orchestration/event_definitions.py`).
- **Event**: one run of one pipeline for one datasource + operation. One SQS
  message, one `event_log_details` row.
- **Job**: one stage of an event. Allowed stages: `extract`,
  `bronze_load`, `silver_transform`. Jobs run in order, never in
  parallel, one `job_log_details` row each. (Historical rows may carry
  `check`, from the retired `test_api_connectors` check.)
- **Event definition**: one `EventDefinition` entry in `EVENT_DEFINITIONS` —
  `event_type`, `datasource_id`, `etl_cls`, `stages`,
  `required_params`, and a one-line `description`.

## How an event flows

1. **Schedule group → EventBridge**: each schedule group is an EventBridge
   rule (e.g. the once-daily scheduler). At import time
   `validate_schedule_groups()` (in `runner.py`) verifies that every event type in
   `SCHEDULE_GROUPS` has an `EventDefinition` — a typo fails the
   deployment loudly instead of silently never running.
   `POST /events/sync` can also enqueue an event manually (source
   `custom`), optionally with `params` (e.g. `market_hash_names`).
2. **Enqueue**: `enqueue_event()` inserts the `event_log_details` row with
   status `Queued` and the event definition's `datasource_id`, then sends one SQS
   message `{event_type, event_id, source, params}`.
3. **SQS consumer**: the `sqs-consumer` Lambda (`batch_size=1`) runs
   `sqs_consumer_logic()` in
   `backend/chalicelib/orchestration/sqs_consumption.py`. It looks up the
   event's `EventDefinition` in `EVENT_DEFINITIONS`. Missing definition or
   unknown event: logged, and the event row (if any) is marked `Failed`. Otherwise
   the consumer marks the event `Running`, runs the definition, and finishes
   the event exactly once — `Completed` on success, `Failed` with
   `error_message` on any exception. It also logs the total event duration.
   Exceptions are deliberately **not** re-raised to SQS (no automatic
   retries, no dead-letter queue): a redelivery would re-run a partially
   completed pipeline. Retries are manual — `POST /events/sync` enqueues a
   fresh event.
4. **Runner**: `run_etl_event()` in `runner.py` executes every
   event. It validates `required_params` (a missing
   param fails the event before any job is created) and runs the
   definition's `stages` in order — always `extract`, then `bronze_load`
   and `silver_transform` when listed — each inside
   `event_logger.job(stage=..., action=...)`. Connection tests run a
   datasource's data ETL with `stages=('extract',)`.
   1. `extract` — the ETL's `extract(**params)` fetches the raw records
      (for a connection test, this is the only stage).
   2. `bronze_load` — `bronze_load(raw_data, job_id)` writes the raw
      records to bronze keyed by this job's `job_id`.
   3. `silver_transform` — `silver_transform(job_id, **params)` reads the
      input **back from bronze by that job ID** and upserts silver rows.
5. **Jobs → bronze/silver**: see the next section. A failing stage marks
   its job `Failed` (with `error_message`), later stages never run, and the
   event ends `Failed` with the same error.

## Job stages and what each writes

| stage | writes | `record_count` means |
|---|---|---|
| `extract` | nothing durable — raw records in memory for the next stage | records extracted |
| `bronze_load` | one S3 bronze object per job (`<datasource>/<feed>/<job_id>.json.gz`), or one object per API file under `<datasource>/<feed>/<job_id>/` for multi-file endpoints | records written to bronze |
| `silver_transform` | upserted silver rows (`item_day_listing`, `item_listing_detail`, ...) | silver rows inserted or updated |

Jobs also carry the pipeline's `datasource_id` (inherited from the event
row).

Bronze is a verbatim copy of the API response (native price units, e.g.
CSFloat cents, market.csgo.com mills). Silver stores **dollars** for every
datasource; ETLs convert at transform time. `etl_skinport_item_sales_history` is
bronze-only today — its `silver_transform` raises `NotImplementedError`,
so those events fail at the silver stage (truthfully) until the transform
lands, while extract and bronze still persist their data.

## Lineage: tracing a silver row back to its bronze data

The `bronze_load` job's ID is the lineage key. It names the bronze object
(`csfloat/item_listings/<job_id>.json.gz`, `market_csgo/item_listing_details/<job_id>/`,
...) **and** is stamped into every silver row the transform writes:

- `ins_job_id` — the job that first inserted the row; never modified.
- `upd_job_id` — the most recent job that changed the row's data columns;
  refreshed only when a value actually changed (conditional upsert, see
  `backend/chalicelib/etl/shared/upsert.py`).

So `SELECT ins_job_id FROM skinsense.item_listing_detail WHERE ...` gives
you the exact bronze object the row was built from, and
`job_log_details.stage/datasource_id/record_count` for that job ID tell you
which event produced it, for which datasource, and how big it was.
Silver always reads bronze by this job ID — never the in-memory extract
payload — so a transform can be re-run against any job's bronze data.

## Event and job statuses

| status | meaning |
|---|---|
| `Queued` | row created at enqueue time; message sent to SQS |
| `Running` | consumer picked it up and is running the event |
| `Completed` | the run returned without raising; `end_time` stamped |
| `Failed` | the run (or the consumer itself) raised; `end_time` and `error_message` (exception type + message, truncated to 2000 chars) stamped |

Jobs use the same `Completed`/`Failed` vocabulary plus `stage`,
`record_count`, and `error_message` on failure. Each event and each job is
finished exactly once; jobs for one event never run in parallel. Rows that
predate these columns (migrated history) have NULL status/stage — treat
NULL as unknown, not failed.

## Why each datasource runs independently

Every feed event belongs to exactly one datasource. That isolation is
deliberate:

- **Failure isolation**: CSFloat being down (rate limit, outage, bad API
  key) fails only the CSFloat events; Skinport and market.csgo.com runs are
  unaffected.
- **Per-source schedules and rate limits**: each API has its own refresh
  cadence and request budget; schedule groups are per-datasource, and each
  event's extract honors its own source's throttling.
- **No cross-source coupling in one event**: a step that needs data from
  several sources would couple their failure modes and schedules. Anything
  cross-source belongs in a *separate downstream event* that reads silver
  (where each source's data has already landed independently). To test
  every connector, run each datasource's `*_test_connection` event.
