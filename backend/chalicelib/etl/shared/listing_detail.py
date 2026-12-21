"""
Shared silver load for ``skinsense.item_listing_detail``: one row per
listing per datasource.

Each datasource's listing-detail ETL turns its source records into one
dict per listing (dollars; columns the source lacks are None) and calls
``upsert_item_listing_details``. That resolves item_ids by
market_hash_name (inserting missing item_master rows) and upserts on
(datasource_id, listing_id) with operation-lineage semantics (see
chalicelib.etl.shared.upsert.conditional_upsert).
"""
import logging

from chalicelib.datasources import DatasourceInfo
from chalicelib.etl.shared.item_master import (
    bulk_get_or_create_items,
    link_parent_items,
    ensure_datasource_row,
    item_attributes_from_name,
)
from chalicelib.etl.shared.upsert import conditional_upsert
from chalicelib.models import ItemListingDetail

logger = logging.getLogger('chalice')

# Rows per upsert statement.
BATCH_SIZE = 500

# Compared on conflict. Excludes the conflict key (datasource_id,
# listing_id), the lineage columns and the deprecated 'day' column (never
# written).
DATA_COLUMNS = [
    'item_id',
    'listing_created_ts',
    'listing_type',
    'list_price',
    'def_index',
    'paint_index',
    'paint_seed',
    'float_value',
    'is_stattrak',
    'is_souvenir',
]


def upsert_item_listing_details(db, datasource: DatasourceInfo, op_id, listings: dict[str, dict]) -> dict:
    """
    Upserts one item_listing_detail row per listing, after making sure the
    datasource row exists.

    Args:
        db: SQLAlchemy session (inside the ETL's transaction).
        datasource: The ETL's datasource (``FeedETL.datasource``).
        op_id: The bronze_load operation's UUID (lineage).
        listings: {listing_id: {'market_hash_name': ..., column: value}}
            with any of ``DATA_COLUMNS`` except ``item_id``; missing
            columns are stored as NULL.

    Returns:
        dict: 'inserted', 'updated', 'unchanged' (from conditional_upsert)
        plus 'unresolved' (listings whose item got no item_id; expected 0).
    """
    ensure_datasource_row(db, datasource)

    item_map: dict[str, str] = {}
    if listings:
        names = sorted({listing['market_hash_name'] for listing in listings.values()})
        item_map, inserted = bulk_get_or_create_items(
            db=db,
            items_data=[{'full_name': name, **item_attributes_from_name(name)} for name in names],
            op_id=op_id,
        )
        if inserted:
            # New names get their parents (see link_parent_items).
            link_parent_items(db, op_id)

    values = []
    unresolved = 0
    for listing_id, listing in listings.items():
        item_id = item_map.get(listing['market_hash_name'])
        if not item_id:
            unresolved += 1
            logger.warning("Skipping listing %s without a resolved item (operation %s)", listing_id, op_id)
            continue
        values.append({
            'listing_id': listing_id,
            'datasource_id': datasource.datasource_id,
            **{column: listing.get(column) for column in DATA_COLUMNS},
            'item_id': item_id,
            'ins_op_id': op_id,
            'upd_op_id': op_id,
        })

    counts = conditional_upsert(
        db=db,
        model=ItemListingDetail,
        values=values,
        conflict_columns=['datasource_id', 'listing_id'],
        data_columns=DATA_COLUMNS,
        batch_size=BATCH_SIZE,
        step="Listing Detail Upsert",
    )
    return {**counts, 'unresolved': unresolved}
