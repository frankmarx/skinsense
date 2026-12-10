# skinsense — CS2 Price Aggregator

Skinsense collects Counter-Strike 2 (CS2) skin market data from three marketplaces (CSFloat, Skinport and market.csgo.com) so prices and listings can be compared across them. EventBridge schedules put work on an SQS queue; a consumer Lambda runs each queued manager's jobs, and each job extracts from a marketplace API, stores the raw response in S3 (bronze) and loads normalized rows into Neon PostgreSQL (silver). A React frontend, behind Cognito login, shows the data and gives admins a console to start runs and a pipeline health page.

## Architecture

```mermaid
flowchart LR
    EB["EventBridge<br/>cron rule"] --> SCH["Scheduler Lambda"]
    SCH --> SQS["SQS queue<br/>(one message per manager)"]
    SQS --> CON["Consumer Lambda<br/>manager → jobs → operations"]
    CON -->|extract| MKT["Marketplace APIs<br/>CSFloat · Skinport · market.csgo.com"]
    CON -->|bronze_load| S3[("S3 bronze<br/>raw gzipped JSON")]
    S3 -->|silver_transform| NEON[("Neon PostgreSQL<br/>silver + run logs")]
    SCH -. event and manager rows .-> NEON

    UI["React frontend<br/>(Vite)"] -->|sign in| COG["Cognito user pool"]
    UI -->|ID token| APIGW["API Gateway<br/>Cognito authorizer"]
    APIGW -. validates token .-> COG
    APIGW --> API["API Lambda<br/>(Chalice routes)"]
    API --> NEON
    API -->|manual runs| SQS
```

The consumer runs one manager at a time (`reserved_concurrency: 1`). Job failures are recorded in the run logs and are not re-raised to SQS; re-runs are started manually from the admin console or `POST /events/sync`. [docs/pipeline.md](docs/pipeline.md) describes the full run model.

## Design decisions

- **Template Method for ETLs.** `FeedETL` defines the stages `extract` → `bronze_load` → `silver_transform`, and one generic `run_job` executes any ETL, logging each stage as an operation. A job can run a prefix of the stages (a connection test runs only `extract`). Files: `backend/chalicelib/etl/feed_etl.py`, `backend/chalicelib/orchestration/runner.py`.
- **Orchestration declared as data.** Jobs (`JOB_DEFINITIONS`), managers (ordered job lists, `MANAGERS`) and schedules (`SCHEDULES`) are plain declarations. A new feed needs its ETL class plus entries in this file, not new handlers or queue code. File: `backend/chalicelib/orchestration/definitions.py`.
- **Fail fast on bad config.** Definitions are validated when `runner.py` is imported (snake_case names, known jobs and managers, stages that are a prefix of the ETL stages and implemented by the ETL class, valid cron), and every route's access level is checked against its authorizer when routes are registered. `chalice deploy` imports the app, so a bad definition fails the deploy instead of silently never running. Files: `backend/chalicelib/orchestration/runner.py`, `backend/chalicelib/routes/access.py`.
- **Replayable transforms.** `silver_transform` receives the `bronze_load` operation's ID and reads its input back from S3 by that ID, never from the in-memory extract, so silver can be rebuilt from any stored bronze object. Files: `backend/chalicelib/etl/feed_etl.py`, `backend/chalicelib/storage/bronze_s3.py`.
- **Idempotency.** Bronze objects are keyed `<datasource>/<feed>/<op_id>.json.gz`, so writing the same key again overwrites it. A scheduled event stores the EventBridge event ID in a unique column, so a duplicate delivery dispatches nothing. A redelivered SQS message for a manager that already finished is skipped, and one that was still running (the Lambda timed out or crashed) is marked `Failed` instead of being run twice. Files: `backend/chalicelib/storage/bronze_s3.py`, `backend/chalicelib/orchestration/run_logger.py`, `backend/chalicelib/orchestration/enqueue.py`.
- **Change-only upserts with lineage.** `conditional_upsert` does `INSERT ... ON CONFLICT DO UPDATE ... WHERE <column> IS DISTINCT FROM excluded.<column>`, so unchanged rows are not rewritten. New rows get `ins_op_id` and `upd_op_id`; `upd_op_id` changes only when data changes. Every silver row traces back to the bronze object and run that wrote it. File: `backend/chalicelib/etl/shared/upsert.py`.
- **Four-level run logging.** Every run is logged as event → manager → job → operation. Each log write opens its own short session and commits, so rows already written survive a later crash. Stages record bad source rows as `bad_rows=<n>` on the operation, managers store their CloudWatch log location, and the admin console's pipeline health page shows the whole tree. Files: `backend/chalicelib/orchestration/run_logger.py`, `frontend/src/pipeline/`.
- **Clients raise on failure.** Marketplace clients call `raise_for_status()` and let the error propagate, so a failed API call fails its operation and the logged status is accurate. The one exception today is CSFloat's price-list call (`get_item_listings`), which still returns an empty list on error. The CSFloat listings client reads `X-RateLimit-Reset` on a 429 and waits for the window (capped at 60 seconds); market.csgo.com requests are throttled to 4 per second, under that API's 5 per second limit. Files: `backend/chalicelib/connectors/*/client.py`, `docs/adding_datasource.md`.

