"""
Tests for the generic helper get_tracked_market_hash_names (DB-backed but
scoped to rows the test owns; no table creation or truncation).

Run just this suite:
    ./venv/bin/python -m pytest chalicelib/tests/test_generic_helpers.py -v
"""
import uuid

from chalicelib.event_definition.helpers.generic_helpers import (
    bulk_get_or_create_items,
    get_or_create_item,
    get_tracked_market_hash_names,
)
from chalicelib.models import ItemMaster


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
            ins_job_id=uuid.uuid4(),
            upd_job_id=uuid.uuid4(),
        )
        db_session.add(item)
        db_session.commit()
    return item


def test_get_tracked_market_hash_names_returns_only_tracked(db_session):
    """
    Only rows with track_listings=true are returned; the helper is a plain
    read (not wired into any event). Assertions are scoped to the name this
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
    job_id = uuid.uuid4()

    try:
        first = bulk_get_or_create_items(db_session, [
            {"full_name": unique_name, "item_type": "AK-47",
             "wear": "Field-Tested", "stat_track": False, "souvenir": False},
        ], job_id=job_id)
        assert isinstance(first[unique_name], uuid.UUID)

        # Duplicate entries resolve to the same single row/UUID.
        second = bulk_get_or_create_items(db_session, [
            {"full_name": unique_name, "item_type": "AK-47",
             "wear": "Field-Tested", "stat_track": False, "souvenir": False},
            {"full_name": unique_name, "item_type": "AK-47",
             "wear": "Field-Tested", "stat_track": False, "souvenir": False},
        ], job_id=job_id)
        assert second[unique_name] == first[unique_name]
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
