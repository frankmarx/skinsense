# Data sources

What we pull from each marketplace, where the raw copy lands in S3, and which silver table it feeds. For how runs work, see [pipeline.md](pipeline.md). To add a feed, see [adding_datasource.md](adding_datasource.md). If this file and the code disagree, the code wins (`backend/chalicelib/orchestration/definitions.py`, `etl/`, `connectors/`, `models/silver/`); please fix this file.

## 1. Terms

| Term | Meaning |
|---|---|
| **Feed** | One kind of data from a datasource, e.g. `item_listings`. The name is the ETL's file name, the S3 folder and the job name's suffix (job = `<datasource>_<feed>`). |
| **Bronze** | The API response stored verbatim as gzipped JSON in S3, one object (or prefix) per `bronze_load` operation, keyed by its `op_id`. Native price units. |
| **Silver** | Validated, deduplicated Postgres tables in the `skinsense` schema. Prices always in USD dollars. Rows carry `ins_op_id`/`upd_op_id` lineage. |
| **`market_hash_name`** | Steam's item name (e.g. `AK-47 \| Redline (Field-Tested)`), the cross-source join key. Resolved to `item_master.item_id` in silver. |
| **Price units** | CSFloat: integer cents (/100). market.csgo.com: integer mills (/1000), except `/v2/prices` which is a dollar string. Skinport: dollars. |
| **Bronze bucket** | `S3_BRONZE_BUCKET`: `skinsense-raw-data-dev` (dev), `skinsense-raw-data` (prod). Paths below are relative to it. |

## 2. Datasources

| `datasource_id` | Slug | Name | Base URL | Auth |
|---|---|---|---|---|
| `1` | `csfloat` | CSFloat | `https://csfloat.com/api/v1` | API key in a raw `Authorization` header (`CSFLOAT_API_KEY`) |
| `2` | `skinport` | Skinport | `https://api.skinport.com/v1` | none (requires `Accept-Encoding: br`) |
| `3` | `market_csgo` | market.csgo.com | `https://market.csgo.com/api` | none for our feeds (`MARKET_CSGO_API_KEY` exists for keyed routes) |

ETLs insert their `datasource` row on first silver write (`ensure_datasource_row`).

## 3. Feeds we ingest

| Job | Manager | Silver table | Status |
|---|---|---|---|
| `csfloat_item_listings` | `load_csfloat` | `item_day_listing` | Full pipeline |
| `csfloat_item_listing_details` | `load_csfloat` | `item_listing_detail` | Full pipeline |
| `skinport_item_master` | `load_skinport` | `item_master` | Full pipeline |
| `skinport_item_listings` | `load_skinport` | `item_day_listing` | Full pipeline |
| `skinport_item_sales_history` | manual only | planned: `item_day_sale` | Bronze only; silver raises `NotImplementedError`, so the job ends `Failed` |
| `market_csgo_item_listing_details` | `load_market_csgo` | `item_listing_detail` | Full pipeline |
| `market_csgo_item_master` | `load_market_csgo` | `item_master` | Full pipeline |
| `market_csgo_item_listings` | `load_market_csgo` | `item_day_listing` | Full pipeline |
| `csfloat_test_connection`, `market_csgo_test_connection` | manual only | none | Extract-only health check |

Bronze for every feed is `<datasource>/<feed>/<op_id>.json.gz` unless noted.

### CSFloat

- **`item_listings`**: `GET /listings/price-list`, the whole catalog. `min_price` = cents / 100, plus `listings_count`. The price list has no snapshot time, so `day` and `snapshot_ts` come from the bronze operation's start time (UTC); re-running silver for the same operation lands on the same day.
- **`item_listing_details`**: `GET /listings?market_hash_name=...&limit=50&cursor=...`, paged to the end, per item. Optional param `market_hash_names`; without it (as on a schedule) it pulls every item with `item_master.track_listings = true`. Key: (`datasource_id`, `listing_id`), `listing_id` = CSFloat listing `id`. `list_price` = cents / 100. Honours `X-RateLimit-Reset` on 429 (up to 5 retries, 60 s each at most). Expensive: keep the tracked list short.

### Skinport

