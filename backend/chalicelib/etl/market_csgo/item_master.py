"""
market.csgo.com item master pipeline: load every distinct item
(market_hash_name + category) in the latest full export into
``skinsense.item_master``.

market.csgo.com has no item-catalog endpoint with a category; the full
export's ``type`` column is the only source of it. This feed does not
download the export itself: it reads the Parquet snapshot the listing-detail
feed already wrote (chalicelib.etl.market_csgo.item_listing_details), so
the export is pulled once. Run it after the ``market_csgo_item_listing_details`` job (the
``load_market_csgo`` manager does).

- extract finds the newest
  ``market_csgo/item_listing_details_parquet/snapshot_date=<date>/<op_id>.parquet``
  (or the one for the ``source_op_id`` param, to re-run an older export).
- bronze_load writes a small pointer to that snapshot at
  ``market_csgo/item_master/<op_id>.json.gz``, so silver resolves its
  input from bronze by its own bronze_load operation ID.
- silver reads only ``market_hash_name`` and ``type`` from the snapshot.

The export lists offers, so an item appears here only while at least one
offer for it is listed (~27.8k items on 2026-12-08).

market.csgo.com is the preferred source for item_master.item_type: its
``type`` replaces the stored category on matched items (never with a null;
Sticker Slabs are always "Charm"; see chalicelib.etl.shared.item_type).
Skinport's item master feed only sets categories on rows it inserts.
"""
import logging
import uuid
from collections import Counter, defaultdict

from chalicelib.db import db_transaction
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.etl.market_csgo.item_listing_details import (
    DATASOURCE,
    FEED as SOURCE_FEED,
    read_snapshot,
)
from chalicelib.etl.shared.item_master import format_sync_counts, sync_item_master
from chalicelib.etl.shared.item_type import market_csgo_item_type
from chalicelib.storage.bronze_parquet import latest_bronze_parquet
from chalicelib.storage.bronze_s3 import bronze_key, get_bronze, put_bronze

logger = logging.getLogger('chalice')

FEED = 'item_master'

# The Parquet columns silver needs.
PARQUET_ITEM_COLUMNS = ['market_hash_name', 'type']


class MarketCsgoItemMasterETL(FeedETL):
    """Listing-detail Parquet snapshot -> item_master load for market.csgo.com."""

    def extract(self, source_op_id: str | None = None, **params) -> dict:
        """
        Picks the full-export snapshot to load: the listing-detail
        bronze_load operation ``source_op_id`` when given, else the most recently
        written listing-detail Parquet snapshot.

        Returns:
            dict: ``{'source_feed', 'source_op_id'}``, the pointer
            bronze_load stores.

        Raises:
            FileNotFoundError: If no listing-detail snapshot exists yet.
        """
        if not source_op_id:
            latest = latest_bronze_parquet(DATASOURCE, SOURCE_FEED)
            if latest is None:
                raise FileNotFoundError(
                    f"No {DATASOURCE}/{SOURCE_FEED} Parquet snapshot in bronze; "
                    "run the market_csgo_item_listing_details job first"
                )
            source_op_id = latest.op_id
        self.log(f"Using market.csgo.com {SOURCE_FEED} snapshot from operation {source_op_id}")
        return {'source_feed': SOURCE_FEED, 'source_op_id': str(source_op_id)}

    def count_records(self, raw_data) -> int | None:
        """The extract payload names one snapshot."""
        return 1 if raw_data else None

    def bronze_load(self, raw_data: dict, op_id: str) -> int:
        """
        Stores the snapshot pointer at ``market_csgo/item_master/<op_id>.json.gz``
        so silver (and any re-run) reads the same snapshot. Returns 1.
        """
        uri = put_bronze(DATASOURCE, FEED, op_id, raw_data)
        self.log(f"Snapshot pointer written to: {uri}")
        return 1

    @db_transaction
    def silver_transform(self, op_id: str, db=None, **params) -> int:
        """
        Loads every distinct item in the listing-detail Parquet snapshot
        this operation's bronze pointer names into
        item_master (see chalicelib.etl.shared.item_master.sync_item_master):
        items are looked up by market_hash_name, matched rows are updated
        when their category or name-derived columns changed, and names
        with no row are inserted. market.csgo.com's category overwrites the
        stored one (``update_item_type=True``).

        Bad rows are counted and noted on the operation as ``bad_rows=<n>
        (missing_name=…, conflicting_type=…)``: offers with no
        market_hash_name are skipped; a name listed under more than one
        ``type`` (not seen in practice) takes its most common non-null
        type and counts once.

        Logs the load confirmation: "found x matched items in item_master;
        updated y of the matched items; inserted z new items".

        Returns:
            int: item_master rows inserted or updated.
        """
        # Imported here, not at module level: app.py imports every ETL, and
        # only the sqs-consumer Lambda has pyarrow (from the AWS SDK for
        # pandas layer). A top-level import crashes the API Lambda.
        import pyarrow as pa

        op_uuid = uuid.UUID(str(op_id))
        pointer = get_bronze(bronze_key(DATASOURCE, FEED, op_id))
        table, parquet_uri = read_snapshot(pointer['source_op_id'], columns=PARQUET_ITEM_COLUMNS)

        # Distinct (name, type) pairs with their offer counts. 'type' is
        # dictionary-encoded in Parquet; decode it for grouping.
        names = table.column('market_hash_name')
        types = table.column('type').cast(pa.string())
        pairs = pa.table({'market_hash_name': names, 'type': types}) \
            .group_by(['market_hash_name', 'type'], use_threads=False) \
            .aggregate([([], 'count_all')])

        type_counts: dict[str, Counter] = defaultdict(Counter)
        missing_name = 0
        for name, raw_type, count in zip(
            pairs.column('market_hash_name').to_pylist(),
            pairs.column('type').to_pylist(),
            pairs.column('count_all').to_pylist(),
        ):
            if not name:
                missing_name += count
                continue
            type_counts[name][raw_type] += count

        items: dict[str, str | None] = {}
        conflicting = 0
        for name, counts in type_counts.items():
            non_null = [(n, t) for t, n in counts.items() if t]
            if len(non_null) > 1:
                conflicting += 1
                logger.warning("market.csgo.com lists %s under several types: %s (operation %s)", name, dict(counts), op_id)
            raw_type = max(non_null)[1] if non_null else None
            items[name] = market_csgo_item_type(name, raw_type)

        counts = sync_item_master(db, items, op_uuid, update_item_type=True)
        self.log(
            f"market.csgo.com item_master load (operation {op_id}) from {parquet_uri}: "
            f"{format_sync_counts(counts)}; offers_read={table.num_rows:,}, "
            f"no_type={sum(1 for t in items.values() if t is None):,}"
        )
        self.note_bad_rows(
            missing_name + conflicting,
            {'missing_name': missing_name, 'conflicting_type': conflicting},
        )
        return counts['inserted'] + counts['updated']
