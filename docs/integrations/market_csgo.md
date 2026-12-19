# market.csgo.com

| | |
|---|---|
| `datasource_id` | `3` |
| Slug | `market_csgo` |
| Base URL | `https://market.csgo.com/api` |
| Auth | none for our feeds (`MARKET_CSGO_API_KEY` exists for keyed routes) |
| Price units | integer mills (divide by 1000), except `/v2/prices`, which is a dollar string |
| Code | `connectors/market_csgo/`, `etl/market_csgo/` |

Which manager runs each feed is in [reference/jobs.md](../reference/jobs.md). Order matters: `item_master` reads the snapshot `item_listing_details` writes.

## Feeds

### `item_listing_details`

- `GET /full-export/USD.json` (index), then every chunk `GET /full-export/<chunk>.json` (about 1.1 to 1.4M listings). Chunks are downloaded in `bronze_load`, throttled to at most 4 requests/s: more than 5/s gets the key deleted.
- Bronze: `market_csgo/item_listing_details/<op_id>/index.json.gz` plus one `<op_id>/<chunk>.json.gz` per chunk, and the whole snapshot as one Parquet file sorted by `market_hash_name` at `market_csgo/item_listing_details_parquet/snapshot_date=<YYYY-MM-DD>/<op_id>.parquet`.
- The JSON is the source of truth; Parquet can be rebuilt from it and is queryable directly (DuckDB: `read_parquet('s3://<bucket>/market_csgo/item_listing_details_parquet/*/*.parquet', hive_partitioning = true, union_by_name = true)`).
- Silver reads only the Parquet file, and only rows for tracked items (`track_listings = true`), narrowed further by an optional `market_hash_names`. Bronze always gets the whole export, so newly tracked items can be backfilled.
- Writes `item_listing_detail`, keyed by (`datasource_id`, `listing_id`), where `listing_id` is the offer `id` (not `<classid>_<instanceid>`, which many listings share). `list_price` = mills / 1000; `stamp` is UTC+3 and converted to UTC. `def_index` and `listing_type` are always NULL; `is_stattrak`/`is_souvenir` come from the name prefix.
- Bad rows: `bronze_load` counts values the Parquet copy stored as null (by column, plus `_row_length` for rows that don't match the index `format`); `silver_transform` counts `invalid`, `duplicate` and `unresolved_item` rows. See [flows/pipeline-run.md](../flows/pipeline-run.md#bad-rows).

### `item_master`

- Downloads nothing. Reads `market_hash_name` and `type` from the newest `item_listing_details` Parquet snapshot (optional `source_op_id` picks an older one). Bronze holds a pointer to the snapshot used.
- Syncs `item_master` and is the preferred category source: it overwrites `item_type`. Covers items with a live offer (about 27.8k). Matching rules are in [reference/schema.md](../reference/schema.md#item_master).

### `item_listings`

- `GET /v2/prices/USD.json`, one keyless request.
- Writes `item_day_listing`: `volume` becomes `listings_count` and `price` (a dollar string) becomes `min_price`; zero-volume items are skipped.
- Bronze keeps the whole response at `market_csgo/item_listings/<op_id>.json.gz`; `day`/`snapshot_ts` come from its `time`.

### `test_connection`

Extract-only health check, run manually.

## Not ingested yet

| Suggested feed | Endpoint | Auth | What it would add |
|---|---|---|---|
| none | `/v2/dictionary/names.json` | public | `name_id` to `market_hash_name` dictionary (about 41k names, no category) |
| `item_sales_history` | `/v2/history?item_id=...` (ids from `/v2/full-history/all.json`) | key | per-item sale history; returned empty data in testing |

None of these have a client function yet.
