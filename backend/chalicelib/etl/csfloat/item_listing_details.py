"""
CSFloat per-listing details into silver ``item_listing_detail``. Bronze,
lineage and stage order: docs/flows/pipeline-run.md.

Bronze keeps the API's integer cents; silver stores dollars
(list_price = cents / 100).
"""
import logging
import uuid
from datetime import datetime

from chalicelib.connectors.csfloat.client import get_item_listing_details
from chalicelib.connectors.csfloat.schemas import ListingDetail
from chalicelib.datasources import CSFLOAT
from chalicelib.db import SessionLocal, db_transaction
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.etl.shared.item_master import get_tracked_market_hash_names
from chalicelib.etl.shared.listing_detail import upsert_item_listing_details

logger = logging.getLogger('chalice')

# CSFloat prices are integer USD cents; silver stores dollars.
CENTS_PER_DOLLAR = 100


class CSFloatListingDetailETL(FeedETL):
    """CSFloat listings per item -> bronze -> item_listing_detail."""

    datasource = CSFLOAT
    feed = 'item_listing_details'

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

    @db_transaction
    def silver_transform(self, op_id: str, market_hash_names: list[str] | None = None, db=None) -> int:
        """
        Upserts one item_listing_detail row per listing in this operation's
        bronze object (see chalicelib.etl.shared.listing_detail).

        ``market_hash_names`` is accepted for the runner's signature and
        ignored: the extract already scoped bronze to the requested (or
        tracked) items. Malformed records, duplicate listing ids and
        listings without ``item.market_hash_name`` are skipped and logged.

        Returns:
            int: The number of silver rows inserted or updated.
        """
        records = self.read_bronze(op_id)
        if not isinstance(records, list) or not records:
            logger.warning("No bronze records found for operation %s", op_id)
            return 0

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

        listings: dict[str, dict] = {}
        for detail in by_listing_id.values():
            item = detail.item
            market_hash_name = item.get('market_hash_name')
            if not market_hash_name:
                skipped += 1
                logger.warning(
                    "Skipping listing %s without item.market_hash_name (operation %s)",
                    detail.id, op_id,
                )
                continue
            listings[detail.id] = {
                "market_hash_name": market_hash_name,
                "listing_created_ts": datetime.fromisoformat(detail.created_at.replace('Z', '+00:00')),
                "listing_type": detail.type,
                "list_price": detail.price / CENTS_PER_DOLLAR,
                "def_index": item.get('def_index'),
                "paint_index": item.get('paint_index'),
                "paint_seed": item.get('paint_seed'),
                "float_value": item.get('float_value'),
                "is_stattrak": item.get('is_stattrak'),
                "is_souvenir": item.get('is_souvenir'),
            }

        counts = upsert_item_listing_details(db, self.datasource, op_uuid, listings)
        inserted, updated, unchanged = counts['inserted'], counts['updated'], counts['unchanged']

        self.log(
            f"Silver listing detail upsert (operation {op_id}): "
            f"inserted={inserted}, updated={updated}, unchanged={unchanged}, skipped={skipped}"
        )
        return inserted + updated
