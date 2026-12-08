"""
Declarations of every job, manager and schedule: what runs, in what order,
and when.

This module holds data only — no execution or validation logic. Adding a
feed or scheduling one means editing this file (plus the ETL class it
names). The runner (``chalicelib.orchestration.runner``) executes these
definitions and validates them at import time.

Terminology (see docs/pipeline.md):

- **Event**: one EventBridge schedule trigger, or one manual run from the
  admin panel. Dispatches one SQS message per manager. One
  ``event_log_details`` row.
- **Manager**: an ordered list of jobs (``MANAGERS``), run one after another
  in one consumer Lambda invocation. Managers never run in parallel (the
  consumer has reserved concurrency 1), but the managers of one event run
  in no guaranteed order: anything whose order matters belongs in the same
  manager. One ``manager_log_details`` row per run.
- **Job**: one ETL run (``JOB_DEFINITIONS``). One ``job_log_details`` row.
- **Operation**: one stage of a job: ``extract``, ``bronze_load`` or
  ``silver_transform`` (``ETL_STAGES``). One ``operation_log_details`` row;
  the bronze_load operation's ``op_id`` keys bronze objects and silver
  lineage (``ins_op_id``/``upd_op_id``).
- **Schedule**: an EventBridge cron rule and the managers each trigger
  dispatches (``SCHEDULES``).
"""
from dataclasses import dataclass

from chalicelib.etl.csfloat.item_listing_details import CSFloatListingDetailETL
from chalicelib.etl.csfloat.item_listings import CSFloatListingETL
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.etl.market_csgo.item_listing_details import MarketCsgoListingDetailETL
from chalicelib.etl.market_csgo.item_listings import MarketCsgoListingETL
from chalicelib.etl.market_csgo.item_master import MarketCsgoItemMasterETL
from chalicelib.etl.skinport.item_listings import SkinportListingETL
from chalicelib.etl.skinport.item_master import SkinportItemMasterETL
from chalicelib.etl.skinport.item_sales_history import SkinportSalesHistoryETL

# ETL stages in execution order. A job runs a prefix of this sequence: each
# stage needs the previous one's output (bronze_load takes the extract
# payload, silver_transform reads bronze by the bronze_load operation's ID).
ETL_STAGES = ('extract', 'bronze_load', 'silver_transform')


@dataclass(frozen=True)
class JobDefinition:
    """
    One job: which ETL runs, for which datasource, and with which params.

    Attributes:
        datasource_id: Integer datasource ID (1 = CSFloat, 2 = Skinport,
            3 = market.csgo.com), stamped on the job and its operations.
        etl_cls: FeedETL subclass whose stages the job runs.
        stages: The ETL stages to run, a prefix of ``ETL_STAGES``: e.g.
            ``('extract',)`` for a connection test (a successful extract
            proves the connection), all three for a full feed.
        required_params: Param names that must be given when the job runs.
            A job with required params can only run manually (a schedule
            has no params to give it).
        description: One human-readable line.

    The job's name is its ``JOB_DEFINITIONS`` key: ``<datasource>_<feed>``
    (connection tests use ``test_connection`` as the feed). Renaming one
    orphans its log history.
    """

    datasource_id: int
    etl_cls: type[FeedETL]
    stages: tuple[str, ...] = ETL_STAGES
    required_params: tuple[str, ...] = ()
    description: str = ''


@dataclass(frozen=True)
class Schedule:
    """
    One EventBridge rule.

    Attributes:
        cron: An EventBridge cron expression, in UTC, e.g.
            ``'cron(0 6 * * ? *)'`` for 06:00 UTC daily.
        managers: The managers each trigger dispatches, one SQS message
            each. They run one at a time in no guaranteed order.
        description: One human-readable line.
        enabled: False keeps the schedule out of EventBridge (no Lambda,
            no rule after the next ``chalice deploy``); it can still be run
            manually (``POST /events/sync`` with ``{"schedule": ...}``).
    """

    cron: str
    managers: tuple[str, ...]
    description: str = ''
    enabled: bool = True


JOB_DEFINITIONS: dict[str, JobDefinition] = {
    'csfloat_item_listings': JobDefinition(
        datasource_id=1,
        etl_cls=CSFloatListingETL,
        description='CSFloat price list: daily item_day_listing snapshot.',
    ),
    'csfloat_item_listing_details': JobDefinition(
        datasource_id=1,
        etl_cls=CSFloatListingDetailETL,
        description=(
            'CSFloat per-listing details for the given market_hash_names, '
            'or every item with item_master.track_listings when none are given.'
        ),
    ),
    'csfloat_test_connection': JobDefinition(
        datasource_id=1,
        etl_cls=CSFloatListingETL,
        stages=('extract',),
        description='CSFloat API connection test.',
    ),
    'market_csgo_item_listing_details': JobDefinition(
        datasource_id=3,
        etl_cls=MarketCsgoListingDetailETL,
        description='market.csgo.com full export into item_listing_detail.',
    ),
    'market_csgo_item_listings': JobDefinition(
        datasource_id=3,
        etl_cls=MarketCsgoListingETL,
        description='market.csgo.com price summary: daily item_day_listing snapshot.',
    ),
    'market_csgo_item_master': JobDefinition(
        datasource_id=3,
        etl_cls=MarketCsgoItemMasterETL,
        description=(
            'market.csgo.com item_master (preferred item_type source) '
            'from the latest item_listing_details snapshot.'
        ),
    ),
    'market_csgo_test_connection': JobDefinition(
        datasource_id=3,
        etl_cls=MarketCsgoListingDetailETL,
        stages=('extract',),
        description='market.csgo.com API connection test.',
    ),
    'skinport_item_listings': JobDefinition(
        datasource_id=2,
        etl_cls=SkinportListingETL,
        description='Skinport /v1/items: daily item_day_listing snapshot (phases combined).',
    ),
    'skinport_item_master': JobDefinition(
        datasource_id=2,
        etl_cls=SkinportItemMasterETL,
        description='Skinport /v1/items into item_master (sets item_type on insert only).',
    ),
    'skinport_item_sales_history': JobDefinition(
        datasource_id=2,
        etl_cls=SkinportSalesHistoryETL,
        description='Skinport sales history to bronze (silver not implemented yet).',
    ),
}

# Ordered jobs per manager. A manager runs its jobs one after another, in
# this order, in one Lambda invocation; a failed job stops the manager (the
# remaining jobs are logged as Skipped). Comment why the order matters.
MANAGERS: dict[str, tuple[str, ...]] = {
    'load_market_csgo': (
        # Downloads the full export (the only download of it).
        'market_csgo_item_listing_details',
        # Reads the Parquet snapshot the job above just wrote.
        'market_csgo_item_master',
        'market_csgo_item_listings',
    ),
    'load_skinport': (
        # Before listings: Skinport only sets item_type on rows it inserts,
        # so its item master should insert new names before listings do.
        'skinport_item_master',
        'skinport_item_listings',
    ),
    'load_csfloat': (
        'csfloat_item_listings',
        # No params on a schedule: pulls every tracked item.
        'csfloat_item_listing_details',
    ),
}

# EventBridge rules. Each gets its own scheduler Lambda
# (``scheduler_<name>``), created by ``chalice deploy``.
SCHEDULES: dict[str, Schedule] = {
    'once_daily': Schedule(
        cron='cron(0 6 * * ? *)',
        managers=('load_market_csgo', 'load_skinport', 'load_csfloat'),
        description='Daily load of every datasource at 06:00 UTC.',
        # Off until the pipeline is verified on prod; manual runs only.
        enabled=False,
    ),
}
