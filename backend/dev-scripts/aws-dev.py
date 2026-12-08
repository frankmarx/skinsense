"""
AWS dev utility: add an event to a stage's SQS job queue defined in
.chalice/config.json.

The event is first registered in event_log_details (the SQS consumer drops
messages whose event_id it does not recognize), then sent to the queue.

Usage (from the backend folder):
    venv/bin/python dev-scripts/aws-dev.py [--stage {dev,prod}] <event_type> [key=value ...]

Examples:
    venv/bin/python dev-scripts/aws-dev.py etl_market_csgo_test_connection
    venv/bin/python dev-scripts/aws-dev.py --stage prod etl_csfloat_test_connection
    venv/bin/python dev-scripts/aws-dev.py etl_csfloat_item_listing_details market_hash_names=AK-47

Stage notes:
- The stage selects the SQS queue URL (and env vars) from
  .chalice/config.json; credentials come from your normal AWS chain.
- Enqueuing for 'prod' requires typing the stage name to confirm.
- Local .env values still take precedence for the local database write —
  see the note in load_chalice_config().
"""
import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Make chalicelib importable when run as a plain script
sys.path.append(BASE_DIR)

from dotenv import load_dotenv

# Load local .env first (DB_URL etc.) so it takes precedence over config.json
load_dotenv(os.path.join(BASE_DIR, '.env'))


def load_chalice_config(stage='dev'):
    """Sets environment variables from .chalice/config.json for the given stage.

    Values already present in the environment (e.g. from .env) win, and
    empty placeholders in config.json are ignored.
    """
    config_path = os.path.join(BASE_DIR, '.chalice', 'config.json')
    with open(config_path) as f:
        config = json.load(f)

    try:
        env_vars = config['stages'][stage].get('environment_variables', {})
    except KeyError:
        raise ValueError(f"Stage '{stage}' not found in {config_path}")

    for key, value in env_vars.items():
        if value and key not in os.environ:
            os.environ[key] = value

    return env_vars


def confirm_prod(stage):
    """Requires typing the stage name to confirm when enqueuing for prod."""
    if stage != 'prod':
        return
    print(
        "You are about to enqueue an event on the PRODUCTION queue "
        f"({os.environ.get('SQS_QUEUE_URL')})."
    )
    answer = input("Type 'prod' to confirm: ")
    if answer.strip() != 'prod':
        print("Aborted.")
        sys.exit(1)


def add_event_to_queue(event_type, source='custom', params=None):
    """Registers the event in the database and adds it to the SQS queue."""
    from chalicelib.orchestration.enqueue import enqueue_event

    print("Event description")
    print(f"  event_type: {event_type}")
    print(f"  source:     {source}")
    if params:
        print(f"  params:     {params}")
    print(f"  queue_url:  {os.environ.get('SQS_QUEUE_URL')}")
    print()
    print("Adding to queue...")

    try:
        event_id = enqueue_event(event_type, source=source, params=params)
    except Exception as e:
        print(f"Failed to add event to the queue: {e}")
        sys.exit(1)

    print(f"Successfully added to queue (event_id: {event_id})")
    return event_id


def _parse_args(argv):
    usage = (
        "Usage: venv/bin/python dev-scripts/aws-dev.py "
        "[--stage {dev,prod}] <event_type> [key=value ...]\n"
        "  e.g. venv/bin/python dev-scripts/aws-dev.py --stage dev etl_csfloat_test_connection"
    )
    stage = 'dev'
    positional = []

    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == '--stage':
            index += 1
            if index >= len(argv):
                print("--stage requires a value (dev or prod)", file=sys.stderr)
                sys.exit(2)
            stage = argv[index]
            if stage not in ('dev', 'prod'):
                print(f"Unknown stage {stage!r} (expected dev or prod)", file=sys.stderr)
                sys.exit(2)
        elif arg.startswith('--stage='):
            stage = arg.split('=', 1)[1]
            if stage not in ('dev', 'prod'):
                print(f"Unknown stage {stage!r} (expected dev or prod)", file=sys.stderr)
                sys.exit(2)
        elif arg.startswith('-'):
            print(f"Unknown option {arg!r}", file=sys.stderr)
            print(usage, file=sys.stderr)
            sys.exit(2)
        else:
            positional.append(arg)
        index += 1

    if not positional:
        print(usage, file=sys.stderr)
        sys.exit(2)

    event_type = positional[0]
    params = {}
    for arg in positional[1:]:
        key, sep, value = arg.partition('=')
        if not sep:
            print(f"Invalid param {arg!r}, expected key=value", file=sys.stderr)
            sys.exit(2)
        params[key] = value

    return stage, event_type, params


if __name__ == '__main__':
    stage, event_type, params = _parse_args(sys.argv[1:])

    load_chalice_config(stage)
    confirm_prod(stage)
    add_event_to_queue(event_type, params=params or None)
