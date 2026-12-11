"""
Checks the per-stage Chalice config and IAM policies (.chalice/).

Locally the code runs with your own AWS credentials, so a missing
permission only shows up in the deployed Lambdas.
"""
import json
import os

import pytest

CHALICE_DIR = os.path.join(os.path.dirname(__file__), '..', '..', '.chalice')


def _stage_policy(stage: str) -> tuple[dict, dict]:
    """The stage's config.json entry and its IAM policy."""
    with open(os.path.join(CHALICE_DIR, 'config.json')) as f:
        config = json.load(f)['stages'][stage]
    # Chalice's default policy file name when a stage sets none.
    policy_file = config.get('iam_policy_file', f'policy-{stage}.json')
    with open(os.path.join(CHALICE_DIR, policy_file)) as f:
        return config, json.load(f)


def _allowed(policy: dict, action: str, resource: str) -> bool:
    for statement in policy['Statement']:
        actions = statement['Action']
        resources = statement['Resource']
        actions = [actions] if isinstance(actions, str) else actions
        resources = [resources] if isinstance(resources, str) else resources
        if statement['Effect'] == 'Allow' and action in actions and resource in resources:
            return True
    return False


@pytest.mark.parametrize('stage', ['dev', 'prod'])
def test_bronze_bucket_can_be_listed(stage):
    """
    latest_bronze_parquet and list_bronze_prefix call ListObjectsV2, which
    needs s3:ListBucket on the bucket itself (not its objects). Without it
    the scheduled market_csgo_item_master job fails with AccessDenied.
    """
    config, policy = _stage_policy(stage)
    bucket = config['environment_variables']['S3_BRONZE_BUCKET']
    assert _allowed(policy, 's3:ListBucket', f'arn:aws:s3:::{bucket}')


# Per-function settings Chalice reads under lambda_functions.<name>. Chalice
# ignores any other key without a warning: "timeout"/"memory_size" once left
# sqs-consumer on the 60 s / 128 MB defaults.
CHALICE_FUNCTION_KEYS = {
    'autogen_policy', 'environment_variables', 'iam_policy_file',
    'iam_role_arn', 'lambda_ephemeral_storage', 'lambda_memory_size',
    'lambda_timeout', 'layers', 'log_retention_in_days', 'manage_iam_role',
    'reserved_concurrency', 'security_group_ids', 'subnet_ids', 'tags', 'xray',
}


@pytest.mark.parametrize('stage', ['dev', 'prod'])
def test_lambda_function_settings_are_chalice_keys(stage):
    config, _ = _stage_policy(stage)
    for name, settings in config.get('lambda_functions', {}).items():
        unknown = set(settings) - CHALICE_FUNCTION_KEYS
        assert not unknown, f"{stage}.{name}: Chalice ignores {sorted(unknown)}"


@pytest.mark.parametrize('stage', ['dev', 'prod'])
def test_sqs_consumer_timeout_and_memory(stage):
    config, _ = _stage_policy(stage)
    consumer = config['lambda_functions']['sqs-consumer']
    assert consumer['lambda_timeout'] == 900
    assert consumer['lambda_memory_size'] == 2048


@pytest.mark.parametrize('stage', ['dev', 'prod'])
def test_api_can_read_the_consumer_logs(stage):
    """
    GET /logs/managers/{manager_id} (the health page's live logs) calls
    GetLogEvents on the sqs-consumer's log streams. Without this the route
    returns 502 AccessDenied in the deployed API Lambda.
    """
    config, policy = _stage_policy(stage)
    account = config['environment_variables']['AWS_ACCOUNT_ID']
    with open(os.path.join(CHALICE_DIR, 'config.json')) as f:
        app_name = json.load(f)['app_name']
    group = f'/aws/lambda/{app_name}-{stage}-sqs-consumer'
    assert _allowed(policy, 'logs:GetLogEvents', f'arn:aws:logs:us-east-1:{account}:log-group:{group}:*')
def test_parquet_codec_is_in_the_lambda_layer():
    """
    The AWS SDK for pandas layer's pyarrow is built without zstd, so bronze
    Parquet must use a codec it has (snappy) or sqs-consumer fails writing it.
    """
    from chalicelib.storage.bronze_parquet import DEFAULT_COMPRESSION
    assert DEFAULT_COMPRESSION == 'snappy'
