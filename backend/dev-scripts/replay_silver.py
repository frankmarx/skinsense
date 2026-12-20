"""
Replays a job's silver_transform from a bronze object already in S3, with
no SQS queue, Lambda or deploy. Use it to try ETL changes on real data.

    venv/bin/python dev-scripts/replay_silver.py --env local --job skinport_item_master --op-id <bronze op_id>
    make replay-silver ENV=dev JOB=skinport_item_master OP=<bronze op_id>

--op-id is the job's bronze_load operation ID (the health page lists each
job's operations). Extra job params go in as --param key=value (repeatable;
a comma-separated value becomes a list, e.g.
--param market_hash_names=A,B).

--env picks the database and the bronze bucket:
- local: starts the throwaway local Postgres (dev-scripts/local-test-db.sh,
  every migration applied) and reads the dev bucket. Neon is not touched.
- dev: the dev Neon database (from the skinsense/dev/config secret) and the
  dev bucket.
- prod: the production database (from the production secret) and the prod
  bucket. Asks you to type "prod" to confirm.

The database URL always comes from the chosen stage's secret (or the local
Postgres), never from DB_URL in .env, so a leftover .env value cannot point
a replay at the wrong database. The bucket and secret name come from that
stage in .chalice/config.json.

A replay writes silver rows exactly as the job would, with the original
bronze op_id as lineage (like an SQS retry). It does not write run logs, so
it does not show on the health page. The target database must already have
the migrations the code needs (local always does).
"""
import argparse
import json
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(BASE_DIR)

# Which .chalice/config.json stage supplies the bucket and secret per --env.
CONFIG_STAGE = {'local': 'dev', 'dev': 'dev', 'prod': 'prod'}


def parse_params(pairs: list[str]) -> dict:
    """--param key=value pairs -> dict; a value with commas becomes a list."""
    params = {}
    for pair in pairs:
        key, sep, value = pair.partition('=')
        if not sep or not key:
            raise SystemExit(f"--param must be key=value, got {pair!r}")
        params[key] = value.split(',') if ',' in value else value
    return params


def stage_environment(stage: str) -> dict:
    """The stage's environment_variables from .chalice/config.json."""
    with open(os.path.join(BASE_DIR, '.chalice', 'config.json')) as f:
        return json.load(f)['stages'][stage]['environment_variables']


def start_local_db() -> str:
    """Starts the local Postgres (migrated to head) and returns its URL."""
    result = subprocess.run(
        [os.path.join(BASE_DIR, 'dev-scripts', 'local-test-db.sh'), 'start'],
        cwd=BASE_DIR, check=True, capture_output=True, text=True,
    )
    return result.stdout.strip().splitlines()[-1]


def configure(env: str) -> str:
    """
    Sets the environment variables the app reads for ``env`` and returns the
    database URL. Must run before the app opens a database connection.
    """
    stage_env = stage_environment(CONFIG_STAGE[env])
    os.environ['S3_BRONZE_BUCKET'] = stage_env['S3_BRONZE_BUCKET']
    os.environ['SECRETS_SECRET_NAME'] = stage_env['SECRETS_SECRET_NAME']
    os.environ.setdefault('AWS_REGION', 'us-east-1')
    # Never take DB_URL from the shell or .env; resolve it below.
    os.environ.pop('DB_URL', None)

    if env == 'local':
        db_url = start_local_db()
    else:
        from chalicelib.utils.config import get_secrets
        db_url = get_secrets().get('DB_URL')
        if not db_url:
            raise SystemExit(f"No DB_URL in secret {stage_env['SECRETS_SECRET_NAME']}")
    os.environ['DB_URL'] = db_url
    return db_url


def confirm(env: str, db_url: str, job: str, op_id: str, assume_yes: bool) -> None:
    host = db_url.split('@')[-1]
    print(f"Target: {env.upper()} ({host}), bucket {os.environ['S3_BRONZE_BUCKET']}")
    print(f"Replaying {job} silver_transform from bronze op {op_id}")
    if env == 'local' or assume_yes and env != 'prod':
        return
    expected = 'prod' if env == 'prod' else 'y'
    answer = input(f"Write to {env}? Type {expected!r} to continue: ").strip()
    if answer != expected:
        raise SystemExit("Aborted.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--env', required=True, choices=sorted(CONFIG_STAGE))
    parser.add_argument('--job', required=True, help='Job name from JOB_DEFINITIONS, e.g. skinport_item_master')
    parser.add_argument('--op-id', required=True, help="The job's bronze_load operation ID")
    parser.add_argument('--param', action='append', default=[], help='Job param key=value (repeatable)')
    parser.add_argument('--yes', action='store_true', help='Skip the dev confirmation (prod always asks)')
    args = parser.parse_args()

    params = parse_params(args.param)
    db_url = configure(args.env)

    # Imported after configure(): the app reads its settings when used.
    from chalicelib.orchestration.definitions import JOB_DEFINITIONS

    definition = JOB_DEFINITIONS.get(args.job)
    if definition is None:
        raise SystemExit(f"Unknown job {args.job!r}. Jobs: {', '.join(sorted(JOB_DEFINITIONS))}")
    if 'silver_transform' not in definition.stages:
        raise SystemExit(f"{args.job} has no silver_transform stage")

    confirm(args.env, db_url, args.job, args.op_id, args.yes)
    etl = definition.etl_cls()
    count = etl.silver_transform(op_id=args.op_id, **params)
    note = etl.take_stage_note()
    print(f"Done: {count} silver row(s) inserted or updated" + (f"; {note}" if note else ''))


if __name__ == '__main__':
    main()
