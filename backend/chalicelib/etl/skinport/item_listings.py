"""
Skinport listing-summary pipeline: extract /v1/items, persist the raw
response to the S3 bronze layer, and load one ``item_day_listing`` row per
listed item (datasource_id '2').

Bronze is one gzipped JSON object per operation at
``skinport/item_listings/<op_id>.json.gz`` (see
chalicelib.storage.bronze_s3).

/v1/items is fetched with ``tradable=false`` so trade-locked listings are
counted too. Each record gives quantity plus min/max/mean/median listing
price and Skinport's suggested price, already in USD dollars.

- Items with ``quantity = 0`` are skipped: CSFloat and market.csgo.com only
  report listed items, so for every datasource a missing row means "no
  listings".
- Doppler-style finishes come back as one record per phase (``version`` =
  "Phase 2", "Ruby", ...) under the same market_hash_name. They are
  combined into one row per item (see ``combine_skinport_records``).
- ``snapshot_ts`` is Skinport's ``updated_at`` (the time its 5-minute cache
  was built), so the row's ``day`` is that UTC date.
"""
import logging
import uuid
from collections import defaultdict
from datetime import datetime, timezone

from chalicelib.connectors.skinport.client import get_items
from chalicelib.connectors.skinport.schemas import Item
from chalicelib.db import db_transaction
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.etl.shared.day_listing import op_snapshot_ts, upsert_item_day_listings
from chalicelib.etl.shared.item_master import ensure_datasource_row
from chalicelib.storage.bronze_s3 import bronze_key, get_bronze, put_bronze

logger = logging.getLogger('chalice')

DATASOURCE = 'skinport'
FEED = 'item_listings'

SKINPORT_DATASOURCE_ID = '2'
SKINPORT_DATASOURCE_NAME = 'Skinport'
SKINPORT_DATASOURCE_URL = 'https://skinport.com'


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


class SkinportListingETL(FeedETL):
    """Extract -> S3 bronze -> item_day_listing pipeline for Skinport."""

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

    def bronze_load(self, raw_data: list[dict], op_id: str) -> int:
        """
        Writes the raw extract verbatim (gzipped JSON) to
        ``skinport/item_listings/<op_id>.json.gz``; re-running the same operation
        overwrites the same key, so SQS retries are idempotent.

        Returns:
            int: The number of raw records written to bronze.
        """
        self.log(f"Writing {len(raw_data)} raw record(s) to bronze S3 for operation {op_id}")
        bronze_uri = put_bronze(DATASOURCE, FEED, op_id, raw_data)
        self.log(f"Bronze object written: {bronze_uri}")
        return len(raw_data)

    @db_transaction
    def silver_transform(self, op_id: str, db=None, **params) -> int:
        """
        Reads this operation's bronze object and upserts one item_day_listing row
        per listed item (see chalicelib.etl.shared.day_listing).

        Records that fail the ``Item`` schema are skipped and noted on the
        operation as ``bad_rows=<n> (invalid=…)``. Unlisted items (quantity 0)
        and the extra per-phase records are expected and not counted as
        bad.

        Returns:
            int: Silver rows inserted or updated.
        """
        op_uuid = uuid.UUID(str(op_id))
        key = bronze_key(DATASOURCE, FEED, op_id)
        raw_items = get_bronze(key)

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
        ensure_datasource_row(db, SKINPORT_DATASOURCE_ID, SKINPORT_DATASOURCE_NAME, SKINPORT_DATASOURCE_URL)
        counts = upsert_item_day_listings(db, self.datasource_id, op_uuid, snapshot_ts, summaries)

        self.log(
            f"Silver Skinport item_day_listing upsert (operation {op_id}) from {key}: "
            f"day={counts['day']}, records_read={len(raw_items)}, items={len(by_name)}, "
            f"listed_items={len(summaries)}, phases_combined={phase_combined}, "
            f"inserted={counts['inserted']}, updated={counts['updated']}, "
            f"unchanged={counts['unchanged']}, invalid={invalid}"
        )
        self.note_bad_rows(invalid + counts['unresolved'], {'invalid': invalid, 'unresolved_item': counts['unresolved']})
        return counts['inserted'] + counts['updated']
