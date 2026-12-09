"""
CSFloat listing-detail pipeline: extract raw listings from the CSFloat API,
persist the raw response to the S3 bronze layer, and transform it into
silver ``item_listing_detail`` rows.

Bronze is one gzipped JSON object per operation at
``csfloat/item_listing_details/<op_id>.json.gz`` (see chalicelib.storage.bronze_s3),
where ``<op_id>`` is the bronze_load operation's operation_log_details.op_id.
Silver rows carry that operation ID in ``ins_op_id``/``upd_op_id`` so every row
points back to the bronze object it came from. Bronze keeps prices in the
API's native integer cents; silver stores dollars (list_price = cents/100),
the unit convention for every datasource's silver rows.
"""
import logging
import uuid
from datetime import datetime

from chalicelib.connectors.csfloat.client import get_item_listing_details
from chalicelib.connectors.csfloat.schemas import ListingDetail
from chalicelib.db import SessionLocal, db_transaction
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.etl.shared.item_master import (
    bulk_get_or_create_items,
    ensure_datasource_row,
    get_tracked_market_hash_names,
    item_attributes_from_name,
)
from chalicelib.etl.shared.upsert import conditional_upsert
from chalicelib.models import ItemListingDetail
from chalicelib.storage.bronze_s3 import bronze_key, get_bronze, put_bronze

logger = logging.getLogger('chalice')

DATASOURCE = 'csfloat'
FEED = 'item_listing_details'

# CSFloat prices are integer USD cents; silver stores dollars.
CENTS_PER_DOLLAR = 100

# CSFloat datasource row (FK target for silver rows).
CSFLOAT_DATASOURCE_ID = '1'
CSFLOAT_DATASOURCE_NAME = 'CSFloat'
CSFLOAT_DATASOURCE_URL = 'https://csfloat.com'

# Rows per upsert statement; keeps statement size and Neon round trips low.
BATCH_SIZE = 500

# Marketplace data columns compared/updated on conflict. Excludes the
# conflict key (datasource_id, listing_id), ins_op_id, upd_op_id, and the
# deprecated 'day' column (never written by this ETL).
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


