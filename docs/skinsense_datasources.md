# Skinsense Datasources: What We Ingest and Where It Lands

A developer reference for **what we do with marketplace data**: which feeds we pull, which API endpoint each one calls, where the raw copy lands in S3, which silver table it feeds, and how it is keyed and converted. For how events and jobs run and are logged, see [`pipeline.md`](pipeline.md). For adding a new feed, see [`adding_datasource.md`](adding_datasource.md).

Source of truth for this document: `backend/chalicelib/orchestration/definitions.py` (`JOB_DEFINITIONS`, `MANAGERS`, `SCHEDULES`), the ETLs in `backend/chalicelib/etl/`, the connectors in `backend/chalicelib/connectors/`, and the silver models in `backend/chalicelib/models/silver/`. If this file and the code disagree, the code wins — please update this file.

---

## 1. Terms

| Term | Meaning |
|---|---|
| **Datasource** | A marketplace we pull from. Each has a numeric `datasource_id` (stored as a string in the DB) and a slug used in S3 keys and job names. See §2. |
| **Feed** | One kind of data pulled from a datasource (e.g. `item_listings`). The feed name is the ETL's file name, the S3 bronze folder, and the suffix of the job name. Feed names describe the data: `item_master`, `item_listings`, `item_listing_details`, `item_sales`, `item_sales_history`. |
| **Job** | `{datasource}_{feed}` — one ETL run: the key in `JOB_DEFINITIONS` and the `job_log_details.job_name` value. Connection tests use `{datasource}_test_connection`. Jobs run inside a **manager** (an ordered list of jobs, e.g. `load_csfloat`) dispatched by an **event** (a schedule trigger or manual run); see `docs/pipeline.md`. |
| **Bronze** | Verbatim, gzipped JSON copies of API responses in S3, one object (or one prefix) per `bronze_load` operation. Native price units, no parsing. |
| **Silver** | Validated, typed, deduplicated Postgres tables in the `skinsense` schema. Prices always in **USD dollars**. Every row carries `ins_op_id` / `upd_op_id` lineage back to the bronze operation. |
| **Operation ID** | `operation_log_details.op_id` of a job's `bronze_load` stage. Names the bronze object and is stamped into silver lineage columns. |
| **`market_hash_name`** | Steam's canonical item name (e.g. `AK-47 \| Redline (Field-Tested)`). The cross-source join key; resolved to `item_master.item_id` during silver transform. |
| **Grain** | What one silver row represents (e.g. one item per datasource per day). |
| **Price units** | CSFloat = integer USD **cents** (÷100). market.csgo.com = integer USD **mills** (÷1000). Skinport = decimal USD (as-is). Silver is always dollars. |
| **Bronze bucket** | `S3_BRONZE_BUCKET`: `skinsense-raw-data-dev` (dev stage), `skinsense-raw-data` (prod stage). Set in `backend/.chalice/config.json`. |

---

## 2. Datasources

| `datasource_id` | Slug | Name | Base URL | Auth |
|---|---|---|---|---|
| `1` | `csfloat` | CSFloat | `https://csfloat.com/api/v1` | API key, raw `Authorization` header (`CSFLOAT_API_KEY`) |
| `2` | `skinport` | Skinport | `https://api.skinport.com/v1` | none (requires `Accept-Encoding: br`) |
| `3` | `market_csgo` | market.csgo.com | `https://market.csgo.com/api` | none for the feeds we use (key exists for keyed routes: `MARKET_CSGO_API_KEY`) |

ETLs insert their `datasource` row on first silver write (`ensure_datasource_row`), so silver foreign keys are satisfied on a fresh database.

---

## 3. Feeds we ingest

Bronze paths are relative to the bronze bucket: `s3://<S3_BRONZE_BUCKET>/<path>`.

