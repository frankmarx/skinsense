"""
market.csgo.com full-export pipeline: download the full-export index and
every chunk from the market.csgo.com API, persist each file verbatim to the
S3 bronze layer, and transform the requested rows into silver
``item_listing_detail`` rows.

Bronze is multi-object: one gzipped JSON file per API file under a per-job
prefix ``market_csgo/item_listing_details/<job_id>/`` (see
chalicelib.storage.bronze_s3), where ``<job_id>`` is the 'Loading Bronze'
job's job_log_details.job_id:

- ``market_csgo/item_listing_details/<job_id>/index.json.gz`` — the raw index
  (current chunk list + column order).
- ``market_csgo/item_listing_details/<job_id>/<chunk_name>.json.gz`` — each chunk's
  raw positional-array rows, verbatim.

The same bronze_load also writes one sorted Parquet copy of the whole
snapshot (see chalicelib.storage.bronze_parquet) for history queries. The
extract and bronze stages live in chalicelib.etl.market_csgo.full_export,
shared with the item master feed:

- ``market_csgo/item_listing_details_parquet/snapshot_date=<YYYY-MM-DD>/<job_id>.parquet``

Silver reads only the Parquet snapshot, pulling just the tracked names'
row groups; a job without one fails. Storing the export whole (rather than
pre-filtering) keeps bronze a faithful copy of the source and lets silver
re-run for any subset of items without re-fetching.

market.csgo.com listing identity is the export's ``id`` column, the
market.csgo.com offer id (unique per row in the export); silver rows key on
it with datasource_id '3'. ``classid``/``instanceid`` are NOT a listing
key: they describe the item's appearance, and one pair can cover thousands
of listings (~1.34M rows had only ~360k distinct pairs). Whether ``id``
survives a price change or relist is not yet verified across snapshots. Prices arrive as integer USD mills and are converted to
dollars in silver (silver stores dollars for every datasource).
"""
import logging
import uuid
from datetime import datetime, timedelta, timezone

from chalicelib.connectors.market_csgo.schemas import FullExportListing
from chalicelib.db import db_transaction
from chalicelib.etl.market_csgo.full_export import (
    MARKET_CSGO_DATASOURCE_ID,
    MARKET_CSGO_DATASOURCE_NAME,
    MARKET_CSGO_DATASOURCE_URL,
    PARQUET_SORT_COLUMN,
    MarketCsgoFullExportETL,
)
from chalicelib.etl.shared.item_master import (
    bulk_get_or_create_items,
    ensure_datasource_row,
    get_tracked_market_hash_names,
    item_attributes_from_name,
)
from chalicelib.etl.shared.upsert import conditional_upsert
from chalicelib.models import ItemListingDetail

logger = logging.getLogger('chalice')

FEED = 'item_listing_details'

# USD mills per dollar (market.csgo.com prices are integer mills).
MILLS_PER_DOLLAR = 1000

# Rows per upsert statement; keeps statement size and Neon round trips low.
BATCH_SIZE = 500

# Marketplace data columns compared/updated on conflict. Same contract as
# the CSFloat listing-detail ETL: excludes the conflict key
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


