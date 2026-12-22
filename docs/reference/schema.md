# Schema

Every table in the `skinsense` and `accounts` Postgres schemas. [Diagram](schema.html). Models are in `backend/chalicelib/models/` (`silver/`, `common/` and `accounts/`); the code wins if they disagree. Skin data and run logs live in `skinsense`; people and, later, billing live in `accounts`.

## Silver tables

Every silver table has NOT NULL `ins_op_id` (first inserting operation, never changed) and `upd_op_id` (last operation that actually changed a data column). Prices are USD dollars.

| Table | Grain | Primary key | Data columns | Written by |
|---|---|---|---|---|
| `datasource` | one marketplace | `datasource_id` | `name`, `url` | the shared silver upserts, on first write (`ensure_datasource_row`, from `datasources.py`) |
| `parent_item_master` | one skin: `base_item` + `finish`, across every wear, StatTrak and Souvenir variant | `parent_item_id` (UUID) | `name` (`P250 \| Asiimov`, `Karambit` for a vanilla knife), `base_item`, `finish` (unique together), `def_index` | `csgo_api_parent_item_master` (sets `def_index`); `link_parent_items`, called by every silver transform that writes item_master |
| `parent_item_paint` | one paint a skin comes in (one per phase for Doppler-style finishes) | (`parent_item_id`, `paint_index`) | `phase` | `csgo_api_parent_item_master` |
| `item_master` | one item, by `market_hash_name`, shared across datasources | `item_id` (UUID) | `full_name`, `item_type`, `base_item` (`AK-47`, `Karambit`), `finish` (`Redline`), `wear`, `stat_track`, `souvenir`, `track_listings`, `parent_item_id` | Skinport and market.csgo.com `item_master`; every other transform inserts missing names (`bulk_get_or_create_items`, no category) |
| `item_day_listing` | item x datasource x UTC day of the source snapshot | (`item_id`, `datasource_id`, `day`) | `listings_count`, `min_price`, `max_price`, `mean_price`, `median_price`, `suggested_price` (NULL where the source lacks them), `snapshot_ts` | all three `item_listings` feeds |
| `item_paint_day_listing` | item x paint (Doppler-style phase) x datasource x UTC day | (`item_id`, `paint_index`, `datasource_id`, `day`) | same as `item_day_listing` | Skinport `item_listings` |
| `item_listing_detail` | one listing per datasource | (`datasource_id`, `listing_id`) | `item_id`, `listing_created_ts` (UTC), `listing_type`, `list_price`, `def_index`, `paint_index`, `paint_seed`, `float_value`, `is_stattrak`, `is_souvenir` (`day` is deprecated, never written) | CSFloat and market.csgo.com `item_listing_details` |
| `item_day_sale` | item x datasource x day | (`item_id`, `datasource_id`, `day`) | `sell_count`, `min_price` | nothing yet (planned: Skinport `item_sales_history`) |

Only `item_master` is exposed through the API ([api.md](api.md)).

### `item_master`

- Synced by `sync_item_master` (`etl/shared/item_master.py`; step by step in [flows/sync-item-master.md](../flows/sync-item-master.md)). Each name is matched to `full_name` exactly, with no case folding: Steam has distinct names like `Sticker | NiKo | Paris 2023` and `Sticker | niko  | Paris 2023`. Changed rows are updated, new names inserted, and a renamed item gets a new row.
- `item_type` uses market.csgo.com's vocabulary (`Rifle`, `Knife`, `Sticker`, `Charm`, ...). market.csgo.com overwrites it; Skinport only sets it on insert.
- `base_item`, `finish` and `wear` come from the name (`etl/shared/market_hash_name.py`). `wear` is set only by a trailing `(Factory New)`, `(Minimal Wear)`, `(Field-Tested)`, `(Well-Worn)` or `(Battle-Scarred)`, otherwise `Unknown`. A sticker's `(Holo)` and tournament stay in `finish`.
- `parent_item_id` links an item to its skin in `parent_item_master`. Only items with a real wear or a name starting with `★` get one (vanilla knives have finish `Default`); stickers, cases and the like stay NULL. `link_parent_items` (`etl/shared/item_master.py`) is called by the item_master silver transforms after `sync_item_master`, and by the day-listing and listing-detail upserts only when `bulk_get_or_create_items` reports it inserted new names (existing rows are already linked): it creates missing parents, links rows, and clears the parent of rows that fell out of scope.

