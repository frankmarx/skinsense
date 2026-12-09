# Pipeline Architecture

How a run flows from an EventBridge trigger (or a manual run) to silver.
Everything that can run, in what order, and when is declared in
`backend/chalicelib/orchestration/definitions.py`.

## Terminology

| Level | Example | One per | Runs in | Log table |
|---|---|---|---|---|
| **Event** | `once_daily` | EventBridge trigger, or one manual run | scheduler Lambda (dispatch only) | `event_log_details` |
| **Manager** | `load_skinport` | SQS message | one `sqs-consumer` Lambda invocation | `manager_log_details` |
| **Job** | `skinport_item_master` | ETL run, in the manager's order | the manager's Lambda | `job_log_details` |
| **Operation** | `skinport_item_master` · `bronze_load` | ETL stage | the manager's Lambda | `operation_log_details` |

- **Schedules** (`SCHEDULES`): one EventBridge cron rule each, listing the
  managers every trigger dispatches. A schedule gets a Lambda and rule only
  in the stages whose `ENABLED_SCHEDULES` (`.chalice/config.json`) lists
  it; elsewhere it can still be run manually. `once_daily` (13:00 UTC =
  06:00 UTC-7) is enabled on **dev** only; prod runs are manual.
- **Managers** (`MANAGERS`): an ordered list of jobs. Comment why the order
  matters next to the list.
- **Jobs** (`JOB_DEFINITIONS`): one ETL (`FeedETL` subclass) and the stages
  it runs. Named `<datasource>_<feed>`.
- **Operations**: the stages `extract` → `bronze_load` → `silver_transform`
  (`ETL_STAGES`). A job runs a prefix of them (a connection test runs only
  `extract`).

All names are lowercase snake_case. IDs are `event_id`, `manager_id`,
`job_id` and `op_id`.

## Ordering and concurrency

1. **A manager is the unit of ordering.** Its jobs run one after another,
   in list order, in one Lambda invocation. Anything whose order matters
   goes in the same manager.
2. **Managers never overlap.** `sqs-consumer` has `reserved_concurrency: 1`
   (`.chalice/config.json`), so only one manager runs at a time and no two
   datasources write silver concurrently. The managers of one event run
   one after another in **no guaranteed order**: while one runs, SQS
   delivers the others to a throttled Lambda and they retry after the
   queue's visibility timeout.
3. Each manager gets its own 15-minute Lambda budget. Keep managers small
   enough to finish well inside it.

## How a run flows

### Scheduled

1. EventBridge fires a schedule's rule. `enqueue.register_schedules`
   registers one Lambda per `SCHEDULES` entry (`scheduler_<schedule>`);
   `chalice deploy` creates the rules.
2. The scheduler creates the **event** row with the EventBridge event ID as
   `event_id` (unique: a duplicate delivery of the same trigger is detected
   and dispatches nothing), `event_name` (the schedule), `source =
   'scheduled'` and `event_time`. The event row only records what fired;
   it has no status of its own.
3. It creates every **manager** row (`Queued`, with its `position`), then
   sends one SQS message per manager. If a send fails, every manager not
   yet run is marked `Failed` with `dispatch failed: ...`:

   ```json
   {"event_id": "...", "manager_id": "...", "manager_name": "load_skinport",
    "jobs": ["skinport_item_master", "skinport_item_listings"], "params": {}}
   ```

   The job list travels in the message, so a manager runs the jobs its
   event dispatched even if `MANAGERS` changes before it is consumed.

### Consumer (one manager per invocation)

1. Claims the manager row:
   - `Queued` → `Running`, then runs it;
   - already finished → skipped (an SQS redelivery);
   - already `Running` → the previous delivery's Lambda ended mid-run
     (timeout or crash). The manager and its unfinished jobs and operations
     are marked `Failed` with `interrupted: ...`, and it is **not** re-run.
