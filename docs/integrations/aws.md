# AWS

Every AWS resource Skinsense uses, per stage, and the settings that matter. Region `us-east-1`. Values per stage live in `backend/.chalice/config.json`; the variables are described in [reference/configuration.md](../reference/configuration.md).

## Lambdas

`chalice deploy` creates, for each stage:

| Function | Trigger | Settings |
|---|---|---|
| `skinsense-backend-<stage>-scheduler_<schedule>` | EventBridge rule, one per enabled schedule | dispatch only |
| `skinsense-backend-<stage>-sqs-consumer` | SQS, `batch_size=1` | reserved concurrency 1, 900 s timeout, 2048 MB ([why](../flows/parquet-snapshots.md#memory)), AWS SDK for pandas layer |
| `skinsense-backend-<stage>` | API Gateway | reserved concurrency 5 |

The consumer's reserved concurrency of 1 is what keeps managers from overlapping ([flows/pipeline-run.md](../flows/pipeline-run.md#ordering-and-concurrency)). Only the consumer has the pyarrow layer; upgrading it is in [development.md](../development.md#upgrading-the-pyarrow-layer).

## EventBridge

One cron rule per schedule listed in the stage's `ENABLED_SCHEDULES`. Dev enables `once_daily`; prod enables none, so prod runs are manual. The schedules themselves are in [reference/jobs.md](../reference/jobs.md#schedules).

## SQS

| Stage | Queue |
|---|---|
| dev | `skinsense-job-queue` |
| prod | `skinsense-job-queue-prod` |

- Visibility timeout must be at least 900 seconds (the consumer's timeout).
- No automatic retry and no dead-letter queue: failures are logged and re-run manually.

## S3 (bronze)

| Stage | Bucket |
|---|---|
| dev | `skinsense-raw-data-dev` |
| prod | `skinsense-raw-data` |

Keys are `<datasource>/<feed>/<op_id>.json.gz`, or an `<op_id>/` prefix for multi-file feeds. Feed-specific layouts are in each marketplace's integration doc; the market.csgo.com Parquet copy is in [flows/parquet-snapshots.md](../flows/parquet-snapshots.md).

```bash
aws s3 ls s3://skinsense-raw-data-dev/csfloat/item_listings/
```

```python
from chalicelib.storage.bronze_s3 import bronze_key, get_bronze

records = get_bronze(bronze_key('csfloat', 'item_listings', '<op_id>'))
```

## Secrets Manager

| Stage | Secret |
|---|---|
| dev | `skinsense/dev/config` |
| prod | `skinsense/production/config` |

Each holds only `DB_URL`, `CSFLOAT_API_KEY` and `MARKET_CSGO_API_KEY`. A blank env var falls back to the secret.

## Cognito

The user pool settings the app depends on, and how to add users. How sign-in works at runtime is in [flows/sign-in.md](../flows/sign-in.md).

Each stage's pool and app client IDs are `COGNITO_USER_POOL_ID` and `COGNITO_CLIENT_ID` in `backend/.chalice/config.json`. The frontend gets them from `GET /config` and calls Cognito's API directly, so there is no Amplify, no `amplify/` folder and no build-time Cognito config.

### Required settings

- **Sign-in identifier:** email (users sign in with their email, which is also their Cognito username).
- **App client:** public (no secret), with `ALLOW_USER_PASSWORD_AUTH` (what `/sign-in` uses) and `ALLOW_REFRESH_TOKEN_AUTH`.
- **Self-registration:** on for `/sign-up` to work (Sign-up > Self-registration). While it's off, `/sign-up` shows "Sign-up is closed for now" and only admins can create users. With it on, anyone can make an account and use every `user` route.
- **`admin` group:** members get the Control Center and admin routes.

For `/sign-up` codes and `/forgot-password` to work:

- **Account recovery:** "Email only" (Sign-in experience > Account recovery), with self-service recovery on.
- **Attribute verification:** "Send email message, verify email address" (Sign-up experience > Attribute verification and user account confirmation). Without it, Cognito answers every reset request with "no registered/verified email".
- **Verified email on each user:** `email_verified` = true.

### Adding a user or admin

1. AWS console > Cognito > the stage's user pool > Users > Create user. Enter the email, send an invitation (or set a temporary password) and tick "Mark email address as verified".
2. For an admin, open the user > Group memberships > Add user to group > `admin`.
3. The user signs in and sets a new password.

A user created without a verified email can't reset their password: open the user > Edit > tick it. A user still on their temporary password (status "Force change password") can't reset either: they sign in with the temporary password first, or an admin resends the invitation.

### Deploy requirement

`build_cognito_authorizer()` runs at import time, so `chalice deploy` and `chalice local` fail with a `RuntimeError` if `COGNITO_USER_POOL_ID` or `AWS_ACCOUNT_ID` is missing. This is intentional: deploying admin and user routes without an authorizer would leave them unprotected.

## API Gateway

- Stage path `api`, Cognito authorizer on every route except `GET /config` ([flows/sign-in.md](../flows/sign-in.md)).
- Throttling: prod 5 requests/s (burst 10), dev 2 requests/s (burst 5), set by `dev-scripts/apply-api-throttling.py`.
- CORS on API Gateway's own responses (such as the authorizer's 401) is added by `dev-scripts/apply-gateway-responses.py`. Chalice resets both on every deploy, so the `make deploy-*` targets re-run them.

## CloudWatch

Lambda logs go to `/aws/lambda/<function>`. `GET /logs/managers/{manager_id}` reads the consumer's log group ([reference/api.md](../reference/api.md)).

## IAM

The Lambda policies are `backend/.chalice/dev-policy.json` and `backend/.chalice/policy-prod.json`: logs, the stage's queue, secret and bucket, and `logs:GetLogEvents` on the consumer's log group. A new permission goes in both, with a check in `tests/test_chalice_config.py`.

For local runs, your own AWS user or role needs:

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
