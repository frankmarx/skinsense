"""
market.csgo.com listing-summary pipeline: extract /v2/prices/USD.json,
persist the raw response to the S3 bronze layer, and load one
``item_day_listing`` row per item (datasource_id '3').

Bronze is one gzipped JSON object per operation at
``market_csgo/item_listings/<op_id>.json.gz`` holding the whole response
(envelope included, so the snapshot ``time`` is kept).

One keyless request covers every item with an offer: ``volume`` (offer
count) becomes listings_count and ``price`` (lowest offer, a dollar
string, not mills) becomes min_price. max/mean/median are not in this
endpoint and stay NULL; they would need the full export. ``snapshot_ts`` is
the response's ``time``, so the row's ``day`` is that UTC date.
"""
import logging
import uuid
from datetime import datetime, timezone

from chalicelib.connectors.market_csgo.client import get_prices
from chalicelib.connectors.market_csgo.schemas import PriceSummary
from chalicelib.db import db_transaction
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.etl.market_csgo.item_listing_details import (
    DATASOURCE,
    MARKET_CSGO_DATASOURCE_ID,
    MARKET_CSGO_DATASOURCE_NAME,
    MARKET_CSGO_DATASOURCE_URL,
)
from chalicelib.etl.shared.day_listing import op_snapshot_ts, upsert_item_day_listings
from chalicelib.etl.shared.item_master import ensure_datasource_row
from chalicelib.storage.bronze_s3 import bronze_key, get_bronze, put_bronze

logger = logging.getLogger('chalice')

FEED = 'item_listings'


class MarketCsgoListingETL(FeedETL):
    """Extract -> S3 bronze -> item_day_listing pipeline for market.csgo.com."""

    def extract(self, **params) -> dict:
        """
        Fetches the per-item price summary. Returns the raw response
        (envelope + items) exactly as the API returned it.
        """
        self.log("Extracting price summary from market.csgo.com /v2/prices/USD.json")
        raw = get_prices()
        self.log(f"Extracted {len(raw.get('items', []))} price summary record(s)")
        return raw

    def count_records(self, raw_data) -> int | None:
        """The extract payload is the response envelope; count its items."""
        if isinstance(raw_data, dict):
            return len(raw_data.get('items', []))
        return None

    def bronze_load(self, raw_data: dict, op_id: str) -> int:
        """
        Writes the raw response verbatim (gzipped JSON) to
        ``market_csgo/item_listings/<op_id>.json.gz``; re-running the same
        operation overwrites the same key, so SQS retries are idempotent.

        Returns:
            int: The number of item records written to bronze.
        """
        count = len(raw_data.get('items', []))
        self.log(f"Writing {count} raw record(s) to bronze S3 for operation {op_id}")
        bronze_uri = put_bronze(DATASOURCE, FEED, op_id, raw_data)
        self.log(f"Bronze object written: {bronze_uri}")
        return count

    @db_transaction
    def silver_transform(self, op_id: str, db=None, **params) -> int:
        """
        Reads this operation's bronze object and upserts one item_day_listing row
        per item with offers (see chalicelib.etl.shared.day_listing).

        Bad rows are skipped and noted on the operation as ``bad_rows=<n>
        (invalid=…, duplicate=…)``: records that fail ``PriceSummary``
        validation, and earlier copies of a name listed twice (the last one
        is kept). Items with ``volume`` 0 are skipped (not counted as bad),
        matching the other datasources where a missing row means "no
        listings".

        Returns:
            int: Silver rows inserted or updated.
        """
        op_uuid = uuid.UUID(str(op_id))
        key = bronze_key(DATASOURCE, FEED, op_id)
        raw = get_bronze(key)
        records = raw.get('items', []) if isinstance(raw, dict) else []

        invalid = duplicate = unlisted = 0
        summaries: dict[str, dict] = {}
        for record in records:
            try:
                item = PriceSummary(**record)
            except Exception as e:
                invalid += 1
                logger.warning("Skipping malformed market.csgo.com price record (operation %s): %s", op_id, e)
                continue
            if item.volume <= 0:
                unlisted += 1
                continue
            if item.market_hash_name in summaries:
                duplicate += 1
                logger.warning("Duplicate market.csgo.com price record for %s (operation %s)", item.market_hash_name, op_id)
            summaries[item.market_hash_name] = {
                'listings_count': item.volume,
                'min_price': item.price,
            }

        try:
            snapshot_ts = datetime.fromtimestamp(int(raw['time']), tz=timezone.utc)
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            snapshot_ts = op_snapshot_ts(db, op_uuid)

        ensure_datasource_row(db, MARKET_CSGO_DATASOURCE_ID, MARKET_CSGO_DATASOURCE_NAME, MARKET_CSGO_DATASOURCE_URL)
        counts = upsert_item_day_listings(db, self.datasource_id, op_uuid, snapshot_ts, summaries)

        self.log(
            f"Silver market.csgo.com item_day_listing upsert (operation {op_id}) from {key}: "
            f"day={counts['day']}, records_read={len(records)}, items={len(summaries)}, "
            f"inserted={counts['inserted']}, updated={counts['updated']}, "
            f"unchanged={counts['unchanged']}, unlisted={unlisted}, "
            f"invalid={invalid}, duplicate={duplicate}"
        )
        self.note_bad_rows(
            invalid + duplicate + counts['unresolved'],
            {'invalid': invalid, 'duplicate': duplicate, 'unresolved_item': counts['unresolved']},
        )
        return counts['inserted'] + counts['updated']
