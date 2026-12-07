"""
market.csgo.com full-export pipeline: download the full-export index and
every chunk from the market.csgo.com API, persist each file verbatim to the
S3 bronze layer, and transform the requested rows into silver
``item_listing_detail`` rows.

Bronze is multi-object: one gzipped JSON file per API file under a per-job
prefix ``market_csgo/full_export/<job_id>/`` (see
chalicelib.storage.bronze_s3), where ``<job_id>`` is the 'Loading Bronze'
job's job_log_details.job_id:

- ``market_csgo/full_export/<job_id>/index.json.gz`` — the raw index
  (current chunk list + column order).
- ``market_csgo/full_export/<job_id>/<chunk_name>.json.gz`` — each chunk's
  raw positional-array rows, verbatim.

Chunk rows are positional arrays in the index ``format`` order; the silver
transform zips them with the format before validating against the
connector's schema. Storing chunks whole (rather than pre-filtering) keeps
bronze a faithful copy of the source and lets silver re-run for any subset
of items without re-fetching.

market.csgo.com listing identity is ``<classid>_<instanceid>`` (Steam asset
identity, stable across relists); silver rows key on that with
datasource_id '3'. Prices arrive as integer USD mills and are converted to
dollars in silver (silver stores dollars for every datasource).
"""
import logging
import uuid
from datetime import datetime, timedelta, timezone

from chalicelib.connectors.market_csgo.client import (
    get_full_export_chunk,
    get_full_export_index,
)
from chalicelib.connectors.market_csgo.schemas import FullExportListing
from chalicelib.db import db_transaction
from chalicelib.event_definition.helpers.csfloat_helpers import parse_market_hash_name
from chalicelib.event_definition.helpers.generic_helpers import (
    bulk_get_or_create_items,
    ensure_datasource_row,
)
from chalicelib.loaders.feed_loader import FeedLoader
from chalicelib.loaders.upsert import conditional_upsert
from chalicelib.models import ItemListingDetail
from chalicelib.storage.bronze_s3 import (
    bronze_file_key,
    bronze_job_prefix,
    get_bronze,
    list_bronze_prefix,
    put_bronze_file,
)
from chalicelib.utils.config import get_s3_bronze_bucket

logger = logging.getLogger('chalice')

DATASOURCE = 'market_csgo'
ENDPOINT = 'full_export'
INDEX_FILENAME = 'index'

# market.csgo.com datasource row (FK target for silver rows).
MARKET_CSGO_DATASOURCE_ID = '3'
MARKET_CSGO_DATASOURCE_NAME = 'market.csgo.com'
MARKET_CSGO_DATASOURCE_URL = 'https://market.csgo.com'

# USD mills per dollar (market.csgo.com prices are integer mills).
MILLS_PER_DOLLAR = 1000

# Rows per upsert statement; keeps statement size and Neon round trips low.
BATCH_SIZE = 500

# Marketplace data columns compared/updated on conflict. Same contract as
# the CSFloat listing-detail loader: excludes the conflict key
# (datasource_id, listing_id), ins_job_id, upd_job_id, and the deprecated
# 'day' column.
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


def _is_stattrak(market_hash_name: str) -> bool:
    return market_hash_name.startswith('StatTrak™') or market_hash_name.startswith('★ StatTrak™')


def _is_souvenir(market_hash_name: str) -> bool:
    return market_hash_name.startswith('Souvenir')


# market.csgo.com 'stamp' values ("2026-12-02 00:23:32") are in the
# provider's server timezone, UTC+3 — verified by comparing fresh listing
# stamps and chunk filenames (unix epoch) against the index 'time' field.
STAMP_TIMEZONE = timezone(timedelta(hours=3))


