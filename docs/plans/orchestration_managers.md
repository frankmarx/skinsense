# Plan: Event → Manager → Job → Operation orchestration

Branch: `feature/orchestration-managers` · Status: **built** (backend, admin panel, docs) · 2026-12-08 · remaining: migrate dev/prod and `chalice deploy`

## Goal

Replace "schedule group → many independent events" with a four-level
hierarchy where every name means one thing, one log row, and one execution
boundary:

| Level | Example | One per | Runs in | Log table |
|---|---|---|---|---|
| **Event** | `once_daily` | EventBridge trigger, or one manual run from the admin panel | scheduler Lambda (only dispatches) | `event_log_details` |
| **Manager** | `load_skinport` | SQS message | its own `sqs-consumer` Lambda invocation | `manager_log_details` |
| **Job** | `skinport_item_master` | ETL run, in the manager's list order | the manager's Lambda | `job_log_details` |
| **Operation** | `skinport_item_master` / `bronze_load` | ETL stage (extract, bronze_load, silver_transform) | the manager's Lambda | `operation_log_details` |

Rules that keep it simple:

1. **A manager is the unit of ordering.** Jobs inside a manager always run
   in list order, in one Lambda invocation. Anything whose order matters goes
   in the same manager, with a comment saying why.
2. **Managers never overlap.** `sqs-consumer` gets `reserved_concurrency: 1`,
   so only one manager runs at a time and no two datasources write silver
   concurrently. Managers from one event run one after another, in no
   guaranteed order (see rule 1).
3. **Lineage points at operations.** Bronze objects are keyed by, and silver
   rows stamped with, the operation ID: `ins_job_id`/`upd_job_id` become
   `ins_op_id`/`upd_op_id`.

The SQS queue stays as it is (standard queue, no FIFO, no DLQ).

## Naming conventions

- Every name is lowercase snake_case: schedules (`once_daily`), managers
  (`load_skinport`), jobs (`skinport_item_master`).
- Job names are `<datasource>_<feed>` (today's event types without the
  `etl_` prefix): `market_csgo_item_listing_details`, `csfloat_test_connection`.
- IDs: `event_id`, `manager_id`, `job_id`, `op_id`. Silver lineage uses the
  same spelling: `ins_op_id`, `upd_op_id`.
- An operation's stage is a column (`stage = 'bronze_load'`), not part of a
  name. The admin panel can display `skinport_item_master · bronze_load`.

## Configuration (code)

`backend/chalicelib/orchestration/definitions.py` (replaces
`event_definitions.py`):

```python
# Job = one ETL. Same fields as today's EventDefinition (datasource_id,
# etl_cls, stages, required_params, description).
JOB_DEFINITIONS = {
    'market_csgo_item_listing_details': JobDefinition(...),
    'market_csgo_item_master': JobDefinition(...),
    ...
}

# Manager = ordered jobs, run one after another in one Lambda.
MANAGERS = {
    'load_market_csgo': [
        'market_csgo_item_listing_details',  # downloads the full export
        'market_csgo_item_master',           # reads that export's Parquet snapshot
        'market_csgo_item_listings',
    ],
    'load_skinport': [
        'skinport_item_master',              # before listings: Skinport only sets item_type on rows it inserts
        'skinport_item_listings',
    ],
    'load_csfloat': [
        'csfloat_item_listings',
        'csfloat_item_listing_details',      # no params on a schedule -> tracked items
    ],
}

# Schedule = one EventBridge rule: a cron expression and the managers it dispatches.
SCHEDULES = {
    'once_daily': Schedule(cron='cron(0 6 * * ? *)', managers=['load_market_csgo', 'load_skinport', 'load_csfloat']),
}
```

Import-time validation (as today, extended):
- every job's `stages` is a prefix of extract → bronze_load → silver_transform
  and its ETL class implements them;
- every manager lists only known jobs, with no duplicates;
- every schedule lists only known managers and has a valid cron expression;
- jobs with `required_params` cannot appear in a manager (a schedule has no
  params to give them).

Jobs not in any manager (`csfloat_test_connection`,
`market_csgo_test_connection`, `skinport_item_sales_history`) are still
runnable manually.

## Runtime flow

### Scheduled

1. EventBridge fires the `once_daily` rule. `enqueue.py` registers one
   `@app.schedule` per `SCHEDULES` entry (`app.schedule(cron, name=...)` in a
   loop), replacing the commented-out decorators.
2. The scheduler handler creates the **event** row with
   `event_id = <EventBridge event id>`, `schedule_name`, `source='scheduled'`.
   `event_id` is unique: a duplicate EventBridge delivery hits the existing
   row and is skipped (logged, nothing enqueued).
3. For each manager in the schedule it creates a **manager** row
   (`status='Queued'`, `position`) and sends one SQS message:
   `{"event_id": ..., "manager_id": ..., "manager_name": ..., "params": {}}`.
4. The event row moves to `Running` once its managers are queued.

