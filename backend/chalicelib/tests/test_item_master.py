"""
Tests for the item_master helpers (DB-backed but
scoped to rows the test owns; no table creation or truncation).

Run just this suite:
    ./venv/bin/python -m pytest chalicelib/tests/test_item_master.py -v
"""
import logging
import uuid

from chalicelib.etl.shared.item_master import (
    bulk_get_or_create_items,
    get_or_create_item,
    get_tracked_market_hash_names,
    link_parent_items,
    sync_item_master,
)
from chalicelib.datasources import SKINPORT
from chalicelib.etl.shared.listing_detail import upsert_item_listing_details
from chalicelib.models import ItemListingDetail, ItemMaster, ParentItemMaster


TRACKED_NAME = "P250 | Tracked Helper Test (Field-Tested)"


def _get_or_seed_item(db_session):
    """
    Finds (or creates) the ItemMaster row this test owns, stamping fresh
    lineage ids only on creation. Returns the ORM row.
    """
    item = db_session.query(ItemMaster).filter(
        ItemMaster.full_name == TRACKED_NAME
    ).first()
    if item is None:
        item = ItemMaster(
            item_id=uuid.uuid4(),
            full_name=TRACKED_NAME,
            item_type="P250",
            wear="Field-Tested",
            ins_op_id=uuid.uuid4(),
            upd_op_id=uuid.uuid4(),
        )
        db_session.add(item)
        db_session.commit()
    return item


def test_get_tracked_market_hash_names_returns_only_tracked(db_session):
    """
    Only rows with track_listings=true are returned; the helper is a plain
    read (the market.csgo.com silver load uses it). Assertions are scoped to the name this
    test owns, and the flag is reset afterwards for rerun safety.
    """
    item = _get_or_seed_item(db_session)
    item.track_listings = True
    db_session.commit()

    try:
        names = get_tracked_market_hash_names(db_session)
        assert isinstance(names, list)
        assert TRACKED_NAME in names
    finally:
        item.track_listings = False
        db_session.commit()


def test_get_tracked_market_hash_names_excludes_untracked(db_session):
    """
    Rows with track_listings=false (the default) are excluded.
    """
    item = _get_or_seed_item(db_session)
    item.track_listings = False
    db_session.commit()

    names = get_tracked_market_hash_names(db_session)
    assert TRACKED_NAME not in names


def test_bulk_get_or_create_items_returns_uuid_objects(db_session):
    """
    Resolved item_ids are uuid.UUID objects (not strings), whether the row
    existed already or was created by the call.
    """
    unique_name = "AK-47 | UUID Helper Test (Field-Tested)"
    op_id = uuid.uuid4()

    try:
        first, first_inserted = bulk_get_or_create_items(db_session, [
            {"full_name": unique_name, "item_type": "AK-47",
             "wear": "Field-Tested", "stat_track": False, "souvenir": False},
        ], op_id=op_id)
        assert isinstance(first[unique_name], uuid.UUID)

        # Duplicate entries resolve to the same single row/UUID.
        second, second_inserted = bulk_get_or_create_items(db_session, [
            {"full_name": unique_name, "item_type": "AK-47",
             "wear": "Field-Tested", "stat_track": False, "souvenir": False},
            {"full_name": unique_name, "item_type": "AK-47",
             "wear": "Field-Tested", "stat_track": False, "souvenir": False},
        ], op_id=op_id)
        assert second[unique_name] == first[unique_name]
        assert (first_inserted, second_inserted) == (1, 0)
        rows = db_session.query(ItemMaster).filter(
            ItemMaster.full_name == unique_name
        ).all()
        assert len(rows) == 1
        assert rows[0].track_listings is False
    finally:
        db_session.query(ItemMaster).filter(
            ItemMaster.full_name == unique_name
        ).delete(synchronize_session=False)
        db_session.commit()