# The Parquet columns silver needs (everything FullExportListing requires
# plus the fields mapped into item_listing_detail).
PARQUET_SILVER_COLUMNS = [
    'id', 'market_hash_name', 'price', 'classid', 'instanceid',
    'stamp', 'float', 'paintseed', 'paintindex',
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
    timezone-aware UTC datetime, matching the CSFloat ETL's storage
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


class MarketCsgoListingDetailETL(MarketCsgoFullExportETL):
    """Full-export index + chunks -> S3 bronze -> silver upsert pipeline for
    market.csgo.com listing details. Extract and bronze stages are shared
    with the item master feed (see chalicelib.etl.market_csgo.full_export)."""

    feed = FEED

    @db_transaction
    def silver_transform(self, job_id: str, market_hash_names: list[str] | None = None, db=None) -> int:
        """
        Rebuilds listings from this job's bronze Parquet snapshot and
        upserts them into ``skinsense.item_listing_detail`` with
        datasource_id '3'.

        Everything is resolved from bronze by this job's ID, never from the
        in-memory extract payload, so silver can re-run against any job's
        bronze export regardless of which job wrote it. The source is
        ``market_csgo/item_listing_details_parquet/snapshot_date=<date>/<job_id>.parquet``,
        with the date taken from the job's bronze index ``time``. Only
        ``PARQUET_SILVER_COLUMNS`` are read, and the name filter is pushed
        down to row groups: the file is sorted by market_hash_name, so only
        the few row groups that can hold a requested name are decoded. A
        job with no Parquet snapshot fails; the JSON chunks are not read.

        Only tracked items are loaded: rows whose ``market_hash_name`` has
        ``item_master.track_listings = true``. When ``market_hash_names``
        is given it narrows that further to the requested names; requested
        names that are not tracked are skipped and logged. With no tracked
        items (or none of the requested names tracked) nothing is loaded
        and 0 is returned. The full export always stays in bronze (JSON
        and Parquet), so newly tracked items can be backfilled later.

        Bad rows are skipped and logged instead of failing the job, and
        noted on the job as ``bad_rows=<n> (invalid=…, duplicate=…,
        unresolved_item=…)``: rows that fail ``FullExportListing``
        validation (e.g. a null required field), earlier copies of a
        listing id seen twice (the last row is kept; file order is a
        stable sort of the export), and listings whose item could not be
        resolved. The upsert (see
        chalicelib.etl.shared.upsert.conditional_upsert) runs in batches
        with job-lineage semantics: unchanged rows are left untouched
        (including upd_job_id), changed rows get their data columns and
        upd_job_id refreshed, and ins_job_id is never modified.

        Returns:
            int: The number of silver rows inserted or updated.

        Raises:
            FileNotFoundError: If the job has no bronze Parquet snapshot.
        """
        job_uuid = uuid.UUID(str(job_id))
        tracked_names = set(get_tracked_market_hash_names(db))
        if market_hash_names:
            requested = set(market_hash_names)
            untracked = sorted(requested - tracked_names)
            if untracked:
                self.log(
                    f"Skipping {len(untracked)} requested name(s) without "
                    f"track_listings (job {job_id}): {', '.join(untracked)}"
                )
            names_filter = requested & tracked_names
        else:
            names_filter = tracked_names
        if not names_filter:
            self.log(f"No tracked items to load from market.csgo.com export (job {job_id}); silver unchanged")
            self.note_bad_rows(0)
            return 0

        table, parquet_uri = self.read_snapshot(
            job_id,
            columns=PARQUET_SILVER_COLUMNS,
            filters=[(PARQUET_SORT_COLUMN, 'in', sorted(names_filter))],
        )

        invalid = duplicate = unresolved = 0
        by_listing_id: dict[str, FullExportListing] = {}
        for record in table.to_pylist():
            # Parquet stores 'float' as float64; the schema field is the
            # API's string form. str() round-trips the value exactly.
            if record.get('float') is not None:
                record['float'] = str(record['float'])
            try:
                listing = FullExportListing(**record)
            except Exception as e:
                invalid += 1
                logger.warning(
                    "Skipping malformed market.csgo.com row in %s (job %s): %s",
                    parquet_uri, job_id, e,
                )
                continue
            listing_id = str(listing.id)
            if listing_id in by_listing_id:
                duplicate += 1
                logger.warning(
                    "Skipping duplicate listing %s in %s (job %s)",
                    listing_id, parquet_uri, job_id,
                )
            by_listing_id[listing_id] = listing

        ensure_datasource_row(
            db, MARKET_CSGO_DATASOURCE_ID, MARKET_CSGO_DATASOURCE_NAME, MARKET_CSGO_DATASOURCE_URL
        )

        item_map: dict[str, str] = {}
        if by_listing_id:
            items_data = []
            for market_hash_name in sorted({l.market_hash_name for l in by_listing_id.values()}):
                items_data.append({"full_name": market_hash_name, **item_attributes_from_name(market_hash_name)})
            item_map = bulk_get_or_create_items(db=db, items_data=items_data, job_id=job_uuid)

        detail_values = []
        for listing_id, listing in by_listing_id.items():
            item_id = item_map.get(listing.market_hash_name)
            if not item_id:
                unresolved += 1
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

        self.log(
            f"Silver market.csgo.com listing upsert (job {job_id}) from {parquet_uri}: "
            f"rows_read={table.num_rows}, rows_matched={len(by_listing_id)}, "
            f"inserted={counts['inserted']}, updated={counts['updated']}, "
            f"unchanged={counts['unchanged']}, invalid={invalid}, "
            f"duplicate={duplicate}, unresolved_item={unresolved}"
        )
        self.note_bad_rows(
            invalid + duplicate + unresolved,
            {'invalid': invalid, 'duplicate': duplicate, 'unresolved_item': unresolved},
        )
        return counts['inserted'] + counts['updated']
