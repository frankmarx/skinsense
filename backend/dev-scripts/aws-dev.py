"""
AWS dev utility: dispatch a schedule, a manager or a single job to a
stage's SQS queue defined in .chalice/config.json, as a manual event.

The event and manager rows are first registered in the log tables (the SQS
consumer drops messages whose manager it does not recognize), then one
message per manager is sent to the queue.

Usage (from the backend folder):
    venv/bin/python dev-scripts/aws-dev.py [--stage {dev,prod}] <schedule|manager|job> [key=value ...]

Examples:
    venv/bin/python dev-scripts/aws-dev.py market_csgo_test_connection
    venv/bin/python dev-scripts/aws-dev.py load_skinport
    venv/bin/python dev-scripts/aws-dev.py once_daily
    venv/bin/python dev-scripts/aws-dev.py --stage prod csfloat_test_connection
    venv/bin/python dev-scripts/aws-dev.py csfloat_item_listing_details market_hash_names=AK-47

key=value params are only accepted for a single job.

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
        "You are about to dispatch to the PRODUCTION queue "
        f"({os.environ.get('SQS_QUEUE_URL')})."
    )
    answer = input("Type 'prod' to confirm: ")
    if answer.strip() != 'prod':
        print("Aborted.")
        sys.exit(1)


def dispatch(target, params=None):
    """Dispatches a schedule, manager or job as a manual event."""
    from chalicelib.orchestration.definitions import JOB_DEFINITIONS, MANAGERS, SCHEDULES
    from chalicelib.orchestration.enqueue import dispatch_job, dispatch_manager, dispatch_schedule

    if target in SCHEDULES:
        kind = 'schedule'
    elif target in MANAGERS:
        kind = 'manager'
    elif target in JOB_DEFINITIONS:
        kind = 'job'
    else:
        print(f"Unknown schedule, manager or job: {target!r}", file=sys.stderr)
        sys.exit(2)
    if params and kind != 'job':
        print("key=value params are only accepted for a single job", file=sys.stderr)
        sys.exit(2)

    print(f"Dispatching {kind} {target}")
    if params:
        print(f"  params:    {params}")
    print(f"  queue_url: {os.environ.get('SQS_QUEUE_URL')}")
    print()

    try:
        if kind == 'schedule':
            event_id = dispatch_schedule(target, source='manual')
        elif kind == 'manager':
            event_id = dispatch_manager(target)
        else:
            event_id = dispatch_job(target, params=params)
    except Exception as e:
        print(f"Failed to dispatch: {e}")
        sys.exit(1)

    print(f"Dispatched (event_id: {event_id})")
    return event_id


def _parse_args(argv):
    usage = (
        "Usage: venv/bin/python dev-scripts/aws-dev.py "
        "[--stage {dev,prod}] <schedule|manager|job> [key=value ...]\n"
        "  e.g. venv/bin/python dev-scripts/aws-dev.py --stage dev csfloat_test_connection"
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

    target = positional[0]
    params = {}
    for arg in positional[1:]:
        key, sep, value = arg.partition('=')
        if not sep:
            print(f"Invalid param {arg!r}, expected key=value", file=sys.stderr)
            sys.exit(2)
        params[key] = value

    return stage, target, params


if __name__ == '__main__':
    stage, target, params = _parse_args(sys.argv[1:])

    load_chalice_config(stage)
    confirm_prod(stage)
    dispatch(target, params=params or None)