def test_get_or_create_item_returns_uuid_item_id(db_session):
    """
    get_or_create_item creates rows with uuid.UUID item_ids and returns the
    same row on subsequent calls.
    """
    unique_name = "AWP | UUID Helper Test (Field-Tested)"
    try:
        item = get_or_create_item(db_session, unique_name, item_type="AWP",
                                  wear="Field-Tested")
        assert isinstance(item.item_id, uuid.UUID)
        db_session.commit()

        again = get_or_create_item(db_session, unique_name)
        assert again.item_id == item.item_id
    finally:
        db_session.query(ItemMaster).filter(
            ItemMaster.full_name == unique_name
        ).delete(synchronize_session=False)
        db_session.commit()


def _cleanup(db_session, names):
    """Deletes the test's item_master rows, then the parents they used."""
    db_session.rollback()
    rows = db_session.query(ItemMaster).filter(ItemMaster.full_name.in_(list(names)))
    parent_ids = {row.parent_item_id for row in rows if row.parent_item_id}
    rows.delete(synchronize_session=False)
    if parent_ids:
        db_session.query(ParentItemMaster).filter(
            ParentItemMaster.parent_item_id.in_(parent_ids)
        ).delete(synchronize_session=False)
    db_session.commit()


def _rows(db_session, name):
    return db_session.query(ItemMaster).filter(
        ItemMaster.full_name == name
    ).order_by(ItemMaster.item_id).all()


def test_sync_item_master_inserts_then_matches(db_session, caplog):
    """
    New names are inserted with their category and the columns parsed from
    the name; a second identical load matches them and changes nothing.
    """
    suffix = uuid.uuid4().hex[:8]
    awp = f"StatTrak™ AWP | Sync {suffix} (Field-Tested)"
    case = f"Sync {suffix} Case"
    job1, job2 = uuid.uuid4(), uuid.uuid4()
    try:
        counts = sync_item_master(db_session, {awp: "Sniper Rifle", case: "Container"}, job1, update_item_type=True)
        db_session.commit()
        assert counts == {
            'names': 2, 'matched': 0, 'matched_names': 0, 'duplicate_names': 0,
            'updated': 0, 'unchanged': 0, 'inserted': 2,
        }
        row = _rows(db_session, awp)[0]
        assert (row.item_type, row.base_item, row.finish, row.wear, row.stat_track, row.souvenir) == \
            ("Sniper Rifle", "AWP", f"Sync {suffix}", "Field-Tested", True, False)
        assert row.ins_op_id == job1 and row.upd_op_id == job1

        caplog.set_level(logging.INFO, logger='chalice')
        counts = sync_item_master(db_session, {awp: "Sniper Rifle", case: "Container"}, job2,
                                  update_item_type=True, records_read=5)
        db_session.commit()
        assert (counts['matched'], counts['updated'], counts['unchanged'], counts['inserted']) == (2, 0, 2, 0)
        db_session.expire_all()
        assert _rows(db_session, awp)[0].upd_op_id == job1
        messages = [record.getMessage() for record in caplog.records]
        assert "[Item Master Sync] Read 5 records from bronze data." in messages
        assert "[Item Master Sync] Matched 2 items to item_master." in messages
        assert "[Item Master Sync] Updated 0 matched items in item_master." in messages
        assert "Finished Item Master Sync." in messages
    finally:
        _cleanup(db_session, [awp, case])