### `parent_item_master` and `parent_item_paint`

- `def_index` (base item, AK-47 is 7) and `paint_index` (finish, Redline is 282) are the game's IDs; marketplaces like CSFloat identify a skin by the pair. They come from the skin catalog ([integrations/csgo_api.md](../integrations/csgo_api.md)).
- Most parents have one paint row. Doppler-style finishes have one per phase, with `phase` set (`Ruby`, `Phase 2`); a vanilla knife has `paint_index` 0. A (`def_index`, `paint_index`) pair maps to exactly one parent and phase.
- `def_index` is NULL, and there are no paint rows, for a parent `link_parent_items` created that the catalog doesn't list. Paint rows are deleted with their parent.

### `item_day_listing`

One row per listed item, per datasource, per day (`etl/shared/day_listing.py`). A later snapshot the same day overwrites that day's values, and `snapshot_ts` is the snapshot that last changed the row. Items with no listings get no row.

### `item_paint_day_listing`

The per-phase detail behind `item_day_listing`, for sources that split Doppler-style finishes by phase (Skinport), written in the same transaction. Items without phases get no rows; unlike `item_day_listing`, phases with no listings do get one (`listings_count` 0) for their `suggested_price`. `paint_index` has no foreign key: `parent_item_paint` is keyed by (`parent_item_id`, `paint_index`), so the link is a join through `item_master.parent_item_id`, and the ETL resolves the paint from the parent and phase name before writing.

### `item_listing_detail`

Upsert-only. Sold or delisted listings are never removed or flagged, so a row means "seen at least once". Use `upd_op_id` and that operation's time to judge freshness.

## Run-log tables

One row per run level, each committed on its own so it survives a crash. How they get written is in [flows/pipeline-run.md](../flows/pipeline-run.md).

| Table | Key columns | Notes |
|---|---|---|
| `event_log_details` | `event_id` (unique), `event_name`, `source` (`scheduled`, `manual`, or `local` from `dev-scripts/run_job.py`), `event_time` | no status column; `GET /logs` derives one |
| `manager_log_details` | `manager_id`, `event_id`, `manager_name`, `position`, `status`, `error_message`, `log_group`, `log_stream`, `lambda_request_id` | the log fields let the API read its CloudWatch lines |
| `job_log_details` | `job_id`, `manager_id`, `job_name`, `datasource_id`, `position`, `params`, `status`, `error_message` | datasource and params are stored here only; operations share them |
| `operation_log_details` | `op_id`, `job_id`, `stage`, `action`, `status`, `record_count`, `error_message` | `op_id` of `bronze_load` names the bronze object |

Managers, jobs and operations have `start_time` and `end_time`; events have `event_time`. All are stored in UTC without an offset. Status values are in [flows/pipeline-run.md](../flows/pipeline-run.md#statuses).

## Account tables (`accounts` schema)

| Table | Key columns | Notes |
|---|---|---|
| `account` | `account_id` (UUID), `cognito_sub` (unique), `email` (lowercased, indexed, not unique), `name`, `night_mode` and `show_breakdown` (both default true), `created_at`, `updated_at` | one row per Cognito user, written by `GET /me`; the two settings are changed by `PATCH /me/settings`; `updated_at` moves only when the email or name changes |

How rows get created and the Stripe tables planned next to it: [flows/accounts.md](../flows/accounts.md).

## Useful queries

Trace a silver row to its bronze object and run:

```sql
SELECT d.listing_id, o.op_id, j.job_name, j.datasource_id, o.record_count, o.end_time
FROM skinsense.item_listing_detail d
JOIN skinsense.operation_log_details o ON o.op_id = d.ins_op_id
JOIN skinsense.job_log_details j ON j.job_id = o.job_id
WHERE d.listing_id = '<listing_id>';
-- bronze object: s3://<bucket>/<datasource slug>/<feed>/<op_id>.json.gz (or .../<op_id>/ for market.csgo.com)
```

Operations that succeeded but skipped bad rows:

```sql
SELECT o.start_time, j.job_name, o.stage, o.record_count, o.error_message
FROM skinsense.operation_log_details o
JOIN skinsense.job_log_details j ON j.job_id = o.job_id
WHERE o.status = 'Completed' AND o.error_message LIKE 'bad_rows=%'
  AND o.error_message <> 'bad_rows=0';
```
