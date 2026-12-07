"""
CSFloat price-list pipeline: extract the global price list from the CSFloat
API, persist the raw response to the S3 bronze layer, and transform it into
silver ``item_day_listing`` rows (one daily snapshot per item).

Bronze is one gzipped JSON object per job at
``csfloat/price_list/<job_id>.json.gz`` (see chalicelib.storage.bronze_s3),
where ``<job_id>`` is the 'Loading Bronze' job's job_log_details.job_id.
Silver rows carry that job ID in ``ins_job_id``/``upd_job_id`` so every row
points back to the bronze object it came from. Bronze keeps prices in the
API's native integer cents; silver stores dollars (min_price = cents/100),
the unit convention for every datasource's silver rows.
"""
import logging
import uuid
from datetime import date

from chalicelib.connectors.csfloat.client import get_item_listings
from chalicelib.connectors.csfloat.schemas import Listing
from chalicelib.db import db_transaction
from chalicelib.event_definition.helpers.csfloat_helpers import parse_market_hash_name
from chalicelib.event_definition.helpers.generic_helpers import (
    bulk_get_or_create_items,
    ensure_datasource_row,
)
from chalicelib.loaders.feed_loader import FeedLoader
from chalicelib.loaders.upsert import conditional_upsert
from chalicelib.models import ItemDayListing
from chalicelib.storage.bronze_s3 import bronze_key, get_bronze, put_bronze

logger = logging.getLogger('chalice')

DATASOURCE = 'csfloat'
ENDPOINT = 'price_list'

# CSFloat prices are integer USD cents; silver stores dollars.
CENTS_PER_DOLLAR = 100

# CSFloat datasource row (FK target for silver rows).
CSFLOAT_DATASOURCE_ID = '1'
CSFLOAT_DATASOURCE_NAME = 'CSFloat'
CSFLOAT_DATASOURCE_URL = 'https://csfloat.com'

# Rows per upsert statement.
BATCH_SIZE = 500

# Marketplace data columns compared/updated on conflict. Unlike
# ItemListingDetail, 'day' is part of the natural key (the daily snapshot
# identity), so it is written on insert and never compared.
DATA_COLUMNS = ['listings_count', 'min_price']


class CSFloatListingLoader(FeedLoader):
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

    def bronze_load(self, raw_data: list[dict], job_id: str) -> int:
        """
        Writes the raw extract to the S3 bronze layer for this job.

        The payload is stored verbatim (gzipped JSON) at
        ``csfloat/price_list/<job_id>.json.gz``; re-running the same job
        overwrites the same key, so SQS retries are idempotent.

        Returns:
            int: The number of raw records written to bronze.
        """
        self.log(f"Writing {len(raw_data)} raw record(s) to bronze S3 for job {job_id}")
        bronze_uri = put_bronze(DATASOURCE, ENDPOINT, job_id, raw_data)
        self.log(f"Bronze object written: {bronze_uri}")
        return len(raw_data)

    @db_transaction
    def silver_transform(self, job_id: str, db=None) -> int:
        """
        Rebuilds price-list entries from the bronze S3 object for this job
        and upserts them into ``skinsense.item_day_listing`` as today's
        snapshot.

        The input is read back from bronze by the bronze_load job's ID
        (``csfloat/price_list/<job_id>.json.gz``), never from the in-memory
        extract payload, so silver can re-run against any job's bronze
        object. Malformed records are skipped and logged instead of failing
        the batch. The upsert (see
        chalicelib.loaders.upsert.conditional_upsert) conflicts on the
        natural key (item_id, datasource_id, day) with job-lineage
        semantics: unchanged rows are left untouched (including
        upd_job_id), changed rows get their data columns and upd_job_id
        refreshed, and ins_job_id is never modified.

        Returns:
            int: The number of silver rows inserted or updated.
        """
        records = get_bronze(bronze_key(DATASOURCE, ENDPOINT, job_id))
        if not isinstance(records, list) or not records:
            logger.warning("No bronze records found for job %s", job_id)
            return 0

        ensure_datasource_row(
            db, CSFLOAT_DATASOURCE_ID, CSFLOAT_DATASOURCE_NAME, CSFLOAT_DATASOURCE_URL
        )

        job_uuid = uuid.UUID(str(job_id))
        today = date.today()

        listings: list[Listing] = []
        skipped = 0
        for record in records:
            try:
                listings.append(Listing(**record))
            except Exception as e:
                skipped += 1
                logger.warning(
                    "Skipping malformed CSFloat price list record (job %s): %s",
                    job_id, e,
                )

        by_name: dict[str, Listing] = {}
        for listing in listings:
            if listing.market_hash_name in by_name:
                skipped += 1
                logger.warning(
                    "Skipping duplicate price list entry %s in payload (job %s)",
                    listing.market_hash_name, job_id,
                )
            by_name[listing.market_hash_name] = listing

        items_to_resolve = []
        for market_hash_name in by_name:
            gun, skin, wear, stattrack, souvenir = parse_market_hash_name(market_hash_name)
            items_to_resolve.append({
                "full_name": market_hash_name,
                "item_type": gun,
                "wear": wear,
                "stat_track": stattrack,
                "souvenir": souvenir,
            })

        item_map = bulk_get_or_create_items(db=db, items_data=items_to_resolve, job_id=job_uuid)

        listing_values = []
        for market_hash_name, listing in by_name.items():
            item_id = item_map.get(market_hash_name)
            if not item_id:
                continue

            listing_values.append({
                "item_id": item_id,
                "datasource_id": self.datasource_id,
                "day": today,
                "listings_count": listing.quantity,
                "min_price": listing.min_price / CENTS_PER_DOLLAR,
                "ins_job_id": job_uuid,
                "upd_job_id": job_uuid,
            })

        counts = conditional_upsert(
            db=db,
            model=ItemDayListing,
            values=listing_values,
            conflict_columns=['item_id', 'datasource_id', 'day'],
            data_columns=DATA_COLUMNS,
            batch_size=BATCH_SIZE,
        )
        inserted, updated, unchanged = counts['inserted'], counts['updated'], counts['unchanged']

        self.log(
            f"Silver item day listing upsert (job {job_id}): "
            f"inserted={inserted}, updated={updated}, unchanged={unchanged}, skipped={skipped}"
        )
        return inserted + updated
