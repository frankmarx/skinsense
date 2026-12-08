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
        └── index.css       # Core styling & Light/Dark design variables
```

---

## ⚡ Quick Start: Backend Setup (Chalice)

The backend is built using **AWS Chalice**, which deploys your code as a set of managed AWS resources.

### Deployed AWS Resources
When you run `chalice deploy`, the following resources are created:
- **`skinsense-backend-dev-master_scheduler_twice_daily` (Lambda Function):** An orchestrator triggered by EventBridge on a twice-daily schedule, queuing batch jobs (e.g. CSFloat item listings).
- **`skinsense-backend-dev-master_scheduler_once_daily` (Lambda Function):** An orchestrator triggered by EventBridge on a once-daily schedule, queuing batch jobs (e.g. CSFloat connection test).
- **`skinsense-backend-dev-sqs-consumer` (Lambda Function):** The SQS consumer function. It pulls jobs from the queue one-by-one using `batch_size=1` and dispatches them via the command registry.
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
- **Upgrading the layer version.** The version is pinned (`:36` = AWS SDK for pandas 3.18.0). To move to a newer one, find the latest version in the [AWS SDK for pandas layer docs](https://aws-sdk-pandas.readthedocs.io/en/stable/layers.html) (or check a version number with `aws lambda get-layer-version --layer-name arn:aws:lambda:us-east-1:336392948345:layer:AWSSDKPandas-Python311 --version-number <n>`), update both stages in `config.json`, deploy to dev, and run a market.csgo event before deploying to prod.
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
   ```

4. **Launch the Vite development server:**
   ```bash
   npm run dev
   ```
   *The application will launch automatically in your browser at `http://localhost:3000`.*

---

## ⚙️ Architecture & Features

### 🕒 Scheduled Data Aggregation
EventBridge scheduled triggers (groups defined in `SCHEDULE_GROUPS`, `backend/chalicelib/orchestration/event_definitions.py`) enqueue batch jobs to an SQS queue on a recurring basis, grouped by frequency:
- **`once_daily`**: runs the CSFloat connection test each day.
- **`twice_daily`**: pulls the latest item listings from the **CSFloat API**.

A dedicated `sqs-consumer` Lambda pulls jobs from the queue one at a time (`batch_size=1`) and runs each one from its event definition (`EVENT_DEFINITIONS`), keeping each sync isolated per datasource. Every event is fully logged (`event_log_details`) with a final status (`Completed`/`Failed` plus error details), and every stage of every event is logged as its own job (`job_log_details`) with its stage (`extract`/`bronze_load`/`silver_transform`/`check`) and record counts. The consumer never re-raises failures to SQS (no automatic retries); a failed event is recorded and can be re-run manually by enqueuing a fresh event via `POST /events/sync`. See [docs/pipeline.md](docs/pipeline.md) for the full pipeline model.

### 📡 REST API Endpoints
- **`GET /skin-data/items`** — returns the current item master list from the database.
- **`POST /events/sync`** — manually queues a sync job. Accepts `{"event_type": ...}` plus an optional `params` object forwarded to the job, e.g.:
  ```json
  {
    "event_type": "etl_csfloat_item_listing_details",
    "params": { "market_hash_names": ["AWP | Asiimov (Field-Tested)"] }
  }
  ```
  The same payload works for `etl_market_csgo_item_listing_details` (params optional). Its silver load only ever includes items with `item_master.track_listings = true`; `market_hash_names` narrows that further, and omitting it loads every tracked item. The full export always lands in bronze (JSON + Parquet).
- **`GET /logs`** — returns recent job log entries.
- **`GET /config`** — returns frontend auth configuration (Cognito IDs).

### 📦 Listing-Level Data (S3 bronze + Neon silver)
Listing details (per-listing price, float, paint seed/index, StatTrak™/Souvenir flags) are pulled per item for both **CSFloat** (`etl_csfloat_item_listing_details`) and **market.csgo.com** (`etl_market_csgo_item_listing_details`). CSFloat paginates its `/listings` endpoint per item; market.csgo.com's by-item search endpoint carries no float data, so its job downloads the full export (all chunks) to S3 bronze — one gzipped JSON object per API file under `market_csgo/item_listing_details/<job_id>/` — and the silver transform reads back only the requested items. The same bronze load also writes the whole snapshot as **one Parquet file** sorted by `market_hash_name` under `market_csgo/item_listing_details_parquet/snapshot_date=<YYYY-MM-DD>/<job_id>.parquet`, so history across snapshots can be queried directly (e.g. DuckDB `read_parquet('s3://<bucket>/market_csgo/item_listing_details_parquet/*/*.parquet', hive_partitioning = true, union_by_name = true)`). The silver transform reads only this Parquet file, decoding just the row groups that hold tracked names; a job with no Parquet file fails its silver stage. The JSON stays the source of truth; the Parquet copy can be rebuilt from it. Both sources upsert into the shared `skinsense.item_listing_detail` table (keyed on `datasource_id` + listing identity). **Silver prices are stored in dollars** for every datasource (CSFloat cents and market.csgo.com mills are converted on load; bronze keeps the raw native units).

### 🎨 Minimalist Frontend UI Theme
- **Dual Theme Support:** Fully reactive Dark & Light mode using standard CSS custom property injection. Responsive buttons allow quick toggle on top header.
- **Search & Sort Logic:** In-memory, highly-efficient filtering of items as you type, with select controls to sort prices ascending/descending or alphabetical.

