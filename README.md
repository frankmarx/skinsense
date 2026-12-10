# Skinsense

Skinsense collects Counter-Strike 2 skin market data from CSFloat, Skinport and market.csgo.com so prices and listings can be compared across marketplaces. Scheduled jobs pull each marketplace's API, store the raw responses in S3 (bronze) and load normalized rows into Neon PostgreSQL (silver). A React frontend behind Cognito login shows the data and gives admins run controls and a pipeline health page.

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

The consumer runs one manager at a time. Failed jobs are logged and re-run manually from the admin console. See [docs/pipeline.md](docs/pipeline.md) for the full run model.

## Design decisions

- **One ETL contract.** Every feed subclasses `FeedETL` (extract → bronze_load → silver_transform), and one generic runner executes any of them. (`etl/feed_etl.py`, `orchestration/runner.py`)
- **Orchestration as data.** Jobs, managers and schedules are declarations, so a new feed needs an ETL class and a few entries, not new handlers. (`orchestration/definitions.py`)
- **Fail fast.** Definitions and route access levels are validated at import time, so a bad config fails the deploy. (`orchestration/runner.py`, `routes/access.py`)
- **Replayable transforms.** Silver reads its input from bronze by operation ID, never from memory. (`storage/bronze_s3.py`)
- **Idempotent runs.** Duplicate EventBridge and SQS deliveries are detected, and upserts only write rows that changed (`IS DISTINCT FROM`), stamping `ins_op_id`/`upd_op_id` for lineage. (`etl/shared/upsert.py`, `orchestration/run_logger.py`)
- **Observable.** Each run is logged as event → manager → job → operation, every row committed on its own so it survives a crash, and shown on the pipeline health page. (`orchestration/run_logger.py`, `frontend/src/pipeline/`)

Backend paths are relative to `backend/chalicelib/`.

## Project structure

```text
skinsense/
├── docs/                   # Pipeline, datasources, API, auth and deployment references
├── backend/                # AWS Chalice app (Python)
│   ├── app.py              # Entry point: Lambdas and route registration
│   ├── .chalice/           # Per-stage config and IAM policies
│   ├── chalicelib/
│   │   ├── orchestration/  # Definitions, enqueue, SQS consumer, runner, run logging
│   │   ├── etl/            # FeedETL base class and one ETL per feed
│   │   ├── connectors/     # Marketplace API clients and schemas
│   │   ├── storage/        # S3 bronze helpers (JSON, Parquet)
│   │   ├── models/         # SQLAlchemy models (silver and run logs)
│   │   ├── routes/         # API routes and access policy
│   │   ├── utils/          # Config and CloudWatch helpers
│   │   └── tests/          # pytest suite
│   ├── migrations/         # Alembic migrations
│   └── dev-scripts/        # Manual dispatch and API Gateway setup scripts
└── frontend/               # Vite + React app
    └── src/
        ├── auth/           # Cognito login gate
        ├── api/            # Authenticated fetch helper
        ├── pages/          # Dashboard and admin pages
        ├── admin/          # Admin console (admins only)
        ├── pipeline/       # Pipeline health page
        └── components/     # Shared components
```

## Development setup

### Prerequisites

- Python 3.11 (the deployed Lambdas and the pyarrow layer use 3.11)
- Node.js 18+ and npm
- AWS credentials on your machine (`~/.aws/credentials`, SSO or an assumed role), region `us-east-1` unless `AWS_REGION` is set. Never put AWS keys in `.env` or any config file.
- Access to the Neon project (dev/test branch)

### 1. AWS permissions for local runs

Your AWS user or role needs read access to the dev secret and read/write access to the dev bronze bucket:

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

Only whoever applies production migrations also needs `GetSecretValue` on `skinsense/production/config`.

### 2. Backend

```bash
cd backend
python3 -m venv venv
source venv/bin/activate          # Windows: .\venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
```

Leave the values in `.env` blank. `chalice local` runs the `dev` stage from `.chalice/config.json`, and blank credentials are read from the `skinsense/dev/config` secret. Fill a value in only to override it locally (for example, a different `DB_URL`).

Start the API:

```bash
chalice local --port 8000
```

The API is at `http://127.0.0.1:8000` (try `/config`). Local runs use the dev database and dev SQS queue, so "Run now" in the admin console starts real dev runs.

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` (use `localhost`, not `127.0.0.1`; it must match the dev stage's `ALLOWED_ORIGIN`). The frontend calls `http://127.0.0.1:8000` by default; to point it elsewhere, create `frontend/.env`:

```env
VITE_API_URL=http://127.0.0.1:8000
```

