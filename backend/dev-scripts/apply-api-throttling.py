"""
Applies API Gateway stage-level throttling to a stage's REST API.

Idempotent: uses 'replace' patch operations, so re-running with the same
values is a no-op (and re-running after `chalice deploy` re-applies the
settings — Chalice itself never manages method settings, but a
`chalice delete` + redeploy recreates the API and drops them).

Reads the REST API id and stage name from .chalice/deployed/<stage>.json
(written by `chalice deploy`), falling back to looking the API up by name
(skinsense-backend-<stage>) for freshly deleted/recreated deployments.

Usage (from the backend folder):
    ./venv/bin/python dev-scripts/apply-api-throttling.py --stage dev
    ./venv/bin/python dev-scripts/apply-api-throttling.py --stage prod
"""
import argparse
import json
import os
import sys

import boto3

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Throttling per stage: rate (requests/second) and burst. These are the
# stage-wide defaults that apply to every method of the REST API.
THROTTLING = {
    'prod': {'rate': 5, 'burst': 10},
    'dev': {'rate': 2, 'burst': 5},
}

ACCOUNT_ID = '538712952225'
REGION = 'us-east-1'


def load_deployed_stage(stage: str) -> tuple[str | None, str]:
    """
    Returns (rest_api_id, api_stage) from .chalice/deployed/<stage>.json,
    or (None, api_stage) when nothing is deployed yet.
    """
    deployed_path = os.path.join(BASE_DIR, '.chalice', 'deployed', f'{stage}.json')
    rest_api_id = None
    api_stage = 'api'
    if os.path.exists(deployed_path):
        with open(deployed_path) as f:
            deployed = json.load(f)
        for resource in deployed.get('resources', []):
            if resource.get('resource_type') == 'rest_api':
                rest_api_id = resource.get('rest_api_id')
    return rest_api_id, api_stage


def load_config_api_stage(stage: str) -> str:
    """Returns the api_gateway_stage name from .chalice/config.json."""
    config_path = os.path.join(BASE_DIR, '.chalice', 'config.json')
    with open(config_path) as f:
        config = json.load(f)
    return config['stages'][stage].get('api_gateway_stage', 'api')


def find_rest_api_by_name(apigateway, stage: str) -> str | None:
    """Finds the REST API named 'skinsense-backend-<stage>' (Chalice's name)."""
    apis = apigateway.get_rest_apis(limit=500)['items']
    for api in apis:
        if api['name'] == f'skinsense-backend-{stage}':
            return api['id']
    return None


def format_throttling(stage_settings: dict) -> str:
    """Formats a methodSettings dict for printing."""
    if not stage_settings:
        return '(no method settings)'
    lines = []
    for key, settings in sorted(stage_settings.items()):
        rate = settings.get('throttlingRateLimit', '(unset)')
        burst = settings.get('throttlingBurstLimit', '(unset)')
        lines.append(f"{key}: rate={rate} req/s, burst={burst}")
    return '; '.join(lines)


def main():
    parser = argparse.ArgumentParser(
        description='Apply API Gateway stage throttling for a Chalice stage.'
    )
    parser.add_argument('--stage', required=True, choices=sorted(THROTTLING),
                        help='Chalice stage to throttle')
    args = parser.parse_args()

    target = THROTTLING[args.stage]
    apigateway = boto3.client('apigateway', region_name=REGION)

    rest_api_id, _ = load_deployed_stage(args.stage)
    if not rest_api_id:
        rest_api_id = find_rest_api_by_name(apigateway, args.stage)
    if not rest_api_id:
        print(
            f"No REST API found for stage '{args.stage}' (nothing deployed "
            "and no API named 'skinsense-backend-"
            f"{args.stage}'). Run `chalice deploy --stage {args.stage}` first."
        )
        sys.exit(1)

    api_stage = load_config_api_stage(args.stage)

    before = apigateway.get_stage(restApiId=rest_api_id, stageName=api_stage)
    print(f"Stage: {rest_api_id} / {api_stage} ({args.stage})")
    print(f"  before: {format_throttling(before.get('methodSettings', {}))}")

    apigateway.update_stage(
        restApiId=rest_api_id,
        stageName=api_stage,
        patchOperations=[
            {
                'op': 'replace',
                'path': '/*/*/throttling/rateLimit',
                'value': str(target['rate']),
            },
            {
                'op': 'replace',
                'path': '/*/*/throttling/burstLimit',
                'value': str(target['burst']),
            },
        ],
    )

    after = apigateway.get_stage(restApiId=rest_api_id, stageName=api_stage)
    print(f"  after:  {format_throttling(after.get('methodSettings', {}))}")
    print(
        f"Throttling applied for stage '{args.stage}': "
        f"rate={target['rate']} req/s, burst={target['burst']}"
    )


if __name__ == '__main__':
    main()
