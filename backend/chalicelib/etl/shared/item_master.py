"""
Shared item_master helpers.

item_master is keyed by ``item_id`` only. Every ETL finds an item's
item_id by looking up its market_hash_name in ``full_name`` (exact match,
no normalization), inserting a new row when there is none. A renamed item
therefore gets a new row.

full_name is not unique in the schema, so two loads inserting the same new
name at once could both insert it (the duplicates seen in production).
Every insert path here first takes a transaction-scoped advisory lock
(``ITEM_MASTER_LOCK_KEY``), re-checks which names are missing, and only
then inserts, so concurrent loads cannot create duplicates. The lock is
released when the ETL's transaction commits or rolls back.

Where duplicate rows already exist for a name, lookups resolve to one of
them (the lowest item_id, so the choice is stable) and the item master
sync updates all of them.
"""
import uuid
from collections import defaultdict

from sqlalchemy import bindparam, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from chalicelib.datasources import DatasourceInfo
from chalicelib.etl.shared.market_hash_name import parse_market_hash_name
from chalicelib.models import Datasource, ItemMaster

# pg_advisory_xact_lock key that serializes item_master inserts. Any
# constant works as long as every writer uses the same one.
ITEM_MASTER_LOCK_KEY = 7_302_011

# Names per SELECT ... WHERE full_name IN (...) and rows per INSERT/UPDATE.
LOOKUP_BATCH_SIZE = 5000
WRITE_BATCH_SIZE = 1000

# Columns derived from the name alone (identical whichever source sent it).
NAME_COLUMNS = ['base_item', 'finish', 'wear', 'stat_track', 'souvenir']


def ensure_datasource_row(db, datasource: DatasourceInfo):
    """
    Ensures the datasource's row exists so silver rows satisfy their
    foreign key. The shared silver upserts call it, so pipelines heal
    themselves on a fresh database.

    Idempotent: selects first and only inserts when missing, committing with
    the surrounding transaction.
    """
    ds = db.query(Datasource).filter(
        Datasource.datasource_id == datasource.datasource_id
    ).first()
    if not ds:
        db.add(Datasource(datasource_id=datasource.datasource_id, name=datasource.name, url=datasource.url))
        db.flush()


def item_attributes_from_name(market_hash_name: str) -> dict:
    """
    The item_master columns parsed from a market_hash_name (see
    parse_market_hash_name): base_item, finish, wear, stat_track, souvenir.

    Example: "StatTrak™ AK-47 | Redline (Field-Tested)" ->
    {"base_item": "AK-47", "finish": "Redline", "wear": "Field-Tested",
     "stat_track": True, "souvenir": False}
    """
    base_item, finish, wear, stat_track, souvenir = parse_market_hash_name(market_hash_name)
    return {
        'base_item': base_item,
        'finish': finish,
        'wear': wear,
        'stat_track': stat_track,
        'souvenir': souvenir,
    }


def lock_item_master(db) -> None:
    """
    Takes the transaction-scoped advisory lock that serializes item_master
    inserts (see the module docstring). Held until the transaction ends.
    """
    db.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': ITEM_MASTER_LOCK_KEY})


def _batches(values: list, size: int):
    for start in range(0, len(values), size):
        yield values[start:start + size]


def _find_rows_by_name(db, names, columns) -> list:
    """Every item_master row whose full_name is in ``names``, ordered by
    item_id, with the requested columns."""
    rows = []
    for batch in _batches(sorted(names), LOOKUP_BATCH_SIZE):
        rows.extend(db.execute(
            select(*columns)
            .where(ItemMaster.full_name.in_(batch))
            .order_by(ItemMaster.item_id)
        ).all())
    return rows


def _new_item_row(full_name: str, attributes: dict, op_id) -> dict:
    return {
        'item_id': uuid.uuid4(),
        'full_name': full_name,
        'item_type': attributes.get('item_type'),
        'base_item': attributes.get('base_item'),
        'finish': attributes.get('finish'),
        'wear': attributes.get('wear'),
        'stat_track': attributes.get('stat_track'),
        'souvenir': bool(attributes.get('souvenir', False)),
        'ins_op_id': op_id,
        'upd_op_id': op_id,
    }


