import os
import json
import boto3
from functools import lru_cache
from botocore.exceptions import ClientError

SECRET_NAME = "skinsense/production/config"

@lru_cache(maxsize=1)
def get_secrets():
    region_name = os.environ.get('AWS_REGION', 'us-east-1')

    session = boto3.session.Session()
    client = session.client(
        service_name='secretsmanager',
        region_name=region_name
    )

    try:
        response = client.get_secret_value(SecretId=SECRET_NAME)
    except ClientError as e:
        print(f"Error fetching secrets: {e}")
        raise e

    return json.loads(response['SecretString'])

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
