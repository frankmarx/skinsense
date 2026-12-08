"""
market.csgo.com item master pipeline: download the full export, persist it
to the S3 bronze layer, and load every distinct item (market_hash_name +
category) into ``skinsense.item_master``.

market.csgo.com has no item-catalog endpoint with a category; the full
export's ``type`` column is the only source of it, so this feed downloads
the full export like the listing-detail feed does (shared stages in
chalicelib.etl.market_csgo.full_export), under its own feed name:

- ``market_csgo/item_master/<job_id>/index.json.gz`` and
  ``market_csgo/item_master/<job_id>/<chunk_name>.json.gz`` — raw JSON.
- ``market_csgo/item_master_parquet/snapshot_date=<YYYY-MM-DD>/<job_id>.parquet``
  — the Parquet copy silver reads (only ``market_hash_name`` and ``type``).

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

import pyarrow as pa

from chalicelib.db import db_transaction
from chalicelib.etl.market_csgo.full_export import MarketCsgoFullExportETL
from chalicelib.etl.shared.item_master import format_sync_counts, sync_item_master
from chalicelib.etl.shared.item_type import market_csgo_item_type

logger = logging.getLogger('chalice')

FEED = 'item_master'

# The Parquet columns silver needs.
PARQUET_ITEM_COLUMNS = ['market_hash_name', 'type']


class MarketCsgoItemMasterETL(MarketCsgoFullExportETL):
    """Full export -> S3 bronze -> item_master load for market.csgo.com."""

    feed = FEED

    @db_transaction
    def silver_transform(self, job_id: str, db=None, **params) -> int:
        """
        Loads every distinct item in this job's bronze Parquet snapshot into
        item_master (see chalicelib.etl.shared.item_master.sync_item_master):
        items are looked up by market_hash_name, matched rows are updated
        when their category or name-derived columns changed, and names
        with no row are inserted. market.csgo.com's category overwrites the
        stored one (``update_item_type=True``).

        Bad rows are counted and noted on the job as ``bad_rows=<n>
        (missing_name=…, conflicting_type=…)``: offers with no
        market_hash_name are skipped; a name listed under more than one
        ``type`` (not seen in practice) takes its most common non-null
        type and counts once.

        Logs the load confirmation: "found x matched items in item_master;
        updated y of the matched items; inserted z new items".

        Returns:
            int: item_master rows inserted or updated.
        """
        job_uuid = uuid.UUID(str(job_id))
        table, parquet_uri = self.read_snapshot(job_id, columns=PARQUET_ITEM_COLUMNS)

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
                logger.warning("market.csgo.com lists %s under several types: %s (job %s)", name, dict(counts), job_id)
            raw_type = max(non_null)[1] if non_null else None
            items[name] = market_csgo_item_type(name, raw_type)

        counts = sync_item_master(db, items, job_uuid, update_item_type=True)
        self.log(
            f"market.csgo.com item_master load (job {job_id}) from {parquet_uri}: "
            f"{format_sync_counts(counts)}; offers_read={table.num_rows:,}, "
            f"no_type={sum(1 for t in items.values() if t is None):,}"
        )
        self.note_bad_rows(
            missing_name + conflicting,
            {'missing_name': missing_name, 'conflicting_type': conflicting},
        )
        return counts['inserted'] + counts['updated']
