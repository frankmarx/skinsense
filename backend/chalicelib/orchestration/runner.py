"""
Runs managers and jobs, and validates the definitions.

``run_manager`` runs a manager's jobs in order (one job row each);
``run_job`` runs one job's stages in order (one operation row each):
always ``extract``, then ``bronze_load`` and ``silver_transform`` when the
job lists them. The bronze_load operation's ID is passed to
``silver_transform``, which reads its input back from bronze by that ID.

At import time this module validates ``JOB_DEFINITIONS``, ``MANAGERS`` and
``SCHEDULES`` (``chalicelib.orchestration.definitions``), so a bad
definition or a typo fails the deployment loudly instead of silently never
running.
"""
import logging
import re

from chalicelib.orchestration import run_logger
from chalicelib.orchestration.definitions import (
    ETL_STAGES,
    JOB_DEFINITIONS,
    MANAGERS,
    SCHEDULES,
    JobDefinition,
    Schedule,
)

logger = logging.getLogger('chalice')

# Free-text action stamped on each operation row; the structured `stage`
# column carries the machine-readable stage.
STAGE_ACTIONS = {
    'extract': 'Extracting raw records',
    'bronze_load': 'Loading raw records to bronze',
    'silver_transform': 'Transforming bronze into silver',
}

NAME_PATTERN = re.compile(r'^[a-z][a-z0-9_]*$')
CRON_PATTERN = re.compile(r'^cron\(\S+ \S+ \S+ \S+ \S+ \S+\)$')


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------

def validate_job_definition(job_name: str, definition: JobDefinition) -> None:
    """Checks one job's name, ETL class and stage list. Raises RuntimeError."""
    if not NAME_PATTERN.match(job_name):
        raise RuntimeError(f"Job name '{job_name}' must be lowercase snake_case.")
    if definition.etl_cls is None:
        raise RuntimeError(f"Job '{job_name}' is missing etl_cls.")
    stages = tuple(definition.stages)
    if not stages or stages != ETL_STAGES[:len(stages)]:
        raise RuntimeError(
            f"Job '{job_name}' has stages {stages}; expected a prefix of "
            f"{ETL_STAGES} (each stage needs the previous one's output)."
        )
    missing = [stage for stage in stages if not definition.etl_cls.implements(stage)]
    if missing:
        raise RuntimeError(
            f"Job '{job_name}' runs {', '.join(missing)} but "
            f"{definition.etl_cls.__name__} does not implement it."
        )
    datasource, feed = definition.etl_cls.datasource, definition.etl_cls.feed
    if datasource is not None and not job_name.startswith(f"{datasource.slug}_"):
        raise RuntimeError(
            f"Job '{job_name}' runs a {datasource.slug} ETL; its name must start with '{datasource.slug}_'."
        )
    if datasource is not None and feed is not None and 'bronze_load' in stages \
            and job_name != f"{datasource.slug}_{feed}":
        raise RuntimeError(
            f"Job '{job_name}' writes bronze under {datasource.slug}/{feed}; "
            f"name it '{datasource.slug}_{feed}'."
        )


def validate_job_definitions(jobs: dict[str, JobDefinition]) -> None:
    """Validates every job definition. Raises RuntimeError on the first problem."""
    for job_name, definition in jobs.items():
        validate_job_definition(job_name, definition)


def validate_managers(managers: dict[str, tuple[str, ...]], jobs: dict[str, JobDefinition]) -> None:
    """
    Checks every manager: a snake_case name, at least one job, only known
    jobs, no job listed twice, and no job with required params (a manager
    passes no params to its jobs). Raises RuntimeError.
    """
    for manager_name, job_names in managers.items():
        if not NAME_PATTERN.match(manager_name):
            raise RuntimeError(f"Manager name '{manager_name}' must be lowercase snake_case.")
        if not job_names:
            raise RuntimeError(f"Manager '{manager_name}' has no jobs.")
        unknown = [name for name in job_names if name not in jobs]
        if unknown:
            raise RuntimeError(
                f"Manager '{manager_name}' lists unknown job(s): {', '.join(unknown)}. "
                "Add them to JOB_DEFINITIONS or fix the manager."
            )
        duplicates = sorted({name for name in job_names if list(job_names).count(name) > 1})
        if duplicates:
            raise RuntimeError(f"Manager '{manager_name}' lists job(s) more than once: {', '.join(duplicates)}.")
        needs_params = [name for name in job_names if jobs[name].required_params]
        if needs_params:
            raise RuntimeError(
                f"Manager '{manager_name}' lists job(s) with required params: "
                f"{', '.join(needs_params)}. A manager passes no params; run those jobs manually."
            )


def validate_schedules(schedules: dict[str, Schedule], managers: dict[str, tuple[str, ...]]) -> None:
    """
    Checks every schedule: a snake_case name, a cron expression, and at
    least one manager, all known and none listed twice. Raises RuntimeError.
    """
    for schedule_name, schedule in schedules.items():
        if not NAME_PATTERN.match(schedule_name):
            raise RuntimeError(f"Schedule name '{schedule_name}' must be lowercase snake_case.")
        if not CRON_PATTERN.match(schedule.cron):
            raise RuntimeError(
                f"Schedule '{schedule_name}' has cron {schedule.cron!r}; expected an "
                "EventBridge expression like 'cron(0 6 * * ? *)'."
            )
        if not schedule.managers:
            raise RuntimeError(f"Schedule '{schedule_name}' has no managers.")
        unknown = [name for name in schedule.managers if name not in managers]
        if unknown:
            raise RuntimeError(
                f"Schedule '{schedule_name}' lists unknown manager(s): {', '.join(unknown)}. "
                "Add them to MANAGERS or fix the schedule."
            )
        if len(set(schedule.managers)) != len(schedule.managers):
            raise RuntimeError(f"Schedule '{schedule_name}' lists a manager more than once.")


