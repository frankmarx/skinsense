# Skinport

| | |
|---|---|
| `datasource_id` | `2` |
| Slug | `skinport` |
| Base URL | `https://api.skinport.com/v1` |
| Auth | none (requires `Accept-Encoding: br`) |
| Price units | dollars |
| Code | `connectors/skinport/`, `etl/skinport/` |

Bronze keys are `skinport/<feed>/<op_id>.json.gz`. Which manager runs each feed is in [reference/jobs.md](../reference/jobs.md).

## Feeds

### `item_master`

- `GET /items?app_id=730&currency=USD&tradable=false`.
- Syncs `item_master`. Sets `item_type` only on rows it inserts, mapping its `market_page` URL onto market.csgo.com's types (`etl/shared/item_type.py`). Skinport's catalog includes unlisted items (about 37.1k). Matching rules are in [reference/schema.md](../reference/schema.md#item_master).

### `item_listings`

- Same endpoint as `item_master`.
- Writes `item_day_listing`, one row per listed item; `quantity = 0` items are skipped. The only source that fills `max_price`, `mean_price`, `median_price` and `suggested_price`.
- Doppler-style finishes come back once per phase and are combined into one row: counts summed, lowest min, highest max, listing-weighted mean, and `median_price`/`suggested_price` NULL when more than one phase is listed.
- `day` and `snapshot_ts` come from `updated_at`.

### `item_sales_history`

- `GET /sales/history?app_id=730&currency=USD`. Manual only.
- Bronze only: silver raises `NotImplementedError`, so the job ends `Failed`.
- Returns trailing 24h / 7d / 30d / 90d aggregates, not daily rows, so the planned `item_day_sale` transform must derive daily figures (for example day-over-day deltas). Bronze already holds what a backfill needs.

## Not ingested yet

| Endpoint | Auth | What it would add |
|---|---|---|
| `/sales/out-of-stock?app_id=730&currency=USD` | public | items with sales but zero current supply |

No client function yet.
