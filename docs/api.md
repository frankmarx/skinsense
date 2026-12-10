# REST API

Access levels are declared in `ROUTE_ACCESS` (`backend/chalicelib/routes/access.py`). User routes need a signed-in user's Cognito ID token; admin routes also need the `admin` group (see [Login](auth.md)).

- **`GET /skin-data/items`** (user) — returns the current item master list from the database.
- **`POST /events/sync`** (admin) — starts a manual run (returns `202` with the `event_id`). The body names exactly one of a schedule, a manager or a job:
  ```json
  {"schedule": "once_daily"}
  {"manager": "load_skinport"}
  {"job": "csfloat_item_listing_details", "params": {"market_hash_names": ["AWP | Asiimov (Field-Tested)"]}}
  ```
  Only a job takes `params`; it runs inside a one-job manager named `manual_<job>`. Without `market_hash_names`, both listing-details jobs use every item with `item_master.track_listings = true` (for market.csgo.com the names narrow the silver load; the full export always lands in bronze, JSON + Parquet).
- **`GET /logs`** (admin) — returns the 50 most recent events, each with its managers, their jobs and the jobs' operations nested (`{"events": [...]}`). Each event's `status` is derived from its managers.
- **`GET /config`** (public, the only public route) — returns frontend auth configuration (Cognito user pool and app client IDs — public identifiers).