validate_job_definitions(JOB_DEFINITIONS)
validate_managers(MANAGERS, JOB_DEFINITIONS)
validate_schedules(SCHEDULES, MANAGERS)


# --------------------------------------------------------------------------
# Execution
# --------------------------------------------------------------------------

def _validate_required_params(job_name: str, definition: JobDefinition, params: dict) -> None:
    """
    Raises ValueError when a required param is missing or empty (absent,
    None, an empty string, or an empty list).
    """
    missing = [
        name for name in definition.required_params
        if name not in params or params[name] is None or params[name] == '' or params[name] == []
    ]
    if missing:
        raise ValueError(f"Missing required param(s) for job '{job_name}': {', '.join(missing)}")


def run_job(job_id: str, job_name: str, definition: JobDefinition, **params) -> dict:
    """
    Runs one job's stages in order, each as an operation of ``job_id``.

    Each operation's ``record_count`` is stamped (records extracted,
    records written to bronze, silver rows inserted or updated), and a note
    a stage records with ``FeedETL.note_bad_rows`` is stored in that
    operation's ``error_message`` even when it succeeds.

    Returns:
        dict: stage -> record count, for every stage run.

    Raises:
        ValueError: If a required param is missing.
        Exception: Whatever the failing stage raised, after that operation
            (and only that one) has been marked Failed; later stages never run.
    """
    _validate_required_params(job_name, definition, params)
    etl = definition.etl_cls()
    stages = definition.stages
    stage_counts = {}
    logger.info(f"Running job '{job_name}' {stages} (job {job_id})")

    def stage(name):
        logger.info(f"Job '{job_name}': starting {name}")
        return run_logger.operation(
            job_id, stage=name, action=STAGE_ACTIONS[name]
        )

    with stage('extract') as extract_op:
        raw_data = etl.extract(**params)
        extract_op.record_count = etl.count_records(raw_data)
    stage_counts['extract'] = extract_op.record_count

    if 'bronze_load' in stages:
        with stage('bronze_load') as load_op:
            load_op.record_count = etl.bronze_load(raw_data, op_id=load_op.op_id)
            load_op.error_message = etl.take_stage_note()
        stage_counts['bronze_load'] = load_op.record_count

    if 'silver_transform' in stages:
        with stage('silver_transform') as silver_op:
            silver_op.record_count = etl.silver_transform(op_id=load_op.op_id, **params)
            silver_op.error_message = etl.take_stage_note()
        stage_counts['silver_transform'] = silver_op.record_count

    return stage_counts


def run_manager(manager_id: str, manager_name: str, job_names: list[str], params: dict | None = None) -> dict:
    """
    Runs a manager's jobs in order, one job row each, then finishes the
    manager row. Never raises for a job failure.

    A failed job (including an unknown job name or a missing required
    param) stops the manager: the remaining jobs are logged as 'Skipped'
    and the manager ends 'Failed'.

    Args:
        manager_id: The manager row to run (already claimed as Running).
        manager_name: For logging.
        job_names: The jobs to run, in order (from the SQS message, so the
            list is the one the event dispatched).
        params: Passed to every job (manual single-job runs only; {} on a
            schedule).

    Returns:
        dict: ``{'status': 'Completed'|'Failed', 'jobs': {job_name: stage
        counts, or 'Failed'/'Skipped'}}``.
    """
    params = params or {}
    results = {}
    failed_job = None
    failure = None
    for position, job_name in enumerate(job_names):
        definition = JOB_DEFINITIONS.get(job_name)
        datasource_id = definition.datasource_id if definition else None
        if failed_job is not None:
            run_logger.skip_job(
                manager_id, job_name, position, f"skipped: {failed_job} failed", datasource_id=datasource_id
            )
            results[job_name] = 'Skipped'
            continue
        job_id = run_logger.create_job(manager_id, job_name, position, datasource_id=datasource_id, params=params)
        try:
            if definition is None:
                raise KeyError(f"No job definition named '{job_name}'")
            results[job_name] = run_job(job_id, job_name, definition, **params)
        except Exception as e:
            logger.error(f"Job '{job_name}' failed in manager '{manager_name}' ({manager_id}): {e}")
            run_logger.finish_job(job_id, success=False, error_message=e)
            results[job_name] = 'Failed'
            failed_job, failure = job_name, e
            continue
        run_logger.finish_job(job_id, success=True)

    status = 'Failed' if failed_job else 'Completed'
    run_logger.finish_manager(
        manager_id,
        success=failed_job is None,
        error_message=f"job {failed_job} failed: {run_logger.format_error_message(failure)}" if failed_job else None,
    )
    result = {'status': status, 'manager': manager_name, 'jobs': results}
    logger.info(f"Manager result: {result}")
    return result