## Project structure

```text
skinsense/
├── README.md
├── docs/                     # Pipeline model, datasource guide, design plans
│   └── plans/                # Design notes for past features
├── backend/                  # AWS Chalice app (Python)
│   ├── app.py                # Entry point: CORS, scheduler and SQS consumer Lambdas, route registration
│   ├── .chalice/             # Per-stage config (dev, prod) and IAM policies
│   ├── chalicelib/
│   │   ├── orchestration/    # Job/manager/schedule definitions, enqueue, SQS consumer, runner, run logging
│   │   ├── etl/              # FeedETL base class, one ETL per feed per marketplace, shared silver helpers
│   │   ├── connectors/       # Marketplace API clients and pydantic schemas (csfloat, skinport, market_csgo)
│   │   ├── storage/          # S3 bronze helpers (gzipped JSON, Parquet snapshots)
│   │   ├── models/           # SQLAlchemy models: silver tables and run-log tables
│   │   ├── routes/           # API routes and the per-route access policy (Cognito)
│   │   ├── utils/            # Config (env vars with Secrets Manager fallback), CloudWatch links
│   │   ├── tests/            # pytest suite
│   │   └── db.py             # SQLAlchemy engine and sessions
│   ├── migrations/           # Alembic migrations
│   ├── dev-scripts/          # Manual dispatch, API Gateway throttling and gateway responses, backfills
│   ├── Makefile              # Deploy and migration commands
│   ├── requirements.txt      # Packaged into the Lambdas
│   └── requirements-dev.txt  # Adds chalice CLI, pytest, moto, pyarrow for local work
└── frontend/                 # Vite + React app
    ├── index.html
    ├── vite.config.js        # Dev server on port 3000
    └── src/
        ├── App.jsx           # Signed-in app shell: price dashboard and admin console
        ├── auth/             # Amplify config and the Cognito login gate
        ├── api/              # API base URL and authFetch (ID-token requests)
        ├── pages/            # Dashboard and admin panel pages
        ├── admin/            # Lazy-loaded admin console (admins only)
        ├── pipeline/         # Pipeline health page: run list, run tree and status views
        └── components/       # Shared components (header)
```

## Testing

The backend has 153 pytest tests (as collected by `pytest --collect-only`). Run them from `backend/`:

```bash
./venv/bin/python -m pytest chalicelib/tests -v
```

