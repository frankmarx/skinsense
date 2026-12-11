"""
Checks the per-stage IAM policies (.chalice/) grant what the Lambdas call.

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