def test_sync_item_master_item_type_rules(db_session):
    """
    update_item_type=True (market.csgo.com) replaces the category;
    update_item_type=False (Skinport) is insert-only and never changes a
    matched row's category, not even a NULL one; a None category never
    erases a stored one. Changed rows get the new upd_op_id.
    """
    suffix = uuid.uuid4().hex[:8]
    a = f"AWP | Rules A {suffix} (Field-Tested)"
    b = f"AWP | Rules B {suffix} (Field-Tested)"
    try:
        # Skinport inserts with its category (None for b).
        sync_item_master(db_session, {a: "Rifle", b: None}, uuid.uuid4(), update_item_type=False)
        db_session.commit()

        # Skinport never updates item_type on matched rows, even a NULL one.
        counts = sync_item_master(db_session, {a: "Shotgun", b: "Sniper Rifle"}, uuid.uuid4(), update_item_type=False)
        db_session.commit()
        db_session.expire_all()
        assert _rows(db_session, a)[0].item_type == "Rifle"
        assert _rows(db_session, b)[0].item_type is None
        assert (counts['updated'], counts['unchanged']) == (0, 2)

        # market.csgo.com overwrites and fills; None leaves the stored value alone.
        mc_job = uuid.uuid4()
        counts = sync_item_master(db_session, {a: "Sniper Rifle", b: "Sniper Rifle"}, mc_job, update_item_type=True)
        db_session.commit()
        db_session.expire_all()
        assert _rows(db_session, a)[0].item_type == "Sniper Rifle"
        assert _rows(db_session, b)[0].item_type == "Sniper Rifle"
        assert _rows(db_session, b)[0].upd_op_id == mc_job
        assert (counts['updated'], counts['unchanged']) == (2, 0)

        counts = sync_item_master(db_session, {a: None, b: None}, uuid.uuid4(), update_item_type=True)
        db_session.commit()
        db_session.expire_all()
        assert [_rows(db_session, n)[0].item_type for n in (a, b)] == ["Sniper Rifle", "Sniper Rifle"]
        assert (counts['updated'], counts['unchanged']) == (0, 2)
    finally:
        _cleanup(db_session, [a, b])


def test_sync_item_master_updates_every_duplicate_row(db_session):
    """
    Pre-existing duplicate rows for one name are all matched and updated,
    and reported in duplicate_names; nothing new is inserted.
    """
    name = f"AK-47 | Dup {uuid.uuid4().hex[:8]} (Field-Tested)"
    try:
        for _ in range(2):
            db_session.add(ItemMaster(
                item_id=uuid.uuid4(), full_name=name, item_type="AK-47",
                ins_op_id=uuid.uuid4(), upd_op_id=uuid.uuid4(),
            ))
        db_session.commit()

        counts = sync_item_master(db_session, {name: "Rifle"}, uuid.uuid4(), update_item_type=True)
        db_session.commit()
        db_session.expire_all()
        assert (counts['matched'], counts['duplicate_names'], counts['updated'], counts['inserted']) == (2, 1, 2, 0)
        assert [r.item_type for r in _rows(db_session, name)] == ["Rifle", "Rifle"]
        assert [r.base_item for r in _rows(db_session, name)] == ["AK-47", "AK-47"]

        # Lookups resolve to the lowest item_id, consistently.
        lowest = _rows(db_session, name)[0].item_id
        assert bulk_get_or_create_items(db_session, [{"full_name": name}])[0][name] == lowest
    finally:
        _cleanup(db_session, [name])


def _parent(db_session, name):
    row = _rows(db_session, name)[0]
    if row.parent_item_id is None:
        return None
    return db_session.get(ParentItemMaster, row.parent_item_id)


def test_sync_item_master_leaves_parents_alone(db_session):
    """Parents are a separate step: a sync alone links nothing."""
    name = f"P250 | No Parent {uuid.uuid4().hex[:8]} (Field-Tested)"
    try:
        sync_item_master(db_session, {name: None}, uuid.uuid4(), update_item_type=True)
        db_session.commit()
        assert _rows(db_session, name)[0].parent_item_id is None
    finally:
        _cleanup(db_session, [name])


