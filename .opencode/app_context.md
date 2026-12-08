# SkinSense Application Context

## Overview
SkinSense aggregates CSGO skin data from various APIs ("Data Sources") into a Neon Postgres database and presents insights via a React frontend.

## Architecture
- **Backend**: Manages scheduled tasks and provides API endpoints to the frontend.
- **Frontend**: React application for displaying data insights.

## Database Model Hierarchy (Neon Postgres)
1.  **Global Models**: Shared across the application.
2.  **Silver Models**: Standardized data.
    - Mandatory column: `datasource_id`

## Data Pipeline Lifecycle
Data ingestion is managed by `FeedETL` subclasses (one per datasource endpoint, defining its extract, load and transform) located in `backend/chalicelib/etl/{datasourcename}/`. Each `FeedETL` has a `job_id` (EventBridge AWS ID).

### Pipeline Steps
1.  **Data Pulling** (`backend/chalicelib/connectors/`)
    - Fetches data from APIs.
    - Uses **Pydantic BaseModels** for schema definition.
2.  **Bronze Load** (`backend/chalicelib/storage/bronze_s3.py`)
    - Writes the raw API response verbatim (gzipped JSON) to S3, keyed by the loading job's `job_id`. Bronze has no Postgres tables.
3.  **Silver Transform**
    - Reads the bronze S3 object back using the loading job's `job_id`.
    - Transforms/cleans data into the standardized **Silver** format.
    - Inserts into Silver table with `datasource_id`.
