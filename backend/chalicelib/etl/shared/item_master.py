import uuid
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from chalicelib.models import Datasource, ItemMaster

def ensure_datasource_row(db, datasource_id: str, name: str, url: str = None):
    """
    Ensures a datasource row exists so silver rows satisfy their foreign key.

    Idempotent: selects first and only inserts when missing, committing with
    the surrounding transaction. ETLs call this before their silver
    upserts so pipelines are self-healing on a fresh database.
    """
    ds = db.query(Datasource).filter(
        Datasource.datasource_id == datasource_id
    ).first()
    if not ds:
        db.add(Datasource(datasource_id=datasource_id, name=name, url=url))
        db.flush()

def get_or_create_item(db, full_name: str, item_type: str = None, wear: str = None,
                        stat_track: bool = None, souvenir: bool = False,
                        job_id: uuid.UUID = None):
    """
    Generic helper to retrieve an existing ItemMaster record or create a new one.
    Used for single-item operations. Returns the ItemMaster ORM record; its
    item_id is a uuid.UUID object.

    When creating a row, the lineage columns ins_job_id/upd_job_id are
    stamped with ``job_id`` (the loading job's UUID); when ``job_id`` is
    omitted, fresh UUIDs are generated so the insert satisfies the NOT NULL
    lineage columns.
    """
    item = db.query(ItemMaster).filter(
        ItemMaster.full_name == full_name,
    ).first()

    if not item:
        lineage_id = job_id if job_id is not None else uuid.uuid4()
        item = ItemMaster(
            item_id=uuid.uuid4(),
            full_name=full_name,
            item_type=item_type,
            wear=wear,
            stat_track=stat_track,
            souvenir=souvenir,
            ins_job_id=lineage_id,
            upd_job_id=lineage_id,
        )
        db.add(item)
        db.flush()

    return item

def bulk_get_or_create_items(db, items_data: list[dict], job_id=None):
    """
    High-efficiency helper to resolve a batch of items.

    :param items_data: List of dicts containing {'full_name': ..., 'item_type': ..., 'wear': ..., 'stat_track': ..., 'souvenir': ...}.
        Entries are deduplicated by full_name, so callers may pass one entry
        per listing.
    :param job_id: Optional job UUID. When provided, newly created ItemMaster
        rows get it stamped into their NOT NULL ins_job_id/upd_job_id lineage
        columns; call sites that don't pass it will fail on insert against
        the migrated schema.
    :return: A dictionary mapping {full_name: item_id} where every item_id is
        a uuid.UUID object.
    """
    # Deduplicate by full_name: callers (e.g. listing-detail ETLs) pass
    # one entry per listing, but each distinct item must resolve to exactly
    # one ItemMaster row.
    unique_items = {}
    for item in items_data:
        unique_items.setdefault(item['full_name'], item)
    items_data = list(unique_items.values())
    all_names = set(unique_items)

    # 1. Bulk fetch existing items
    existing_items = db.execute(
        select(ItemMaster.full_name, ItemMaster.item_id)
        .filter(ItemMaster.full_name.in_(all_names))
    ).all()

    item_map = {name: item_id for name, item_id in existing_items}

    # 2. Identify and bulk insert missing items
    missing_items = [item for item in items_data if item['full_name'] not in item_map]

    if missing_items:
        new_records = []
        for item in missing_items:
            item_id = uuid.uuid4()
            item_map[item['full_name']] = item_id

            new_records.append({
                "item_id": item_id,
                "full_name": item['full_name'],
                "item_type": item.get('item_type'),
                "wear": item.get('wear'),
                "stat_track": item.get('stat_track'),
                "souvenir": item.get('souvenir', False),
                "ins_job_id": job_id,
                "upd_job_id": job_id,
            })

        db.execute(pg_insert(ItemMaster), new_records)
        db.flush()

    return item_map


def get_tracked_market_hash_names(db) -> list[str]:
    """
    Returns the full_names of items marked for individual-listing pulls
    (item_master.track_listings = true), as a sorted list. Used by the
    market.csgo.com silver transform to load only tracked items.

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