S3 is mocked with [moto](https://github.com/getmoto/moto) (the `mock_s3` fixture in `chalicelib/tests/conftest.py`). Pipeline and database tests run against a Neon test branch set in `chalicelib/tests/.env.test`, and a few connection tests call the live marketplace APIs.

---

## ⚡ Quick Start: Backend Setup (Chalice)

The backend is built using **AWS Chalice**, which deploys your code as a set of managed AWS resources.

### Deployed AWS Resources
When you run `chalice deploy`, the following resources are created:
- **`skinsense-backend-dev-scheduler_<schedule>` (Lambda Function + EventBridge rule):** One per `SCHEDULES` entry (`backend/chalicelib/orchestration/definitions.py`) listed in the stage's `ENABLED_SCHEDULES` (`.chalice/config.json`): `once_daily` on dev, none on prod. A schedule fires on its cron, logs an event keyed by the EventBridge event ID, and sends one SQS message per manager.
- **`skinsense-backend-dev-sqs-consumer` (Lambda Function):** Runs one manager (its jobs, in order) per message (`batch_size=1`). `reserved_concurrency: 1` keeps managers from overlapping.
- **`Rest API` (AWS API Gateway):** The public HTTP endpoint the frontend calls; routes each request to the correct handler. A separate service from Lambda in the AWS console (search "API Gateway").
- **`skinsense-backend-dev` (Lambda Function):** Runs your Chalice app code, invoked by API Gateway for each incoming request.

### Prerequisites
- Python 3.9, 3.10, or 3.11 installed
- PostgreSQL database instance

### Installation Steps

1. **Navigate to the backend directory:**
   ```bash
   cd backend
   ```

2. **Create and activate a Python virtual environment:**
   - **macOS/Linux:**
     ```bash
     python3 -m venv venv
     source venv/bin/activate
     ```
   - **Windows:**
     ```bash
     python -m venv venv
     .\venv\Scripts\activate
     ```

3. **Install the required dependencies:**
   ```bash
   pip install -r requirements-dev.txt
   ```
   This installs `requirements.txt` plus local-only tools (moto, pyarrow). Only `requirements.txt` is packaged into the Lambdas; see [Deploying](#-deploying) for how pyarrow reaches the deployed consumer.

4. **Set up configuration (Secrets Manager by default):**
   Locally you don't need to fill in any secrets. `chalice local` runs the **dev** stage from `.chalice/config.json`, which sets the non-secret values and `SECRETS_SECRET_NAME=skinsense/dev/config`. Each setting is read from the environment first, then from that secret through your AWS credentials (see [Local AWS Credentials](#local-aws-credentials-secrets-manager--bronze-s3)).

   Still create a `backend/.env` with the keys left **blank**:
   ```bash
   cp .env.example .env
   ```
   A blank value falls back to Secrets Manager. A filled-in value **overrides** it (`app.py` loads `.env` with `override=True`), so only fill one in to point local runs at something else, e.g. a different database. The tests don't use this file: they read `chalicelib/tests/.env.test` (copy `chalicelib/tests/.env.test.example`).

   The settings and where they come from:

   | Variable | Description | Sensitive? | Production source |
   |---|---|---|---|
   | `DB_URL` | PostgreSQL connection string (e.g. `postgresql://user:pass@host:5432/db`) | Yes — credential | AWS Secrets Manager |
   | `CSFLOAT_API_KEY` | API key authenticating requests to the CSFloat API | Yes — credential | AWS Secrets Manager |
   | `MARKET_CSGO_API_KEY` | API key for market.csgo.com keyed routes (the full-export endpoints are public) | Yes — credential | AWS Secrets Manager |
   | `COGNITO_CLIENT_ID` | Cognito App Client ID (a single-page application client, no client secret), sent to the frontend by `GET /config` for sign-in | No — public identifier | `.chalice/config.json` (plaintext Lambda env var) |
   | `COGNITO_USER_POOL_ID` | Cognito User Pool ID, used for sign-in and the API's Cognito authorizer | No — public identifier | `.chalice/config.json` (plaintext Lambda env var) |
   | `SQS_QUEUE_NAME` | Name of the SQS queue that batch jobs are sent to | No — resource identifier | `.chalice/config.json` (plaintext Lambda env var) |
   | `SQS_QUEUE_URL` | URL of the SQS queue that batch jobs are sent to | No — resource identifier | `.chalice/config.json` (plaintext Lambda env var) |
   | `S3_BRONZE_BUCKET` | S3 bucket holding raw bronze-layer API responses (dev: `skinsense-raw-data-dev`, prod: `skinsense-raw-data`) | No — resource identifier | `.chalice/config.json` (plaintext Lambda env var) |

   > **Where values live:** each stage has its own Secrets Manager secret, named by `SECRETS_SECRET_NAME` in `.chalice/config.json`: `skinsense/dev/config` (dev stage, including `chalice local`) and `skinsense/production/config` (prod). Each holds only the three credentials: `DB_URL`, `CSFLOAT_API_KEY` and `MARKET_CSGO_API_KEY`. Everything else (`COGNITO_*`, `SQS_*`, `S3_BRONZE_BUCKET`, `AWS_ACCOUNT_ID`, `ALLOWED_ORIGIN`) is a plaintext Lambda env var in `.chalice/config.json`, which `chalice local` applies too. The credential keys also appear there as `""`: an empty value means "read it from the stage's secret".
   >
   > ⚠️ The `SQS_*` variables and `S3_BRONZE_BUCKET` have **no Secrets Manager fallback** — they are read only from the environment (Lambda env vars from `config.json`, or the `chalice local` injection). They must always be set to real values, or the SQS consumer and bronze storage will break: an empty `S3_BRONZE_BUCKET` raises a clear `ValueError` on first use.

5. **Start the local backend server:**
   ```bash
   chalice local --port 8000
   ```
    *Your API will now be running and accessible at `http://127.0.0.1:8000` (e.g. the `/skin-data/items` endpoint).*

### Local AWS Credentials (Secrets Manager + bronze S3)

`chalice local` runs with **your laptop's AWS credentials** (the default credential chain: `~/.aws/credentials`, SSO, or an assumed role), in `us-east-1` unless `AWS_REGION` says otherwise. Do not put AWS access keys in `.env` or any config file.

Local runs need:

- `secretsmanager:GetSecretValue` on the **dev secret only** (`skinsense/dev/config`), for the database URL and API keys. (Running `make update-prod-database` also needs it on `skinsense/production/config`; give that only to whoever applies production migrations.)
- `s3:PutObject` and `s3:GetObject` on the **dev bucket only** (`arn:aws:s3:::skinsense-raw-data-dev/*`), for bronze-layer jobs that write raw API responses.

Example minimal IAM policy for a local development user:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "secretsmanager:GetSecretValue",
      "Resource": "arn:aws:secretsmanager:us-east-1:<account-id>:secret:skinsense/dev/config-*"
    },
    {
      "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:GetObject"],
      "Resource": "arn:aws:s3:::skinsense-raw-data-dev/*"
    }
  ]
}
```

> Local runs use the **dev** database and the **dev** SQS queue: the admin panel's "Run now" buttons start real dev runs.

> The test suite does **not** need AWS credentials: S3 is mocked with [moto](https://github.com/getmoto/moto) under the bucket name from `chalicelib/tests/.env.test`.

### 🚀 Deploying

Deploy from `backend/` with the Makefile targets, which also re-apply API Gateway throttling:

```bash
make deploy-dev
```

```bash
make deploy-prod
```

Chalice deploys with the Python version of the environment it runs in, so run it from the project venv (**Python 3.11**). The Lambda runtime must match the layer below.

A deploy also creates or updates one EventBridge rule per entry in `SCHEDULES` and applies `reserved_concurrency: 1` to `sqs-consumer`. Keep the SQS queue's **visibility timeout at least 900 s** (the consumer's timeout): while one manager runs, the others' deliveries are throttled and retried after that timeout, and a shorter one could hand a still-running manager's message to SQS again.

#### pyarrow via the AWS SDK for pandas layer

Bronze Parquet snapshots (see [Listing-Level Data](#-listing-level-data-s3-bronze--neon-silver)) need **pyarrow**. It is too large to bundle comfortably under Lambda's 250 MB unzipped package limit, so it is **not** in `requirements.txt`. The `sqs-consumer` Lambda gets it from AWS's managed [AWS SDK for pandas](https://aws-sdk-pandas.readthedocs.io/en/stable/layers.html) layer, attached in `.chalice/config.json` for both stages:

```json
"sqs-consumer": {
  "timeout": 900,
  "memory_size": 2048,
  "layers": [
    "arn:aws:lambda:us-east-1:336392948345:layer:AWSSDKPandas-Python311:36"
  ]
}
```

- **Only the consumer has the layer.** The API and scheduler Lambdas import the same modules, so `chalicelib/storage/bronze_parquet.py` imports pyarrow lazily inside its functions. Keep it that way: a top-level `import pyarrow` in anything `app.py` imports would break the Lambdas without the layer.
- **The layer's Python version must match the runtime.** `AWSSDKPandas-Python311` is for `python3.11`. If you move the project to a different Python, switch to the matching layer name (e.g. `AWSSDKPandas-Python312`) and its version.
- **Upgrading the layer version.** The version is pinned (`:36` = AWS SDK for pandas 3.18.0). To move to a newer one, find the latest version in the [AWS SDK for pandas layer docs](https://aws-sdk-pandas.readthedocs.io/en/stable/layers.html) (or check a version number with `aws lambda get-layer-version --layer-name arn:aws:lambda:us-east-1:336392948345:layer:AWSSDKPandas-Python311 --version-number <n>`), update both stages in `config.json`, deploy to dev, and run the `load_market_csgo` manager before deploying to prod.
- **Region.** The ARN is for `us-east-1`. AWS publishes the layer in every region under the same account; change the region in the ARN if the stack moves.
- **Memory.** The consumer runs with **2048 MB**. Building the Parquet snapshot of a full market.csgo.com export (~1.3M rows) peaks at about 1.1 GB, measured locally.

After deploying, confirm the consumer picked up the layer and memory:

```bash
aws lambda get-function-configuration --function-name skinsense-backend-dev-sqs-consumer --query '[Runtime,MemorySize,Layers[].Arn]'
```

### Database Migrations

Migrations are developed against a **Neon dev branch** (a copy of `main`) before a single clean migration is applied to production. The test suite also runs against this branch via `backend/chalicelib/tests/.env.test`.

When you change a model in `backend/chalicelib/models/`, run from `backend/`:

```bash
make update-test-database
```

This prompts for a migration message, then autogenerates and applies the migration against the dev branch (it prints the target host first, credentials masked). Run the tests to verify:

```bash
./venv/bin/python -m pytest chalicelib/tests -v
```

**Iteration rule — never stack draft migrations.** Alembic chains revisions, so multiple drafts generated while iterating would all have to run on production. If the model needs changes after a draft migration:

1. Delete the draft migration file from `backend/migrations/versions/`.
2. Reset the Neon dev branch from `main` in the Neon dashboard (instant, copy-on-write — the branch returns to the last production revision).
3. Edit the model, then run `make update-test-database` again to regenerate a fresh single migration.

When everything is confirmed, apply exactly one clean migration to production:

```bash
make update-prod-database
```

This shows the production host, asks for confirmation, runs `alembic upgrade head` against the `DB_URL` in the `skinsense/production/config` secret (a `DB_URL` in `backend/.env` overrides it), and prints the landed revision via `alembic current`.

> **Run-log reset (`d2b8f6a4c9e7`):** the event → manager → job → operation migration drops and recreates the run-log tables, so their history is **purged**, and renames the silver lineage columns `ins_job_id`/`upd_job_id` to `ins_op_id`/`upd_op_id` (values kept). Deploy the backend right after it lands: older code still writes the old log tables.

Manual equivalents, if you ever need them:

```bash
cd backend
DB_URL='<branch-url>' ./venv/bin/alembic revision --autogenerate -m "description of change"
DB_URL='<branch-url>' ./venv/bin/alembic upgrade head
```

---


## 💻 Quick Start: Frontend Setup (Vite + React)

The frontend is a lightweight, responsive dashboard built with **Vite**, **React**, and modern CSS variables, supporting real-time theme toggling (Light/Dark mode) and full searching/sorting capabilities.

### Prerequisites
- Node.js (v18+ recommended)
- npm or yarn package manager

### Installation Steps

1. **Navigate to the frontend directory:**
   ```bash
   cd frontend
   ```

2. **Install package dependencies:**
   ```bash
   npm install
   ```

3. **Configure Environment Variables:**
   By default, the frontend contacts the Chalice local backend on port `8000`; set `VITE_API_URL` in `frontend/.env` if you host the backend elsewhere:
   ```env
   VITE_API_URL=http://127.0.0.1:8000
   ```
   The app opens on the login page; see [Login (Cognito)](#-login-cognito).

4. **Launch the Vite development server:**
   ```bash
   npm run dev
   ```
   *The application will launch automatically in your browser at `http://localhost:3000`.* The port is pinned in `vite.config.js` because it must match the dev stage's `ALLOWED_ORIGIN` (`http://localhost:3000`) in `backend/.chalice/config.json`. Use `localhost`, not `127.0.0.1`: CORS compares the exact origin.