| Datasource | Feed | Job | Manager | API URL suffix | Required params | Bronze S3 location | Bronze `record_count` | Silver table | Silver grain / conflict key | Unit conversion | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|
| CSFloat | `item_listings` | `csfloat_item_listings` | `load_csfloat` | `/listings/price-list` | — | `csfloat/item_listings/<op_id>.json.gz` | price-list entries (whole catalog) | `item_day_listing` | one item × datasource × day — (`item_id`, `datasource_id`, `day`) | `min_price` cents ÷ 100; `day`/`snapshot_ts` from the bronze job's start (UTC) | Full pipeline |
| CSFloat | `item_listing_details` | `csfloat_item_listing_details` | `load_csfloat` | `/listings?market_hash_name=…&limit=50&cursor=…` (paged to exhaustion, per item) | optional `market_hash_names` (list); default: every item with `item_master.track_listings = true` | `csfloat/item_listing_details/<op_id>.json.gz` | listings across all requested items | `item_listing_detail` | one listing — (`datasource_id`, `listing_id`); `listing_id` = CSFloat listing `id` | `list_price` cents ÷ 100 | Full pipeline |
| CSFloat | `test_connection` | `csfloat_test_connection` | manual only | `/listings/price-list` | — | — (extract only) | — | — | — | — | Extract-only health check |
| Skinport | `item_listings` | `skinport_item_listings` | `load_skinport` | `/items?app_id=730&currency=USD&tradable=false` | — | `skinport/item_listings/<op_id>.json.gz` | one record per item (Doppler-style finishes once per phase) | `item_day_listing` | one item × datasource × day; phases combined into one row; unlisted items skipped | none (already USD); `day`/`snapshot_ts` from `updated_at` | Full pipeline |
| Skinport | `item_master` | `skinport_item_master` | `load_skinport` | `/items?app_id=730&currency=USD&tradable=false` | — | `skinport/item_master/<op_id>.json.gz` | one record per item (Doppler-style finishes once per phase) | `item_master` | one item — looked up by `full_name`; `item_id` is the key | none | Full pipeline |
| Skinport | `item_sales_history` | `skinport_item_sales_history` | manual only | `/sales/history?app_id=730&currency=USD` | — | `skinport/item_sales_history/<op_id>.json.gz` | one entry per item | *(planned: `item_day_sale`)* | — | none needed (already USD) | **Bronze only** — `silver_transform` raises `NotImplementedError`, so the job ends `Failed` at the silver stage (not in any manager) |
| market.csgo.com | `item_listing_details` | `market_csgo_item_listing_details` | `load_market_csgo` | `/full-export/USD.json` (index) then `/full-export/<chunk>.json` (every chunk) | optional `market_hash_names` (narrows silver further). **Silver loads only items with `item_master.track_listings = true`**; bronze always gets the whole export | multi-object: `market_csgo/item_listing_details/<op_id>/index.json.gz` + `market_csgo/item_listing_details/<op_id>/<chunk>.json.gz` per chunk | chunk rows (~1.1–1.4M listings; index not counted) | `item_listing_detail` | one listing — (`datasource_id`, `listing_id`); `listing_id` = market.csgo.com offer `id` (not `<classid>_<instanceid>`, which describes an item's appearance and is shared by many listings) | `list_price` mills ÷ 1000; `stamp` UTC+3 → UTC | Full pipeline |
| market.csgo.com | `item_listings` | `market_csgo_item_listings` | `load_market_csgo` | `/v2/prices/USD.json` | — | `market_csgo/item_listings/<op_id>.json.gz` (whole response, envelope included) | items in the response | `item_day_listing` | one item × datasource × day; zero-volume items skipped | `price` is a dollar string (not mills); `day`/`snapshot_ts` from the response `time` | Full pipeline |
| market.csgo.com | `item_master` | `market_csgo_item_master` | `load_market_csgo` | none — reads the latest `item_listing_details` Parquet snapshot (the `load_market_csgo` manager runs `market_csgo_item_listing_details` first) | optional `source_op_id` (a listing-detail `bronze_load` operation, to load an older export) | `market_csgo/item_master/<op_id>.json.gz` (pointer to the source snapshot) | 1 (the pointer) | `item_master` | one item — looked up by `full_name`; `item_id` is the key | none | Full pipeline |
| market.csgo.com | `test_connection` | `market_csgo_test_connection` | manual only | `/full-export/USD.json` | — | — (extract only) | — | — | — | — | Extract-only health check |

### Per-feed notes

- **Listing summaries (`item_listings`, all three datasources)** — one `item_day_listing` row per listed item, per datasource, per UTC day of the source snapshot (shared load: `chalicelib/etl/shared/day_listing.py`). A later snapshot on the same day overwrites that day's values; `snapshot_ts` is the time of the snapshot that last changed the row (not compared, so identical values leave the row unchanged). Items with no listings get no row on any datasource. Columns a source lacks stay NULL: only Skinport fills `max_price`, `mean_price`, `median_price` and `suggested_price`. Skinport reports Doppler-style finishes once per phase; they are combined into one row: counts summed, lowest min, highest max, listing-weighted mean, and `median_price`/`suggested_price` NULL when more than one phase is listed (77 items on 2026-12-08).
- **CSFloat `item_listings`** — the price list has no snapshot time, so `day` and `snapshot_ts` come from the bronze job's start time (UTC); re-running silver for the same job lands on the same day.
- **CSFloat `item_listing_details`** — paginates `/listings` 50 at a time per item and honours `X-RateLimit-Reset` on 429 (up to 5 retries, ≤60 s each). Expensive: keep the tracked list short. Without `market_hash_names` (as in the `load_csfloat` manager) it pulls every item with `item_master.track_listings = true` (`get_tracked_market_hash_names()`); a manual run can pass its own list. (market.csgo.com's silver load does use it: only tracked items are loaded.)
- **market.csgo.com `item_listing_details`** — chunks are downloaded during `bronze_load` (not `extract`), throttled to ≤4 req/s because >5 req/s gets the key deleted. `def_index` and `listing_type` are always NULL (not in the export); `is_stattrak`/`is_souvenir` are derived from the name prefix.
- **Item master feeds (Skinport and market.csgo.com `item_master`)** — load every item a source lists into `item_master` via `sync_item_master`: each `market_hash_name` is looked up in `full_name` (exact match, no case normalization: Steam has distinct items such as `Sticker | NiKo | Paris 2023` and `Sticker | niko  | Paris 2023`), matched rows are updated when values changed, and new names are inserted. The silver_transform operation logs `found x matched items in item_master; updated y of the matched items; inserted z new items`. `item_type` is the category in market.csgo.com's vocabulary (`Rifle`, `Sniper Rifle`, `Knife`, `Gloves`, `Sticker`, `Container`, `Charm`, …; Sticker Slabs are always `Charm`). **market.csgo.com is the preferred category source** and overwrites `item_type`; **Skinport never updates `item_type`**: it sets it only on rows it inserts, even if a matched row's `item_type` is NULL. Skinport's category comes from its `market_page` URL (e.g. `/market/rifle/awp`) and is mapped onto market.csgo.com's types (`chalicelib/etl/shared/item_type.py`). market.csgo.com's item master downloads nothing: it reads `market_hash_name` and `type` from the newest `item_listing_details` Parquet snapshot (only the full export carries `type`), so it must run after that job (the `load_market_csgo` manager orders it so), and covers only items with a live offer (~27.8k); Skinport's catalog includes unlisted items (~37.1k names).
- **Skinport `item_sales_history`** — the API returns trailing 24h / 7d / 30d / 90d aggregates, not per-day rows. The future `item_day_sale` transform must derive daily figures (e.g. from day-over-day deltas of the trailing volumes). All the raw data needed for a backfill is already in bronze.
- **Listing churn** — `item_listing_detail` is upsert-only. Listings that sold or were delisted are never removed or flagged; a row's presence means "seen at least once", not "currently listed". Use `upd_op_id` / that operation's time to judge freshness.

---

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
| Item catalog (`item_master`) | ✅ names only (via any transform) | ✅ `item_master` (category on insert only) | ✅ `item_master` (preferred category) |
| Daily min price + supply (`item_day_listing`) | ✅ | ✅ (+ max/mean/median/suggested) | ✅ |
| Per-listing float/seed/price (`item_listing_detail`) | ✅ requested items only | — | ✅ entire market |
| Sales (`item_day_sale`) | — | 🟡 bronze only | — |

---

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

---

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

## 7. Listing-level data (S3 bronze + Neon silver)

Listing details (per-listing price, float, paint seed/index, StatTrak™/Souvenir flags) are pulled per item for both **CSFloat** (`csfloat_item_listing_details`) and **market.csgo.com** (`market_csgo_item_listing_details`). CSFloat paginates its `/listings` endpoint per item; market.csgo.com's by-item search endpoint carries no float data, so its job downloads the full export (all chunks) to S3 bronze — one gzipped JSON object per API file under `market_csgo/item_listing_details/<op_id>/` — and the silver transform reads back only the tracked (or requested) items. The same bronze load also writes the whole snapshot as **one Parquet file** sorted by `market_hash_name` under `market_csgo/item_listing_details_parquet/snapshot_date=<YYYY-MM-DD>/<op_id>.parquet`, so history across snapshots can be queried directly (e.g. DuckDB `read_parquet('s3://<bucket>/market_csgo/item_listing_details_parquet/*/*.parquet', hive_partitioning = true, union_by_name = true)`). The silver transform reads only this Parquet file, decoding just the row groups that hold tracked names; an operation with no Parquet file fails its silver stage. The JSON stays the source of truth; the Parquet copy can be rebuilt from it. Both sources upsert into the shared `skinsense.item_listing_detail` table (keyed on `datasource_id` + listing identity). **Silver prices are stored in dollars** for every datasource (CSFloat cents and market.csgo.com mills are converted on load; bronze keeps the raw native units).