def get_or_create_item(db, full_name: str, item_type: str = None, wear: str = None,
                        stat_track: bool = None, souvenir: bool = False,
                        op_id: uuid.UUID = None):
    """
    Generic helper to retrieve an existing ItemMaster record or create a new one.
    Used for single-item operations. Returns the ORM record; its item_id is
    a uuid.UUID object. base_item and finish are parsed from the name.

    When creating a row, the lineage columns ins_op_id/upd_op_id are
    stamped with ``op_id`` (the loading operation's UUID); when ``op_id`` is
    omitted, fresh UUIDs are generated so the insert satisfies the NOT NULL
    lineage columns.
    """
    def find():
        return db.query(ItemMaster).filter(
            ItemMaster.full_name == full_name,
        ).order_by(ItemMaster.item_id).first()

    item = find()
    if not item:
        lock_item_master(db)
        item = find()

    if not item:
        lineage_id = op_id if op_id is not None else uuid.uuid4()
        parsed = item_attributes_from_name(full_name)
        item = ItemMaster(
            item_id=uuid.uuid4(),
            full_name=full_name,
            item_type=item_type,
            base_item=parsed['base_item'],
            finish=parsed['finish'],
            wear=wear,
            stat_track=stat_track,
            souvenir=souvenir,
            ins_op_id=lineage_id,
            upd_op_id=lineage_id,
        )
        db.add(item)
        db.flush()

    return item


def bulk_get_or_create_items(db, items_data: list[dict], op_id=None):
    """
    Resolves a batch of names to item_ids, inserting the missing ones.
    Existing rows are never modified (the item master ETLs do that).

    :param items_data: List of dicts with 'full_name' plus the item_master
        columns to set on insert (typically ``item_attributes_from_name``,
        optionally 'item_type'). Entries are deduplicated by full_name, so
        callers may pass one entry per listing.
    :param op_id: Optional operation UUID. When provided, newly created ItemMaster
        rows get it stamped into their NOT NULL ins_op_id/upd_op_id lineage
        columns; call sites that don't pass it will fail on insert against
        the migrated schema.
    :return: A dictionary mapping {full_name: item_id} where every item_id is
        a uuid.UUID object. Where a name has duplicate rows, the lowest
        item_id is returned.
    """
    unique_items = {}
    for item in items_data:
        unique_items.setdefault(item['full_name'], item)

    def existing_map():
        found = {}
        for name, item_id in _find_rows_by_name(db, unique_items, [ItemMaster.full_name, ItemMaster.item_id]):
            found.setdefault(name, item_id)
        return found

    item_map = existing_map()
    if len(item_map) < len(unique_items):
        # Re-check under the lock: another load may have inserted some of
        # the missing names since the first read.
        lock_item_master(db)
        item_map = existing_map()
        new_records = [
            _new_item_row(name, item, op_id)
            for name, item in unique_items.items()
            if name not in item_map
        ]
        for batch in _batches(new_records, WRITE_BATCH_SIZE):
            db.execute(pg_insert(ItemMaster), batch)
        for record in new_records:
            item_map[record['full_name']] = record['item_id']
        db.flush()

    return item_map


