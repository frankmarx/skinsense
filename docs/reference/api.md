# REST API

Every route, its access level and its request and response shapes. Access levels are declared in `ROUTE_ACCESS` (`backend/chalicelib/routes/access.py`). User routes need a signed-in user's Cognito ID token; admin routes also need the `admin` group ([flows/sign-in.md](../flows/sign-in.md)).

- **`GET /me`** (user) — the signed-in user's account: `{"account_id", "email", "name", "is_admin", "created_at", "settings": {"night_mode"}}`. Creates the `accounts.account` row on the first call and refreshes its email and name from the ID token after that ([flows/accounts.md](../flows/accounts.md)). `400` if the token has no email. Never cached.
- **`PATCH /me/settings`** (user) — saves the signed-in user's settings: body `{"night_mode": true}` or `{"night_mode": false}`, returned as saved. `400` for any other body; `404` if `GET /me` hasn't created the account yet.
- **`GET /skin-data/items`** (user) — returns one page of the item master list (`?limit=` up to 500, default 100; `?offset=`), as `{"items", "total", "limit", "offset"}`. Each item has `item_id`, `full_name`, `item_type`, `base_item`, `finish`, `wear` and `stat_track`.
- **`POST /skin-data/items/lookup`** (user) — returns the item master rows for a list of names, in the same item shape: body `{"names": ["AK-47 | Redline (Field-Tested)", ...]}` (at most 1000 non-empty strings, matched exactly against `full_name`), response `{"items": [...]}`. Names with no row are left out. The inventory page uses it to load only the items in the user's inventory.
- **`POST /events/sync`** (admin) — starts a manual run (returns `202` with the `event_id`). The body names exactly one of a schedule, a manager or a job:
  ```json
  {"schedule": "once_daily"}
  {"manager": "load_skinport"}
  {"job": "csfloat_item_listing_details", "params": {"market_hash_names": ["AWP | Asiimov (Field-Tested)"]}}
  ```
  Only a job takes `params`; it runs inside a one-job manager named `manual_<job>`. Names are listed in [jobs.md](jobs.md). Without `market_hash_names`, both listing-details jobs use every item with `item_master.track_listings = true` (for market.csgo.com the names narrow the silver load; the full export always lands in bronze, JSON + Parquet).
- **`GET /logs`** (admin) — returns the 50 most recent events, each with its managers, their jobs and the jobs' operations nested (`{"events": [...]}`). Each event's `status` is derived from its managers.
- **`GET /logs/managers/{manager_id}`** (admin) — returns one manager's CloudWatch log lines (`{"manager_id", "status", "lines": [{"timestamp", "message"}], "next_token", "cloudwatch_url"}`), read from the consumer Lambda's log stream starting at the manager's start time. Pass `?next_token=` from the previous response to get only newer lines. The pipeline health page polls this every 3 seconds while a manager is Running. Its job and operation views read the same manager's lines and keep only those stamped with their IDs (`[op=...]`, `[job=...]`; see [flows/pipeline-run.md](../flows/pipeline-run.md#text-logs)). A manager not yet picked up by the consumer returns no lines. Needs `logs:GetLogEvents` on the sqs-consumer log group (in both stage policies, [integrations/aws.md](../integrations/aws.md#iam)). It polls rather than streams because CloudWatch Live Tail doesn't work through API Gateway + Lambda.
- **`GET /config`** (public, the only public route) — returns frontend auth configuration (Cognito user pool and app client IDs — public identifiers). The sign-in pages need it before anyone is signed in.
