"""
CSFloat listing-detail pipeline: extract raw listings from the CSFloat API,
persist the raw response to the S3 bronze layer, and transform it into
silver ``item_listing_detail`` rows.

Bronze is one gzipped JSON object per job at
``csfloat/listing_detail/<job_id>.json.gz`` (see chalicelib.storage.bronze_s3),
where ``<job_id>`` is the 'Loading Bronze' job's job_log_details.job_id.
Silver rows carry that job ID in ``ins_job_id``/``upd_job_id`` so every row
points back to the bronze object it came from.
"""
import logging
import uuid
from datetime import datetime

from chalicelib.connectors.csfloat.client import get_item_listing_details
from chalicelib.connectors.csfloat.schemas import ListingDetail
from chalicelib.db import db_transaction
from chalicelib.event_definition.helpers.csfloat_helpers import parse_market_hash_name
from chalicelib.event_definition.helpers.generic_helpers import bulk_get_or_create_items
from chalicelib.loaders.feed_loader import FeedLoader
from chalicelib.loaders.upsert import conditional_upsert
from chalicelib.models import ItemListingDetail
from chalicelib.storage.bronze_s3 import get_bronze, put_bronze

logger = logging.getLogger('chalice')

DATASOURCE = 'csfloat'
ENDPOINT = 'listing_detail'

# Rows per upsert statement; keeps statement size and Neon round trips low.
BATCH_SIZE = 500

# Marketplace data columns compared/updated on conflict. Excludes the
# conflict key (datasource_id, listing_id), ins_job_id, upd_job_id, and the
# deprecated 'day' column (never written by this loader).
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


class CSFloatListingDetailLoader(FeedLoader):
    """Extract -> S3 bronze -> silver upsert pipeline for CSFloat listing details."""

    def extract(self, market_hash_names: list[str]) -> list[dict]:
        """
        Fetches every active CSFloat listing for each requested item.

        Parameter-only: the caller decides which items to fetch. Returns the
        raw API records (list of dicts) exactly as the API returned them.
        """
        self.log(f"Extracting listing details from CSFloat for {len(market_hash_names)} item(s)")
        raw_listings: list[dict] = []
        for market_hash_name in market_hash_names:
            raw_listings.extend(get_item_listing_details(market_hash_name))
        self.log(f"Extracted {len(raw_listings)} listing detail record(s)")
        return raw_listings

    def bronze_load(self, raw_data: list[dict], job_id: str) -> str:
        """
        Writes the raw extract to the S3 bronze layer for this job.

        The payload is stored verbatim (gzipped JSON) at
        ``csfloat/listing_detail/<job_id>.json.gz``; re-running the same job
        overwrites the same key, so SQS retries are idempotent.
        """
        self.log(f"Writing {len(raw_data)} raw record(s) to bronze S3 for job {job_id}")
        bronze_uri = put_bronze(DATASOURCE, ENDPOINT, job_id, raw_data)
        self.log(f"Bronze object written: {bronze_uri}")
        return bronze_uri

    @db_transaction
    def silver_transform(self, bronze_uri: str, job_id: str, db=None):
        """
        Rebuilds listings from the bronze S3 object and upserts them into
        ``skinsense.item_listing_detail``.

        Malformed records are skipped and logged instead of failing the
        batch. The upsert (see chalicelib.loaders.upsert.conditional_upsert)
        runs in batches with job-lineage semantics: unchanged rows are left
        untouched (including upd_job_id), changed rows get their data
        columns and upd_job_id refreshed, and ins_job_id is never modified.
        """
        records = get_bronze(bronze_uri)
        if not isinstance(records, list) or not records:
            return {"status": "error", "message": "No bronze records found for this job"}

        job_uuid = uuid.UUID(str(job_id))

        details: list[ListingDetail] = []
        skipped = 0
        for record in records:
            try:
                details.append(ListingDetail(**record))
            except Exception as e:
                skipped += 1
                logger.warning(
                    "Skipping malformed CSFloat listing record (job %s): %s",
                    job_id, e,
                )

        by_listing_id: dict[str, ListingDetail] = {}
        for detail in details:
            if detail.id in by_listing_id:
                skipped += 1
                logger.warning(
                    "Skipping duplicate listing %s in payload (job %s)",
                    detail.id, job_id,
                )
            by_listing_id[detail.id] = detail

        items_to_resolve = []
        for detail in by_listing_id.values():
            market_hash_name = detail.item.get('market_hash_name')
            if not market_hash_name:
                skipped += 1
                logger.warning(
                    "Skipping listing %s without item.market_hash_name (job %s)",
                    detail.id, job_id,
                )
                continue
            gun, skin, wear, stattrack = parse_market_hash_name(market_hash_name)
            items_to_resolve.append({
                "full_name": market_hash_name,
                "item_type": gun,
                "wear": wear,
                "stat_track": stattrack,
            })

        item_map = bulk_get_or_create_items(db=db, items_data=items_to_resolve, job_id=job_uuid)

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
                "list_price": detail.price,
                "def_index": item.get('def_index'),
                "paint_index": item.get('paint_index'),
                "paint_seed": item.get('paint_seed'),
                "float_value": item.get('float_value'),
                "is_stattrak": item.get('is_stattrak'),
                "is_souvenir": item.get('is_souvenir'),
                "ins_job_id": job_uuid,
                "upd_job_id": job_uuid,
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
            f"Silver listing detail upsert (job {job_id}): "
            f"inserted={inserted}, updated={updated}, unchanged={unchanged}, skipped={skipped}"
        )
        return {
            "status": "success",
            "processed_items": len(records),
            "inserted": inserted,
            "updated": updated,
            "unchanged": unchanged,
            "skipped": skipped,
        }
