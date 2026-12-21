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
- Doppler-style finishes come back once per phase, the phase name in `version` (`Phase 1` to `Phase 4`, `Ruby`, `Sapphire`, `Black Pearl`, `Emerald`; `null` for every other item). They are combined into one `item_day_listing` row: counts summed, lowest min, highest max, listing-weighted mean, and `median_price`/`suggested_price` NULL when more than one phase is listed.
- Each phase record is also written as it is to `item_paint_day_listing`, phases with no listings included (`suggested_price` is still set). The phase name is matched exactly to `parent_item_paint.phase` of the item's parent; a phase with no paint row is skipped and counted as `unresolved_paint` in `bad_rows`.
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
