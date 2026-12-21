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

Parents are kept separate from these writes: the item master transforms
call ``link_parent_items`` after every sync, and the listing upserts only
when ``bulk_get_or_create_items`` inserted new names (``link_parents``),
in the same transaction, which keeps parent_item_master and
item_master.parent_item_id in step.
"""
import logging
import uuid
from collections import defaultdict

from sqlalchemy import bindparam, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from chalicelib.datasources import DatasourceInfo
from chalicelib.etl.shared.market_hash_name import NO_FINISH, WEARS, parse_market_hash_name
from chalicelib.models import Datasource, ItemMaster
from chalicelib.utils.log_context import log_step

logger = logging.getLogger('chalice')

# Every batched write here is one statement per batch, never a per-row
# executemany: inserts are a multi-row INSERT ... VALUES, updates join an
# unnest() of arrays (see _UPDATE_ITEMS), like conditional_upsert.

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


# Which item_master rows get a parent: a real wear, or a leading star
# (knives and gloves, vanilla ones included). Decided from the name alone,
# so rows inserted without a category are covered too.
_PARENT_SCOPE = (
    "(im.wear IN :wears OR im.full_name LIKE '★%') "
    "AND im.base_item IS NOT NULL AND im.finish IS NOT NULL"
)

_INSERT_PARENTS = text(f"""
    INSERT INTO skinsense.parent_item_master
        (parent_item_id, name, base_item, finish, ins_op_id, upd_op_id)
    SELECT gen_random_uuid(),
           CASE WHEN s.finish = :no_finish THEN s.base_item
                ELSE s.base_item || ' | ' || s.finish END,
           s.base_item, s.finish, :op_id, :op_id
    FROM (
        SELECT DISTINCT im.base_item, im.finish
        FROM skinsense.item_master im
        WHERE {_PARENT_SCOPE}
    ) s
    ON CONFLICT (base_item, finish) DO NOTHING
""").bindparams(bindparam('wears', expanding=True))

_COUNT_SKINS = text(f"""
    SELECT count(*) FROM (
        SELECT DISTINCT im.base_item, im.finish
        FROM skinsense.item_master im
        WHERE {_PARENT_SCOPE}
    ) s
""").bindparams(bindparam('wears', expanding=True))

_LINK_PARENTS = text(f"""
    UPDATE skinsense.item_master im
    SET parent_item_id = p.parent_item_id, upd_op_id = :op_id
    FROM skinsense.parent_item_master p
    WHERE p.base_item = im.base_item AND p.finish = im.finish
      AND {_PARENT_SCOPE}
      AND im.parent_item_id IS DISTINCT FROM p.parent_item_id
""").bindparams(bindparam('wears', expanding=True))

_UNLINK_OUT_OF_SCOPE = text(f"""
    UPDATE skinsense.item_master im
    SET parent_item_id = NULL, upd_op_id = :op_id
    WHERE im.parent_item_id IS NOT NULL
      AND NOT ({_PARENT_SCOPE})