class CSFloatListingDetailETL(FeedETL):
    """Extract -> S3 bronze -> silver upsert pipeline for CSFloat listing details."""

    def extract(self, market_hash_names: list[str] | None = None) -> list[dict]:
        """
        Fetches every active CSFloat listing for each requested item.

        With no ``market_hash_names`` (e.g. on a schedule), fetches every
        item with ``item_master.track_listings = true``. A single string is
        wrapped into a one-element list. Returns the raw API records (list
        of dicts) exactly as the API returned them.

        Expensive: CSFloat pages 50 listings at a time per item, so keep the
        tracked set small.
        """
        if isinstance(market_hash_names, str):
            market_hash_names = [market_hash_names]
        if not market_hash_names:
            with SessionLocal() as db:
                market_hash_names = get_tracked_market_hash_names(db)
            self.log(f"No market_hash_names given; using {len(market_hash_names)} tracked item(s)")
        self.log(f"Extracting listing details from CSFloat for {len(market_hash_names)} item(s)")
        raw_listings: list[dict] = []
        for market_hash_name in market_hash_names:
            raw_listings.extend(get_item_listing_details(market_hash_name))
        self.log(f"Extracted {len(raw_listings)} listing detail record(s)")
        return raw_listings

    def bronze_load(self, raw_data: list[dict], op_id: str) -> int:
        """
        Writes the raw extract to the S3 bronze layer for this operation.

        The payload is stored verbatim (gzipped JSON) at
        ``csfloat/item_listing_details/<op_id>.json.gz``; re-running the same operation
        overwrites the same key, so SQS retries are idempotent.

        Returns:
            int: The number of raw records written to bronze.
        """
        self.log(f"Writing {len(raw_data)} raw record(s) to bronze S3 for operation {op_id}")
        bronze_uri = put_bronze(DATASOURCE, FEED, op_id, raw_data)
        self.log(f"Bronze object written: {bronze_uri}")
        return len(raw_data)

    @db_transaction
    def silver_transform(self, op_id: str, market_hash_names: list[str] | None = None, db=None) -> int:
        """
        Rebuilds listings from the bronze S3 object for this operation and
        upserts them into ``skinsense.item_listing_detail``.

        The input is read back from bronze by the bronze_load operation's ID
        (``csfloat/item_listing_details/<op_id>.json.gz``), never from the
        in-memory extract payload, so silver can re-run against any operation's
        bronze object. ``market_hash_names`` is accepted for the runner's
        signature compatibility and ignored: the extract already scoped the
        bronze payload to the requested (or tracked) items. Malformed
        records are skipped and logged instead of failing the batch. The
        upsert (see chalicelib.etl.shared.upsert.conditional_upsert) runs in
        batches with operation-lineage semantics: unchanged rows are left
        untouched (including upd_op_id), changed rows get their data
        columns and upd_op_id refreshed, and ins_op_id is never modified.

        Returns:
            int: The number of silver rows inserted or updated.
        """
        records = get_bronze(bronze_key(DATASOURCE, FEED, op_id))
        if not isinstance(records, list) or not records:
            logger.warning("No bronze records found for operation %s", op_id)
            return 0

        ensure_datasource_row(
            db, CSFLOAT_DATASOURCE_ID, CSFLOAT_DATASOURCE_NAME, CSFLOAT_DATASOURCE_URL
        )

        op_uuid = uuid.UUID(str(op_id))

        details: list[ListingDetail] = []
        skipped = 0
        for record in records:
            try:
                details.append(ListingDetail(**record))
            except Exception as e:
                skipped += 1
                logger.warning(
                    "Skipping malformed CSFloat listing record (operation %s): %s",
                    op_id, e,
                )

        by_listing_id: dict[str, ListingDetail] = {}
        for detail in details:
            if detail.id in by_listing_id:
                skipped += 1
                logger.warning(
                    "Skipping duplicate listing %s in payload (operation %s)",
                    detail.id, op_id,
                )
            by_listing_id[detail.id] = detail

        items_to_resolve = []
        for detail in by_listing_id.values():
            market_hash_name = detail.item.get('market_hash_name')
            if not market_hash_name:
                skipped += 1
                logger.warning(
                    "Skipping listing %s without item.market_hash_name (operation %s)",
                    detail.id, op_id,
                )
                continue
            items_to_resolve.append({"full_name": market_hash_name, **item_attributes_from_name(market_hash_name)})

        item_map = bulk_get_or_create_items(db=db, items_data=items_to_resolve, op_id=op_uuid)

        detail_values = []
        for detail in by_listing_id.values():
            market_hash_name = detail.item.get('market_hash_name')
            item_id = item_map.get(market_hash_name)
            if not item_id:
                continue

            item = detail.item
            detail_values.append({
                "listing_id": detail.id,
                "item_id": item_id,
                "datasource_id": self.datasource_id,
                "listing_created_ts": datetime.fromisoformat(detail.created_at.replace('Z', '+00:00')),
                "listing_type": detail.type,
                "list_price": detail.price / CENTS_PER_DOLLAR,
                "def_index": item.get('def_index'),
                "paint_index": item.get('paint_index'),
                "paint_seed": item.get('paint_seed'),
                "float_value": item.get('float_value'),
                "is_stattrak": item.get('is_stattrak'),
                "is_souvenir": item.get('is_souvenir'),
                "ins_op_id": op_uuid,
                "upd_op_id": op_uuid,
            })

        counts = conditional_upsert(
            db=db,
            model=ItemListingDetail,
            values=detail_values,
            conflict_columns=['datasource_id', 'listing_id'],
            data_columns=DATA_COLUMNS,
            batch_size=BATCH_SIZE,
        )
        inserted, updated, unchanged = counts['inserted'], counts['updated'], counts['unchanged']

        self.log(
            f"Silver listing detail upsert (operation {op_id}): "
            f"inserted={inserted}, updated={updated}, unchanged={unchanged}, skipped={skipped}"
        )
        return inserted + updated
