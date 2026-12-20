# Configuration

Every environment variable, where its value comes from, and how local runs override it. Getters are in `backend/chalicelib/utils/config.py`.

## Stage variables

Set per stage in `backend/.chalice/config.json`:

| Variable | Value |
|---|---|
| `SECRETS_SECRET_NAME` | `skinsense/dev/config` or `skinsense/production/config` |
| `DB_URL`, `CSFLOAT_API_KEY`, `MARKET_CSGO_API_KEY` | `""` (read from the stage's secret) |
| `COGNITO_USER_POOL_ID`, `COGNITO_CLIENT_ID` | The stage's user pool and app client ([integrations/aws.md](../integrations/aws.md#cognito)) |
| `AWS_ACCOUNT_ID` | The AWS account (used to build the Cognito authorizer ARN) |
| `SQS_QUEUE_NAME`, `SQS_QUEUE_URL` | The stage's job queue |
| `S3_BRONZE_BUCKET` | `skinsense-raw-data-dev` or `skinsense-raw-data` |
| `ALLOWED_ORIGIN` | The frontend's exact origin (dev: `http://localhost:3000`) |
| `ENABLED_SCHEDULES` | Comma-separated schedule names to create rules for (dev: `once_daily`, prod: empty) |

- **Secrets** (`DB_URL`, `CSFLOAT_API_KEY`, `MARKET_CSGO_API_KEY`) fall back to the stage's Secrets Manager secret when blank. The secret holds only these three.
- **Everything else** has no secret fallback and must be a real value. `COGNITO_USER_POOL_ID` and `AWS_ACCOUNT_ID` fail the deploy when missing; new non-secret getters should raise when empty.

## Local overrides

- `backend/.env` (from `.env.example`): leave blank to use the dev secret; a value here overrides it. A `DB_URL` here also overrides the dev and prod secrets for `make update-dev-database` and `make update-prod-database`, so clear it before running those. Tests ignore it.
- `backend/chalicelib/tests/.env.test`: `CSFLOAT_API_KEY`, for the live API tests ([testing.md](../testing.md#live-api-tests)).
- `frontend/.env`: `VITE_API_URL`, the API base URL (default `http://127.0.0.1:8000`).

Adding a variable: [checklists.md](checklists.md#new-environment-variable).
