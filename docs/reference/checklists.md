# Change checklists

Every place to update for common changes, docs included, in the same PR. Paths are relative to `backend/chalicelib/` unless they start with `backend/`, `frontend/` or `docs/`.

## Silver table column (add, rename, drop)

1. The model in `models/silver/<table>.py`, and its docstring if it lists columns.
2. Migration: from `backend/`, `make new-migration`, then `make test-local` (which also rebuilds the schema from every migration). If the model changes again, delete the draft and run it again rather than stacking a second migration. Only the maintainer applies migrations (`make update-dev-database`, `make update-prod-database`).
3. `DATA_COLUMNS` in the shared upsert that writes the table, if the column is compared on upsert:
   - `item_day_listing` and `item_paint_day_listing`: `etl/shared/day_listing.py` (shared `DATA_COLUMNS`)
   - `item_listing_detail`: `etl/shared/listing_detail.py`
4. The dicts built in each feed's `silver_transform` (`etl/<datasource>/item_listings.py` or `item_listing_details.py`).
5. If the API exposes the table: `routes/skin_data.py`, `docs/reference/api.md`, and the frontend that reads it (`frontend/src/inventory/useItemMasterLookup.js` fetches item master rows; `frontend/src/inventory/inventoryModel.js` joins them to the inventory).
6. `docs/reference/schema.md`, and the feed sections in `docs/integrations/<datasource>.md` that mention the column.
7. Tests for each affected feed in `tests/<datasource>/`.

## Run-log table column (`event_`, `manager_`, `job_`, `operation_log_details`)

1. The model in `models/common/`, then the migration (step 2 above).
2. `orchestration/run_logger.py`, where the rows are written.
3. `routes/admin.py` (`get_logs_handler`) if `GET /logs` should return it, and `docs/reference/api.md`.
4. `frontend/src/pipeline/runModel.js` if the health page should show it.
5. `docs/reference/schema.md`, and `docs/flows/pipeline-run.md` if it changes how a run is logged.
6. `tests/test_lifecycle.py` and `tests/test_admin_routes.py`.

## New job or data source

Follow [development.md](../development.md#adding-a-data-source-or-feed). It covers the registry, connector, ETL, `orchestration/definitions.py`, Control Center button, tests and docs.

## New API route

1. The handler in `routes/` and its registration in `routes/route_registry.py`.
2. An access level in `ROUTE_ACCESS` (`routes/access.py`). Import fails without one.
3. `docs/reference/api.md`, and `tests/test_route_access.py`.

## New AWS resource or permission

1. Both stage policies (`backend/.chalice/dev-policy.json`, `backend/.chalice/policy-prod.json`), with a check in `tests/test_chalice_config.py`.
2. `docs/integrations/aws.md`.

## New environment variable

1. A getter in `utils/config.py`. Secrets fall back to Secrets Manager; non-secret per-stage values (like `S3_BRONZE_BUCKET`) should raise when empty.
2. Both stages in `backend/.chalice/config.json`.
3. The table in `docs/reference/configuration.md`.
4. A secret: also both stage secrets, and `backend/.env.example`.
5. A new AWS permission: see above.