2. Runs the jobs in order. Each job gets a `job_log_details` row, and each
   of its stages an `operation_log_details` row:
   - `extract` fetches raw data from the API.
   - `bronze_load` writes it verbatim to S3, keyed by its `op_id`.
   - `silver_transform` reads bronze back by that `op_id` and upserts silver.

   A failing stage fails its job; later stages don't run.
3. **A failed job stops its manager.** The remaining jobs get `Skipped` rows
   (`error_message = 'skipped: <job> failed'`), and the manager ends `Failed`
   with `job <name> failed: <error>`.
4. Finishes the manager (`Completed` or `Failed`).

Failures are recorded, never re-raised to SQS (the queue has no automatic
retry or dead-letter queue). Re-runs are manual.

### Manual

`POST /events/sync` (admin) and `backend/dev-scripts/aws-dev.py` dispatch
one of:

- a **schedule**: `{"schedule": "once_daily"}` — every manager in it, now;
- a **manager**: `{"manager": "load_skinport"}`;
- a **job**: `{"job": "csfloat_item_listing_details", "params": {...}}` —
  wrapped in a one-job manager named `manual_<job>`. Only a job takes params.

Manual events have `source = 'manual'`, a generated `event_id`, and as
`event_name` whatever was run (`once_daily`, `load_skinport`,
`manual_<job>`).

## Operations (stages)

| stage | writes | `record_count` |
|---|---|---|
| `extract` | nothing (in memory) | records extracted |
| `bronze_load` | S3 object `<datasource>/<feed>/<op_id>.json.gz` (or an `<op_id>/` prefix for multi-file feeds) | records written |
| `silver_transform` | silver rows | rows inserted or updated |

Bronze keeps native price units; silver stores dollars.

Stages that can meet bad source rows record how many in the operation's
`error_message`, even when it succeeds: `bad_rows=<n>`, plus a breakdown
when n > 0, e.g. `bad_rows=3 (duplicate=1, invalid=2)`. A failed
operation's exception replaces the note. For market.csgo.com,
`bronze_load` counts rows the Parquet copy could not take cleanly (values
stored as null, by column; `_row_length` for rows that don't match the
index `format`), and `silver_transform` counts rows it skipped (`invalid`,
`duplicate`, `unresolved_item`). NULL means the stage doesn't count bad
rows.

```sql
SELECT o.start_time, j.job_name, o.stage, o.record_count, o.error_message
FROM skinsense.operation_log_details o
JOIN skinsense.job_log_details j ON j.job_id = o.job_id
WHERE o.status = 'Completed' AND o.error_message LIKE 'bad_rows=%'
  AND o.error_message <> 'bad_rows=0';
```

## Lineage

The `bronze_load` operation's ID names the bronze object and is stamped
into every silver row: `ins_op_id` (first insert) and `upd_op_id` (last
data change). Any silver row can be traced to its bronze object, and
through `operation_log_details` → `job_log_details` →
`manager_log_details` → `event_log_details` to the run that wrote it.

## Statuses

Managers, jobs and operations each store a status:

| status | used by | meaning |
|---|---|---|
| `Queued` | manager | dispatched, waiting in SQS |
| `Running` | all | in progress |
| `Completed` | all | finished without error |
| `Failed` | all | raised (or was interrupted, or its dispatch failed); `error_message` stamped |
| `Skipped` | job | never ran because an earlier job in its manager failed |

Events store none. `GET /logs` derives one from the event's managers
(`run_logger.event_status`): `Running` while any is `Queued` or `Running`,
else `Failed` if any failed, else `Completed`.

Datasource and params are recorded on the job only (`job_log_details`);
its operations share them.

## Datasource isolation

Each job belongs to exactly one datasource, so one API failing fails only
its job (and the rest of its manager). Group a datasource's jobs into its
own manager (`load_<datasource>`) so a failure there doesn't skip another
source's jobs. Anything cross-source belongs in a separate downstream job
that reads silver.