def sync_item_master(db, items: dict[str, str | None], op_id, update_item_type: bool) -> dict:
    """
    Loads a source's item list into item_master: finds each name's item_id
    by full_name, updates the matched rows whose values changed, and inserts
    a new row for every name with no match.

    Columns written: item_type (the category given per name) and the
    columns parsed from the name (``NAME_COLUMNS``). track_listings is never
    touched. Updated rows get ``upd_op_id = op_id``; inserted rows get
    both lineage columns set to it; unchanged rows are left as they are.

    item_type rules:
    - A None category never erases an existing value.
    - ``update_item_type=True`` (market.csgo.com, the preferred source):
      the source's category replaces the stored one.
    - ``update_item_type=False`` (Skinport): insert only. The source's
      category is written on new rows; a matched row's item_type is never
      changed, even when it is NULL.

    Args:
        db: SQLAlchemy session (inside the ETL's transaction).
        items: {market_hash_name: item_type or None}, one entry per name.
        op_id: The loading operation's UUID (lineage).
        update_item_type: Whether this source may overwrite item_type.

    Returns:
        dict: 'names' (distinct names loaded), 'matched' (item_master rows
        found for them), 'matched_names', 'duplicate_names' (names with
        more than one row), 'updated' (matched rows changed), 'unchanged',
        'inserted' (new rows).
    """
    lock_item_master(db)

    columns = [ItemMaster.item_id, ItemMaster.full_name, ItemMaster.item_type] + [
        getattr(ItemMaster, column) for column in NAME_COLUMNS
    ]
    rows_by_name = defaultdict(list)
    for row in _find_rows_by_name(db, items, columns):
        rows_by_name[row.full_name].append(row)

    updates = []
    for name, rows in rows_by_name.items():
        desired = item_attributes_from_name(name)
        source_type = items[name]
        for row in rows:
            if update_item_type and source_type is not None:
                new_type = source_type
            else:
                # Insert-only sources (Skinport) never change a matched
                # row's item_type, not even a NULL one.
                new_type = row.item_type
            changed = new_type != row.item_type or any(
                desired[column] != getattr(row, column) for column in NAME_COLUMNS
            )
            if changed:
                updates.append({'b_item_id': row.item_id, 'item_type': new_type, **desired, 'upd_op_id': op_id})

    if updates:
        stmt = (
            update(ItemMaster.__table__)
            .where(ItemMaster.__table__.c.item_id == bindparam('b_item_id'))
            .values({column: bindparam(column) for column in ['item_type', *NAME_COLUMNS, 'upd_op_id']})
        )
        for batch in _batches(updates, WRITE_BATCH_SIZE):
            db.execute(stmt, batch)

    new_records = [
        _new_item_row(name, {'item_type': item_type, **item_attributes_from_name(name)}, op_id)
        for name, item_type in items.items()
        if name not in rows_by_name
    ]
    for batch in _batches(new_records, WRITE_BATCH_SIZE):
        db.execute(pg_insert(ItemMaster), batch)
    db.flush()

    matched = sum(len(rows) for rows in rows_by_name.values())
    return {
        'names': len(items),
        'matched': matched,
        'matched_names': len(rows_by_name),
        'duplicate_names': sum(1 for rows in rows_by_name.values() if len(rows) > 1),
        'updated': len(updates),
        'unchanged': matched - len(updates),
        'inserted': len(new_records),
    }


def format_sync_counts(counts: dict) -> str:
    """
    The load confirmation line for ``sync_item_master`` counts, e.g.
    "found 27,512 matched items in item_master; updated 310 of the matched
    items; inserted 254 new items (27,766 names loaded; 0 names have
    duplicate rows)".
    """
    return (
        f"found {counts['matched']:,} matched items in item_master; "
        f"updated {counts['updated']:,} of the matched items; "
        f"inserted {counts['inserted']:,} new items "
        f"({counts['names']:,} names loaded; "
        f"{counts['duplicate_names']:,} names have duplicate rows)"
    )


def get_tracked_market_hash_names(db) -> list[str]:
    """
    Returns the full_names of items marked for individual-listing pulls
    (item_master.track_listings = true), as a sorted list. Used by the
    market.csgo.com listing-detail silver transform (to load only tracked
    items) and by the CSFloat listing-detail extract (to pull them).

    Args:
        db: SQLAlchemy session.

    Returns:
        list[str]: Sorted market hash names with track_listings enabled.
    """
    rows = db.execute(
        select(ItemMaster.full_name)
        .where(ItemMaster.track_listings.is_(True))
        .order_by(ItemMaster.full_name)
    ).all()
    return [name for (name,) in rows]
