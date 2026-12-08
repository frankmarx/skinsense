"""
Adds CORS headers to API Gateway's own error responses for a stage.

API Gateway answers some requests itself, before the Lambda runs: the Cognito
authorizer's 401 (UNAUTHORIZED, which falls back to DEFAULT_4XX), throttling
429s, missing-route 403s, and DEFAULT_5XX errors. Chalice doesn't configure
gateway responses, so those replies carry no Access-Control-Allow-Origin
header and the browser reports them as network errors instead of statuses.

This script sets DEFAULT_4XX and DEFAULT_5XX to send:
    Access-Control-Allow-Origin:  the stage's ALLOWED_ORIGIN (.chalice/config.json)
    Access-Control-Allow-Headers: Content-Type,Authorization
    Vary: Origin
then creates a new deployment of the API Gateway stage so they take effect.

Idempotent: put-gateway-response replaces the whole response each time.
Run it after every `chalice deploy` (the Makefile deploy targets do), because
Chalice re-imports the API definition on deploy and drops these settings.

Usage (from the backend folder):
    ./venv/bin/python dev-scripts/apply-gateway-responses.py --stage dev
    ./venv/bin/python dev-scripts/apply-gateway-responses.py --stage prod
"""
import argparse
import json
import os
import sys

import boto3

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGION = 'us-east-1'

# Must match ALLOWED_ORIGIN_PLACEHOLDER in chalicelib/utils/config.py.
ALLOWED_ORIGIN_PLACEHOLDER = 'REPLACE_WITH_FRONTEND_ORIGIN'
ALLOW_HEADERS = 'Content-Type,Authorization'
RESPONSE_TYPES = ('DEFAULT_4XX', 'DEFAULT_5XX')
# API Gateway's default body for these responses.
RESPONSE_TEMPLATE = '{"message":$context.error.messageString}'


def load_stage_config(stage: str) -> tuple[str, str]:
    """Returns (api_gateway_stage, ALLOWED_ORIGIN) from .chalice/config.json."""
    config_path = os.path.join(BASE_DIR, '.chalice', 'config.json')
    with open(config_path) as f:
        config = json.load(f)
    stage_config = config['stages'][stage]
    api_stage = stage_config.get('api_gateway_stage', 'api')
    origin = stage_config.get('environment_variables', {}).get('ALLOWED_ORIGIN', '')
    return api_stage, origin


def load_deployed_rest_api_id(stage: str) -> str | None:
    """Returns the REST API id from .chalice/deployed/<stage>.json, if any."""
    deployed_path = os.path.join(BASE_DIR, '.chalice', 'deployed', f'{stage}.json')
    if not os.path.exists(deployed_path):
        return None
    with open(deployed_path) as f:
        deployed = json.load(f)
    for resource in deployed.get('resources', []):
        if resource.get('resource_type') == 'rest_api':
            return resource.get('rest_api_id')
    return None


def find_rest_api_by_name(apigateway, stage: str) -> str | None:
    """Finds the REST API named 'skinsense-backend-<stage>' (Chalice's name)."""
    for api in apigateway.get_rest_apis(limit=500)['items']:
        if api['name'] == f'skinsense-backend-{stage}':
            return api['id']
    return None


def main():
    parser = argparse.ArgumentParser(
        description='Add CORS headers to API Gateway error responses for a Chalice stage.'
    )
    parser.add_argument('--stage', required=True, choices=['dev', 'prod'],
                        help='Chalice stage to update')
    args = parser.parse_args()

    api_stage, origin = load_stage_config(args.stage)
    if not origin or origin == ALLOWED_ORIGIN_PLACEHOLDER:
        print(
            f"WARNING: skipping gateway responses for stage '{args.stage}': "
            f"ALLOWED_ORIGIN is {origin!r}. Set it to the frontend's origin in "
            ".chalice/config.json, then re-run this script."
        )
        return

    apigateway = boto3.client('apigateway', region_name=REGION)
    rest_api_id = load_deployed_rest_api_id(args.stage) or find_rest_api_by_name(
        apigateway, args.stage
    )
    if not rest_api_id:
        print(
            f"No REST API found for stage '{args.stage}'. Run "
            f"`chalice deploy --stage {args.stage}` first."
        )
        sys.exit(1)

    # Header values are mapping expressions: static strings are single-quoted.
    response_parameters = {
        'gatewayresponse.header.Access-Control-Allow-Origin': f"'{origin}'",
        'gatewayresponse.header.Access-Control-Allow-Headers': f"'{ALLOW_HEADERS}'",
        'gatewayresponse.header.Vary': "'Origin'",
    }
    print(f"API: {rest_api_id} / {api_stage} ({args.stage}), origin {origin}")
    for response_type in RESPONSE_TYPES:
        apigateway.put_gateway_response(
            restApiId=rest_api_id,
            responseType=response_type,
            responseParameters=response_parameters,
            responseTemplates={'application/json': RESPONSE_TEMPLATE},
        )
        print(f"  {response_type}: CORS headers set")

    apigateway.create_deployment(
        restApiId=rest_api_id,
        stageName=api_stage,
        description='Apply CORS headers to gateway responses',
    )
    print(f"Deployed stage '{api_stage}' with updated gateway responses.")


if __name__ == '__main__':
    main()