def _parse_stamp(stamp) -> datetime | None:
    """
    Parses a market.csgo.com listing timestamp (UTC+3 server time) into a
    timezone-aware UTC datetime, matching the CSFloat loader's storage
    convention.
    """
    if not stamp:
        return None
    try:
        return datetime.strptime(stamp, '%Y-%m-%d %H:%M:%S').replace(tzinfo=STAMP_TIMEZONE).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _parse_float(value) -> float | None:
    """
    Parses the full-export 'float' column ("0.3165942132473" or null) into
    a float.
    """
    if value is None or value == '':
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class MarketCsgoFullExportLoader(FeedLoader):
    """Full-export index + chunks -> S3 bronze -> silver upsert pipeline for
    market.csgo.com listing details."""

    def extract(self, **params) -> dict:
        """
        Fetches the full-export index (current chunk list + column order).

        Chunks are downloaded during bronze_load (one at a time, throttled
        under the provider's hard 5 req/s limit) so memory stays bounded:
        the full export is ~137 chunks × 10,000 rows (~300MB parsed).
        Returns the raw index exactly as the API returned it.

        Accepts the pipeline params for signature compatibility; the
        by-item ``market_hash_names`` filter is applied in
        ``silver_transform`` only.
        """
        self.log("Extracting full-export index from market.csgo.com")
        index = get_full_export_index()
        self.log(
            f"Index: {len(index.get('items', []))} chunk(s), "
            f"format of {len(index.get('format', []))} column(s)"
        )
        return index

    def count_records(self, raw_data) -> int | None:
        """The extract payload is the index document; its record count is
        the number of chunk files it enumerates."""
        if isinstance(raw_data, dict):
            return len(raw_data.get('items', []))
        return None

    def bronze_load(self, raw_data: dict, job_id: str) -> int:
        """
        Writes the index and every chunk to the S3 bronze layer for this job.

        The index goes to ``market_csgo/full_export/<job_id>/index.json.gz``
        and each chunk's rows verbatim to
        ``market_csgo/full_export/<job_id>/<chunk_name>.json.gz``; re-running
        the same job overwrites the same keys, so SQS retries are
        idempotent. The job prefix URI is derivable from the job ID via
        ``bronze_job_prefix(DATASOURCE, ENDPOINT, job_id)``, which
        ``silver_transform`` uses to read the objects back.

        Returns:
            int: The number of raw chunk rows written to bronze (the index
            object is metadata and is not counted).
        """
        chunk_names = raw_data.get('items', [])
        self.log(f"Writing full-export index and {len(chunk_names)} chunk(s) to bronze S3 for job {job_id}")
        put_bronze_file(DATASOURCE, ENDPOINT, job_id, INDEX_FILENAME, raw_data)
        rows_written = 0
        for chunk_name in chunk_names:
            rows = get_full_export_chunk(chunk_name)
            rows_written += len(rows)
            put_bronze_file(DATASOURCE, ENDPOINT, job_id, chunk_name, rows)
        prefix_uri = f"s3://{get_s3_bronze_bucket()}/{DATASOURCE}/{ENDPOINT}/{job_id}"
        self.log(f"Bronze objects written under: {prefix_uri}")
        return rows_written

    @db_transaction
    def silver_transform(self, job_id: str, market_hash_names: list[str] | None = None, db=None) -> int:
        """
        Rebuilds listings from the bronze S3 objects for this job and
        upserts them into ``skinsense.item_listing_detail`` with
        datasource_id '3'.

        Everything is resolved from the bronze prefix for this job's ID
        (``market_csgo/full_export/<job_id>/``), never from the in-memory
        extract payload, so silver can re-run against any job's bronze
        export regardless of which job wrote it. When
        ``market_hash_names`` is given, only rows for those names are
        loaded; when omitted, every row in the export is loaded.

        Chunks are streamed one at a time (read -> zip rows with the index
        format -> filter -> validate -> upsert) so memory stays bounded.
        Malformed records are skipped and logged instead of failing the
        batch. The upsert (see
        chalicelib.loaders.upsert.conditional_upsert) runs in batches with
        job-lineage semantics: unchanged rows are left untouched (including
        upd_job_id), changed rows get their data columns and upd_job_id
        refreshed, and ins_job_id is never modified.

        Returns:
            int: The number of silver rows inserted or updated.
        """
        bronze_prefix = bronze_job_prefix(DATASOURCE, ENDPOINT, job_id)
        index = get_bronze(bronze_file_key(DATASOURCE, ENDPOINT, job_id, INDEX_FILENAME))
        columns = index.get('format', [])

        chunk_keys = [
            key for key in list_bronze_prefix(bronze_prefix)
            if not key.endswith(f"/{INDEX_FILENAME}.json.gz")
        ]
        if not chunk_keys:
            logger.warning("No bronze chunk objects found for job %s", job_id)
            return 0

        job_uuid = uuid.UUID(str(job_id))
        names_filter = set(market_hash_names) if market_hash_names else None

        ensure_datasource_row(
            db, MARKET_CSGO_DATASOURCE_ID, MARKET_CSGO_DATASOURCE_NAME, MARKET_CSGO_DATASOURCE_URL
        )

        item_map: dict[str, str] = {}

        def resolve_items(names: list[str]) -> None:
            """
            Resolves ItemMaster rows for any names not yet in item_map,
            creating them as needed, in one bulk call.
            """
            missing = sorted({n for n in names if n not in item_map})
            if not missing:
                return
            items_data = []
            for market_hash_name in missing:
                gun, skin, wear, stattrack, souvenir = parse_market_hash_name(market_hash_name)
                items_data.append({
                    "full_name": market_hash_name,
                    "item_type": gun,
                    "wear": wear,
                    "stat_track": stattrack,
                    "souvenir": souvenir,
                })
            item_map.update(bulk_get_or_create_items(db=db, items_data=items_data, job_id=job_uuid))

        inserted = updated = unchanged = skipped = 0
        rows_scanned = rows_matched = 0

        for chunk_key in chunk_keys:
            rows = get_bronze(chunk_key)
            if not isinstance(rows, list):
                logger.warning("Skipping non-list bronze chunk %s (job %s)", chunk_key, job_id)
                continue
            rows_scanned += len(rows)

            by_listing_id: dict[str, FullExportListing] = {}
            for row in rows:
                record = dict(zip(columns, row)) if isinstance(row, list) else row
                name = record.get('market_hash_name') if isinstance(record, dict) else None
                if names_filter is not None and name not in names_filter:
                    continue
                try:
                    listing = FullExportListing(**record)
                except Exception as e:
                    skipped += 1
                    logger.warning(
                        "Skipping malformed market.csgo.com row in %s (job %s): %s",
                        chunk_key, job_id, e,
                    )
                    continue
                listing_id = f"{listing.classid}_{listing.instanceid}"
                if listing_id in by_listing_id:
                    skipped += 1
                    logger.warning(
                        "Skipping duplicate listing %s in %s (job %s)",
                        listing_id, chunk_key, job_id,
                    )
                by_listing_id[listing_id] = listing

            rows_matched += len(by_listing_id)
            if not by_listing_id:
                continue

            resolve_items([l.market_hash_name for l in by_listing_id.values()])

            detail_values = []
            for listing_id, listing in by_listing_id.items():
                item_id = item_map.get(listing.market_hash_name)
                if not item_id:
                    skipped += 1
                    logger.warning(
                        "Skipping listing %s without a resolved item (job %s)",
                        listing_id, job_id,
                    )
                    continue

                detail_values.append({
                    "listing_id": listing_id,
                    "item_id": item_id,
                    "datasource_id": self.datasource_id,
                    "listing_created_ts": _parse_stamp(listing.stamp),
                    "listing_type": None,  # full-export rows carry no listing type
                    "list_price": listing.price / MILLS_PER_DOLLAR,
                    "def_index": None,  # not exposed by market.csgo.com
                    "paint_index": listing.paintindex,
                    "paint_seed": listing.paintseed,
                    "float_value": _parse_float(listing.float_value),
                    "is_stattrak": _is_stattrak(listing.market_hash_name),
                    "is_souvenir": _is_souvenir(listing.market_hash_name),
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
            inserted += counts['inserted']
            updated += counts['updated']
            unchanged += counts['unchanged']

        self.log(
            f"Silver market.csgo.com listing upsert (job {job_id}): "
            f"chunks={len(chunk_keys)}, rows_scanned={rows_scanned}, "
            f"rows_matched={rows_matched}, inserted={inserted}, "
            f"updated={updated}, unchanged={unchanged}, skipped={skipped}"
        )
        return inserted + updated
