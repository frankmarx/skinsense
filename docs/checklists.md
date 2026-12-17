# Change checklists

Every place to update for common changes. Paths are relative to `backend/chalicelib/` unless they start with `backend/`, `frontend/` or `docs/`.

## Silver table column (add, rename, drop)

1. The model in `models/silver/<table>.py`, and its docstring if it lists columns.
2. Migration: from `backend/`, `make update-test-database`, then `make test-local` (which also rebuilds the schema from every migration). If the model changes again, delete the draft and reset the test branch rather than stacking a second migration. Only the maintainer applies migrations to production.
3. `DATA_COLUMNS` in the ETLs that write the table, if the column is compared on upsert:
   - `item_day_listing`: `etl/shared/day_listing.py`
   - `item_listing_detail`: `etl/csfloat/item_listing_details.py` and `etl/market_csgo/item_listing_details.py`
4. The row dicts built in each of those ETLs' `silver_transform`.
5. If the API exposes the table: `routes/skin_data.py`, `docs/api.md`, and the frontend that reads it (`frontend/src/App.jsx` fetches `/skin-data/items`; `frontend/src/inventory/inventoryModel.js` joins it to the inventory).
6. `docs/skinsense_datasources.md` section 4.
7. Tests for each affected feed in `tests/<datasource>/`.

## Run-log table column (`event_`, `manager_`, `job_`, `operation_log_details`)

1. The model in `models/common/`, then the migration (step 2 above).
2. `orchestration/run_logger.py`, where the rows are written.
3. `routes/admin.py` (`get_logs_handler`) if `GET /logs` should return it, and `docs/api.md`.
4. `frontend/src/pipeline/runModel.js` if the health page should show it.
5. `docs/pipeline.md`.
6. `tests/test_lifecycle.py` and `tests/test_admin_routes.py`.

## New job or data source

Follow [adding_datasource.md](adding_datasource.md). It lists the connector, ETL, `orchestration/definitions.py`, admin button, tests and docs.

## New API route

1. The handler in `routes/` and its registration in `routes/route_registry.py`.
2. An access level in `ROUTE_ACCESS` (`routes/access.py`). Import fails without one.
3. `docs/api.md`, and `tests/test_route_access.py`.

## New environment variable

1. A getter in `utils/config.py`. Secrets fall back to Secrets Manager; non-secret per-stage values (like `S3_BRONZE_BUCKET`) should raise when empty.
2. Both stages in `backend/.chalice/config.json`.
3. The table in README "Deployment > 1. Check stage configuration".
4. A secret: also both stage secrets, and `backend/.env.example`.
5. A new AWS permission: both `backend/.chalice/dev-policy.json` and `backend/.chalice/policy-prod.json`, with a check in `tests/test_chalice_config.py`.
