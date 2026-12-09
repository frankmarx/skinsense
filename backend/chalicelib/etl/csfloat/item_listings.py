"""
CSFloat price-list pipeline: extract the global price list from the CSFloat
API, persist the raw response to the S3 bronze layer, and transform it into
silver ``item_day_listing`` rows (one daily snapshot per item).

Bronze is one gzipped JSON object per operation at
``csfloat/item_listings/<op_id>.json.gz`` (see chalicelib.storage.bronze_s3),
where ``<op_id>`` is the bronze_load operation's operation_log_details.op_id.
Silver rows carry that operation ID in ``ins_op_id``/``upd_op_id`` so every row
points back to the bronze object it came from. Bronze keeps prices in the
API's native integer cents; silver stores dollars (min_price = cents/100),
the unit convention for every datasource's silver rows.
"""
import logging
import uuid

from chalicelib.connectors.csfloat.client import get_item_listings
from chalicelib.connectors.csfloat.schemas import Listing
from chalicelib.db import db_transaction
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.etl.shared.day_listing import op_snapshot_ts, upsert_item_day_listings
from chalicelib.etl.shared.item_master import ensure_datasource_row
from chalicelib.storage.bronze_s3 import bronze_key, get_bronze, put_bronze

logger = logging.getLogger('chalice')

DATASOURCE = 'csfloat'
FEED = 'item_listings'

# CSFloat prices are integer USD cents; silver stores dollars.
CENTS_PER_DOLLAR = 100

# CSFloat datasource row (FK target for silver rows).
CSFLOAT_DATASOURCE_ID = '1'
CSFLOAT_DATASOURCE_NAME = 'CSFloat'
CSFLOAT_DATASOURCE_URL = 'https://csfloat.com'

class CSFloatListingETL(FeedETL):
    """Extract -> S3 bronze -> silver upsert pipeline for the CSFloat price list."""

    def extract(self) -> list[dict]:
        """
        Fetches the global CSFloat price list.
        Returns the raw API records (list of dicts) exactly as the API
        returned them.
        """
        self.log("Extracting item listings from CSFloat price list")
        raw_listings = get_item_listings()
        self.log(f"Extracted {len(raw_listings)} price list record(s)")
        return raw_listings

    def bronze_load(self, raw_data: list[dict], op_id: str) -> int:
        """
        Writes the raw extract to the S3 bronze layer for this operation.

        The payload is stored verbatim (gzipped JSON) at
        ``csfloat/item_listings/<op_id>.json.gz``; re-running the same operation
        overwrites the same key, so SQS retries are idempotent.

        Returns:
            int: The number of raw records written to bronze.
        """
        self.log(f"Writing {len(raw_data)} raw record(s) to bronze S3 for operation {op_id}")
        bronze_uri = put_bronze(DATASOURCE, FEED, op_id, raw_data)
        self.log(f"Bronze object written: {bronze_uri}")
        return len(raw_data)

    @db_transaction
    def silver_transform(self, op_id: str, db=None) -> int:
        """
        Rebuilds price-list entries from the bronze S3 object for this operation
        and upserts them into ``skinsense.item_day_listing`` (see
        chalicelib.etl.shared.day_listing). The row's ``day`` and
        ``snapshot_ts`` come from the bronze operation's start time (UTC): the
        price list has no snapshot time of its own.

        The input is read back from bronze by the bronze_load operation's ID
        (``csfloat/item_listings/<op_id>.json.gz``), never from the in-memory
        extract payload, so silver can re-run against any operation's bronze
        object. Malformed records are skipped and logged instead of failing
        the batch. The upsert (see
        chalicelib.etl.shared.upsert.conditional_upsert) conflicts on the
        natural key (item_id, datasource_id, day) with operation-lineage
        semantics: unchanged rows are left untouched (including
        upd_op_id), changed rows get their data columns and upd_op_id
        refreshed, and ins_op_id is never modified.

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
        listings: list[Listing] = []
        skipped = 0
        for record in records:
            try:
                listings.append(Listing(**record))
            except Exception as e:
                skipped += 1
                logger.warning(
                    "Skipping malformed CSFloat price list record (operation %s): %s",
                    op_id, e,
                )

        by_name: dict[str, Listing] = {}
        for listing in listings:
            if listing.market_hash_name in by_name:
                skipped += 1
                logger.warning(
                    "Skipping duplicate price list entry %s in payload (operation %s)",
                    listing.market_hash_name, op_id,
                )
            by_name[listing.market_hash_name] = listing

        summaries = {
            name: {
                "listings_count": listing.quantity,
                "min_price": listing.min_price / CENTS_PER_DOLLAR,
            }
            for name, listing in by_name.items()
        }
        # The price list carries no snapshot time: use the bronze operation's
        # start time, so re-runs of this operation land on the same day.
        snapshot_ts = op_snapshot_ts(db, op_uuid)
        counts = upsert_item_day_listings(db, self.datasource_id, op_uuid, snapshot_ts, summaries)
        inserted, updated, unchanged = counts['inserted'], counts['updated'], counts['unchanged']

        self.log(
            f"Silver item day listing upsert (operation {op_id}): day={counts['day']}, "
            f"inserted={inserted}, updated={updated}, unchanged={unchanged}, skipped={skipped}"
        )
        return inserted + updated
