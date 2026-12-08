# skinsense — CS2 Price Aggregator

A professional-grade, serverless full-stack Counter-Strike 2 (CS2) market price aggregator. The application fetches up-to-date pricing data using a scheduled lambda function, stores it in a secure PostgreSQL index, and serves it through a clean, modern, and minimalistic single-page dashboard.

---

## 📂 Project Structure

```text
skinsense/
├── README.md               # Main instructions and setup guide
├── backend/                # Serverless AWS Chalice Python Backend
│   ├── .chalice/
│   │   └── config.json     # AWS Chalice stage configurations
│   ├── app.py              # Backend API routes, scheduled tasks & helpers
│   └── requirements.txt    # Python package dependencies
└── frontend/               # Modern Vite + React Frontend Dashboard
    ├── index.html          # HTML Entrypoint
    ├── package.json        # JS/Node dependencies and scripts
    ├── vite.config.js      # Vite configuration (runs on port 3000)
    └── src/
        ├── main.jsx        # React DOM mounting
        ├── App.jsx         # Minimalist single-page dashboard component
        ├── admin/          # Lazy-loaded admin chunk: Amplify config, Authenticator, admin console
        ├── api/            # API base URL + adminFetch (ID-token-authenticated requests)
        └── index.css       # Core styling & Light/Dark design variables
```

---

## ⚡ Quick Start: Backend Setup (Chalice)

The backend is built using **AWS Chalice**, which deploys your code as a set of managed AWS resources.

### Deployed AWS Resources
When you run `chalice deploy`, the following resources are created:
- **`skinsense-backend-dev-scheduler_<schedule>` (Lambda Function + EventBridge rule):** One per **enabled** entry in `SCHEDULES` (`backend/chalicelib/orchestration/definitions.py`); none while `once_daily` is disabled. A schedule fires on its cron, logs an event keyed by the EventBridge event ID, and sends one SQS message per manager.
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

4. **Set up Environment Variables:**
   Copy the example file into a local `.env` and populate it with your values:
   ```bash
   cp .env.example .env
   ```

   The variables defined in `.env.example`:

   | Variable | Description | Sensitive? | Production source |
   |---|---|---|---|
   | `DB_URL` | PostgreSQL connection string (e.g. `postgresql://user:pass@host:5432/db`) | Yes — credential | AWS Secrets Manager |
   | `CSFLOAT_API_KEY` | API key authenticating requests to the CSFloat API | Yes — credential | AWS Secrets Manager |
   | `MARKET_CSGO_API_KEY` | API key for market.csgo.com keyed routes (the full-export endpoints are public) | Yes — credential | AWS Secrets Manager |
   | `COGNITO_CLIENT_ID` | Cognito App Client ID, used by the frontend for auth flows | No — public identifier | AWS Secrets Manager |
   | `COGNITO_USER_POOL_ID` | Cognito User Pool ID, used for auth configuration | No — public identifier | AWS Secrets Manager |
   | `SQS_QUEUE_NAME` | Name of the SQS queue that batch jobs are sent to | No — resource identifier | `.chalice/config.json` (plaintext Lambda env var) |
   | `SQS_QUEUE_URL` | URL of the SQS queue that batch jobs are sent to | No — resource identifier | `.chalice/config.json` (plaintext Lambda env var) |
   | `S3_BRONZE_BUCKET` | S3 bucket holding raw bronze-layer API responses (dev: `skinsense-raw-data-dev`, prod: `skinsense-raw-data`) | No — resource identifier | `.chalice/config.json` (plaintext Lambda env var) |

   > **Note:** In production (Lambda), the sensitive values live in AWS Secrets Manager under the `skinsense/production/config` secret, while the non-sensitive `SQS_*` and `S3_BRONZE_BUCKET` values are set as plaintext Lambda environment variables via `.chalice/config.json`. Locally, `chalice local` applies the same `config.json` env vars (dev stage), so those values come from there too — the sensitive ones fall back to Secrets Manager via your AWS credentials.
   >
   > ⚠️ The `SQS_*` variables and `S3_BRONZE_BUCKET` have **no Secrets Manager fallback** — they are read only from the environment (Lambda env vars from `config.json`, or the `chalice local` injection). They must always be set to real values, or the SQS consumer and bronze storage will break: an empty `S3_BRONZE_BUCKET` raises a clear `ValueError` on first use.

5. **Start the local backend server:**
   ```bash
   chalice local --port 8000
   ```
    *Your API will now be running and accessible at `http://127.0.0.1:8000` (e.g. the `/skin-data/items` endpoint).*

### Local AWS Credentials (bronze S3)

`chalice local` runs with **your laptop's AWS credentials** (the default credential chain: `~/.aws/credentials`, SSO, or an assumed role). Do not put AWS access keys in `.env` or any config file.

