# CSFloat

| | |
|---|---|
| `datasource_id` | `1` |
| Slug | `csfloat` |
| Base URL | `https://csfloat.com/api/v1` |
| Auth | API key in a raw `Authorization` header (`CSFLOAT_API_KEY`) |
| Price units | integer cents (divide by 100) |
| Code | `connectors/csfloat/`, `etl/csfloat/` |

Bronze keys are `csfloat/<feed>/<op_id>.json.gz`. Which manager runs each feed is in [reference/jobs.md](../reference/jobs.md).

## Rate limits

Read from the `X-RateLimit-Limit`, `-Remaining` and `-Reset` headers on every response (Reset is unix seconds). CSFloat doesn't publish them; measured 2026-12-20:

| Route | Limit | Window |
|---|---|---|
| `/listings` | 200 requests (one page of 50 is one request) | 1 hour, fixed: opened by the first call, refills at Reset |
| `/listings/price-list` | 50,000, separate from `/listings` | about 4 hours |

To re-measure, run `dev-scripts/probe_csfloat.py` from `backend/` (8 calls over about 50 minutes, writes nothing). It also checks `/listings?def_index=&paint_index=`, which returns every wear, StatTrak and Souvenir listing of one skin or Doppler phase. The default sort isn't by recency; pass `sort_by=most_recent` for newest first.

## Feeds

### `item_listings`

- `GET /listings/price-list`: the whole catalog in one call.
- Writes `item_day_listing`: `min_price` (cents / 100) and `listings_count`.
- The price list has no snapshot time, so `day` and `snapshot_ts` come from the bronze operation's start time (UTC). Re-running silver for the same operation lands on the same day.

### `item_listing_details`

- `GET /listings?market_hash_name=...&limit=50&cursor=...`, paged to the end, per item.
- Optional param `market_hash_names`; without it (as on a schedule) it pulls every item with `item_master.track_listings = true`.
- Writes `item_listing_detail`, keyed by (`datasource_id`, `listing_id`), where `listing_id` is the CSFloat listing `id`. `list_price` = cents / 100.
- Honours `X-RateLimit-Reset` on 429 (up to 5 retries, 60 s each at most). Expensive: keep the tracked list short.

### `test_connection`

Extract-only health check, run manually.

## Not ingested yet

| Suggested feed | Endpoint | Auth | What it would add |
|---|---|---|---|
| `item_sales` | `/history/{market_hash_name}/sales` | public | 40 most recent sales per item, with float/seed and CSFloat's `predicted_price` |
| `item_sales_history` | `/history/{market_hash_name}/graph` | public | daily average sale price and count per item, about 5.5 years deep; a natural fit for `item_day_sale` |
| `item_master` | `/schema` | public | full game catalog (weapons, collections, rarities) |
| none | `/meta/exchange-rates` | public | USD multipliers for other currencies |

None of these have a client function yet.
