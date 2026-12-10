# Architecture

How Skinsense's pieces fit together, and the main design decisions behind them. For the run model in detail (statuses, ordering, lineage), see [pipeline.md](pipeline.md).

## Overview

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

The consumer runs one manager at a time. Failed jobs are logged and re-run manually from the admin console. See [pipeline.md](pipeline.md) for the full run model.

## Design decisions

- **One ETL contract.** Every feed subclasses `FeedETL` (extract → bronze_load → silver_transform), and one generic runner executes any of them. (`etl/feed_etl.py`, `orchestration/runner.py`)
- **Orchestration as data.** Jobs, managers and schedules are declarations, so a new feed needs an ETL class and a few entries, not new handlers. (`orchestration/definitions.py`)
- **Fail fast.** Definitions and route access levels are validated at import time, so a bad config fails the deploy. (`orchestration/runner.py`, `routes/access.py`)
- **Replayable transforms.** Silver reads its input from bronze by operation ID, never from memory. (`storage/bronze_s3.py`)
- **Idempotent runs.** Duplicate EventBridge and SQS deliveries are detected, and upserts only write rows that changed (`IS DISTINCT FROM`), stamping `ins_op_id`/`upd_op_id` for lineage. (`etl/shared/upsert.py`, `orchestration/run_logger.py`)
- **Observable.** Each run is logged as event → manager → job → operation, every row committed on its own so it survives a crash, and shown on the pipeline health page. (`orchestration/run_logger.py`, `frontend/src/pipeline/`)

Backend paths are relative to `backend/chalicelib/`.