Bronze-layer jobs write raw API responses to S3, so local runs of the full pipeline need:

- `s3:PutObject` and `s3:GetObject` on the **dev bucket only** (`arn:aws:s3:::skinsense-raw-data-dev/*`).

Example minimal IAM policy for a local development user:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:GetObject"],
      "Resource": "arn:aws:s3:::skinsense-raw-data-dev/*"
    }
  ]
}
```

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

This shows the production host, asks for confirmation, runs `alembic upgrade head` (using `DB_URL` from `backend/.env`), and prints the landed revision via `alembic current`.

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

3. **Configure Environment Variables (Optional):**
   By default, the frontend attempts to contact the Chalice local backend on port `8000`. You can explicitly set this using an `.env` file or environment variable if you host the backend elsewhere:
   ```env
   VITE_API_URL=http://127.0.0.1:8000
   # Show the ⚙️ admin toggle (UI only; the backend enforces auth either way)
   VITE_ENABLE_ADMIN=true
   ```

4. **Launch the Vite development server:**
   ```bash
   npm run dev
   ```
   *The application will launch automatically in your browser at `http://localhost:3000`.* The port is pinned in `vite.config.js` because it must match the dev stage's `ALLOWED_ORIGIN` (`http://localhost:3000`) in `backend/.chalice/config.json`. Use `localhost`, not `127.0.0.1`: CORS compares the exact origin.

---

## 🔐 Admin Login (Cognito)

The admin panel (event triggers + logs) sits behind a Cognito login. The public dashboard needs no login and never loads Amplify.

### How it works

1. **Toggle (UI only).** `VITE_ENABLE_ADMIN=true` shows the ⚙️ button. It only hides UI; real protection is on the backend.
2. **Lazy chunk.** Opening the panel lazy-loads `frontend/src/admin/AdminRoot.jsx` (Amplify + Amplify UI live in that separate chunk, not in the dashboard bundle).
3. **Runtime config.** The chunk calls the public `GET /config`, which returns `cognito_user_pool_id` and `cognito_client_id`, and runs `Amplify.configure(...)` once. **No Amplify CLI, no `amplify/` folder, no `aws-exports.js`, and no build-time Cognito env vars**: each stage's IDs come from its own backend.
4. **Login.** `<Authenticator hideSignUp loginMechanisms={['email']}>` shows the sign-in form (email + password, no sign-up). First-login forced password change and "Forgot your password?" are handled by the Authenticator.
5. **Authenticated requests.** `frontend/src/api/adminFetch.js` sends `Authorization: Bearer <ID token>` on `GET /logs` and `POST /events/sync`. The **ID token** is used because it carries `cognito:groups`, and the API Gateway authorizer has no OAuth scopes configured. Public calls (`/skin-data/items`, `/config`) are sent without a token.
6. **Backend check.** API Gateway's Cognito authorizer validates the token, then `require_admin_group` (`backend/chalicelib/routes/access.py`) checks for the `admin` group.

| Status | Meaning | Frontend behaviour |
|---|---|---|
| **401** | Token missing, invalid or expired (rejected by API Gateway before the Lambda runs) | Signs out and returns to the login form with "Your session has expired" |
| **403** | Valid token, but the user isn't in the `admin` group | Shows "Your account isn't in the admin group" plus a sign-out button; no retries |
| other | Backend error | Shows the backend's `message` field |

> **Deployed 401s and CORS:** API Gateway's own authorizer responses don't carry CORS headers (Chalice doesn't configure gateway responses), so the browser reports a deployed 401 as a network error, not a status. `adminFetch` handles the common case (an expired session that can't be refreshed) as a 401 locally before sending anything. Any other network failure is shown as "Couldn't reach the API".
>
> **`chalice local` doesn't verify tokens:** it decodes the JWT without checking the signature or expiry, and it never returns 401. A request with no token reaches the handler without claims and gets a 403. Test the 401 path against a deployed stage.

### Adding an admin

1. In the AWS console → **Cognito** → the stage's user pool → **Users** → **Create user**. Enter their email, choose **Send an email invitation** (or set a temporary password), and mark the email as verified.
2. Open the user → **Group memberships** → **Add user to group** → `admin`.
3. The user signs in with the temporary password. The Authenticator then makes them set a new one (the user starts in `FORCE_CHANGE_PASSWORD`).

A user who isn't in `admin` can sign in but gets the 403 message. Self sign-up is hidden in the UI. It must also be disabled on the pool ("Only allow administrators to create users"), because hiding the form doesn't stop direct API calls.

