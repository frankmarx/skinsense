"""
Shared silver load for ``skinsense.item_day_listing``: one listing
summary per item, datasource and day; and for its per-phase detail,
``skinsense.item_paint_day_listing`` (``upsert_item_paint_day_listings``).

Each datasource's listing ETL turns its source records into one summary
per market_hash_name (dollars; columns the source lacks are None) and
calls ``upsert_item_day_listings``. That resolves item_ids by name
(inserting missing item_master rows, without a category; the item master
ETLs fill that) and upserts with operation-lineage semantics (see
chalicelib.etl.shared.upsert.conditional_upsert):

- ``day`` is the UTC date of the source snapshot, so re-running silver for
  the same bronze operation always lands on the same day.
- Price and count columns are compared; a row only changes when one of
  them does.
- ``snapshot_ts`` is written with any change but never compared: it is the
  time of the snapshot that last changed the row.
"""
import logging
from datetime import datetime, timezone

from sqlalchemy import text

from chalicelib.datasources import DatasourceInfo
from chalicelib.etl.shared.item_master import (
    bulk_get_or_create_items,
    link_parent_items,
    ensure_datasource_row,
    item_attributes_from_name,
)
from chalicelib.etl.shared.upsert import conditional_upsert
from chalicelib.models import ItemDayListing, ItemPaintDayListing, OperationLogDetails

logger = logging.getLogger('chalice')

# Rows per upsert statement.
BATCH_SIZE = 500

# Compared on conflict. Excludes the natural key (item_id, datasource_id,
# day), the lineage columns and snapshot_ts.
DATA_COLUMNS = [
    'listings_count',
    'min_price',
    'max_price',
    'mean_price',
    'median_price',
    'suggested_price',
]
REFRESH_COLUMNS = ['snapshot_ts']


def op_snapshot_ts(db, op_id) -> datetime:
    """
    The start time (UTC) of an operation, for sources whose snapshot carries no
    time of its own (the CSFloat price list). Stable for re-runs of the
    same bronze operation. Falls back to now when the operation row is missing.
    """
    start_time = db.query(OperationLogDetails.start_time).filter(
        OperationLogDetails.op_id == op_id
    ).order_by(OperationLogDetails.start_time).limit(1).scalar()
    if start_time is None:
        return datetime.now(timezone.utc).replace(microsecond=0)
    if start_time.tzinfo is None:
        # operation_log_details.start_time is a naive server timestamp (UTC).
        start_time = start_time.replace(tzinfo=timezone.utc)
    return start_time.astimezone(timezone.utc)


def upsert_item_day_listings(db, datasource: DatasourceInfo, op_id, snapshot_ts: datetime,
                             summaries: dict[str, dict]) -> dict:
    """
    Upserts one item_day_listing row per name in ``summaries``, after
    making sure the datasource row exists.

    Args:
        db: SQLAlchemy session (inside the ETL's transaction).
        datasource: The ETL's datasource (``FeedETL.datasource``).
        op_id: The bronze_load operation's UUID (lineage).
        snapshot_ts: Timezone-aware time of the source snapshot; its UTC
            date is the row's ``day``.
        summaries: {market_hash_name: {column: value}} with any of
            ``DATA_COLUMNS``; missing columns are stored as NULL.

    Returns:
        dict: 'inserted', 'updated', 'unchanged' (from conditional_upsert)
        plus 'unresolved' (names that got no item_id; expected 0) and
        'day'.
    """
    ensure_datasource_row(db, datasource)
    snapshot_ts = snapshot_ts.astimezone(timezone.utc)
    day = snapshot_ts.date()
    item_map, inserted = bulk_get_or_create_items(
        db=db,
        items_data=[{'full_name': name, **item_attributes_from_name(name)} for name in summaries],
        op_id=op_id,
    )
    if inserted:
        # New names get their parents (see link_parent_items).
        link_parent_items(db, op_id)

    values = []
    unresolved = 0
    for name, summary in summaries.items():
        item_id = item_map.get(name)
        if not item_id:
            unresolved += 1
            continue
        values.append({
            'item_id': item_id,
            'datasource_id': datasource.datasource_id,
            'day': day,
            **{column: summary.get(column) for column in DATA_COLUMNS},
            'snapshot_ts': snapshot_ts,
            'ins_op_id': op_id,
            'upd_op_id': op_id,
        })

    logger.info(f"Snapshot day: {day} (UTC).")
    counts = conditional_upsert(
        db=db,
        model=ItemDayListing,
        values=values,
        conflict_columns=['item_id', 'datasource_id', 'day'],
        data_columns=DATA_COLUMNS,
        refresh_columns=REFRESH_COLUMNS,
        batch_size=BATCH_SIZE,
        step="Day Listing Upsert",
    )
    return {**counts, 'unresolved': unresolved, 'day': day}


