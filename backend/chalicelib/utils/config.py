import os
import json
import logging
import boto3
from functools import lru_cache
from botocore.exceptions import ClientError

logger = logging.getLogger('chalice')

# Secret name per stage. Each stage's config.json declares which secret its
# Lambdas read via SECRETS_SECRET_NAME so dev never resolves the production
# secret (and its database) by accident. Prod keeps the original name.
PRODUCTION_SECRET_NAME = "skinsense/production/config"
DEV_SECRET_NAME = "skinsense/dev/config"

# Per-stage CORS origin for the API. Prod ships with a placeholder that
# must be replaced once the frontend is hosted (a loud warning is logged
# at startup while it is still the placeholder).
ALLOWED_ORIGIN_PLACEHOLDER = "REPLACE_WITH_FRONTEND_ORIGIN"
DEFAULT_ALLOWED_ORIGIN = "http://localhost:3000"


@lru_cache(maxsize=1)
def get_secrets():
    region_name = os.environ.get('AWS_REGION', 'us-east-1')

    session = boto3.session.Session()
    client = session.client(
        service_name='secretsmanager',
        region_name=region_name
    )

    try:
        response = client.get_secret_value(SecretId=get_secret_name())
    except ClientError as e:
        logger.error(f"Error fetching secrets: {e}")
        raise e

    return json.loads(response['SecretString'])


def get_secret_name():
    """
    Returns the Secrets Manager secret name this stage reads.

    Read only from the SECRETS_SECRET_NAME environment variable (set per
    stage in .chalice/config.json); there is deliberately no fallback to a
    default secret so a stage can never silently read another stage's
    secret (previously every stage fell back to the production secret).

    Returns:
        str: The secret name, e.g. 'skinsense/dev/config'.

    Raises:
        ValueError: If SECRETS_SECRET_NAME is not set or is empty.
    """
    name = os.environ.get('SECRETS_SECRET_NAME')
    if not name:
        raise ValueError(
            "SECRETS_SECRET_NAME is not set. Each stage must declare the "
            "secret it reads in .chalice/config.json (dev: "
            "'skinsense/dev/config', prod: 'skinsense/production/config')."
        )
    return name


def get_allowed_origin():
    """
    Returns the single browser origin allowed by CORS for this stage.

    Read from the ALLOWED_ORIGIN environment variable (set per stage in
    .chalice/config.json). Defaults to the local dev origin when unset
    (e.g. plain `chalice local` without config injection) — never '*'.
    """
    return os.environ.get('ALLOWED_ORIGIN') or DEFAULT_ALLOWED_ORIGIN


def get_aws_account_id():
    """
    Returns the AWS account ID for this stage (non-secret identifier).

    Read from the AWS_ACCOUNT_ID environment variable (set per stage in
    .chalice/config.json); used to build resource ARNs such as the Cognito
    user pool ARN for the admin authorizer.
    """
    return os.environ.get('AWS_ACCOUNT_ID')


def get_db_url():
    return os.environ.get('DB_URL') or get_secrets().get('DB_URL')

def get_cognito_client_id():
    return os.environ.get('COGNITO_CLIENT_ID') or get_secrets().get('COGNITO_CLIENT_ID')

def get_cognito_user_pool_id():
    return os.environ.get('COGNITO_USER_POOL_ID') or get_secrets().get('COGNITO_USER_POOL_ID')

def get_csfloat_api_key():
    return os.environ.get('CSFLOAT_API_KEY') or get_secrets().get('CSFLOAT_API_KEY')

def get_market_csgo_api_key():
    return os.environ.get('MARKET_CSGO_API_KEY') or get_secrets().get('MARKET_CSGO_API_KEY')

def get_enabled_schedules() -> tuple[str, ...]:
    """
    The SCHEDULES that get an EventBridge rule in this stage: the
    comma-separated ENABLED_SCHEDULES environment variable (set per stage
    in .chalice/config.json). Unset or empty means none (manual runs only).
    """
    raw = os.environ.get('ENABLED_SCHEDULES') or ''
    return tuple(name.strip() for name in raw.split(',') if name.strip())

def get_sqs_queue_url():
    return os.environ.get('SQS_QUEUE_URL')

def get_sqs_queue_name():
    return os.environ.get('SQS_QUEUE_NAME')

def get_s3_bronze_bucket():
    """
    Returns the S3 bucket used for bronze-layer raw API responses.

    Non-secret, stage-specific resource identifier (like the SQS_* settings):
    read only from the environment, with no Secrets Manager fallback. An
    unset or empty value is a configuration error, not something to silently
    default past.

    Returns:
        str: The bucket name, e.g. 'skinsense-raw-data-dev'.

    Raises:
        ValueError: If S3_BRONZE_BUCKET is not set or is empty.
    """
    bucket = os.environ.get('S3_BRONZE_BUCKET')
    if not bucket:
        raise ValueError(
            "S3_BRONZE_BUCKET is not set. Configure it for this stage "
            "(e.g. 'skinsense-raw-data-dev' in .chalice/config.json or .env)."
        )
    return bucket
