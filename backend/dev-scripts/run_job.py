"""
Runs one job, or part of it, from your machine against local, dev or prod,
with no SQS queue, Lambda or deploy. Use it to try ETL changes on real data.

Edit the settings below, then run from backend/:

    venv/bin/python dev-scripts/run_job.py

STAGES picks what runs:
- 'silver': replays silver_transform from a bronze object already in S3
  (OP_ID = the job's bronze_load operation ID, from the health page). No
  marketplace API call.
- 'bronze': extract + bronze_load. Calls the marketplace API and writes a
  new bronze object to ENV's bucket; silver is not touched.
- 'full': every stage the job defines, exactly like a scheduled run.
A bronze object can't be rebuilt from an older one: bronze is the raw API
response, so redoing bronze means calling the API again.

ENV picks the database and the bronze bucket:
- local: starts the throwaway local Postgres (dev-scripts/local-test-db.sh,
  every migration applied) and uses the dev bucket. Neon is not touched,
  but 'bronze' and 'full' write new objects to the dev bucket.
- dev: the dev Neon database (from the skinsense/dev/config secret) and the
  dev bucket. Asks to confirm.
- prod: the production database (from the production secret) and the prod
  bucket. You have to type "prod" to confirm.

The database URL always comes from the chosen stage's secret (or the local
Postgres), never from DB_URL in .env, so a leftover .env value cannot point
a run at the wrong database. The bucket and secret name come from that
stage in .chalice/config.json. Marketplace API keys come from that stage's
secret too.

Every run is logged in the target database's run-log tables like a real
one: an event with source "local" named local_<job>, one manager, one job
and its operations. It shows on that environment's health page, without a
CloudWatch link. A 'silver' replay records source_op_id in the job's
params, and its silver rows get the original bronze op_id as lineage, as on
an SQS retry. The target database must already have the migrations the code
needs (local always does).
"""

# ---- Settings: edit these -------------------------------------------------

ENV = 'local'                      # 'local', 'dev' or 'prod'
JOB = 'skinport_item_master'       # a JOB_DEFINITIONS name
STAGES = 'silver'                  # 'silver', 'bronze' or 'full'
OP_ID = ''                         # 'silver' only: the job's bronze_load operation ID
PARAMS = {}                        # job params, e.g. {'market_hash_names': ['AK-47 | Redline (Field-Tested)']}

# ---------------------------------------------------------------------------

import json
import logging
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(BASE_DIR)

# The app logs through the 'chalice' logger, which only has a handler inside
# Chalice or Lambda. Print its INFO lines here too, with timestamps.
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', stream=sys.stdout)
logging.getLogger('chalice').setLevel(logging.INFO)
log = logging.getLogger('chalice')
for noisy in ('botocore', 'boto3', 'urllib3', 's3transfer'):
    logging.getLogger(noisy).setLevel(logging.WARNING)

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
        # stdout is the URL; stderr passes through, so a failure shows why.
        cwd=BASE_DIR, stdout=subprocess.PIPE, text=True,
    )
    if result.returncode != 0:
        raise SystemExit("dev-scripts/local-test-db.sh start failed (its error is printed above)")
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
        log.info("Starting the local Postgres (first run builds it from the migrations)...")
        db_url = start_local_db()
    else:
        from chalicelib.utils.config import get_secrets
        log.info(f"Reading the database URL from {stage_env['SECRETS_SECRET_NAME']}...")
        db_url = get_secrets().get('DB_URL')
        if not db_url:
            raise SystemExit(f"No DB_URL in secret {stage_env['SECRETS_SECRET_NAME']}")
    os.environ['DB_URL'] = db_url
    return db_url


def confirm(env: str, db_url: str) -> None:
    host = db_url.split('@')[-1]
    log.info(f"Target: {env.upper()} ({host}), bucket {os.environ['S3_BRONZE_BUCKET']}")
    source = f" from bronze op {OP_ID}" if STAGES == 'silver' else ''
    log.info(f"Running {JOB} ({STAGES}){source}")
    if env == 'local':
        return
    expected = 'prod' if env == 'prod' else 'y'
    answer = input(f"Write to {env}? Type {expected!r} to continue: ").strip()
    if answer != expected:
        raise SystemExit("Aborted.")


def run_stages(job_id: str, definition) -> dict:
    """Runs the chosen stages as operations of ``job_id``; stage -> count."""
    from dataclasses import replace

    from chalicelib.orchestration import run_logger
    from chalicelib.orchestration.runner import STAGE_ACTIONS, run_job

    if STAGES == 'full':
        return run_job(job_id, JOB, definition, **PARAMS)
    if STAGES == 'bronze':
        return run_job(job_id, JOB, replace(definition, stages=('extract', 'bronze_load')), **PARAMS)
    etl = definition.etl_cls()
    log.info(f"Job '{JOB}': starting silver_transform from bronze op {OP_ID}")
    with run_logger.operation(job_id, 'silver_transform', STAGE_ACTIONS['silver_transform']) as op:
        op.record_count = etl.silver_transform(op_id=OP_ID, **PARAMS)
        op.error_message = etl.take_stage_note()
    return {'silver_transform': op.record_count}


def run(definition) -> dict:
    """
    Runs the job inside run-log rows (event, manager, job), the way the
    consumer Lambda would, so the run is recorded with its outcome. Raises
    whatever the job raised, after logging it as Failed.
    """
    from chalicelib.orchestration import run_logger

    run_name = f"local_{JOB}"
    job_params = {**PARAMS, 'source_op_id': OP_ID} if STAGES == 'silver' else PARAMS
    event_id = run_logger.create_event('local', run_name)
    manager_id = run_logger.create_manager(event_id, run_name, position=0)
    run_logger.claim_manager(manager_id)
    job_id = run_logger.create_job(
        manager_id, JOB, position=0, datasource_id=definition.datasource_id, params=job_params,
    )
    try:
        counts = run_stages(job_id, definition)
    except BaseException as e:  # Ctrl-C too, so the run never stays 'Running'
        e = e if str(e) else type(e).__name__
        run_logger.finish_job(job_id, success=False, error_message=e)
        run_logger.finish_manager(manager_id, success=False, error_message=f"job {JOB} failed: {e}")
        raise
    run_logger.finish_job(job_id, success=True)
    run_logger.finish_manager(manager_id, success=True)
    log.info(f"Logged as event {event_id}")
    return counts


def main() -> None:
    if ENV not in CONFIG_STAGE:
        raise SystemExit(f"ENV must be one of {sorted(CONFIG_STAGE)}, got {ENV!r}")
    if STAGES not in ('silver', 'bronze', 'full'):
        raise SystemExit(f"STAGES must be 'silver', 'bronze' or 'full', got {STAGES!r}")
    if STAGES == 'silver' and not OP_ID:
        raise SystemExit("Set OP_ID to the job's bronze_load operation ID")
    db_url = configure(ENV)

    # Imported after configure(): the app reads its settings when used.
    from chalicelib.orchestration.definitions import JOB_DEFINITIONS

    definition = JOB_DEFINITIONS.get(JOB)
    if definition is None:
        raise SystemExit(f"Unknown job {JOB!r}. Jobs: {', '.join(sorted(JOB_DEFINITIONS))}")
    needed = {'silver': 'silver_transform', 'bronze': 'bronze_load', 'full': 'extract'}[STAGES]
    if needed not in definition.stages:
        raise SystemExit(f"{JOB} has no {needed} stage")

    confirm(ENV, db_url)
    log.info(f"Done: {run(definition)}")


if __name__ == '__main__':
    main()
