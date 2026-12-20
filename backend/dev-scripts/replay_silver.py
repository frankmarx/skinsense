"""
Replays a job's silver_transform from a bronze object already in S3, with
no SQS queue, Lambda or deploy. Use it to try ETL changes on real data.

Edit the settings below, then run from backend/:

    venv/bin/python dev-scripts/replay_silver.py

ENV picks the database and the bronze bucket:
- local: starts the throwaway local Postgres (dev-scripts/local-test-db.sh,
  every migration applied) and reads the dev bucket. Neon is not touched.
- dev: the dev Neon database (from the skinsense/dev/config secret) and the
  dev bucket. Asks to confirm.
- prod: the production database (from the production secret) and the prod
  bucket. You have to type "prod" to confirm.

The database URL always comes from the chosen stage's secret (or the local
Postgres), never from DB_URL in .env, so a leftover .env value cannot point
a replay at the wrong database. The bucket and secret name come from that
stage in .chalice/config.json.

The replay is logged like any run, in the target database's run-log
tables: an event with source "replay" named replay_<job>, one manager, one
job (its params include source_op_id) and one silver_transform operation.
It shows on that environment's health page, without a CloudWatch link.
Silver rows get the original bronze op_id as lineage, as on an SQS retry.
The target database must already have the migrations the code needs (local
always does).
"""

# ---- Settings: edit these -------------------------------------------------

ENV = 'local'                      # 'local', 'dev' or 'prod'
JOB = 'skinport_item_master'       # a JOB_DEFINITIONS name
OP_ID = ''                         # the job's bronze_load operation ID (health page)
PARAMS = {}                        # job params, e.g. {'market_hash_names': ['AK-47 | Redline (Field-Tested)']}

# ---------------------------------------------------------------------------

import json
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(BASE_DIR)

# Which .chalice/config.json stage supplies the bucket and secret per ENV.
CONFIG_STAGE = {'local': 'dev', 'dev': 'dev', 'prod': 'prod'}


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


def confirm(env: str, db_url: str) -> None:
    host = db_url.split('@')[-1]
    print(f"Target: {env.upper()} ({host}), bucket {os.environ['S3_BRONZE_BUCKET']}")
    print(f"Replaying {JOB} silver_transform from bronze op {OP_ID}")
    if env == 'local':
        return
    expected = 'prod' if env == 'prod' else 'y'
    answer = input(f"Write to {env}? Type {expected!r} to continue: ").strip()
    if answer != expected:
        raise SystemExit("Aborted.")


def replay(etl) -> int:
    """
    Runs the silver transform inside run-log rows (event, manager, job,
    operation), the way the consumer Lambda would, so the replay is
    recorded with its outcome. Raises whatever the transform raised.
    """
    from chalicelib.orchestration import run_logger
    from chalicelib.orchestration.runner import STAGE_ACTIONS

    run_name = f"replay_{JOB}"
    event_id = run_logger.create_event('replay', run_name)
    manager_id = run_logger.create_manager(event_id, run_name, position=0)
    run_logger.claim_manager(manager_id)
    job_id = run_logger.create_job(
        manager_id, JOB, position=0,
        datasource_id=etl.datasource_id, params={**PARAMS, 'source_op_id': OP_ID},
    )
    try:
        with run_logger.operation(job_id, 'silver_transform', STAGE_ACTIONS['silver_transform']) as op:
            op.record_count = etl.silver_transform(op_id=OP_ID, **PARAMS)
            op.error_message = etl.take_stage_note()
    except Exception as e:
        run_logger.finish_job(job_id, success=False, error_message=e)
        run_logger.finish_manager(manager_id, success=False, error_message=f"job {JOB} failed: {e}")
        raise
    run_logger.finish_job(job_id, success=True)
    run_logger.finish_manager(manager_id, success=True)
    print(f"Logged as event {event_id}")
    return op.record_count


def main() -> None:
    if ENV not in CONFIG_STAGE:
        raise SystemExit(f"ENV must be one of {sorted(CONFIG_STAGE)}, got {ENV!r}")
    if not OP_ID:
        raise SystemExit("Set OP_ID to the job's bronze_load operation ID")
    db_url = configure(ENV)

    # Imported after configure(): the app reads its settings when used.
    from chalicelib.orchestration.definitions import JOB_DEFINITIONS

    definition = JOB_DEFINITIONS.get(JOB)
    if definition is None:
        raise SystemExit(f"Unknown job {JOB!r}. Jobs: {', '.join(sorted(JOB_DEFINITIONS))}")
    if 'silver_transform' not in definition.stages:
        raise SystemExit(f"{JOB} has no silver_transform stage")

    confirm(ENV, db_url)
    count = replay(definition.etl_cls())
    print(f"Done: {count} silver row(s) inserted or updated")


if __name__ == '__main__':
    main()