""").bindparams(bindparam('wears', expanding=True))


def link_parent_items(db, op_id=None) -> dict:
    """
    Keeps skins grouped: creates a parent_item_master row for every
    (base_item, finish) among in-scope items that has none, points each
    in-scope item_master row at its parent, and clears the parent of rows
    that fell out of scope (e.g. after a parser fix). In scope means a
    real wear or a name starting with "★" (``_PARENT_SCOPE``).

    Set-based and idempotent over the whole table, so it also backfills.
    Takes the item_master advisory lock itself (re-entrant within a
    transaction), so concurrent loads cannot race on new parents; the
    unique (base_item, finish) constraint backs that up. Rows it changes get
    ``upd_op_id = op_id``; new parents get both lineage columns set to it.

    Args:
        db: SQLAlchemy session (inside the ETL's transaction).
        op_id: The loading operation's UUID; a fresh one when omitted.

    Logged as the "Parent Item Link" step (chalicelib.utils.log_context).

    Returns:
        dict: 'skins' (distinct in-scope base_item + finish),
        'parents_inserted', 'items_linked', 'items_unlinked'.
    """
    params = {
        'op_id': op_id if op_id is not None else uuid.uuid4(),
        'wears': list(WEARS),
        'no_finish': NO_FINISH,
    }
    scope_params = {k: params[k] for k in ('op_id', 'wears')}
    with log_step("Parent Item Link"):
        lock_item_master(db)
        skins = db.execute(_COUNT_SKINS, {'wears': params['wears']}).scalar_one()
        logger.info(f"Found {skins:,} skins in item_master.")
        inserted = db.execute(_INSERT_PARENTS, params).rowcount
        logger.info(f"Matched {skins - inserted:,} skins to existing parents.")
        linked = db.execute(_LINK_PARENTS, scope_params).rowcount
        logger.info(f"Linked {linked:,} items to parents ({inserted:,} new parents).")
        unlinked = db.execute(_UNLINK_OUT_OF_SCOPE, scope_params).rowcount
        if unlinked:
            logger.info(f"Unlinked {unlinked:,} items that no longer qualify for a parent.")
        db.flush()
    return {'skins': skins, 'parents_inserted': inserted, 'items_linked': linked, 'items_unlinked': unlinked}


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


def bulk_get_or_create_items(db, items_data: list[dict], op_id=None, link_parents: bool = False):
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
    :param link_parents: When True and any row was inserted, runs
        ``link_parent_items`` so the new rows get their parents. Rows that
        already existed were linked when they were inserted (and the item
        master ETLs re-link the whole table), so nothing is done when no
        row is new.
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
            db.execute(pg_insert(ItemMaster).values(batch))
        for record in new_records:
            item_map[record['full_name']] = record['item_id']
        db.flush()
        if new_records and link_parents:
            link_parent_items(db, op_id)

    return item_map


# One round trip per batch: the rows' new values arrive as parallel arrays
# and are joined back by item_id. (An executemany UPDATE costs one round
# trip per row, which is minutes for a large sync over a slow link.)
_UPDATE_ITEMS = text("""
    UPDATE skinsense.item_master im
    SET item_type = v.item_type, base_item = v.base_item, finish = v.finish,
        wear = v.wear, stat_track = v.stat_track, souvenir = v.souvenir,
        upd_op_id = :op_id
    FROM unnest(
        CAST(:item_ids AS uuid[]), CAST(:item_type AS text[]), CAST(:base_item AS text[]),
        CAST(:finish AS text[]), CAST(:wear AS text[]), CAST(:stat_track AS boolean[]),
        CAST(:souvenir AS boolean[])
    ) AS v(item_id, item_type, base_item, finish, wear, stat_track, souvenir)
    WHERE im.item_id = v.item_id
""")


def sync_item_master(db, items: dict[str, str | None], op_id, update_item_type: bool,
                     records_read: int | None = None, record_label: str = 'records') -> dict:
    """
    Loads a source's item list into item_master: finds each name's item_id
    by full_name, updates the matched rows whose values changed, and inserts
    a new row for every name with no match.

    Columns written: item_type (the category given per name) and the
    columns parsed from the name (``NAME_COLUMNS``). track_listings and
    parent_item_id are never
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
        records_read: Bronze records the names came from, for the log
            (more than the names when a name repeats, e.g. Doppler phases).
        record_label: What a record is, for that log line ('offers').

    Returns:
        dict: 'names' (distinct names loaded), 'matched' (item_master rows
        found for them), 'matched_names', 'duplicate_names' (names with
        more than one row), 'updated' (matched rows changed), 'unchanged',
        'inserted' (new rows).

    Logged as the "Item Master Sync" step (chalicelib.utils.log_context).
    """
    with log_step("Item Master Sync"):
        logger.info("Waiting for item_master lock.")
        lock_item_master(db)
        if records_read is not None:
            logger.info(f"Read {records_read:,} {record_label} from bronze data.")
        logger.info(f"Found {len(items):,} distinct item names in bronze data.")
        no_type = sum(1 for item_type in items.values() if item_type is None)
        if no_type:
            logger.info(f"{no_type:,} names have no item_type in this source.")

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
        matched = sum(len(rows) for rows in rows_by_name.values())
        logger.info(f"Matched {matched:,} items to item_master.")

        total_batches = -(-len(updates) // WRITE_BATCH_SIZE)
        for number, batch in enumerate(_batches(updates, WRITE_BATCH_SIZE), start=1):
            logger.debug(f"Updating changed rows, batch {number}/{total_batches} ({len(batch):,} rows).")
            db.execute(_UPDATE_ITEMS, {
                'op_id': op_id,
                'item_ids': [str(u['b_item_id']) for u in batch],
                **{column: [u[column] for u in batch] for column in ['item_type', *NAME_COLUMNS]},
            })

        new_records = [
            _new_item_row(name, {'item_type': item_type, **item_attributes_from_name(name)}, op_id)
            for name, item_type in items.items()
            if name not in rows_by_name
        ]
        for batch in _batches(new_records, WRITE_BATCH_SIZE):
            db.execute(pg_insert(ItemMaster).values(batch))
        db.flush()
        logger.info(f"Inserted {len(new_records):,} new items to item_master.")
        logger.info(f"Updated {len(updates):,} matched items in item_master.")

    return {
        'names': len(items),
        'matched': matched,
        'matched_names': len(rows_by_name),
        'duplicate_names': sum(1 for rows in rows_by_name.values() if len(rows) > 1),
        'updated': len(updates),
        'unchanged': matched - len(updates),
        'inserted': len(new_records),
    }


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
