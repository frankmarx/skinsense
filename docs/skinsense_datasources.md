# Skinsense Datasources: What We Ingest and Where It Lands

A developer reference for **what we do with marketplace data**: which feeds we pull, which API endpoint each one calls, where the raw copy lands in S3, which silver table it feeds, and how it is keyed and converted. For how events and jobs run and are logged, see [`pipeline.md`](pipeline.md). For adding a new feed, see [`adding_datasource.md`](adding_datasource.md).

Source of truth for this document: `backend/chalicelib/orchestration/event_definitions.py` (`EVENT_DEFINITIONS`, `SCHEDULE_GROUPS`), the ETLs in `backend/chalicelib/etl/`, the connectors in `backend/chalicelib/connectors/`, and the silver models in `backend/chalicelib/models/silver/`. If this file and the code disagree, the code wins — please update this file.

---

## 1. Terms

| Term | Meaning |
|---|---|
| **Datasource** | A marketplace we pull from. Each has a numeric `datasource_id` (stored as a string in the DB) and a slug used in S3 keys and event types. See §2. |
| **Feed** | One kind of data pulled from a datasource (e.g. `item_listings`). The feed name is the ETL's file name, the S3 bronze folder, and the suffix of the event type. Feed names describe the data: `item_master`, `item_listings`, `item_listing_details`, `item_sales`, `item_sales_history`. |
| **Event type** | `etl_{datasource}_{feed}` — the key in `EVENT_DEFINITIONS`, the SQS message type, and the `event_log_details.event_type` value. Connection tests use `etl_{datasource}_test_connection`. |
| **Bronze** | Verbatim, gzipped JSON copies of API responses in S3, one object (or one prefix) per `bronze_load` job. Native price units, no parsing. |
| **Silver** | Validated, typed, deduplicated Postgres tables in the `skinsense` schema. Prices always in **USD dollars**. Every row carries `ins_job_id` / `upd_job_id` lineage back to the bronze job. |
| **Job ID** | `job_log_details.job_id` of the `bronze_load` job. Names the bronze object and is stamped into silver lineage columns. |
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