# (item_id, phase) -> paint_index for the given items: their parent's
# phase paints (parent_item_paint rows with a phase).
_PHASE_PAINTS = text("""
    SELECT im.item_id, pip.phase, pip.paint_index
    FROM skinsense.item_master im
    JOIN skinsense.parent_item_paint pip ON pip.parent_item_id = im.parent_item_id
    WHERE im.item_id = ANY(:item_ids) AND pip.phase IS NOT NULL
""")


def upsert_item_paint_day_listings(db, datasource: DatasourceInfo, op_id, snapshot_ts: datetime,
                                   summaries: dict[tuple[str, str], dict]) -> dict:
    """
    Upserts one item_paint_day_listing row per (market_hash_name, phase)
    in ``summaries``. Same lineage and change semantics as
    ``upsert_item_day_listings``, which should run first in the same
    transaction (it makes sure the datasource row exists).

    Each name resolves to its item_id (inserting a missing item_master
    row and linking its parent), then the phase name to the parent's
    ``parent_item_paint.paint_index`` (exact match on ``phase``). Entries
    that do not resolve, usually a finish the skin catalog does not list
    yet, are skipped and counted.

    Args:
        db: SQLAlchemy session (inside the ETL's transaction).
        datasource: The ETL's datasource (``FeedETL.datasource``).
        op_id: The bronze_load operation's UUID (lineage).
        snapshot_ts: Timezone-aware time of the source snapshot; its UTC
            date is the row's ``day``.
        summaries: {(market_hash_name, phase): {column: value}} with any of
            ``DATA_COLUMNS``; missing columns are stored as NULL.

    Returns:
        dict: 'inserted', 'updated', 'unchanged' (from conditional_upsert)
        plus 'unresolved' (entries with no item or paint).
    """
    snapshot_ts = snapshot_ts.astimezone(timezone.utc)
    day = snapshot_ts.date()
    names = {name for name, _ in summaries}
    item_map, inserted = bulk_get_or_create_items(
        db=db,
        items_data=[{'full_name': name, **item_attributes_from_name(name)} for name in names],
        op_id=op_id,
    )
    if inserted:
        # New names get their parents (see link_parent_items).
        link_parent_items(db, op_id)
    paints = {
        (item_id, phase): paint_index
        for item_id, phase, paint_index in db.execute(_PHASE_PAINTS, {'item_ids': list(item_map.values())})
    }

    values = []
    unresolved = 0
    for (name, phase), summary in summaries.items():
        item_id = item_map.get(name)
        paint_index = paints.get((item_id, phase))
        if paint_index is None:
            unresolved += 1
            continue
        values.append({
            'item_id': item_id,
            'paint_index': paint_index,
            'datasource_id': datasource.datasource_id,
            'day': day,
            **{column: summary.get(column) for column in DATA_COLUMNS},
            'snapshot_ts': snapshot_ts,
            'ins_op_id': op_id,
            'upd_op_id': op_id,
        })
    if unresolved:
        logger.warning(f"Skipped {unresolved:,} phase entries with no matching parent_item_paint row.")

    counts = conditional_upsert(
        db=db,
        model=ItemPaintDayListing,
        values=values,
        conflict_columns=['item_id', 'paint_index', 'datasource_id', 'day'],
        data_columns=DATA_COLUMNS,
        refresh_columns=REFRESH_COLUMNS,
        batch_size=BATCH_SIZE,
        step="Paint Day Listing Upsert",
    )
    return {**counts, 'unresolved': unresolved}