- **`item_master`** and **`item_listings`**: both call `GET /items?app_id=730&currency=USD&tradable=false`. Prices are already dollars.
- `item_listings` writes one row per listed item; `quantity = 0` items are skipped. Doppler-style finishes come back once per phase and are combined into one row: counts summed, lowest min, highest max, listing-weighted mean, and `median_price`/`suggested_price` NULL when more than one phase is listed. `day`/`snapshot_ts` come from `updated_at`.
- **`item_sales_history`**: `GET /sales/history?app_id=730&currency=USD`. Returns trailing 24h / 7d / 30d / 90d aggregates, not daily rows, so the future `item_day_sale` transform must derive daily figures (e.g. day-over-day deltas). Bronze already holds what a backfill needs.

### market.csgo.com

- **`item_listing_details`**: `GET /full-export/USD.json` (index), then every chunk `GET /full-export/<chunk>.json` (~1.1 to 1.4M listings). Chunks are downloaded in `bronze_load`, throttled to at most 4 requests/s because more than 5/s gets the key deleted.
  - Bronze: `<op_id>/index.json.gz` plus one `<op_id>/<chunk>.json.gz` per chunk, and the whole snapshot as one Parquet file sorted by `market_hash_name` at `market_csgo/item_listing_details_parquet/snapshot_date=<YYYY-MM-DD>/<op_id>.parquet`. The JSON is the source of truth; Parquet can be rebuilt from it and is queryable directly (DuckDB: `read_parquet('s3://<bucket>/market_csgo/item_listing_details_parquet/*/*.parquet', hive_partitioning = true, union_by_name = true)`).
  - Silver reads only the Parquet file, and only rows for tracked items (`track_listings = true`), narrowed further by an optional `market_hash_names`. Bronze always gets the whole export, so newly tracked items can be backfilled.
  - Key: (`datasource_id`, `listing_id`), `listing_id` = the offer `id` (not `<classid>_<instanceid>`, which many listings share). `list_price` = mills / 1000; `stamp` is UTC+3 and converted to UTC. `def_index` and `listing_type` are always NULL; `is_stattrak`/`is_souvenir` come from the name prefix.
- **`item_master`**: downloads nothing. Reads `market_hash_name` and `type` from the newest `item_listing_details` Parquet snapshot (optional `source_op_id` picks an older one), so it runs after that job in `load_market_csgo`. Bronze holds a pointer to the snapshot used.
- **`item_listings`**: `GET /v2/prices/USD.json`, one keyless request. `volume` becomes `listings_count` and `price` (a dollar string) becomes `min_price`; zero-volume items are skipped. Bronze keeps the whole response; `day`/`snapshot_ts` come from its `time`.

### Shared behaviour

- **Daily listing summaries** (`item_day_listing`, all three datasources, `etl/shared/day_listing.py`): one row per listed item, per datasource, per UTC day of the source snapshot. A later snapshot the same day overwrites that day's values. `snapshot_ts` is the snapshot that last changed the row. Items with no listings get no row. Only Skinport fills `max_price`, `mean_price`, `median_price` and `suggested_price`.
- **Item master** (Skinport and market.csgo.com `item_master`, `sync_item_master`): each name is matched to `full_name` exactly (no case folding: Steam has distinct names like `Sticker | NiKo | Paris 2023` and `Sticker | niko  | Paris 2023`). Changed rows are updated and new names inserted. `item_type` uses market.csgo.com's vocabulary (`Rifle`, `Knife`, `Sticker`, `Charm`, ...). market.csgo.com is the preferred category source and overwrites it; Skinport only sets it on rows it inserts, mapping its `market_page` URL onto market.csgo.com's types (`etl/shared/item_type.py`). market.csgo.com covers items with a live offer (~27.8k); Skinport's catalog includes unlisted items (~37.1k).
- **Listing churn**: `item_listing_detail` is upsert-only. Sold or delisted listings are never removed or flagged, so a row means "seen at least once". Use `upd_op_id` and that operation's time to judge freshness.

## 4. Silver tables

All in the `skinsense` schema. Every table has NOT NULL `ins_op_id` (first inserting operation, never changed) and `upd_op_id` (last operation that actually changed a data column).

