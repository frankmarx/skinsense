# Glossary

The fixed terms used across the code and docs. Run levels nest as Event > Manager > Job > Operation; don't rename them.

| Term | Meaning |
|---|---|
| **Schedule** | An EventBridge cron rule and the managers each trigger dispatches (`SCHEDULES`). |
| **Event** | One trigger of a schedule, or one manual run. Logged in `event_log_details`. |
| **Manager** | An ordered list of jobs, run in one consumer Lambda invocation from one SQS message (`MANAGERS`). Usually one per datasource, named `load_<datasource>`. Logged in `manager_log_details`. |
| **Job** | One run of one feed's ETL, named `<datasource>_<feed>` (`JOB_DEFINITIONS`). Logged in `job_log_details`. |
| **Operation** | One ETL stage of a job: `extract`, `bronze_load` or `silver_transform`. Logged in `operation_log_details`. |
| **Datasource** | A marketplace, identified by `datasource_id` and a slug (`csfloat`, `skinport`, `market_csgo`). Registered in `backend/chalicelib/datasources.py`. |
| **Feed** | One kind of data from a datasource, e.g. `item_listings`. The name is the ETL's file name, the S3 folder and the job name's suffix. |
| **Bronze** | The API response stored verbatim as gzipped JSON in S3, keyed by the `bronze_load` operation's `op_id`. Native price units. |
| **Silver** | Validated, deduplicated Postgres tables in the `skinsense` schema. Prices always in USD dollars. |
| **Lineage** | `ins_op_id` (first insert) and `upd_op_id` (last data change) on every silver row, pointing at the `bronze_load` operation. |
| **`market_hash_name`** | Steam's item name (e.g. `AK-47 \| Redline (Field-Tested)`), the cross-source join key. Resolved to `item_master.item_id` in silver. |
| **Parent item** | A skin across all its variants (`P250 \| Asiimov` covers every wear, StatTrak and Souvenir). A `parent_item_master` row; `item_master.parent_item_id` points to it. |
| **def_index, paint_index** | The game's IDs for a skin's base item (AK-47 is 7) and finish (Redline is 282). Stored on `parent_item_master` and `parent_item_paint`; CSFloat filters listings by them. |
| **Phase** | A Doppler-style finish's variant (`Phase 2`, `Ruby`, `Emerald`). Each has its own `paint_index` under one parent. |
| **Tracked item** | An `item_master` row with `track_listings = true`. Listing-detail jobs pull only these on a schedule. |

All names are lowercase snake_case. IDs are `event_id`, `manager_id`, `job_id` and `op_id`.
