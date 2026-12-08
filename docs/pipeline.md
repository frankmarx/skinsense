# Pipeline Architecture

How a pipeline event flows from schedule to silver. Everything that can run
is declared in `backend/chalicelib/orchestration/event_definitions.py`.

## Terminology

- **Schedule group**: a named schedule (e.g. `once_daily`) that enqueues a
  set of event types. Defined in `SCHEDULE_GROUPS`.
- **Event**: one run of one pipeline for one datasource. Events are defined
  by `EventDefinition` entries in `EVENT_DEFINITIONS`. One SQS message, one
  `event_log_details` row.
- **Job**: one stage of an event (`extract`, `bronze_load`,
  `silver_transform`). Jobs run in order, one `job_log_details` row each.

## How an event flows

1. **Schedule**: each schedule group is an EventBridge rule, run using
   `enqueue.py`. `POST /events/sync` can also enqueue an event manually.
2. **Enqueue**: creates the `event_log_details` row (`Queued`) and sends one
   SQS message.
3. **Consume**: the `sqs-consumer` Lambda picks up the message and runs the
   event's definition. Failures are logged, not retried; re-run by enqueuing
   a fresh event.
4. **Run**: the runner executes the definition's stages in order:
   - `extract` fetches raw data from the API.
   - `bronze_load` writes it verbatim to S3, keyed by the job's `job_id`.
   - `silver_transform` reads bronze back by that `job_id` and upserts
     silver rows.

   A failing stage fails the event; later stages don't run.

## Job stages

| stage | writes | `record_count` |
|---|---|---|
| `extract` | nothing (in memory) | records extracted |
| `bronze_load` | S3 object `<datasource>/<feed>/<job_id>.json.gz` (or a `<job_id>/` prefix for multi-file feeds) | records written |
| `silver_transform` | silver rows | rows inserted or updated |

Bronze keeps native price units; silver stores dollars.

Stages that can meet bad source rows record how many in the job's
`error_message`, even when the job succeeds: `bad_rows=<n>`, plus a
breakdown when n > 0, e.g. `bad_rows=3 (duplicate=1, invalid=2)`. A failed
job's exception replaces the note. For market.csgo.com, `bronze_load`
counts rows the Parquet copy could not take cleanly (values stored as null,
by column; `_row_length` for rows that don't match the index `format`), and
`silver_transform` counts rows it skipped (`invalid`, `duplicate`,
`unresolved_item`). NULL means the stage doesn't count bad rows.

```sql
SELECT start_time, stage, record_count, error_message
FROM skinsense.job_log_details
WHERE status = 'Completed' AND error_message LIKE 'bad_rows=%'
  AND error_message <> 'bad_rows=0';
```

## Lineage

The `bronze_load` job's ID names the bronze object and is stamped into
every silver row: `ins_job_id` (first insert) and `upd_job_id` (last data
change). Any silver row can be traced back to its bronze object.

## Statuses

| status | meaning |
|---|---|
| `Queued` | enqueued, waiting in SQS |
| `Running` | consumer is running it |
| `Completed` | finished without error |
| `Failed` | raised; `error_message` stamped |

Jobs use `Completed`/`Failed`. NULL status on old rows means unknown.

## Datasource isolation

Each event belongs to exactly one datasource, so one API failing doesn't
affect the others, and each source keeps its own schedule and rate limits.
Anything cross-source belongs in a separate downstream event that reads
silver.