---

## 🔐 Login (Cognito)

The whole app sits behind a Cognito login: nothing but the sign-in form renders until someone signs in, and every API route except `GET /config` needs a signed-in user's token. The admin panel (run controls, run log, pipeline health) is for members of the `admin` group only.

### How it works

1. **Runtime config.** `frontend/src/auth/AuthGate.jsx` calls the public `GET /config`, which returns `cognito_user_pool_id` and `cognito_client_id`, and runs `Amplify.configure(...)` once. **No Amplify CLI, no `amplify/` folder, no `aws-exports.js`, and no build-time Cognito env vars**: each stage's IDs come from its own backend.
2. **Login.** `<Authenticator hideSignUp loginMechanisms={['email']}>` wraps the whole app and shows the sign-in form (email + password, no sign-up). First-login forced password change and "Forgot your password?" are handled by the Authenticator.
3. **Admin toggle.** The ⚙️ button shows only when the ID token's `cognito:groups` includes `admin`. This only hides UI; the backend checks the group itself. The admin console is a separate chunk, loaded when an admin opens it.
4. **Authenticated requests.** `frontend/src/api/authFetch.js` sends `Authorization: Bearer <ID token>` on every API call except `GET /config`. The **ID token** is used because it carries `cognito:groups`, and the API Gateway authorizer has no OAuth scopes configured.
5. **Backend check.** Every route declares an access level in `ROUTE_ACCESS` (`backend/chalicelib/routes/access.py`):
   - `admin` — Cognito authorizer + `require_admin_group` (403 without the `admin` group).
   - `user` — Cognito authorizer + `require_signed_in` (401 without a signed-in user's claims).
   - `public` — no auth. Only `GET /config`, which the login page needs.

   `validate_route_access` runs at import time and fails the deploy if a route has no level, or if its authorizer doesn't match its level (an `admin`/`user` route without the authorizer, or a `public` route with one).

| Status | Meaning | Frontend behaviour |
|---|---|---|
| **401** | Token missing, invalid or expired (rejected by API Gateway before the Lambda runs) | Signs out and returns to the login form with "Your session has expired" |
| **403** | Valid token, but the user isn't in the `admin` group (admin routes) | Shows "Your account isn't in the admin group" plus a sign-out button; no retries |
| other | Backend error | Shows the backend's `message` field |

> **Deployed 401s and CORS:** API Gateway's own authorizer responses don't carry CORS headers (Chalice doesn't configure gateway responses), so the browser reports a deployed 401 as a network error, not a status. `authFetch` handles the common case (an expired session that can't be refreshed) as a 401 locally before sending anything. Any other network failure is shown as "Couldn't reach the API".
>
> **`chalice local` doesn't verify tokens:** it decodes the JWT without checking the signature or expiry, and it never returns 401 itself. A request with no token reaches the handler without claims: admin routes return 403 and user routes return 401 (from `require_signed_in`). Test the authorizer's 401 path against a deployed stage.

### Adding a user or admin

1. In the AWS console → **Cognito** → the stage's user pool → **Users** → **Create user**. Enter their email, choose **Send an email invitation** (or set a temporary password), and mark the email as verified.
2. For an admin only: open the user → **Group memberships** → **Add user to group** → `admin`.
3. The user signs in with the temporary password. The Authenticator then makes them set a new one (the user starts in `FORCE_CHANGE_PASSWORD`).

A user who isn't in `admin` can sign in and see the dashboard, but not the admin panel. Self sign-up is hidden in the UI. It must also be disabled on the pool ("Only allow administrators to create users"), because hiding the form doesn't stop direct API calls, and anyone who signs up could read every `user` route.

The app client must be a **public client (no client secret)** with `ALLOW_USER_SRP_AUTH` and `ALLOW_REFRESH_TOKEN_AUTH`. Browser apps can't keep a secret, and Amplify can't sign in with a client that has one.

### Deploy note

`build_cognito_authorizer()` runs **at import time** (from `register_all_routes`), so `chalice deploy` (and `chalice local`) must be able to resolve `COGNITO_USER_POOL_ID`, set for each stage in `.chalice/config.json`. If it's missing, the deploy fails with a `RuntimeError`. **This is intentional:** deploying admin and user routes without an authorizer would leave them unprotected. `AWS_ACCOUNT_ID` must be set for the same reason.

---

## ⚙️ Architecture & Features

### 🕒 Scheduled Data Aggregation
Runs are organized in four levels, all declared in `backend/chalicelib/orchestration/definitions.py`:

| Level | Example | What it is | Log table |
|---|---|---|---|
| **Event** | `once_daily` | one EventBridge trigger (`SCHEDULES`) or one manual run | `event_log_details` |
| **Manager** | `load_skinport` | an ordered list of jobs; one SQS message, one consumer Lambda (`MANAGERS`) | `manager_log_details` |
| **Job** | `skinport_item_master` | one ETL run (`JOB_DEFINITIONS`) | `job_log_details` |
| **Operation** | `bronze_load` | one ETL stage: `extract` / `bronze_load` / `silver_transform` | `operation_log_details` |

The **`once_daily`** schedule (13:00 UTC = 06:00 UTC-7; enabled on **dev** only via `ENABLED_SCHEDULES`, so prod runs are manual) dispatches `load_market_csgo` (listing details → item master → listings), `load_skinport` (item master → listings) and `load_csfloat` (listings → listing details for tracked items). Connection tests are manual-only.

The `sqs-consumer` Lambda runs one manager at a time (reserved concurrency 1), so no two datasources write silver at once. Within a manager, jobs run in order; a failed job marks the rest `Skipped` and fails the manager, while other managers still run. Managers, jobs and operations each end `Completed` or `Failed` with an error message; an event only records what fired, and its status is derived from its managers. Failures are never re-raised to SQS (no automatic retries); re-run from the admin panel or `POST /events/sync`. Silver rows carry `ins_op_id`/`upd_op_id` lineage back to the `bronze_load` operation. See [docs/pipeline.md](docs/pipeline.md) for the full model.

### 📡 REST API Endpoints
Access levels are declared in `ROUTE_ACCESS` (`backend/chalicelib/routes/access.py`). User routes need a signed-in user's Cognito ID token; admin routes also need the `admin` group (see [Login](#-login-cognito)).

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

### 📦 Listing-Level Data (S3 bronze + Neon silver)
Listing details (per-listing price, float, paint seed/index, StatTrak™/Souvenir flags) are pulled per item for both **CSFloat** (`csfloat_item_listing_details`) and **market.csgo.com** (`market_csgo_item_listing_details`). CSFloat paginates its `/listings` endpoint per item; market.csgo.com's by-item search endpoint carries no float data, so its job downloads the full export (all chunks) to S3 bronze — one gzipped JSON object per API file under `market_csgo/item_listing_details/<op_id>/` — and the silver transform reads back only the tracked (or requested) items. The same bronze load also writes the whole snapshot as **one Parquet file** sorted by `market_hash_name` under `market_csgo/item_listing_details_parquet/snapshot_date=<YYYY-MM-DD>/<op_id>.parquet`, so history across snapshots can be queried directly (e.g. DuckDB `read_parquet('s3://<bucket>/market_csgo/item_listing_details_parquet/*/*.parquet', hive_partitioning = true, union_by_name = true)`). The silver transform reads only this Parquet file, decoding just the row groups that hold tracked names; an operation with no Parquet file fails its silver stage. The JSON stays the source of truth; the Parquet copy can be rebuilt from it. Both sources upsert into the shared `skinsense.item_listing_detail` table (keyed on `datasource_id` + listing identity). **Silver prices are stored in dollars** for every datasource (CSFloat cents and market.csgo.com mills are converted on load; bronze keeps the raw native units).

### 🎨 Minimalist Frontend UI Theme
- **Dual Theme Support:** Fully reactive Dark & Light mode using standard CSS custom property injection. Responsive buttons allow quick toggle on top header.
- **Search & Sort Logic:** In-memory, highly-efficient filtering of items as you type, with select controls to sort prices ascending/descending or alphabetical.