| Table | Grain | Primary key | Data columns | Written by | Exposed via API |
|---|---|---|---|---|---|
| `datasource` | one marketplace | `datasource_id` | `name`, `url` | every ETL (`ensure_datasource_row`) | — |
| `item_master` | one item, looked up by `market_hash_name` (shared across datasources; a renamed item gets a new row) | `item_id` (UUID) | `full_name`, `item_type` (category), `base_item` (`AK-47`, `Karambit`, …), `finish` (`Redline`), `wear`, `stat_track`, `souvenir`, `track_listings` | Skinport and market.csgo.com `item_master` (`sync_item_master`); every other silver transform inserts missing names (`bulk_get_or_create_items`, no category) | `GET /skin-data/items` (`limit`/`offset` paging) |
| `item_day_listing` | item × datasource × day (UTC date of the source snapshot) | (`item_id`, `datasource_id`, `day`) | `listings_count`, `min_price`, `max_price`, `mean_price`, `median_price`, `suggested_price` (dollars; NULL where the source lacks them), `snapshot_ts` | CSFloat, Skinport and market.csgo.com `item_listings` | — |
| `item_listing_detail` | one listing per datasource | (`datasource_id`, `listing_id`) | `item_id`, `listing_created_ts` (UTC), `listing_type`, `list_price`, `def_index`, `paint_index`, `paint_seed`, `float_value`, `is_stattrak`, `is_souvenir` (`day` is deprecated, never written) | CSFloat `item_listing_details`, market.csgo.com `item_listing_details` | — |
| `item_day_sale` | item × datasource × day | (`item_id`, `datasource_id`, `day`) | `sell_count`, `min_price` | **nothing yet** (planned: Skinport `item_sales_history`) | — |

### Which datasource populates what

| Data | CSFloat | Skinport | market.csgo.com |
|---|---|---|---|
| Item catalog (`item_master`) | Names only (via any transform) | `item_master` (category on insert only) | `item_master` (preferred category) |
| Daily min price + supply (`item_day_listing`) | Yes | Yes, plus max/mean/median/suggested | Yes |
| Per-listing float/seed/price (`item_listing_detail`) | Tracked or requested items | — | Tracked or requested items (whole export in bronze) |
| Sales (`item_day_sale`) | — | Bronze only | — |

## 5. Available but not ingested

API endpoints we do not pull yet — candidates for new feeds. Suggested feed names follow the naming convention in [`adding_datasource.md`](adding_datasource.md).

| Datasource | Suggested feed | API URL suffix | Auth | What it would add | Client function exists? |
|---|---|---|---|---|---|
| CSFloat | `item_sales` | `/history/{market_hash_name}/sales` | public | 40 most recent sales per item, with float/seed and CSFloat's `predicted_price` | no |
| CSFloat | `item_sales_history` | `/history/{market_hash_name}/graph` | public | daily avg sale price + count per item, ~5.5 years deep → natural fit for `item_day_sale` | no |
| CSFloat | `item_master` | `/schema` | public | full game catalog (weapons, collections, rarities) | no |
| CSFloat | — | `/meta/exchange-rates` | public | USD multipliers for other currencies | no |
| Skinport | — | `/sales/out-of-stock?app_id=730&currency=USD` | public | items with sales but zero current supply | no |
| market.csgo.com | — | `/v2/dictionary/names.json` | public | `name_id ↔ market_hash_name` dictionary (~41k names, no category) | no |
| market.csgo.com | `item_sales_history` | `/v2/history?item_id=…` (ids from `/v2/full-history/all.json`) | key | per-item sale history — returned empty data in testing | no |

## 6. Quick lookups

Find the bronze object behind a silver row:

```sql
SELECT d.listing_id, o.op_id, j.job_name, j.datasource_id, o.record_count, o.end_time
FROM skinsense.item_listing_detail d
JOIN skinsense.operation_log_details o ON o.op_id = d.ins_op_id
JOIN skinsense.job_log_details j ON j.job_id = o.job_id
WHERE d.listing_id = '<listing_id>';
-- bronze object: s3://<bucket>/<datasource slug>/<feed>/<op_id>.json.gz (or …/<op_id>/ for market.csgo.com)
```

List bronze objects for a feed:

```bash
aws s3 ls s3://skinsense-raw-data-dev/csfloat/item_listings/
```

Read one bronze object:

```python
from chalicelib.storage.bronze_s3 import bronze_key, get_bronze

records = get_bronze(bronze_key('csfloat', 'item_listings', '<op_id>'))
```
