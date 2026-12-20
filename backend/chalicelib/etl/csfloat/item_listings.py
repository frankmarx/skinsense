"""
CSFloat price list into silver ``item_day_listing`` (one daily snapshot
per item). Bronze, lineage and stage order: docs/flows/pipeline-run.md.

Bronze keeps the API's integer cents; silver stores dollars
(min_price = cents / 100).
"""
import logging
import uuid

from chalicelib.connectors.csfloat.client import get_item_listings
from chalicelib.connectors.csfloat.schemas import Listing
from chalicelib.datasources import CSFLOAT
from chalicelib.db import db_transaction
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.etl.shared.day_listing import op_snapshot_ts, upsert_item_day_listings

logger = logging.getLogger('chalice')

# CSFloat prices are integer USD cents; silver stores dollars.
CENTS_PER_DOLLAR = 100


class CSFloatListingETL(FeedETL):
    """CSFloat price list -> bronze -> item_day_listing."""

    datasource = CSFLOAT
    feed = 'item_listings'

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

    @db_transaction
    def silver_transform(self, op_id: str, db=None) -> int:
        """
        Upserts one item_day_listing row per price-list entry in this
        operation's bronze object (see chalicelib.etl.shared.day_listing).
        The row's ``day`` and ``snapshot_ts`` come from the bronze
        operation's start time (UTC): the price list has no snapshot time of
        its own. Malformed and duplicate records are skipped and logged.

        Returns:
            int: The number of silver rows inserted or updated.
        """
        records = self.read_bronze(op_id)
        if not isinstance(records, list) or not records:
            logger.warning("No bronze records found for operation %s", op_id)
            return 0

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
        counts = upsert_item_day_listings(db, self.datasource, op_uuid, snapshot_ts, summaries)
        inserted, updated, unchanged = counts['inserted'], counts['updated'], counts['unchanged']

        self.log(
            f"Silver item day listing upsert (operation {op_id}): day={counts['day']}, "
            f"inserted={inserted}, updated={updated}, unchanged={unchanged}, skipped={skipped}"
        )
        return inserted + updated
