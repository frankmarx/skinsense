"""
Single source of truth for every pipeline the SQS consumer can run.

Terminology (see docs/pipeline.md):

- **Schedule group**: a named schedule (e.g. ``once_daily``) that enqueues a
  set of event types (``SCHEDULE_GROUPS`` in
  ``chalicelib/orchestration/event_registry.py``).
- **Event**: one run of one pipeline for one datasource + operation. One SQS
  message, one ``event_log_details`` row.
- **Job**: one stage of an event. Allowed stages: ``extract``,
  ``bronze_load``, ``silver_transform``, ``check``. Jobs run in order, never
  in parallel, one ``job_log_details`` row each.

Every registered event type has one :class:`PipelineDefinition` entry in
``PIPELINES``. ``EVENT_REGISTRY`` (``sqs_registry.py``) is derived from it,
and ``SCHEDULE_GROUPS`` is validated against it at import time so a typo in a
schedule fails loudly at startup instead of silently never running.

Feed pipelines are executed by :func:`run_feed_event`, check pipelines by
:func:`run_check_event`; the hand-written per-event handlers that used to
live in ``chalicelib/event_definition/`` are gone.
"""
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Literal

from chalicelib.event_definition.csfloat_events import run_test_connection as run_csfloat_test_connection
from chalicelib.event_definition.market_csgo_events import run_test_connection as run_market_csgo_test_connection
from chalicelib.event_definition.skinport_events import run_test_connection as run_skinport_test_connection
from chalicelib.event_definition.test_events import run_test_api_connectors
from chalicelib.loaders.csfloat.load_item_listing_details import CSFloatListingDetailLoader
from chalicelib.loaders.csfloat.load_item_listings import CSFloatListingLoader
from chalicelib.loaders.market_csgo.load_full_export import MarketCsgoFullExportLoader
from chalicelib.loaders.skinport.load_sales_history import SkinportSalesHistoryLoader

if TYPE_CHECKING:
    from chalicelib.orchestration.logging import EventLogger

logger = logging.getLogger('chalice')

# The only job stages a pipeline may run, in execution order for feeds.
ALLOWED_STAGES = ('extract', 'bronze_load', 'silver_transform', 'check')

# Free-text action stamped on each job row; the structured `stage` column
# carries the machine-readable stage.
STAGE_ACTIONS = {
    'extract': 'Extracting raw records',
    'bronze_load': 'Loading raw records to bronze',
    'silver_transform': 'Transforming bronze into silver',
}


@dataclass(frozen=True)
class PipelineDefinition:
    """
    One pipeline: what runs, for which datasource, and with which params.

    Attributes:
        event_type: The registry key and SQS message ``event_type``; also the
            identity stored in ``event_log_details``. Never rename one —
            scheduled config and log history depend on the string.
        datasource_id: Integer datasource ID (1 = CSFloat, 2 = Skinport,
            3 = market.csgo.com), stamped on the event and its jobs. None for
            cross-source checks such as ``test_api_connectors``.
        kind: ``'feed'`` (extract -> bronze -> silver) or ``'check'``.
        loader_cls: FeedLoader subclass to instantiate for ``kind='feed'``.
        check_fn: Callable ``(event_logger, **params)`` for ``kind='check'``;
            it creates its own ``check`` jobs via ``event_logger.job``.
        required_params: Param names that must be present when the event is
            enqueued (e.g. ``('market_hash_names',)`` for listing details).
        description: One human-readable line, shown on the health page.
    """

    event_type: str
    datasource_id: int | None
    kind: Literal['feed', 'check']
    loader_cls: type | None = None
    check_fn: Callable | None = None
    required_params: tuple[str, ...] = ()
    description: str = ''


PIPELINES: dict[str, PipelineDefinition] = {
    'cs_float_item_listings': PipelineDefinition(
        event_type='cs_float_item_listings',
        datasource_id=1,
        kind='feed',
        loader_cls=CSFloatListingLoader,
        required_params=(),
        description='CSFloat price list: daily item_day_listing snapshot.',
    ),
    'cs_float_item_listing_details': PipelineDefinition(
        event_type='cs_float_item_listing_details',
        datasource_id=1,
        kind='feed',
        loader_cls=CSFloatListingDetailLoader,
        required_params=('market_hash_names',),
        description='CSFloat per-listing details for requested items.',
    ),
    'cs_float_test_connection': PipelineDefinition(
        event_type='cs_float_test_connection',
        datasource_id=1,
        kind='check',
        check_fn=run_csfloat_test_connection,
        required_params=(),
        description='CSFloat API connection test.',
    ),
    'market_csgo_full_export': PipelineDefinition(
        event_type='market_csgo_full_export',
        datasource_id=3,
        kind='feed',
        loader_cls=MarketCsgoFullExportLoader,
        required_params=(),
        description='market.csgo.com full export into item_listing_detail.',
    ),
    'market_csgo_test_connection': PipelineDefinition(
        event_type='market_csgo_test_connection',
        datasource_id=3,
        kind='check',
        check_fn=run_market_csgo_test_connection,
        required_params=(),
        description='market.csgo.com API connection test.',
    ),
    'skinport_sales_history': PipelineDefinition(
        event_type='skinport_sales_history',
        datasource_id=2,
        kind='feed',
        loader_cls=SkinportSalesHistoryLoader,
        required_params=(),
        description='Skinport sales history to bronze (silver not implemented yet).',
    ),
    'test_api_connectors': PipelineDefinition(
        event_type='test_api_connectors',
        datasource_id=None,
        kind='check',
        check_fn=run_test_api_connectors,
        required_params=(),
        description='Connection test for every registered connector.',
    ),
}


