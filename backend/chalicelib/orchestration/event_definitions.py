"""
Declarations of every event the SQS consumer can run, and when they run.

This module holds data only — no execution or validation logic. Adding a
feed or scheduling one means editing this file (plus the ETL class it
names). The runner (``chalicelib.orchestration.runner``) executes these
definitions and validates them at import time.

Terminology (see docs/pipeline.md):

- **Event**: one run of one event definition for one datasource +
  operation. One SQS message, one ``event_log_details`` row.
- **Job**: one stage of an event: ``extract``, ``bronze_load`` or
  ``silver_transform`` (``ETL_STAGES``). Jobs run in order, never in
  parallel, one ``job_log_details`` row each.
- **Schedule group**: a named schedule (e.g. ``once_daily``) that enqueues a
  set of event types (``SCHEDULE_GROUPS``).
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

# ETL stages in execution order. An event runs a prefix of this sequence:
# each stage needs the previous one's output (bronze_load takes the extract
# payload, silver_transform reads bronze by the bronze_load job's ID).
ETL_STAGES = ('extract', 'bronze_load', 'silver_transform')


@dataclass(frozen=True)
class EventDefinition:
    """
    One event: what runs, for which datasource, and with which params.

    Attributes:
        event_type: The ``EVENT_DEFINITIONS`` key and SQS message
            ``event_type``; also the identity stored in ``event_log_details``.
            Named ``etl_{datasource}_{feed_name}`` (e.g.
            ``etl_csfloat_item_listings``; connection tests use
            ``test_connection`` as the feed name). Renaming one orphans its
            log history and schedules.
        datasource_id: Integer datasource ID (1 = CSFloat, 2 = Skinport,
            3 = market.csgo.com), stamped on the event and its jobs.
        etl_cls: FeedETL subclass whose stages the event runs.
        stages: The ETL stages to run, a prefix of ``ETL_STAGES``: e.g.
            ``('extract',)`` for a connection test (a successful extract
            proves the connection), all three for a full feed.
        required_params: Param names that must be present when the event is
            enqueued (e.g. ``('market_hash_names',)`` for listing details).
        description: One human-readable line, shown on the health page.
    """

    event_type: str
    datasource_id: int
    etl_cls: type[FeedETL]
    stages: tuple[str, ...] = ETL_STAGES
    required_params: tuple[str, ...] = ()
    description: str = ''


EVENT_DEFINITIONS: dict[str, EventDefinition] = {
    'etl_csfloat_item_listings': EventDefinition(
        event_type='etl_csfloat_item_listings',
        datasource_id=1,
        etl_cls=CSFloatListingETL,
        required_params=(),
        description='CSFloat price list: daily item_day_listing snapshot.',
    ),
    'etl_csfloat_item_listing_details': EventDefinition(
        event_type='etl_csfloat_item_listing_details',
        datasource_id=1,
        etl_cls=CSFloatListingDetailETL,
        required_params=('market_hash_names',),
        description='CSFloat per-listing details for requested items.',
    ),
    'etl_csfloat_test_connection': EventDefinition(
        event_type='etl_csfloat_test_connection',
        datasource_id=1,
        etl_cls=CSFloatListingETL,
        stages=('extract',),
        required_params=(),
        description='CSFloat API connection test.',
    ),
    'etl_market_csgo_item_listing_details': EventDefinition(
        event_type='etl_market_csgo_item_listing_details',
        datasource_id=3,
        etl_cls=MarketCsgoListingDetailETL,
        required_params=(),
        description='market.csgo.com full export into item_listing_detail.',
    ),
    'etl_market_csgo_item_listings': EventDefinition(
        event_type='etl_market_csgo_item_listings',
        datasource_id=3,
        etl_cls=MarketCsgoListingETL,
        required_params=(),
        description='market.csgo.com price summary: daily item_day_listing snapshot.',
    ),
    'etl_market_csgo_item_master': EventDefinition(
        event_type='etl_market_csgo_item_master',
        datasource_id=3,
        etl_cls=MarketCsgoItemMasterETL,
        required_params=(),
        description='market.csgo.com item_master (preferred item_type source) from the latest item_listing_details snapshot.',
    ),
    'etl_market_csgo_test_connection': EventDefinition(
        event_type='etl_market_csgo_test_connection',
        datasource_id=3,
        etl_cls=MarketCsgoListingDetailETL,
        stages=('extract',),
        required_params=(),
        description='market.csgo.com API connection test.',
    ),
    'etl_skinport_item_listings': EventDefinition(
        event_type='etl_skinport_item_listings',
        datasource_id=2,
        etl_cls=SkinportListingETL,
        required_params=(),
        description='Skinport /v1/items: daily item_day_listing snapshot (phases combined).',
    ),
    'etl_skinport_item_master': EventDefinition(
        event_type='etl_skinport_item_master',
        datasource_id=2,
        etl_cls=SkinportItemMasterETL,
        required_params=(),
        description='Skinport /v1/items into item_master (sets item_type on insert only).',
    ),
    'etl_skinport_item_sales_history': EventDefinition(
        event_type='etl_skinport_item_sales_history',
        datasource_id=2,
        etl_cls=SkinportSalesHistoryETL,
        required_params=(),
        description='Skinport sales history to bronze (silver not implemented yet).',
    ),
}

# Event types enqueued by each schedule group. Every entry must be a key of
# EVENT_DEFINITIONS (checked at import time by the runner).
SCHEDULE_GROUPS: dict[str, list[str]] = {
    'once_daily': ['etl_csfloat_test_connection'],
    'twice_daily': ['etl_csfloat_item_listings'],
}
