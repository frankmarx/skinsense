# Skinsense

Skinsense collects Counter-Strike 2 skin market data from CSFloat, Skinport and market.csgo.com so prices and listings can be compared across marketplaces. [What we collect, in plain terms.](docs/business/data-coverage.md)

## Documentation

| Reader | Doc | What's in it |
|---|---|---|
| Developer | [Development](docs/development.md) | Setup, migrations, adding a feed, deployment, step by step |
| Developer | [Testing](docs/testing.md) | Running the tests and writing new ones |
| Developer | [Integrations](docs/integrations/) | AWS (including Cognito), Neon, each marketplace API and the skin catalog |
| Developer | [Flows](docs/flows/) | A pipeline run, the item master sync, a sign-in and accounts, traced step by step |
| Developer | [Reference](docs/reference/) | API, schema, jobs, configuration, inventory and home page data, change checklists, glossary |
| Everyone | [Business](docs/business/) | What data we collect and what's next, without code |

## How it works

An EventBridge schedule triggers a scheduler Lambda, which queues one SQS message per manager (an ordered group of jobs, usually one per marketplace). A consumer Lambda takes one message at a time and runs each job's three stages: extract from the marketplace API, save the raw response to S3 (bronze), and transform it into normalized tables in Neon PostgreSQL (silver). Every step is logged to Postgres.

The React frontend signs users in with Cognito and calls a Chalice API behind API Gateway, which reads from Postgres and lets admins start runs manually and watch them on the pipeline health page.

[Architecture diagram](docs/architecture.html) (open in a browser).

## Design decisions

- **One ETL contract.** Every feed subclasses `FeedETL` (extract, bronze_load, silver_transform), and one generic runner executes any of them.
- **Orchestration as data.** Jobs, managers and schedules are declarations, so a new feed needs an ETL class and a few entries, not new handlers.
- **Fail fast.** Definitions and route access levels are validated at import time, so a bad config fails the deploy.
- **Replayable transforms.** Silver reads its input from bronze by operation ID, never from memory, so any transform can be re-run.
- **Idempotent runs.** Duplicate EventBridge and SQS deliveries are detected, and upserts only write rows that changed, stamping lineage IDs.
- **Observable.** Each run is logged as event, manager, job and operation, every row committed on its own so it survives a crash, and shown on the pipeline health page.

## Project structure

```text
skinsense/
├── docs/                   # Documentation (see the table above)
├── backend/                # AWS Chalice app (Python)
│   ├── app.py              # Entry point: Lambdas and route registration
│   ├── .chalice/           # Per-stage config and IAM policies
│   ├── chalicelib/
│   │   ├── orchestration/  # Definitions, enqueue, SQS consumer, runner, run logging
│   │   ├── etl/            # FeedETL base class and one ETL per feed
│   │   ├── connectors/     # Marketplace API clients and schemas
│   │   ├── storage/        # S3 bronze helpers (JSON, Parquet)
│   │   ├── models/         # SQLAlchemy models (silver, run logs, accounts)
│   │   ├── accounts/       # Account rows for Cognito users
│   │   ├── routes/         # API routes and access policy
│   │   ├── utils/          # Config and CloudWatch helpers
│   │   └── tests/          # pytest suite
│   ├── migrations/         # Alembic migrations
│   └── dev-scripts/        # Manual dispatch, local test DB and API Gateway scripts
└── frontend/               # Vite + React app
    └── src/
        ├── auth/           # Cognito calls and the signed-in user
        ├── account/        # The signed-in user's account row and settings
        ├── theme/          # Night mode
        ├── api/            # Authenticated fetch helper
        ├── pages/          # Account, settings and Control Center pages
        ├── hooks/          # Shared hooks
        ├── filters/        # Checkbox filter tree, for any list of items
        ├── home/           # Home page cards (mock JSON for now)
        ├── inventory/      # The user's inventory (mock JSON for now)
        ├── admin/          # Control Center (admins only)
        ├── pipeline/       # Pipeline health page
        └── components/     # Shared components
```

To run it locally or deploy it, start with [docs/development.md](docs/development.md).
