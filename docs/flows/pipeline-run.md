# A pipeline run

How a run gets from an EventBridge trigger (or a manual run) to silver, and what gets logged on the way. [Diagram](pipeline-run.html). Terms are in [reference/glossary.md](../reference/glossary.md); the jobs, managers and schedules themselves are in [reference/jobs.md](../reference/jobs.md).

## 1. Dispatch

### Scheduled

1. EventBridge fires a schedule's rule, which invokes that schedule's scheduler Lambda (`scheduler_<schedule>`, registered by `enqueue.register_schedules`).
2. The scheduler creates the **event** row: `event_id` is the EventBridge event ID, so a duplicate delivery of the same trigger is detected and dispatches nothing. It also stores `event_name` (the schedule), `source = 'scheduled'` and `event_time`. The event row only records what fired; it has no status of its own.
3. It creates every **manager** row (`Queued`, with its `position`), then sends one SQS message per manager:

   ```json
   {"event_id": "...", "manager_id": "...", "manager_name": "load_skinport",
    "jobs": ["skinport_item_master", "skinport_item_listings"], "params": {}}
   ```

   The job list travels in the message, so a manager runs the jobs its event dispatched even if `MANAGERS` changes before it is consumed. If a send fails, every manager not yet run is marked `Failed` with `dispatch failed: ...`.

### Manual

`POST /events/sync` (admin, [reference/api.md](../reference/api.md)) and `backend/dev-scripts/aws-dev.py` dispatch a schedule, a manager, or a single job (wrapped in a one-job manager named `manual_<job>`). Manual events have `source = 'manual'`, a generated `event_id`, and as `event_name` whatever was run. From here on the run is the same as a scheduled one.

`backend/dev-scripts/run_job.py` runs a job from your machine with no queue ([development.md](../development.md#4-running-a-job-from-your-machine)). It writes the same log rows under an event with `source = 'local'`.

## 2. Consume (one manager per invocation)

1. The consumer claims the manager row:
   - `Queued`: set to `Running`, then run.
   - Already finished: skipped (an SQS redelivery).
   - Already `Running`: the previous delivery's Lambda ended mid-run (timeout or crash). The manager and its unfinished jobs and operations are marked `Failed` with `interrupted: ...`, and it is **not** re-run.
2. It runs the jobs in order. Each job gets a `job_log_details` row, and each of its stages an `operation_log_details` row:

   | Stage | Does | `record_count` |
   |---|---|---|
   | `extract` | fetches raw data from the API (in memory) | records extracted |
   | `bronze_load` | writes it verbatim to S3 at `<slug>/<feed>/<op_id>.json.gz` (market.csgo.com's full export: a folder of files plus a Parquet copy, see [parquet-snapshots.md](parquet-snapshots.md)) | records written |
   | `silver_transform` | reads bronze back by that `op_id` and upserts silver | rows inserted or updated |

   A failing stage fails its job; later stages don't run.
3. **A failed job stops its manager.** The remaining jobs get `Skipped` rows (`error_message = 'skipped: <job> failed'`), and the manager ends `Failed` with `job <name> failed: <error>`.
4. The manager ends `Completed` or `Failed`.

Failures are recorded, never re-raised to SQS (the queue has no automatic retry or dead-letter queue). Re-runs are manual, from the Control Center.

## Text logs

Separate from the run-log tables: free-text lines through `logging.getLogger('chalice')`, which Lambda sends to CloudWatch (and `dev-scripts/run_job.py` prints locally). `utils/log_context.py` adds context to every line without changing the calls:

- **IDs.** Lines logged during an operation carry `[op=<first 8 chars>]`; lines in a job but outside any operation carry `[job=...]`. The op ID leads to its job in the run-log tables. The runner and `run_logger.operation` set them. In CloudWatch Logs Insights, `filter @message like /op=0f21740e/` returns one operation's lines.
- **Steps.** Work finer than an operation (Item Master Sync, Parent Item Link, Day Listing Upsert, Listing Detail Upsert) runs inside `log_step(name)`. It logs `Starting <name>.` and `Finished <name>.` (or `Failed <name>: <error>`), and prefixes the lines inside with `[<name>]`.
- **Fixed lines.** The runner logs `Starting '<job>' job.` and `Starting '<stage>' operation.` (for silver, `... from 'bronze_load' operation <op_id>.`). Every bronze read logs `Reading bronze data from S3: s3://<bucket>/<key>.` Each silver transform logs one `Read N records from bronze data; ...` line with what it kept and skipped, before its upsert step; day-listing upserts also log the snapshot day.

## Ordering and concurrency

1. **A manager is the unit of ordering.** Its jobs run one after another, in list order, in one Lambda invocation. Anything whose order matters goes in the same manager.
2. **Managers never overlap.** The consumer has reserved concurrency 1, so only one manager runs at a time and no two datasources write silver concurrently. The managers of one event run in **no guaranteed order**: while one runs, SQS delivers the others to a throttled Lambda and they retry after the queue's visibility timeout.
3. Each manager gets its own 15-minute Lambda budget. Keep managers small enough to finish well inside it.

## Datasource isolation

Each job belongs to exactly one datasource, so one API failing fails only its job (and the rest of its manager). Each datasource's jobs go in its own `load_<datasource>` manager so a failure there doesn't skip another source's jobs. Anything cross-source belongs in a separate downstream job that reads silver.

## Statuses

| Status | Used by | Meaning |
|---|---|---|
| `Queued` | manager | dispatched, waiting in SQS |
| `Running` | all | in progress |
| `Completed` | all | finished without error |
| `Failed` | all | raised, was interrupted, or its dispatch failed; `error_message` stamped |
| `Skipped` | job | never ran because an earlier job in its manager failed |

Events store none. `GET /logs` derives one from the event's managers (`run_logger.event_status`): `Running` while any is `Queued` or `Running`, else `Failed` if any failed, else `Completed`.

## Bad rows

Stages that can meet bad source rows record how many in the operation's `error_message`, even when it succeeds: `bad_rows=<n>`, plus a breakdown when n > 0, e.g. `bad_rows=3 (duplicate=1, invalid=2)`. A failed operation's exception replaces the note. NULL means the stage doesn't count bad rows. A query to find them is in [reference/schema.md](../reference/schema.md#useful-queries).

## Lineage

The `bronze_load` operation's ID names the bronze object and is stamped into every silver row it writes: `ins_op_id` on first insert, `upd_op_id` on each real change (upserts skip unchanged rows). Any silver row can be traced to its bronze object, and through `operation_log_details`, `job_log_details`, `manager_log_details` and `event_log_details` to the run that wrote it. Because silver reads from bronze, any transform can be re-run from an old `op_id`.
