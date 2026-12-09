"""
market.csgo.com full-export pipeline: download the full-export index and
every chunk from the market.csgo.com API, persist each file verbatim to the
S3 bronze layer, and transform the requested rows into silver
``item_listing_detail`` rows.

Bronze is multi-object: one gzipped JSON file per API file under a per-operation
prefix ``market_csgo/item_listing_details/<op_id>/`` (see
chalicelib.storage.bronze_s3), where ``<op_id>`` is the bronze_load
operation's operation_log_details.op_id:

- ``market_csgo/item_listing_details/<op_id>/index.json.gz`` — the raw index
  (current chunk list + column order).
- ``market_csgo/item_listing_details/<op_id>/<chunk_name>.json.gz`` — each chunk's
  raw positional-array rows, verbatim.

The same bronze_load also writes one sorted Parquet copy of the whole
snapshot (see chalicelib.storage.bronze_parquet) for history queries:

- ``market_csgo/item_listing_details_parquet/snapshot_date=<YYYY-MM-DD>/<op_id>.parquet``

This is the only feed that downloads the full export. The item master feed
(chalicelib.etl.market_csgo.item_master) reads this feed's Parquet snapshot
with ``read_snapshot`` instead of downloading the export again.

Silver reads only the Parquet snapshot, pulling just the tracked names'
row groups; an operation without one fails. Storing the export whole (rather than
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
from collections import Counter
from datetime import datetime, timedelta, timezone

from chalicelib.connectors.market_csgo.client import (
    get_full_export_chunk,
    get_full_export_index,
)
from chalicelib.connectors.market_csgo.schemas import FullExportListing
from chalicelib.db import db_transaction
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.etl.shared.item_master import (
    bulk_get_or_create_items,
    ensure_datasource_row,
    get_tracked_market_hash_names,
    item_attributes_from_name,
)
from chalicelib.etl.shared.upsert import conditional_upsert
from chalicelib.models import ItemListingDetail
from chalicelib.storage.bronze_parquet import (
    bronze_parquet_key,
    get_bronze_parquet,
    put_bronze_parquet,
    rows_to_arrow_table,
)
from chalicelib.storage.bronze_s3 import (
    bronze_file_key,
    get_bronze,
    put_bronze_file,
)
from chalicelib.utils.config import get_s3_bronze_bucket

logger = logging.getLogger('chalice')

DATASOURCE = 'market_csgo'
INDEX_FILENAME = 'index'

# market.csgo.com datasource row (FK target for silver rows).
MARKET_CSGO_DATASOURCE_ID = '3'
MARKET_CSGO_DATASOURCE_NAME = 'market.csgo.com'
MARKET_CSGO_DATASOURCE_URL = 'https://market.csgo.com'

# Column types for the Parquet snapshot. Source columns are kept under
# their API names with native units (price/old_price in USD mills, stamp as
# the raw UTC+3 string); op_id/snapshot_ts/chunk_name are added lineage.
# Columns the provider adds later are kept as strings automatically.
PARQUET_SCHEMA = {
    'op_id': 'category',
    'snapshot_ts': 'timestamp',
    'chunk_name': 'category',
    'price': 'int64',
    'id': 'int64',
    'market_hash_name': 'string',
    'classid': 'int64',
    'instanceid': 'int64',
    'asset': 'int64',
    'old_price': 'int64',
    'stamp': 'string',
    'base_id': 'int64',
    'float': 'float64',
    'phase': 'category',
    'paintseed': 'int64',
    'paintindex': 'int64',
    'stickers': 'string',
    'type': 'category',
    'chance_to_transfer': 'float64',
    'source': 'category',
}
PARQUET_SORT_COLUMN = 'market_hash_name'
# Left out of the Parquet copy (still in the bronze JSON). Measured across
# two exports 6 days apart: inspect_certificate is a per-item encoding that
# duplicates asset/float/paintseed/stickers (~47% of the file);
# real_instance equals instanceid on all but ~0.01% of rows.
PARQUET_DROP_COLUMNS = ('inspect_certificate', 'real_instance')


def snapshot_ts(index_time) -> datetime:
    """
    The snapshot time from the index 'time' field (unix epoch seconds, UTC),
    falling back to now when the index lacks it.
    """
    try:
        return datetime.fromtimestamp(int(index_time), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return datetime.now(timezone.utc).replace(microsecond=0)


FEED = 'item_listing_details'

# USD mills per dollar (market.csgo.com prices are integer mills).
MILLS_PER_DOLLAR = 1000

# Rows per upsert statement; keeps statement size and Neon round trips low.
BATCH_SIZE = 500

# Marketplace data columns compared/updated on conflict. Same contract as
# the CSFloat listing-detail ETL: excludes the conflict key
# (datasource_id, listing_id), ins_op_id, upd_op_id, and the deprecated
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


def read_snapshot(op_id: str, columns: list[str], filters=None):
    """
    Reads this feed's bronze Parquet snapshot for ``op_id`` (a listing-
    detail bronze_load operation), projected to ``columns`` and filtered with
    pyarrow ``filters``. The snapshot date comes from the operation's bronze
    index ``time``. Used by this feed's silver and by the item master feed.

    Returns:
        tuple[pyarrow.Table, str]: The rows and the snapshot's s3:// URI.

    Raises:
        FileNotFoundError: If the operation has no bronze Parquet snapshot.
    """
    index = get_bronze(bronze_file_key(DATASOURCE, FEED, op_id, INDEX_FILENAME))
    snapshot_date = snapshot_ts(index.get('time')).date()
    parquet_uri = f"s3://{get_s3_bronze_bucket()}/{bronze_parquet_key(DATASOURCE, FEED, snapshot_date, op_id)}"
    table = get_bronze_parquet(DATASOURCE, FEED, op_id, snapshot_date, columns=columns, filters=filters)
    if table is None:
        raise FileNotFoundError(f"No bronze Parquet snapshot for operation {op_id}: {parquet_uri}")
    return table, parquet_uri


class MarketCsgoListingDetailETL(FeedETL):
    """Full-export index + chunks -> S3 bronze -> silver upsert pipeline for
    market.csgo.com listing details."""

    def extract(self, **params) -> dict:
        """
        Fetches the full-export index (current chunk list + column order).

        Chunks are downloaded during bronze_load (one at a time, throttled
        under the provider's hard 5 req/s limit) so memory stays bounded:
        the full export is ~137 chunks × 10,000 rows (~300MB parsed).
        Returns the raw index exactly as the API returned it.

        Accepts the pipeline params for signature compatibility; filters
        apply in ``silver_transform`` only.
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

    def bronze_load(self, raw_data: dict, op_id: str) -> int:
        """
        Writes the index and every chunk to the S3 bronze layer for this operation.

        The index goes to ``market_csgo/item_listing_details/<op_id>/index.json.gz`` and
        each chunk's rows verbatim to
        ``market_csgo/item_listing_details/<op_id>/<chunk_name>.json.gz``; re-running the
        same operation overwrites the same keys, so SQS retries are idempotent.

        After every JSON object is stored, the whole snapshot is also
        written as one Parquet file sorted by ``market_hash_name``
        (``market_csgo/item_listing_details_parquet/snapshot_date=<date>/<op_id>.parquet``,
        date from the index ``time``), with each chunk's rows zipped with
        this operation's own index ``format``. Chunks are kept in memory as Arrow
        tables until the end so the file can be sorted; the SQS consumer's
        memory is sized for a full export.

        Rows the Parquet copy could not take cleanly (a value that does not
        fit its column type and was stored as null, or a row whose length
        does not match the index ``format``) are counted and noted on the
        operation as ``bad_rows=<n> (<column>=<count>, ...)``. They are still
        written; the JSON objects hold the originals.

        Returns:
            int: The number of raw chunk rows written to bronze (the index
            object is metadata and is not counted).
        """
        chunk_names = raw_data.get('items', [])
        columns = raw_data.get('format', [])
        snapshot = snapshot_ts(raw_data.get('time'))
        self.log(f"Writing full-export index and {len(chunk_names)} chunk(s) to bronze S3 for operation {op_id}")
        put_bronze_file(DATASOURCE, FEED, op_id, INDEX_FILENAME, raw_data)
        rows_written = 0
        bad_rows = 0
        problems: Counter = Counter()
        tables = []
        for chunk_name in chunk_names:
            rows = get_full_export_chunk(chunk_name)
            rows_written += len(rows)
            put_bronze_file(DATASOURCE, FEED, op_id, chunk_name, rows)
            conversion = rows_to_arrow_table(
                columns,
                rows,
                PARQUET_SCHEMA,
                constants={
                    'op_id': str(op_id),
                    'snapshot_ts': snapshot,
                    'chunk_name': chunk_name.removesuffix('.json'),
                },
                drop=PARQUET_DROP_COLUMNS,
            )
            tables.append(conversion.table)
            bad_rows += conversion.bad_rows
            problems.update(conversion.problems)
        prefix_uri = f"s3://{get_s3_bronze_bucket()}/{DATASOURCE}/{FEED}/{op_id}"
        self.log(f"Bronze objects written under: {prefix_uri}")

        parquet_uri = put_bronze_parquet(
            DATASOURCE, FEED, op_id, snapshot.date(), tables, sort_by=PARQUET_SORT_COLUMN
        )
        self.log(f"Bronze Parquet snapshot written to: {parquet_uri}")
        self.note_bad_rows(bad_rows, problems)
        return rows_written

    @db_transaction
    def silver_transform(self, op_id: str, market_hash_names: list[str] | None = None, db=None) -> int:
        """
        Rebuilds listings from this operation's bronze Parquet snapshot and
        upserts them into ``skinsense.item_listing_detail`` with
        datasource_id '3'.

        Everything is resolved from bronze by this operation's ID, never from the
        in-memory extract payload, so silver can re-run against any operation's
        bronze export regardless of which operation wrote it. The source is
        ``market_csgo/item_listing_details_parquet/snapshot_date=<date>/<op_id>.parquet``,
        with the date taken from the operation's bronze index ``time``. Only
        ``PARQUET_SILVER_COLUMNS`` are read, and the name filter is pushed
        down to row groups: the file is sorted by market_hash_name, so only
        the few row groups that can hold a requested name are decoded. A
        operation with no Parquet snapshot fails; the JSON chunks are not read.

        Only tracked items are loaded: rows whose ``market_hash_name`` has
        ``item_master.track_listings = true``. When ``market_hash_names``
        is given it narrows that further to the requested names; requested
        names that are not tracked are skipped and logged. With no tracked
        items (or none of the requested names tracked) nothing is loaded
        and 0 is returned. The full export always stays in bronze (JSON
        and Parquet), so newly tracked items can be backfilled later.

        Bad rows are skipped and logged instead of failing the operation, and
        noted on the operation as ``bad_rows=<n> (invalid=…, duplicate=…,
        unresolved_item=…)``: rows that fail ``FullExportListing``
        validation (e.g. a null required field), earlier copies of a
        listing id seen twice (the last row is kept; file order is a
        stable sort of the export), and listings whose item could not be
        resolved. The upsert (see
        chalicelib.etl.shared.upsert.conditional_upsert) runs in batches
        with operation-lineage semantics: unchanged rows are left untouched
        (including upd_op_id), changed rows get their data columns and
        upd_op_id refreshed, and ins_op_id is never modified.

        Returns:
            int: The number of silver rows inserted or updated.

        Raises:
            FileNotFoundError: If the operation has no bronze Parquet snapshot.
        """
        op_uuid = uuid.UUID(str(op_id))
        tracked_names = set(get_tracked_market_hash_names(db))
        if market_hash_names:
            requested = set(market_hash_names)
            untracked = sorted(requested - tracked_names)
            if untracked:
                self.log(
                    f"Skipping {len(untracked)} requested name(s) without "
                    f"track_listings (operation {op_id}): {', '.join(untracked)}"
                )
            names_filter = requested & tracked_names
        else:
            names_filter = tracked_names
        if not names_filter:
            self.log(f"No tracked items to load from market.csgo.com export (operation {op_id}); silver unchanged")
            self.note_bad_rows(0)
            return 0

        table, parquet_uri = read_snapshot(
            op_id,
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
                    "Skipping malformed market.csgo.com row in %s (operation %s): %s",
                    parquet_uri, op_id, e,
                )
                continue
            listing_id = str(listing.id)
            if listing_id in by_listing_id:
                duplicate += 1
                logger.warning(
                    "Skipping duplicate listing %s in %s (operation %s)",
                    listing_id, parquet_uri, op_id,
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
            item_map = bulk_get_or_create_items(db=db, items_data=items_data, op_id=op_uuid)

        detail_values = []
        for listing_id, listing in by_listing_id.items():
            item_id = item_map.get(listing.market_hash_name)
            if not item_id:
                unresolved += 1
                logger.warning(
                    "Skipping listing %s without a resolved item (operation %s)",
                    listing_id, op_id,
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

        self.log(
            f"Silver market.csgo.com listing upsert (operation {op_id}) from {parquet_uri}: "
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
