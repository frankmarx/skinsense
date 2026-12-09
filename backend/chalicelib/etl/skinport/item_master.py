"""
Skinport item master pipeline: extract every CS2 item from Skinport's
/v1/items, persist the raw response to the S3 bronze layer, and load the
items (market_hash_name + category) into ``skinsense.item_master``.

Bronze is one gzipped JSON object per operation at
``skinport/item_master/<op_id>.json.gz`` (see chalicelib.storage.bronze_s3).

/v1/items is Skinport's item catalog: it includes items with no current
listings (quantity 0), ~37.7k items on 2026-12-08, more than any other
source. It is fetched with ``tradable=false`` so items listed only as
trade-locked are included too. Skinport has no category field; the category
is the first path segment of ``market_page``, mapped to market.csgo.com's
vocabulary (see chalicelib.etl.shared.item_type).

Do NOT let Skinport update item_master.item_type: market.csgo.com is the
preferred category source. This feed passes ``update_item_type=False`` to
sync_item_master, so Skinport's category is written on insert only; a
matched row's item_type is never changed, even when it is NULL. The
columns parsed from the name (base_item, finish, wear,
stat_track, souvenir) are updated like any other source's.

Doppler-style finishes appear once per phase (``version`` = "Phase 2",
"Ruby", ...) under the same market_hash_name; item_master has one row per
name, so those collapse to one item.
"""
import logging
import uuid

from chalicelib.connectors.skinport.client import get_items
from chalicelib.connectors.skinport.schemas import Item
from chalicelib.db import db_transaction
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.etl.shared.item_master import format_sync_counts, sync_item_master
from chalicelib.etl.shared.item_type import skinport_item_type
from chalicelib.storage.bronze_s3 import bronze_key, get_bronze, put_bronze

logger = logging.getLogger('chalice')

DATASOURCE = 'skinport'
FEED = 'item_master'


class SkinportItemMasterETL(FeedETL):
    """Extract -> S3 bronze -> item_master load for Skinport's item catalog."""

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
        ``skinport/item_master/<op_id>.json.gz``; re-running the same operation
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
        Loads every item in this operation's bronze object into item_master (see
        chalicelib.etl.shared.item_master.sync_item_master): items are
        looked up by market_hash_name, matched rows are updated when their
        name-derived columns changed (never item_type), and names with no
        row are inserted with Skinport's category.

        Bad rows are counted and noted on the operation as ``bad_rows=<n>
        (invalid=…, no_category=…)``: records that fail the ``Item`` schema
        are skipped; records whose market_page has no category are still
        loaded, with no item_type. Repeated names (one record per Doppler
        phase) are expected and not counted.

        Logs the load confirmation: "found x matched items in item_master;
        updated y of the matched items; inserted z new items".

        Returns:
            int: item_master rows inserted or updated.
        """
        op_uuid = uuid.UUID(str(op_id))
        key = bronze_key(DATASOURCE, FEED, op_id)
        raw_items = get_bronze(key)

        invalid = no_category = 0
        items: dict[str, str | None] = {}
        for record in raw_items:
            try:
                item = Item(**record)
            except Exception as e:
                invalid += 1
                logger.warning("Skipping malformed Skinport item record (operation %s): %s", op_id, e)
                continue
            item_type = skinport_item_type(item.market_hash_name, item.market_page)
            if item_type is None:
                no_category += 1
            # Keep a category if any record for this name (e.g. any Doppler
            # phase) has one.
            if items.get(item.market_hash_name) is None:
                items[item.market_hash_name] = item_type

        counts = sync_item_master(db, items, op_uuid, update_item_type=False)
        self.log(
            f"Skinport item_master load (operation {op_id}) from {key}: "
            f"{format_sync_counts(counts)}; records_read={len(raw_items):,}"
        )
        self.note_bad_rows(invalid + no_category, {'invalid': invalid, 'no_category': no_category})
        return counts['inserted'] + counts['updated']
