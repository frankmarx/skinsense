"""
Skinport /v1/items into silver ``item_day_listing``, one row per listed
item, and ``item_paint_day_listing``, one row per Doppler-style phase.
Bronze, lineage and stage order: docs/flows/pipeline-run.md.

/v1/items is fetched with ``tradable=false`` so trade-locked listings are
counted too. Each record gives quantity plus min/max/mean/median listing
price and Skinport's suggested price, already in USD dollars.

- Items with ``quantity = 0`` are skipped: CSFloat and market.csgo.com only
  report listed items, so for every datasource a missing row means "no
  listings".
- Doppler-style finishes come back as one record per phase (``version`` =
  "Phase 2", "Ruby", ...) under the same market_hash_name. They are
  combined into one row per item (see ``combine_skinport_records``), and
  each phase record is also written as it is to item_paint_day_listing,
  including phases with no listings (Skinport still sends their
  suggested_price). See ``phase_summaries``.
- ``snapshot_ts`` is Skinport's ``updated_at`` (the time its 5-minute cache
  was built), so the row's ``day`` is that UTC date.
"""
import logging
import uuid
from collections import defaultdict
from datetime import datetime, timezone

from chalicelib.connectors.skinport.client import get_items
from chalicelib.connectors.skinport.schemas import Item
from chalicelib.datasources import SKINPORT
from chalicelib.db import db_transaction
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.etl.shared.day_listing import (
    DATA_COLUMNS,
    op_snapshot_ts,
    upsert_item_day_listings,
    upsert_item_paint_day_listings,
)

logger = logging.getLogger('chalice')


def combine_skinport_records(records: list[Item]) -> dict | None:
    """
    Combines one item's /v1/items records (one per Doppler phase, usually
    just one) into a single listing summary. Only records with listings
    count. Returns None when none has any.

    With one listed record its values are used as they are. With several:
    listings_count is the sum, min_price the lowest min, max_price the
    highest max, mean_price the listing-weighted mean of the phase means
    (rounded to the cent), and median_price and suggested_price are None
    (a median and a per-phase estimate cannot be combined).
    """
    listed = [r for r in records if r.quantity > 0]
    if not listed:
        return None
    if len(listed) == 1:
        r = listed[0]
        return {
            'listings_count': r.quantity,
            'min_price': r.min_price,
            'max_price': r.max_price,
            'mean_price': r.mean_price,
            'median_price': r.median_price,
            'suggested_price': r.suggested_price,
        }

    mins = [r.min_price for r in listed if r.min_price is not None]
    maxes = [r.max_price for r in listed if r.max_price is not None]
    weighted = [(r.mean_price, r.quantity) for r in listed if r.mean_price is not None]
    weight = sum(q for _, q in weighted)
    return {
        'listings_count': sum(r.quantity for r in listed),
        'min_price': min(mins) if mins else None,
        'max_price': max(maxes) if maxes else None,
        'mean_price': round(sum(m * q for m, q in weighted) / weight, 2) if weight else None,
        'median_price': None,
        'suggested_price': None,
    }


def phase_summaries(records: list[Item]) -> dict[tuple[str, str], dict]:
    """
    One summary per (market_hash_name, phase) for the records that carry
    a phase (``version``), listed or not, with the record's own values.
    Phases with no listings are kept for their suggested_price.
    """
    return {
        (r.market_hash_name, r.version): {
            'listings_count': r.quantity,
            **{column: getattr(r, column) for column in DATA_COLUMNS if column != 'listings_count'},
        }
        for r in records if r.version
    }


class SkinportListingETL(FeedETL):
    """Skinport /v1/items -> bronze -> item_day_listing and item_paint_day_listing."""

    datasource = SKINPORT
    feed = 'item_listings'

    def extract(self, **params) -> list[dict]:
        """
        Fetches every CS2 item on Skinport (/v1/items, tradable and
        trade-locked). Returns the raw API records exactly as the API
        returned them.
        """
        self.log("Extracting items from Skinport /v1/items")
        raw_items = get_items(tradable=False)
        self.log(f"Extracted {len(raw_items)} item record(s)")
        return raw_items

    @db_transaction
    def silver_transform(self, op_id: str, db=None, **params) -> int:
        """
        Reads this operation's bronze object and upserts one item_day_listing row
        per listed item and one item_paint_day_listing row per phase record
        (see chalicelib.etl.shared.day_listing), in one transaction.

        Records that fail the ``Item`` schema are skipped and noted on the
        operation as ``bad_rows=<n> (invalid=…)``, as are phase records
        whose paint is not in parent_item_paint (``unresolved_paint``).
        Unlisted items (quantity 0) are expected and not counted as bad.

        Returns:
            int: Silver rows inserted or updated, both tables together.
        """
        op_uuid = uuid.UUID(str(op_id))
        raw_items = self.read_bronze(op_id)

        invalid = 0
        by_name: dict[str, list[Item]] = defaultdict(list)
        updated_at = []
        for record in raw_items:
            try:
                item = Item(**record)
            except Exception as e:
                invalid += 1
                logger.warning("Skipping malformed Skinport item record (operation %s): %s", op_id, e)
                continue
            by_name[item.market_hash_name].append(item)
            if item.updated_at:
                updated_at.append(item.updated_at)

        summaries = {}
        phase_combined = 0
        for name, records in by_name.items():
            summary = combine_skinport_records(records)
            if summary is None:
                continue
            summaries[name] = summary
            if sum(1 for r in records if r.quantity > 0) > 1:
                phase_combined += 1

        snapshot_ts = (
            datetime.fromtimestamp(max(updated_at), tz=timezone.utc)
            if updated_at else op_snapshot_ts(db, op_uuid)
        )
        self.log(
            f"Read {len(raw_items):,} records ({len(by_name):,} item names) from bronze data; "
            f"{len(summaries):,} listed items to load ({phase_combined:,} with Doppler phases combined), "
            f"{invalid:,} invalid."
        )
        counts = upsert_item_day_listings(db, self.datasource, op_uuid, snapshot_ts, summaries)

        phases = phase_summaries([r for records in by_name.values() for r in records])
        self.log(f"Found {len(phases):,} phase records to load into item_paint_day_listing.")
        paint_counts = upsert_item_paint_day_listings(db, self.datasource, op_uuid, snapshot_ts, phases)

        self.note_bad_rows(
            invalid + counts['unresolved'] + paint_counts['unresolved'],
            {'invalid': invalid, 'unresolved_item': counts['unresolved'],
             'unresolved_paint': paint_counts['unresolved']},
        )
        return counts['inserted'] + counts['updated'] + paint_counts['inserted'] + paint_counts['updated']
