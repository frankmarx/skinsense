# Development

Everything a developer does, step by step: set up, change the schema, add a feed, deploy. Background lives in [integrations](integrations/), [flows](flows/) and [reference](reference/); this doc links to it instead of repeating it.

Backend paths are relative to `backend/chalicelib/` unless they start with `backend/`, `frontend/` or `docs/`.

## Prerequisites

- Python 3.11 (the deployed Lambdas and the pyarrow layer use 3.11)
- Node.js 22.12+ or 24+ (Vitest needs it; 23 and 25 are not supported) and npm
- AWS credentials on your machine (`~/.aws/credentials`, SSO or an assumed role), region `us-east-1` unless `AWS_REGION` is set. Never put AWS keys in `.env` or any config file.
- Your AWS user or role needs the local-run permissions in [integrations/aws.md](integrations/aws.md#iam).
- Access to the Neon project ([integrations/neon.md](integrations/neon.md))

## Setup

### 1. Backend

```bash
cd backend
python3 -m venv venv
source venv/bin/activate          # Windows: .\venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
```

Leave the values in `.env` blank. `chalice local` runs the `dev` stage, and blank credentials are read from the dev secret ([reference/configuration.md](reference/configuration.md)). Fill a value in only to override it locally (for example, a different `DB_URL`).

Start the API:

```bash
chalice local --port 8000
```

The API is at `http://127.0.0.1:8000` (try `/config`). Local runs use the dev database and dev SQS queue, so "Run now" in the Control Center starts real dev runs. `chalice local` doesn't verify tokens; see [flows/sign-in.md](flows/sign-in.md#running-locally).

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` (use `localhost`, not `127.0.0.1`; it must match the dev stage's `ALLOWED_ORIGIN`). The frontend calls `http://127.0.0.1:8000` by default; to point it elsewhere, create `frontend/.env`:

```env
VITE_API_URL=http://127.0.0.1:8000
```

Sign in at `/sign-in` with a user from the dev user pool ([adding a user](integrations/aws.md#adding-a-user-or-admin)), or create one at `/sign-up` if the pool has self-registration on.

Pages have their own URLs (React Router, set up in `frontend/src/App.jsx` the same way as charonrecords):

| URL | Page |
|---|---|
| `/sign-in`, `/sign-up`, `/forgot-password` | Account pages, the only ones open to signed-out visitors ([flows/accounts.md](flows/accounts.md)) |
| `/account` | Profile and sign out |
| `/home` | At-a-glance cards ([reference/home.md](reference/home.md)); `/` and unknown paths redirect here |
| `/inventory` | The user's inventory ([reference/inventory.md](reference/inventory.md)); `/inventory/items` redirects here |
| `/views` | Under construction |
| `/admin/actions` | Run now buttons and the run log (admins) |
| `/admin/health` | Pipeline health (admins) |

To add a page, add a `<Route>` in `App.jsx`, and list it in `components/PagesMenu.jsx` if it belongs in the hamburger menu. Routes inside the `RequireAuth` route need a signed-in user, and `useAuth()` gives the user and `sessionExpired`. Admin pages go under the `/admin` route and read the admin data with `useOutletContext()`. Any host serving the built app needs an SPA rewrite (unknown paths to `index.html`), or a refresh on `/admin/health` returns 404. The Vite dev server already does this.

While something loads, show `components/Spinner.jsx` (the spinning karambit): `<Spinner size={80} label="Loading your inventory" />`, or `CenteredSpinner` to put it in the middle of the space it's in.

Before committing frontend changes: `npm run lint`, `npm test` and `npm run build`.

### 3. Tests

See [testing.md](testing.md). The quickest full run is `make test-local` from `backend/`.

### 4. Running a job from your machine

"Run now" and the schedules always run the deployed code, through the queue. To try ETL code changes on real data without deploying, set the values at the top of `backend/dev-scripts/run_job.py` and run it from `backend/`:

```bash
venv/bin/python dev-scripts/run_job.py
```

- `STAGES`: `silver` replays `silver_transform` from bronze already in S3 (set `OP_ID` to the job's `bronze_load` operation ID, from the health page; no API call). `bronze` runs extract and bronze_load, calling the marketplace API and writing a new bronze object. `full` runs every stage. Bronze is the raw API response, so it can only be redone by calling the API again.
- `ENV`: `local` starts the local test Postgres (every migration applied) and uses the dev bucket; Neon is not touched, but `bronze` and `full` write to the dev bucket. `dev` writes to the dev database and bucket (asks to confirm), `prod` to production (type `prod` to confirm). The database URL and API keys come from the stage's secret, never from `.env`.
- Each run is logged in the target database: an event with source `local` named `local_<job>`, one manager, the job and its operations. A `silver` replay keeps the original bronze op_id as silver lineage.
- The target database needs the migrations the code expects. `dev-scripts/local-test-db.sh reset` wipes the local one.

## Changing the database schema

Migrations are the only thing that creates or changes tables; the app never runs `create_all` (a test fails if any code does). After changing a model in `models/`, from `backend/`:

1. Run `make new-migration` and enter a message. It rebuilds the local test Postgres from the existing migrations and autogenerates the difference from the models into `backend/migrations/versions/`. No Neon database is touched.
2. Read the draft, then run `make test-local`.
3. If the model needs more changes, don't stack a second draft: delete the draft file and run `make new-migration` again.
4. Update everything else the column touches: [reference/checklists.md](reference/checklists.md).
5. Once merged, apply it with `make update-dev-database`, then `make update-prod-database` ([Apply pending migrations](#2-apply-pending-migrations)).

A model in a new Postgres schema (like `accounts`) needs `CREATE SCHEMA IF NOT EXISTS` at the top of its migration; autogenerate doesn't write it.

Manual equivalent:

```bash
DB_URL='<branch-url>' ./venv/bin/alembic revision --autogenerate -m "description"
DB_URL='<branch-url>' ./venv/bin/alembic upgrade head
```

Only the maintainer applies migrations to production (see [Deployment](#deployment)).

## Adding a data source or feed

A new marketplace is a registry entry, a connector, one ETL per feed, and a job entry per feed. A new feed on an existing marketplace skips steps 1 and 2 except for the new client function. The terms are in [reference/glossary.md](reference/glossary.md).

### 1. Registry: `datasources.py`

Add a `DatasourceInfo` and list it in `DATASOURCES`:

```python
MY_SOURCE = DatasourceInfo(datasource_id='4', slug='my_source', name='My Source', url='https://mysource.com')
```

`datasource_id` is the next unused one; never reuse or change it. The slug is lowercase snake_case: it names the bronze folder, the `connectors/` and `etl/` packages, and the job-name prefix. The `datasource` row is inserted on the first silver write.

### 2. Connector: `connectors/<slug>/`

- `client.py`: one function per endpoint, returning the parsed JSON untouched (bronze stores it verbatim). Pass `timeout=REQUEST_TIMEOUT` (`connectors/__init__.py`) and call `raise_for_status()`: never swallow errors, or the job is logged as succeeding with no data. Respect the API's rate limit in the client.
- `schemas.py`: pydantic models that silver validates each record against.
- Keyed API: add a getter to `utils/config.py` (env var with Secrets Manager fallback, like `get_csfloat_api_key`), and add the key to both stage secrets ([reference/configuration.md](reference/configuration.md)).

### 3. ETL: `etl/<slug>/<feed>.py`

One class per feed, named after the data it produces (e.g. `item_listings.py` holds `CSFloatListingETL`), subclassing `FeedETL` (`etl/feed_etl.py`, whose docstring is the full contract):

```python
class MySourceListingETL(FeedETL):
    datasource = MY_SOURCE
    feed = 'item_listings'  # the bronze folder: my_source/item_listings/<op_id>.json.gz

    def extract(self, **params): ...

    @db_transaction
    def silver_transform(self, op_id, db=None, **params) -> int: ...
```

- `extract(**params)`: call the client and return its result; declare only the params it uses. If the payload isn't a list, override `count_records` so the operations get a record count.
- `bronze_load` comes from `FeedETL`: it writes the payload verbatim under the `op_id`. Override it only for a different layout (market.csgo.com's full export writes many files plus a Parquet copy).
- `silver_transform(op_id, **params) -> int`, decorated with `@db_transaction`:
  1. Read input with `self.read_bronze(op_id)`, never from the extract payload, so silver can be re-run.
  2. Validate each record against the schema; skip and count bad ones.
  3. Build one dict per item or listing, in dollars, and pass it to the shared upsert: `upsert_item_day_listings` (`etl/shared/day_listing.py`) for daily summaries, `upsert_item_listing_details` (`etl/shared/listing_detail.py`) for listings, `sync_item_master` (`etl/shared/item_master.py`) for the item master. They insert the datasource row, resolve item_ids and upsert with lineage. Another table: `ensure_datasource_row`, `bulk_get_or_create_items` and `conditional_upsert` (`etl/shared/upsert.py`).
  4. Call `self.note_bad_rows(n, {...})`, and return rows inserted plus updated.

Convert prices to dollars in silver (bronze keeps native units). Implement `silver_transform` only if the job runs it.

### 4. Job: `orchestration/definitions.py`

- Add a `JobDefinition` to `JOB_DEFINITIONS`, named `<slug>_<feed>`. Renaming a job later orphans its log history.

  ```python
  'my_source_item_listings': JobDefinition(
      etl_cls=MySourceListingETL,
      stages=('extract', 'bronze_load', 'silver_transform'),  # the default; a prefix of these
      required_params=(),  # a job with required params can only run manually
      description='One line for the Control Center.',
  ),
  ```

- To schedule it, add it to the datasource's `load_<slug>` manager in `MANAGERS` (create one for a new marketplace, and comment why the order matters), and make sure that manager is in a `SCHEDULES` entry such as `once_daily`.
- A connection test needs no new class: register a data ETL with `stages=('extract',)` as `<slug>_test_connection`.

Nothing else is wired by hand: the consumer and `POST /events/sync` look jobs up in `JOB_DEFINITIONS`. Import fails if a name isn't snake_case, doesn't start with the ETL's slug (or isn't `<slug>_<feed>` for a job that writes bronze), a listed stage isn't implemented, or a manager or schedule names something unknown.

### 5. Control Center button (new manager only)

Add the manager to `RUN_ACTIONS` in `frontend/src/admin/AdminConsole.jsx`.

### 6. Tests

One test per job; see [testing.md](testing.md#writing-a-feed-test).

### 7. Docs, in the same PR

- A new marketplace: a new `docs/integrations/<slug>.md` (copy an existing one), and a row in [business/data-coverage.md](business/data-coverage.md).
- A new feed: its section in the marketplace's integration doc, and its row in [reference/jobs.md](reference/jobs.md).
- A silver table change: [reference/schema.md](reference/schema.md).

## Deployment

The backend deploys with Chalice to two stages, `dev` and `prod`, configured in `backend/.chalice/config.json`. Run everything from `backend/` with the Python 3.11 venv active.

### 1. Check stage configuration

Every variable in [reference/configuration.md](reference/configuration.md#stage-variables) must be set for the stage. The deploy fails if `COGNITO_USER_POOL_ID` or `AWS_ACCOUNT_ID` is missing; empty `SQS_*` or `S3_BRONZE_BUCKET` values fail at runtime instead.

### 2. Apply pending migrations

```bash
make update-dev-database
make update-prod-database
```

Each shows the target host, asks for confirmation, runs `alembic upgrade head` against the stage secret's `DB_URL` (`skinsense/dev/config` or `skinsense/production/config`), and prints the result of `alembic current`. They only apply existing migrations; drafting one is in [Changing the database schema](#changing-the-database-schema). A `DB_URL` in `backend/.env` overrides the secret, so clear it first. If you're applying migration `d2b8f6a4c9e7`, deploy the backend right after: it recreates the run-log tables (purging their history).

### 3. Deploy

```bash
make deploy-dev
make deploy-prod
```

Each target runs `chalice deploy --stage <stage>`, then `dev-scripts/apply-api-throttling.py` and `dev-scripts/apply-gateway-responses.py` to re-apply the API Gateway settings that Chalice resets ([integrations/aws.md](integrations/aws.md#api-gateway)). The Lambdas it creates are listed in [integrations/aws.md](integrations/aws.md#lambdas).

### 4. Verify

```bash
aws lambda get-function-configuration --function-name skinsense-backend-dev-sqs-consumer \
  --query '[Runtime,MemorySize,Layers[].Arn]'
```

Then start a run from the Control Center (or `venv/bin/python dev-scripts/aws-dev.py --stage <stage> <schedule|manager|job>`) and check it on the pipeline health page. [flows/pipeline-run.md](flows/pipeline-run.md#statuses) explains the statuses you'll see.

### Upgrading the pyarrow layer

The consumer gets pyarrow from the `AWSSDKPandas-Python311` layer, pinned in `.chalice/config.json` for both stages. To upgrade:

1. Find the latest version in the [AWS SDK for pandas layer docs](https://aws-sdk-pandas.readthedocs.io/en/stable/layers.html).
2. Update the layer ARN in both stages.
3. Deploy to dev and run the `load_market_csgo` manager.
4. Deploy to prod.

If the Python runtime changes, switch to the matching layer (e.g. `AWSSDKPandas-Python312`). Keep `import pyarrow` inside functions: only the consumer has the layer.