def test_link_parent_items_groups_variants_under_one_parent(db_session):
    """
    Every wear, StatTrak and Souvenir variant of a skin shares one parent;
    a vanilla knife gets a parent with finish "Default"; a case and a
    "(Holo)" sticker get none.
    """
    suffix = uuid.uuid4().hex[:8]
    finish = f"Parent {suffix}"
    variants = [
        f"P250 | {finish} (Field-Tested)",
        f"StatTrak™ P250 | {finish} (Field-Tested)",
        f"Souvenir P250 | {finish} (Minimal Wear)",
    ]
    knife = f"★ Knife{suffix}"
    case = f"Parent {suffix} Case"
    sticker = f"Sticker | Team {suffix} (Holo) | Katowice 2014"
    names = [*variants, knife, case, sticker]
    try:
        op_id = uuid.uuid4()
        sync_item_master(db_session, {name: None for name in names}, op_id, update_item_type=True)
        counts = link_parent_items(db_session, op_id)
        db_session.commit()
        assert counts['parents_inserted'] >= 2 and counts['items_linked'] >= 4

        parents = {_parent(db_session, name).parent_item_id for name in variants}
        assert len(parents) == 1
        parent = _parent(db_session, variants[0])
        assert (parent.name, parent.base_item, parent.finish) == (f"P250 | {finish}", "P250", finish)

        knife_parent = _parent(db_session, knife)
        assert (knife_parent.name, knife_parent.finish) == (f"Knife{suffix}", "Default")

        assert _parent(db_session, case) is None
        assert _parent(db_session, sticker) is None
    finally:
        _cleanup(db_session, names)


def test_listing_upserts_link_new_items(db_session):
    """Names first inserted by a listing upsert get their parent too."""
    suffix = uuid.uuid4().hex[:8]
    name = f"MP9 | Bulk Parent {suffix} (Well-Worn)"
    try:
        upsert_item_listing_details(db_session, SKINPORT, uuid.uuid4(), {
            f"bulk-parent-{suffix}": {'market_hash_name': name, 'list_price': 1.0},
        })
        db_session.commit()
        assert _parent(db_session, name).name == f"MP9 | Bulk Parent {suffix}"
    finally:
        db_session.rollback()
        db_session.query(ItemListingDetail).filter(
            ItemListingDetail.listing_id == f"bulk-parent-{suffix}"
        ).delete(synchronize_session=False)
        db_session.commit()
        _cleanup(db_session, [name])


def test_link_parent_items_relinks_and_unlinks(db_session):
    """
    A row whose parsed columns change moves to the matching parent, and a
    row that falls out of scope (no real wear, no star) loses its parent.
    """
    suffix = uuid.uuid4().hex[:8]
    gun = f"UMP-45 | Relink {suffix} (Field-Tested)"
    stale = f"Sticker | Stale {suffix} (Holo) | Katowice 2014"
    old_parent_id = None
    try:
        op_id = uuid.uuid4()
        sync_item_master(db_session, {gun: None, stale: None}, op_id, update_item_type=True)
        link_parent_items(db_session, op_id)
        db_session.commit()
        old_parent_id = _parent(db_session, gun).parent_item_id

        # Simulate rows written before a parser fix.
        gun_row, stale_row = _rows(db_session, gun)[0], _rows(db_session, stale)[0]
        gun_row.finish = f"Old {suffix}"
        stale_row.parent_item_id = old_parent_id
        stale_row.wear = 'Unknown'
        db_session.commit()

        link_op = uuid.uuid4()
        link_parent_items(db_session, link_op)
        db_session.commit()
        db_session.expire_all()

        moved = _parent(db_session, gun)
        assert moved.finish == f"Old {suffix}" and moved.parent_item_id != old_parent_id
        assert _rows(db_session, gun)[0].upd_op_id == link_op
        assert _rows(db_session, stale)[0].parent_item_id is None
    finally:
        _cleanup(db_session, [gun, stale])
        if old_parent_id is not None:
            db_session.query(ParentItemMaster).filter(
                ParentItemMaster.parent_item_id == old_parent_id
            ).delete(synchronize_session=False)
            db_session.commit()
