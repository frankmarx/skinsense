"""
Executes event definitions and validates them.

``run_event`` / ``run_etl_event`` run an ``EventDefinition``'s stages
(always ``extract``, optionally followed by ``bronze_load`` and
``silver_transform``) with job logging. Connection tests run a
datasource's data ETL with ``stages=('extract',)``.

At import time this module validates ``EVENT_DEFINITIONS`` and
``SCHEDULE_GROUPS`` (``chalicelib.orchestration.event_definitions``), so a
bad definition or a typo in a schedule fails the deployment loudly instead
of silently never running.
"""
import logging
from typing import TYPE_CHECKING

from chalicelib.orchestration.event_definitions import (
    ETL_STAGES,
    EVENT_DEFINITIONS,
    SCHEDULE_GROUPS,
    EventDefinition,
)

if TYPE_CHECKING:
    from chalicelib.orchestration.event_logger import EventLogger

logger = logging.getLogger('chalice')

# Free-text action stamped on each job row; the structured `stage` column
# carries the machine-readable stage.
STAGE_ACTIONS = {
    'extract': 'Extracting raw records',
    'bronze_load': 'Loading raw records to bronze',
    'silver_transform': 'Transforming bronze into silver',
}


def validate_event_definitions(definitions: dict[str, EventDefinition]) -> None:
    """Validates every event definition. Raises RuntimeError on the first problem."""
    for event_type, definition in definitions.items():
        if definition.event_type != event_type:
            raise RuntimeError(
                f"EVENT_DEFINITIONS key '{event_type}' does not match its "
                f"EventDefinition.event_type '{definition.event_type}'."
            )
        if not event_type.startswith('etl_'):
            raise RuntimeError(
                f"Event type '{event_type}' must follow the "
                f"'etl_{{datasource}}_{{feed_name}}' naming pattern."
            )
        validate_event_definition(definition)


def validate_event_definition(definition: EventDefinition) -> None:
    """Checks one event definition's ETL class and stage list."""
    event_type = definition.event_type
    if definition.etl_cls is None:
        raise RuntimeError(f"Event '{event_type}' is missing etl_cls.")
    stages = tuple(definition.stages)
    if not stages or stages != ETL_STAGES[:len(stages)]:
        raise RuntimeError(
            f"Event '{event_type}' has stages {stages}; expected a "
            f"prefix of {ETL_STAGES} (each stage needs the previous one's output)."
        )
    missing = [stage for stage in stages if not definition.etl_cls.implements(stage)]
    if missing:
        raise RuntimeError(
            f"Event '{event_type}' runs {', '.join(missing)} but "
            f"{definition.etl_cls.__name__} does not implement it."
        )


def validate_schedule_groups(schedule_groups: dict[str, list[str]]) -> None:
    """
    Fails loudly if any schedule group references an unknown event type.

    Called at import time with the real ``SCHEDULE_GROUPS`` so a typo or a
    removed event definition breaks startup instead of silently never
    running.
    """
    unknown: dict[str, list[str]] = {}
    for group_name, event_types in schedule_groups.items():
        missing = [et for et in event_types if et not in EVENT_DEFINITIONS]
        if missing:
            unknown[group_name] = missing
    if unknown:
        details = ', '.join(
            f"{group}: {', '.join(event_types)}"
            for group, event_types in unknown.items()
        )
        raise RuntimeError(
            "SCHEDULE_GROUPS references event types with no EventDefinition "
            f"in EVENT_DEFINITIONS: {details}. Add the event to "
            "chalicelib.orchestration.event_definitions.EVENT_DEFINITIONS or "
            "fix the schedule group."
        )


validate_event_definitions(EVENT_DEFINITIONS)
validate_schedule_groups(SCHEDULE_GROUPS)


def _validate_required_params(definition: EventDefinition, params: dict) -> None:
    """
    Raises ValueError when a required param is missing or empty.

    A param counts as missing when absent, None, an empty string, or an
    empty list.
    """
    missing = [
        name for name in definition.required_params
        if name not in params or params[name] is None
        or params[name] == '' or params[name] == []
    ]
    if missing:
        raise ValueError(
            f"Missing required param(s) for event type "
            f"'{definition.event_type}': {', '.join(missing)}"
        )


def run_event(event_logger: 'EventLogger', event_type: str, **params):
    """
    Runs the event definition registered under ``event_type``.

    Raises:
        KeyError: If ``event_type`` has no EventDefinition.
        ValueError / Exception: As ``run_etl_event``.
    """
    return run_etl_event(event_logger, EVENT_DEFINITIONS[event_type], **params)


def run_etl_event(event_logger: 'EventLogger', definition: EventDefinition, **params):
    """
    Generic runner for every event.

    Validates ``required_params``, then runs the definition's ``stages`` in
    order — ``extract`` always, then ``bronze_load`` and ``silver_transform``
    when listed — each inside ``event_logger.job(stage=..., action=...)``.
    The bronze_load job's ID is passed to ``silver_transform``, which reads
    its input back from bronze by that job ID (never from in-memory extract
    data), keeping the ins_job_id/upd_job_id lineage intact. Each job's
    ``record_count`` is stamped: records extracted, records written to
    bronze, silver rows inserted or updated. A note a stage records with
    ``FeedETL.note_bad_rows`` (e.g. ``bad_rows=0``) is stored in that
    job's ``error_message`` even when it succeeds.

    Args:
        event_logger: Logger for the event being run.
        definition: The event to execute.
        **params: Event params, forwarded to the ETL stages.

    Returns:
        dict: Summary with a 'stages' mapping of stage run -> record count.

    Raises:
        ValueError: If a required param is missing or empty.
        Exception: Whatever the failing stage raised, after that job (and
            only that job) has been marked Failed; later stages never run.
    """
    _validate_required_params(definition, params)

    etl = definition.etl_cls(datasource_id=str(definition.datasource_id))
    stages = definition.stages
    stage_counts = {}
    logger.info(f"Running event '{definition.event_type}' {stages}... event: {event_logger.event_id}")

    with event_logger.job(
        stage='extract', action=STAGE_ACTIONS['extract']
    ) as extract_job:
        raw_data = etl.extract(**params)
        extract_job.record_count = etl.count_records(raw_data)
    stage_counts['extract'] = extract_job.record_count

    if 'bronze_load' in stages:
        with event_logger.job(
            stage='bronze_load', action=STAGE_ACTIONS['bronze_load']
        ) as load_job:
            load_job.record_count = etl.bronze_load(raw_data, job_id=load_job.job_id)
            load_job.error_message = etl.take_stage_note()
        stage_counts['bronze_load'] = load_job.record_count

    if 'silver_transform' in stages:
        with event_logger.job(
            stage='silver_transform', action=STAGE_ACTIONS['silver_transform']
        ) as silver_job:
            silver_job.record_count = etl.silver_transform(job_id=load_job.job_id, **params)
            silver_job.error_message = etl.take_stage_note()
        stage_counts['silver_transform'] = silver_job.record_count

    result = {
        'status': 'success',
        'event_type': definition.event_type,
        'stages': stage_counts,
    }
    logger.info(f"Event result: {result}")
    return result