| Datasource | Feed | Event type | Schedule group | API URL suffix | Required params | Bronze S3 location | Bronze `record_count` | Silver table | Silver grain / conflict key | Unit conversion | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|
| CSFloat | `item_listings` | `etl_csfloat_item_listings` | | `/listings/price-list` | — | `csfloat/item_listings/<job_id>.json.gz` | price-list entries (whole catalog) | `item_day_listing` | one item × datasource × day — (`item_id`, `datasource_id`, `day`) | `min_price` cents ÷ 100 | Full pipeline |
| CSFloat | `item_listing_details` | `etl_csfloat_item_listing_details` | | `/listings?market_hash_name=…&limit=50&cursor=…` (paged to exhaustion, per item) | `market_hash_names` (list) | `csfloat/item_listing_details/<job_id>.json.gz` | listings across all requested items | `item_listing_detail` | one listing — (`datasource_id`, `listing_id`); `listing_id` = CSFloat listing `id` | `list_price` cents ÷ 100 | Full pipeline, on demand only |
| CSFloat | `test_connection` | `etl_csfloat_test_connection` | | `/listings/price-list` | — | — (extract only) | — | — | — | — | Extract-only health check |
| Skinport | `item_sales_history` | `etl_skinport_item_sales_history` | | `/sales/history?app_id=730&currency=USD` | — | `skinport/item_sales_history/<job_id>.json.gz` | one entry per item | *(planned: `item_day_sale`)* | — | none needed (already USD) | **Bronze only** — `silver_transform` raises `NotImplementedError`, so the event ends `Failed` at the silver stage |
| market.csgo.com | `item_listing_details` | `etl_market_csgo_item_listing_details` | | `/full-export/USD.json` (index) then `/full-export/<chunk>.json` (every chunk) | optional `market_hash_names` (narrows silver further). **Silver loads only items with `item_master.track_listings = true`**; bronze always gets the whole export | multi-object: `market_csgo/item_listing_details/<job_id>/index.json.gz` + `market_csgo/item_listing_details/<job_id>/<chunk>.json.gz` per chunk | chunk rows (~1.1–1.4M listings; index not counted) | `item_listing_detail` | one listing — (`datasource_id`, `listing_id`); `listing_id` = market.csgo.com offer `id` (not `<classid>_<instanceid>`, which describes an item's appearance and is shared by many listings) | `list_price` mills ÷ 1000; `stamp` UTC+3 → UTC | Full pipeline |
| market.csgo.com | `test_connection` | `etl_market_csgo_test_connection` | | `/full-export/USD.json` | — | — (extract only) | — | — | — | — | Extract-only health check |

### Per-feed notes

- **CSFloat `item_listings`** — `day` is the date the silver transform ran (`date.today()` on the Lambda, i.e. UTC), not a value from the API. Re-running on the same day updates that day's row; history accrues one row per item per day only as often as the event runs.
- **CSFloat `item_listing_details`** — paginates `/listings` 50 at a time per item and honours `X-RateLimit-Reset` on 429 (up to 5 retries, ≤60 s each). Expensive: run it for a short list of items. `item_master.track_listings = true` marks the items intended for this pull (`get_tracked_market_hash_names()`), but nothing wires that list into the CSFloat event yet. (market.csgo.com's silver load does use it: only tracked items are loaded.)
- **market.csgo.com `item_listing_details`** — chunks are downloaded during `bronze_load` (not `extract`), throttled to ≤4 req/s because >5 req/s gets the key deleted. `def_index` and `listing_type` are always NULL (not in the export); `is_stattrak`/`is_souvenir` are derived from the name prefix.
- **Skinport `item_sales_history`** — the API returns trailing 24h / 7d / 30d / 90d aggregates, not per-day rows. The future `item_day_sale` transform must derive daily figures (e.g. from day-over-day deltas of the trailing volumes). All the raw data needed for a backfill is already in bronze.
- **Listing churn** — `item_listing_detail` is upsert-only. Listings that sold or were delisted are never removed or flagged; a row's presence means "seen at least once", not "currently listed". Use `upd_job_id` / the job's time to judge freshness.

---

## 4. Silver tables

All in the `skinsense` schema. Every table has NOT NULL `ins_job_id` (first inserting job, never changed) and `upd_job_id` (last job that actually changed a data column).

| Table | Grain | Primary key | Data columns | Written by | Exposed via API |
|---|---|---|---|---|---|
| `datasource` | one marketplace | `datasource_id` | `name`, `url` | every ETL (`ensure_datasource_row`) | — |
| `item_master` | one distinct `market_hash_name` (shared across datasources) | `item_id` (UUID) | `full_name`, `item_type`, `wear`, `stat_track`, `souvenir`, `track_listings` | every silver transform (`bulk_get_or_create_items`), parsed from `market_hash_name` | `GET /skin-data/items` (`limit`/`offset` paging) |
| `item_day_listing` | item × datasource × day | (`item_id`, `datasource_id`, `day`) | `listings_count`, `min_price` | CSFloat `item_listings` | — |
| `item_listing_detail` | one listing per datasource | (`datasource_id`, `listing_id`) | `item_id`, `listing_created_ts` (UTC), `listing_type`, `list_price`, `def_index`, `paint_index`, `paint_seed`, `float_value`, `is_stattrak`, `is_souvenir` (`day` is deprecated, never written) | CSFloat `item_listing_details`, market.csgo.com `item_listing_details` | — |
| `item_day_sale` | item × datasource × day | (`item_id`, `datasource_id`, `day`) | `sell_count`, `min_price` | **nothing yet** (planned: Skinport `item_sales_history`) | — |

### Which datasource populates what

| Data | CSFloat | Skinport | market.csgo.com |
|---|---|---|---|
| Item catalog (`item_master`) | ✅ (via any transform) | — | ✅ (via transform) |
| Daily min price + supply (`item_day_listing`) | ✅ | — | — |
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
| Skinport | `item_listings` | `/items?app_id=730&currency=USD&tradable=true` | public | per-item min/max/mean/median, quantity, `suggested_price` → fits `item_day_listing` | **yes** (`get_items`) |
| Skinport | — | `/sales/out-of-stock?app_id=730&currency=USD` | public | items with sales but zero current supply | no |
| market.csgo.com | `item_listings` | `/v2/prices/USD.json` | public | min listing price + live offer count per item → fits `item_day_listing` | no |
| market.csgo.com | `item_master` | `/v2/dictionary/names.json` | public | `name_id ↔ market_hash_name` dictionary | no |
| market.csgo.com | `item_sales_history` | `/v2/history?item_id=…` (ids from `/v2/full-history/all.json`) | key | per-item sale history — returned empty data in testing | no |

---

## 6. Quick lookups

Find the bronze object behind a silver row:

```sql
SELECT d.listing_id, j.job_id, j.datasource_id, j.record_count, j.end_time
FROM skinsense.item_listing_detail d
JOIN skinsense.job_log_details j ON j.job_id = d.ins_job_id
WHERE d.listing_id = '<listing_id>';
-- bronze object: s3://<bucket>/<datasource slug>/<feed>/<job_id>.json.gz (or …/<job_id>/ for market.csgo.com)
```

List bronze objects for a feed:

```bash
aws s3 ls s3://skinsense-raw-data-dev/csfloat/item_listings/
```

Read one bronze object:

```python
from chalicelib.storage.bronze_s3 import bronze_key, get_bronze

records = get_bronze(bronze_key('csfloat', 'item_listings', '<job_id>'))
```
