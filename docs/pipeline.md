# Pipeline Architecture

How a skinsense pipeline event flows from schedule to silver, and how every
step is logged. The single source of truth for what can run is
`backend/chalicelib/orchestration/pipeline_registry.py` (`PIPELINES`).

## Terminology

- **Schedule group**: a named schedule (e.g. `once_daily`) that enqueues a
  set of event types. Defined in `SCHEDULE_GROUPS`
  (`backend/chalicelib/orchestration/event_registry.py`).
- **Event**: one run of one pipeline for one datasource + operation. One SQS
  message, one `event_log_details` row.
- **Job**: one stage of an event. Allowed stages: `extract`,
  `bronze_load`, `silver_transform`, `check`. Jobs run in order, never in
  parallel, one `job_log_details` row each.
- **Pipeline definition**: one `PipelineDefinition` entry in `PIPELINES` —
  `event_type`, `datasource_id` (None for cross-source checks),
  `kind` (`feed` | `check`), `loader_cls` or `check_fn`,
  `required_params`, and a one-line `description`.

## How an event flows

1. **Schedule group → EventBridge**: each schedule group is an EventBridge
   rule (e.g. the once-daily scheduler). At import time
   `validate_schedule_groups()` verifies that every event type in
   `SCHEDULE_GROUPS` has a `PipelineDefinition` — a typo fails the
   deployment loudly instead of silently never running.
   `POST /events/sync` can also enqueue an event manually (source
   `custom`), optionally with `params` (e.g. `market_hash_names`).
2. **Enqueue**: `enqueue_event()` inserts the `event_log_details` row with
   status `Queued` and the pipeline's `datasource_id`, then sends one SQS
   message `{event_type, event_id, source, params}`.
3. **SQS consumer**: the `sqs-consumer` Lambda (`batch_size=1`) runs
   `sqs_consumer_logic()` in
   `backend/chalicelib/orchestration/sqs_registry.py`. It looks up the
   handler in `EVENT_REGISTRY` (derived from `PIPELINES`; each entry is the
   generic runner bound to its definition). Missing handler or unknown
   event: logged, and the event row (if any) is marked `Failed`. Otherwise
   the consumer marks the event `Running`, runs the handler, and finishes
   the event exactly once — `Completed` on success, `Failed` with
   `error_message` on any exception. It also logs the total event duration.
   Exceptions are deliberately **not** re-raised to SQS (no automatic
   retries, no dead-letter queue): a redelivery would re-run a partially
   completed pipeline. Retries are manual — `POST /events/sync` enqueues a
   fresh event.
4. **Runner**: `run_feed_event()` (feeds) and `run_check_event()`
   (checks) in `pipeline_registry.py` execute the pipeline. Feed runners
   validate `required_params` (a missing param fails the event before any
   job is created) and run the stages in order, each inside
   `event_logger.job(stage=..., action=...)`:
   1. `extract` — the loader's `extract(**params)` fetches the raw records.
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
| `bronze_load` | one S3 bronze object per job (`<datasource>/<endpoint>/<job_id>.json.gz`), or one object per API file under `<datasource>/<endpoint>/<job_id>/` for multi-file endpoints | records written to bronze |
| `silver_transform` | upserted silver rows (`item_day_listing`, `item_listing_detail`, ...) | silver rows inserted or updated |
| `check` | nothing — a connection test or similar, one job per check | not set |

Feed jobs also carry the pipeline's `datasource_id` (inherited from the
event row); check jobs carry the check's datasource, or None for
cross-source checks like `test_api_connectors`.

Bronze is a verbatim copy of the API response (native price units, e.g.
CSFloat cents, market.csgo.com mills). Silver stores **dollars** for every
datasource; loaders convert at transform time. `skinport_sales_history` is
bronze-only today — its `silver_transform` raises `NotImplementedError`,
so those events fail at the silver stage (truthfully) until the transform
lands, while extract and bronze still persist their data.

## Lineage: tracing a silver row back to its bronze data

The `bronze_load` job's ID is the lineage key. It names the bronze object
(`csfloat/price_list/<job_id>.json.gz`, `market_csgo/full_export/<job_id>/`,
...) **and** is stamped into every silver row the transform writes:

- `ins_job_id` — the job that first inserted the row; never modified.
- `upd_job_id` — the most recent job that changed the row's data columns;
  refreshed only when a value actually changed (conditional upsert, see
  `backend/chalicelib/loaders/upsert.py`).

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
| `Running` | consumer picked it up and is executing the handler |
| `Completed` | handler returned without raising; `end_time` stamped |
| `Failed` | handler (or the consumer itself) raised; `end_time` and `error_message` (exception type + message, truncated to 2000 chars) stamped |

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
  (where each source's data has already landed independently) — or a
  cross-source *check* like `test_api_connectors`, which has
  `datasource_id` NULL and tests every connector in its own job.