### Consumer (one manager per invocation)

1. Load the manager row. If it is already finished, skip (SQS redelivery).
   If it is `Running` (the previous attempt's Lambda timed out or crashed),
   mark it and its unfinished job/operation rows `Failed` with
   `interrupted: Lambda ended before the manager finished` and **do not
   re-run** it. Re-runs are manual, as today.
2. Mark the manager `Running`, then run its jobs in order. For each job:
   create the job row, then run its stages as operation rows exactly as the
   runner does today (bronze_load's `op_id` is passed to silver_transform).
3. **A failed job stops its manager.** The remaining jobs get rows with
   status `Skipped` (error_message `skipped: <job> failed`) so the log shows
   what didn't run. The manager ends `Failed`.
4. Finish the manager. Then, holding a row lock on the event
   (`SELECT ... FOR UPDATE`), check whether any sibling manager is still
   unfinished; if none, finish the event: `Completed`, or `Failed` if any
   manager failed (error_message lists them).

### Manual (admin panel)

`POST /events/sync` accepts either:
- `{"manager": "load_skinport"}`, or
- `{"job": "csfloat_item_listing_details", "params": {"market_hash_names": [...]}}`.

Both create an event with `source='manual'` and a generated `event_id`,
`schedule_name = NULL`. A single job is wrapped in a one-job manager row
named `manual_<job>`. Params are validated per job, as today.

## Database (one Alembic migration after `c7a2e5d8f1b3`)

Log tables are **dropped and recreated** (purge). Old rows cannot be
carried over: `job_log_details` changes meaning.

| Table | Columns |
|---|---|
| `event_log_details` | `id` PK, `event_id` UUID **unique**, `event_name` (schedule, or what a manual run ran), `source` (`scheduled`/`manual`), `event_time`. No status: derived from its managers (changed after review). |
| `manager_log_details` | `id` PK, `manager_id` UUID unique, `event_id` FK, `manager_name`, `position`, `status`, `error_message`, `start_time`, `end_time` |
| `job_log_details` | `id` PK, `job_id` UUID unique, `manager_id` FK, `job_name`, `datasource_id`, `position`, `params` (JSONB, as run), `status`, `error_message`, `start_time`, `end_time` |
| `operation_log_details` | `id` PK, `op_id` UUID unique, `job_id` FK, `stage`, `action`, `datasource_id`, `status`, `record_count`, `error_message` (failures and `bad_rows=` notes), `start_time`, `end_time` |

Statuses: `Queued` (event/manager only), `Running`, `Completed`, `Failed`,
`Skipped` (job only).

Silver lineage: rename `ins_job_id` → `ins_op_id` and `upd_job_id` →
`upd_op_id` on `item_master`, `item_day_listing`, `item_day_sale`,
`item_listing_detail`. Values are kept; existing rows point at operation IDs
that no longer exist in the purged logs (there is no FK, so nothing breaks).

`downgrade()` restores the old table shapes (empty) and the old column names.

The migration is run by hand per stage (`alembic upgrade head`), dev first.
**I will confirm with you before running it against any database.**

## Code changes

### Orchestration (`backend/chalicelib/orchestration/`)

| File | Change |
|---|---|
| `event_definitions.py` → `definitions.py` | `JobDefinition`, `JOB_DEFINITIONS`, `MANAGERS`, `Schedule`, `SCHEDULES` |
| `event_logger.py` → `run_logger.py` | One logger per level: `EventLog`, `ManagerLog`, `JobLog`, plus the `operation()` context manager (today's `job()` context manager, renamed; `JobHandle` → `OperationHandle` with `op_id`) |
| `runner.py` | `run_manager(manager_log, params)` → `run_job(...)` → stages as operations; validation extended as above |
| `enqueue.py` | `register_schedules(app)` (one `@app.schedule` per `SCHEDULES` entry), `dispatch_event(schedule_name, eventbridge_id)`, `enqueue_manager(...)`, manual helpers |
| `sqs_consumption.py` | consumes manager messages; redelivery/interrupted handling; event finish with row lock |

### ETL contract (`job_id` → `op_id`)

- `FeedETL`: `bronze_load(raw_data, op_id)`, `silver_transform(op_id, **params)`;
  docstrings updated.
- All ETLs (`csfloat/*`, `skinport/*`, `market_csgo/*`): parameter and
  docstring renames; `job_uuid` → `op_uuid`.
- Shared helpers: `conditional_upsert`, `sync_item_master`,
  `bulk_get_or_create_items`, `upsert_item_day_listings`, `job_snapshot_ts`
  (→ `op_snapshot_ts`; it reads the bronze operation's start time from
  `operation_log_details`).
- Storage: `bronze_key`, `bronze_file_key`, `bronze_job_prefix` (→
  `bronze_op_prefix`), `put_bronze*`, `bronze_parquet_key`,
  `latest_bronze_parquet` (field `job_id` → `op_id`). **The S3 path format
  does not change**: `<datasource>/<feed>/<op_id>.json.gz`, so existing bronze
  objects stay readable.
- `market_csgo_item_master`: param `source_job_id` → `source_op_id`; pointer
  payload key renamed to match.
- Models: silver `ins_op_id`/`upd_op_id`; new log models in
  `models/common/`; `models/__init__.py` exports.

### Behavior changes bundled in

- `csfloat_item_listing_details`: `market_hash_names` becomes optional; with
  none given, it pulls every item with `item_master.track_listings = true`
  (same set market.csgo's listing-detail silver loads). It drops out of
  `required_params`, so it can sit in `load_csfloat`.
- `.chalice/config.json`: `"reserved_concurrency": 1` on `sqs-consumer` for
  both stages.

### Admin API and frontend

- `GET /logs`: returns the latest 50 events, each with its managers → jobs →
  operations nested.
- `POST /events/sync`: the two body shapes above; returns `event_id` and the
  manager IDs queued.
- `frontend/src/admin/AdminConsole.jsx`: buttons per manager plus the two
  connection-test jobs (replacing the hard-coded event types).
- `frontend/src/pages/AdminPage.jsx`: log view as expandable event → manager →
  job rows, with operations (stage, status, record_count, note) under each job.

## Tests

- Rename/rewrite `test_event_lifecycle.py` → `test_run_logger.py` and
  `test_etl_runner.py` → `test_runner.py`.
- New coverage:
  - a manager runs its jobs in list order;
  - a failed job marks later jobs `Skipped` and the manager `Failed`, while
    other managers in the event still run;
  - the event finishes only after its last manager, with the right status;
  - a duplicate EventBridge ID dispatches nothing;
  - a redelivered `Running` manager is marked interrupted and not re-run;
  - definitions validation (unknown job/manager, params on scheduled jobs,
    bad stages);
  - `POST /events/sync` for a manager and for a single job;
  - CSFloat listing details with no names uses tracked items.
- Every existing ETL test: patch targets, `run_event` → manual-job helper,
  `JobLogDetails` → `OperationLogDetails`, `ins_job_id` → `ins_op_id`.
- Full suite green at the end of each commit.

## Documentation

| File | Change |
|---|---|
| `docs/pipeline.md` | Rewrite: terminology table (event/manager/job/operation), how a scheduled and a manual run flow, ordering and concurrency rules, statuses (incl. `Skipped`, interrupted), lineage via `op_id`, failure and re-run policy |
| `docs/adding_datasource.md` | Section 2/3: `op_id` in bronze keys and the ETL contract; section 4: register a `JobDefinition`, add it to a manager (with an ordering comment), add the manager to a schedule |
| `docs/skinsense_datasources.md` | "Event type" column → "Job", "Schedule group" → "Manager"; bronze paths `<job_id>` → `<op_id>`; CSFloat listing details param now optional; item_master `source_op_id` |
| `README.md` | Deployed resources (one scheduler Lambda per schedule, consumer with reserved concurrency 1); "Scheduled Data Aggregation" rewritten around schedules/managers; REST endpoints (`/events/sync` bodies, `/logs` shape); Deploying (reserved concurrency, EventBridge rules created by `chalice deploy`); Database Migrations note about this purge |
| `docs/plans/orchestration_managers.md` | This file; delete or mark "done" once merged |

## Commit sequence

1. Migration and models (log tables + silver column rename).
2. ETL contract rename `job_id` → `op_id` (FeedETL, ETLs, shared helpers,
   storage) with tests.
3. Orchestration: definitions, run logger, runner, consumer, scheduler, with
   tests.
4. CSFloat listing details defaults to tracked items; reserved concurrency.
5. Admin API and frontend.
6. Docs and README.

## Your steps outside the code

- Run the migration per stage after I confirm with you (dev, then prod).
- `chalice deploy` per stage: creates the EventBridge rule(s) and applies
  reserved concurrency.
- Check the SQS queue's visibility timeout is at least 900 s (the consumer's
  timeout); otherwise a long manager's message becomes visible again while it
  is still running and is treated as interrupted.

## Open questions

1. **Cron time** for `once_daily` (UTC). Placeholder: 06:00 UTC.
2. **Connection tests**: today `csfloat_test_connection` is the only scheduled
   event. Keep it in a schedule, or manual only? (Plan: manual only; the
   daily loads already prove the connections.)
3. **Cross-manager item categories**: managers run in no guaranteed order. If
   `load_csfloat` runs before `load_skinport`, CSFloat inserts new names with
   no category, and Skinport never fills a matched row's `item_type`.
   market.csgo.com's item master overwrites categories for listed items, so
   most get fixed, but not items only Skinport lists. Options: let Skinport
   fill `item_type` when it is NULL, or put all item masters in one manager
   that runs first. Out of scope unless you want it here.
4. **Manual single-job manager name**: `manual_<job>` OK?