def _validate_registry() -> None:
    """Validates the PIPELINES table itself at import time."""
    for event_type, definition in PIPELINES.items():
        if definition.event_type != event_type:
            raise RuntimeError(
                f"PIPELINES key '{event_type}' does not match its "
                f"PipelineDefinition.event_type '{definition.event_type}'."
            )
        if definition.kind not in ('feed', 'check'):
            raise RuntimeError(
                f"Pipeline '{event_type}' has invalid kind '{definition.kind}' "
                f"(expected 'feed' or 'check')."
            )
        if definition.kind == 'feed' and definition.loader_cls is None:
            raise RuntimeError(
                f"Feed pipeline '{event_type}' is missing loader_cls."
            )
        if definition.kind == 'check' and definition.check_fn is None:
            raise RuntimeError(
                f"Check pipeline '{event_type}' is missing check_fn."
            )


_validate_registry()


def validate_schedule_groups(schedule_groups: dict[str, list[str]]) -> None:
    """
    Fails loudly if any schedule group references an unknown event type.

    Called at import time with the real ``SCHEDULE_GROUPS`` so a typo or a
    removed pipeline breaks startup instead of silently never running.
    """
    unknown: dict[str, list[str]] = {}
    for group_name, event_types in schedule_groups.items():
        missing = [et for et in event_types if et not in PIPELINES]
        if missing:
            unknown[group_name] = missing
    if unknown:
        details = ', '.join(
            f"{group}: {', '.join(event_types)}"
            for group, event_types in unknown.items()
        )
        raise RuntimeError(
            "SCHEDULE_GROUPS references event types with no PipelineDefinition "
            f"in PIPELINES: {details}. Add the pipeline to "
            "chalicelib.orchestration.pipeline_registry.PIPELINES or fix the "
            "schedule group."
        )


def _validate_required_params(definition: PipelineDefinition, params: dict) -> None:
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


def run_feed_event(event_logger: 'EventLogger', definition: PipelineDefinition, **params):
    """
    Generic runner for ``kind='feed'`` pipelines.

    Validates ``required_params``, then runs the jobs in order —
    ``extract`` -> ``bronze_load`` -> ``silver_transform`` — each inside
    ``event_logger.job(stage=..., action=...)``. The bronze_load job's ID is
    passed to ``silver_transform``, which reads its input back from bronze
    by that job ID (never from in-memory extract data), keeping the
    ins_job_id/upd_job_id lineage intact. Each job's ``record_count`` is
    stamped: records extracted, records written to bronze, silver rows
    inserted or updated.

    Args:
        event_logger: Logger for the event being run.
        definition: The pipeline to execute.
        **params: Event params, forwarded to the loader stages.

    Returns:
        dict: Summary with a 'stages' mapping of stage name -> record count.

    Raises:
        ValueError: If a required param is missing or empty.
        Exception: Whatever the failing stage raised, after that job (and
            only that job) has been marked Failed; later stages never run.
    """
    _validate_required_params(definition, params)

    loader = definition.loader_cls(datasource_id=str(definition.datasource_id))
    logger.info(f"Running feed pipeline '{definition.event_type}'... event: {event_logger.event_id}")

    with event_logger.job(
        stage='extract', action=STAGE_ACTIONS['extract']
    ) as extract_job:
        raw_data = loader.extract(**params)
        extract_job.record_count = loader.count_records(raw_data)

    with event_logger.job(
        stage='bronze_load', action=STAGE_ACTIONS['bronze_load']
    ) as load_job:
        bronze_count = loader.bronze_load(raw_data, job_id=load_job.job_id)
        load_job.record_count = bronze_count

    with event_logger.job(
        stage='silver_transform', action=STAGE_ACTIONS['silver_transform']
    ) as silver_job:
        silver_count = loader.silver_transform(job_id=load_job.job_id, **params)
        silver_job.record_count = silver_count

    result = {
        'status': 'success',
        'event_type': definition.event_type,
        'stages': {
            'extract': extract_job.record_count,
            'bronze_load': load_job.record_count,
            'silver_transform': silver_job.record_count,
        },
    }
    logger.info(f"Feed pipeline result: {result}")
    return result


def run_check_event(event_logger: 'EventLogger', definition: PipelineDefinition, **params):
    """
    Generic runner for ``kind='check'`` pipelines.

    Validates ``required_params``, then delegates to the pipeline's
    ``check_fn(event_logger, **params)``, which creates one or more ``check``
    jobs via ``event_logger.job(stage='check', ...)`` and raises on failure
    (the failing job is marked Failed and the error propagates to the
    event). ``test_api_connectors`` keeps its behavior: every connector is
    tested, each in its own job, and the event fails if any fail.

    Args:
        event_logger: Logger for the event being run.
        definition: The pipeline to execute.
        **params: Event params, forwarded to the check function.

    Returns:
        Whatever ``check_fn`` returns (e.g. per-connector results).

    Raises:
        ValueError: If a required param is missing or empty.
        Exception: Whatever ``check_fn`` raised, after its job was marked
            Failed.
    """
    _validate_required_params(definition, params)

    logger.info(f"Running check pipeline '{definition.event_type}'... event: {event_logger.event_id}")
    result = definition.check_fn(event_logger, **params)
    logger.info(f"Check pipeline '{definition.event_type}' result: {result}")
    return result
