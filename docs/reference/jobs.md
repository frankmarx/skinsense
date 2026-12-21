# Jobs, managers and schedules

Everything that can run, as declared in `backend/chalicelib/orchestration/definitions.py`. If this file and that one disagree, the code wins; fix this file in the same PR. How to add one is in [development.md](../development.md#adding-a-data-source-or-feed).

## Jobs

| Job | Manager | Silver table | Status |
|---|---|---|---|
| `csfloat_item_listings` | `load_csfloat` | `item_day_listing` | Full pipeline |
| `csfloat_item_listing_details` | `load_csfloat` | `item_listing_detail` | Full pipeline |
| `skinport_item_master` | `load_skinport` | `item_master` | Full pipeline |
| `skinport_item_listings` | `load_skinport` | `item_day_listing`, `item_paint_day_listing` | Full pipeline |
| `skinport_item_sales_history` | manual only | planned: `item_day_sale` | Bronze only; the job ends `Failed` |
| `market_csgo_item_listing_details` | `load_market_csgo` | `item_listing_detail` | Full pipeline |
| `market_csgo_item_master` | `load_market_csgo` | `item_master` | Full pipeline |
| `market_csgo_item_listings` | `load_market_csgo` | `item_day_listing` | Full pipeline |
| `csgo_api_parent_item_master` | manual only | `parent_item_master`, `parent_item_paint` | Full pipeline; run after a CS2 update adds skins |
| `csfloat_test_connection`, `market_csgo_test_connection` | manual only | none | Extract-only health check |

Per-feed details (endpoint, keys, units) are in each marketplace's doc: [CSFloat](../integrations/csfloat.md), [Skinport](../integrations/skinport.md), [market.csgo.com](../integrations/market_csgo.md), and the skin catalog [CSGO-API](../integrations/csgo_api.md).

`JobDefinition` fields: `etl_cls` (its `datasource` is the job's), `stages` (a prefix of `extract`, `bronze_load`, `silver_transform`; default all three), `required_params` (a job with any can only run manually) and `description` (shown in the Control Center).

## Managers

Jobs run in this order; the reason is commented next to each list in the code.

| Manager | Jobs, in order | Why the order |
|---|---|---|
| `load_market_csgo` | `item_listing_details`, `item_master`, `item_listings` | `item_master` reads the Parquet snapshot `item_listing_details` writes |
| `load_skinport` | `item_master`, `item_listings` | Skinport sets `item_type` only on rows it inserts, so its item master should insert new names first |
| `load_csfloat` | `item_listings`, `item_listing_details` | none |

A manual job runs in a one-job manager named `manual_<job>`.

## Schedules

| Schedule | Cron (UTC) | Managers | Enabled on |
|---|---|---|---|
| `once_daily` | `cron(0 13 * * ? *)`, 13:00 UTC = 06:00 UTC-7 | `load_market_csgo`, `load_skinport`, `load_csfloat` | dev |

A schedule gets a Lambda and rule only in stages whose `ENABLED_SCHEDULES` lists it; elsewhere it can still be run manually. Prod enables none.