The app client must be a **public client (no client secret)** with `ALLOW_USER_SRP_AUTH` and `ALLOW_REFRESH_TOKEN_AUTH`. Browser apps can't keep a secret, and Amplify can't sign in with a client that has one.

### Deploy note

`build_admin_authorizer()` runs **at import time** (from `register_all_routes`), so `chalice deploy` (and `chalice local`) must be able to resolve `COGNITO_USER_POOL_ID`: either as an env var in `.chalice/config.json` for the stage, or through AWS credentials that can read the stage's secret (`SECRETS_SECRET_NAME`). If it can't, the deploy fails with a `RuntimeError`. **This is intentional:** deploying admin routes without an authorizer would leave them unprotected. `AWS_ACCOUNT_ID` must be set for the same reason.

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

The **`once_daily`** schedule (06:00 UTC; currently **disabled** with `enabled=False`, so runs are manual only) dispatches `load_market_csgo` (listing details → item master → listings), `load_skinport` (item master → listings) and `load_csfloat` (listings → listing details for tracked items). Connection tests are manual-only.

The `sqs-consumer` Lambda runs one manager at a time (reserved concurrency 1), so no two datasources write silver at once. Within a manager, jobs run in order; a failed job marks the rest `Skipped` and fails the manager, while other managers still run. Managers, jobs and operations each end `Completed` or `Failed` with an error message; an event only records what fired, and its status is derived from its managers. Failures are never re-raised to SQS (no automatic retries); re-run from the admin panel or `POST /events/sync`. Silver rows carry `ins_op_id`/`upd_op_id` lineage back to the `bronze_load` operation. See [docs/pipeline.md](docs/pipeline.md) for the full model.

### 📡 REST API Endpoints
Access levels are declared in `ROUTE_ACCESS` (`backend/chalicelib/routes/access.py`). Admin routes need a Cognito ID token for a user in the `admin` group (see [Admin Login](#-admin-login-cognito)).

- **`GET /skin-data/items`** (public) — returns the current item master list from the database.
- **`POST /events/sync`** (admin) — starts a manual run (returns `202` with the `event_id`). The body names exactly one of a schedule, a manager or a job:
  ```json
  {"schedule": "once_daily"}
  {"manager": "load_skinport"}
  {"job": "csfloat_item_listing_details", "params": {"market_hash_names": ["AWP | Asiimov (Field-Tested)"]}}
  ```
  Only a job takes `params`; it runs inside a one-job manager named `manual_<job>`. Without `market_hash_names`, both listing-details jobs use every item with `item_master.track_listings = true` (for market.csgo.com the names narrow the silver load; the full export always lands in bronze, JSON + Parquet).
- **`GET /logs`** (admin) — returns the 50 most recent events, each with its managers, their jobs and the jobs' operations nested (`{"events": [...]}`). Each event's `status` is derived from its managers.
- **`GET /config`** (public) — returns frontend auth configuration (Cognito user pool and app client IDs — public identifiers).

### 📦 Listing-Level Data (S3 bronze + Neon silver)
Listing details (per-listing price, float, paint seed/index, StatTrak™/Souvenir flags) are pulled per item for both **CSFloat** (`csfloat_item_listing_details`) and **market.csgo.com** (`market_csgo_item_listing_details`). CSFloat paginates its `/listings` endpoint per item; market.csgo.com's by-item search endpoint carries no float data, so its job downloads the full export (all chunks) to S3 bronze — one gzipped JSON object per API file under `market_csgo/item_listing_details/<op_id>/` — and the silver transform reads back only the tracked (or requested) items. The same bronze load also writes the whole snapshot as **one Parquet file** sorted by `market_hash_name` under `market_csgo/item_listing_details_parquet/snapshot_date=<YYYY-MM-DD>/<op_id>.parquet`, so history across snapshots can be queried directly (e.g. DuckDB `read_parquet('s3://<bucket>/market_csgo/item_listing_details_parquet/*/*.parquet', hive_partitioning = true, union_by_name = true)`). The silver transform reads only this Parquet file, decoding just the row groups that hold tracked names; an operation with no Parquet file fails its silver stage. The JSON stays the source of truth; the Parquet copy can be rebuilt from it. Both sources upsert into the shared `skinsense.item_listing_detail` table (keyed on `datasource_id` + listing identity). **Silver prices are stored in dollars** for every datasource (CSFloat cents and market.csgo.com mills are converted on load; bronze keeps the raw native units).

### 🎨 Minimalist Frontend UI Theme
- **Dual Theme Support:** Fully reactive Dark & Light mode using standard CSS custom property injection. Responsive buttons allow quick toggle on top header.
- **Search & Sort Logic:** In-memory, highly-efficient filtering of items as you type, with select controls to sort prices ascending/descending or alphabetical.