Sign in with a Cognito user from the dev user pool (see [Adding a user or admin](#adding-a-user-or-admin)).

### 4. Tests

```bash
cd backend
cp chalicelib/tests/.env.test.example chalicelib/tests/.env.test
```

Set `DB_URL` in `.env.test` to the Neon test branch (and `CSFLOAT_API_KEY` for the live CSFloat tests), then run:

```bash
./venv/bin/python -m pytest chalicelib/tests -v
```

The suite has 153 tests. S3 is mocked with moto, so tests need no AWS credentials. Tests don't create or truncate tables; they read the schema from the branch.

### 5. Database migrations

After changing a model in `backend/chalicelib/models/`, from `backend/`:

1. Run `make update-test-database`, enter a migration message, and check the printed target host is the test branch.
2. Run the tests.
3. If the model needs more changes, don't stack a second draft:
   1. Delete the draft from `backend/migrations/versions/`.
   2. Reset the Neon test branch from `main` in the Neon dashboard.
   3. Edit the model and run `make update-test-database` again.

Manual equivalent:

```bash
DB_URL='<branch-url>' ./venv/bin/alembic revision --autogenerate -m "description"
DB_URL='<branch-url>' ./venv/bin/alembic upgrade head
```

## Deployment

The backend deploys with Chalice to two stages, `dev` and `prod`, configured in `backend/.chalice/config.json`. Run everything from `backend/` with the Python 3.11 venv active.

### 1. Check stage configuration

Each stage needs these set in `.chalice/config.json`:

| Variable | Value |
|---|---|
| `SECRETS_SECRET_NAME` | `skinsense/dev/config` or `skinsense/production/config` |
| `DB_URL`, `CSFLOAT_API_KEY`, `MARKET_CSGO_API_KEY` | `""` (read from the stage's secret) |
| `COGNITO_USER_POOL_ID`, `COGNITO_CLIENT_ID` | The stage's user pool and app client |
| `AWS_ACCOUNT_ID` | The AWS account (used to build the Cognito authorizer ARN) |
| `SQS_QUEUE_NAME`, `SQS_QUEUE_URL` | The stage's job queue |
| `S3_BRONZE_BUCKET` | `skinsense-raw-data-dev` or `skinsense-raw-data` |
| `ALLOWED_ORIGIN` | The frontend's exact origin (dev: `http://localhost:3000`) |
| `ENABLED_SCHEDULES` | Comma-separated `SCHEDULES` names to create rules for (dev: `once_daily`, prod: empty) |

The stage's Secrets Manager secret holds only `DB_URL`, `CSFLOAT_API_KEY` and `MARKET_CSGO_API_KEY`. `SQS_*` and `S3_BRONZE_BUCKET` have no secret fallback and must be real values. The deploy fails if `COGNITO_USER_POOL_ID` or `AWS_ACCOUNT_ID` is missing.

The SQS queue's visibility timeout must be at least 900 seconds (the consumer's timeout).

### 2. Apply pending migrations

```bash
make update-prod-database
```

This shows the production host, asks for confirmation, runs `alembic upgrade head` against the production secret's `DB_URL`, and prints the result of `alembic current`. A `DB_URL` in `backend/.env` overrides the secret, so clear it first. If you're applying migration `d2b8f6a4c9e7`, deploy the backend right after: it recreates the run-log tables (purging their history).

### 3. Deploy

```bash
make deploy-dev
make deploy-prod
```

Each target runs `chalice deploy --stage <stage>`, then `dev-scripts/apply-api-throttling.py` and `dev-scripts/apply-gateway-responses.py` to re-apply the API Gateway throttling and CORS gateway responses that Chalice resets. It creates or updates:

- `skinsense-backend-<stage>-scheduler_<schedule>`: one Lambda and EventBridge rule per enabled schedule
- `skinsense-backend-<stage>-sqs-consumer`: the consumer Lambda (`batch_size=1`, reserved concurrency 1, 900 s timeout, 2048 MB, AWS SDK for pandas layer)
- `skinsense-backend-<stage>`: the API Lambda, behind API Gateway

### 4. Verify

```bash
aws lambda get-function-configuration --function-name skinsense-backend-dev-sqs-consumer \
  --query '[Runtime,MemorySize,Layers[].Arn]'
```

Then start a run from the admin console (or `venv/bin/python dev-scripts/aws-dev.py --stage <stage> <schedule|manager|job>`) and check it on the pipeline health page.

### Upgrading the pyarrow layer

The consumer gets pyarrow from the `AWSSDKPandas-Python311` layer, pinned in `.chalice/config.json` for both stages. To upgrade:

1. Find the latest version in the [AWS SDK for pandas layer docs](https://aws-sdk-pandas.readthedocs.io/en/stable/layers.html).
2. Update the layer ARN in both stages.
3. Deploy to dev and run the `load_market_csgo` manager.
4. Deploy to prod.

If the Python runtime changes, switch to the matching layer (e.g. `AWSSDKPandas-Python312`). Keep `import pyarrow` inside functions in `chalicelib/storage/bronze_parquet.py`: only the consumer has the layer.

### Adding a user or admin

1. AWS console → Cognito → the stage's user pool → Users → Create user. Enter the email, send an invitation (or set a temporary password) and mark the email verified.
2. For an admin, open the user → Group memberships → Add user to group → `admin`.
3. The user signs in and sets a new password.

The user pool must have self sign-up disabled ("Only allow administrators to create users"). The app client must be a public client (no secret) with `ALLOW_USER_SRP_AUTH` and `ALLOW_REFRESH_TOKEN_AUTH`.

## Further reading

- [docs/pipeline.md](docs/pipeline.md): events, managers, jobs, operations, statuses and lineage
- [docs/skinsense_datasources.md](docs/skinsense_datasources.md): what each feed ingests and where it lands
- [docs/adding_datasource.md](docs/adding_datasource.md): adding a marketplace or feed
- [docs/api.md](docs/api.md): REST endpoints
- [docs/auth.md](docs/auth.md): Cognito login and access levels
