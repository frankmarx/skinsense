"""
Tests for the csfloat_item_listing_details job (CSFloatListingDetailETL):
extract -> S3 bronze (moto-mocked) -> silver upsert into the test database.

The CSFloat API is always mocked (no network/API key). S3 is mocked with
moto under the bucket name from chalicelib/tests/.env.test; the database is
the Neon test branch via chalicelib/tests/.env.test, mirroring the SQS
consumer flow.

Run just this suite:
    ./venv/bin/python -m pytest chalicelib/tests/csfloat/test_item_listing_details.py -v
"""
import boto3
import uuid
from unittest.mock import patch

from chalicelib.tests.pipeline_test_utils import run_test_job
from chalicelib.etl.csfloat.item_listing_details import CSFloatListingDetailETL
from chalicelib.storage.bronze_s3 import get_bronze
from chalicelib.models import (
    ItemListingDetail,
    ItemMaster,
    Datasource,
)

AK_NAME = "AK-47 | Redline (Field-Tested)"
AWP_NAME = "AWP | Asiimov (Field-Tested)"


def _raw_listing(listing_id: str, market_hash_name: str, float_value=None, price: int = 125000) -> dict:
    """
    Builds a raw CSFloat listing record exactly as the API returns it
    (parsed JSON dict, no object mapping).
    """
    return {
        "id": listing_id,
        "created_at": "2026-10-23T12:00:00.000000Z",
        "type": "buy_now",
        "price": price,
        "state": "listed",
        "seller": {"steam_id": "76561198084749846", "username": "Step7750"},
        "item": {
            "asset_id": "22547095285",
            "def_index": 4,
            "paint_index": 442,
            "paint_seed": 700,
            "float_value": float_value,
            "is_stattrak": False,
            "is_souvenir": False,
            "market_hash_name": market_hash_name,
        },
        "is_seller": False,
        "is_watchlisted": False,
        "watchers": 0,
        "reference": {"base_price": 2412, "predicted_price": 2469},
        "auction_details": None,
    }


def _ensure_datasource(db_session):
    """Ensures the CSFloat datasource row exists (FK target for silver rows)."""
    ds = db_session.query(Datasource).filter(Datasource.datasource_id == "1").first()
    if not ds:
        db_session.add(Datasource(datasource_id="1", name="CSFloat", url="https://csfloat.com"))
        db_session.commit()


def _cleanup_listing_rows(db_session, listing_ids):
    """Removes silver rows from prior test runs so insert counts are deterministic."""
    db_session.query(ItemListingDetail).filter(
        ItemListingDetail.listing_id.in_(listing_ids)
    ).delete(synchronize_session=False)
    db_session.commit()


def _run_listing_details_event(db_session, listings_by_name: dict):
    """
    Runs one csfloat_item_listing_details job end to end (extract -> bronze
    -> silver) for the given names through the dispatch + SQS consumer
    flow, with the CSFloat API mocked. Returns (result, ops) for the job.
    """
    with patch(
        'chalicelib.etl.csfloat.item_listing_details.get_item_listing_details',
        side_effect=lambda name: listings_by_name.get(name, []),
    ):
        return run_test_job('csfloat_item_listing_details', market_hash_names=list(listings_by_name))


def test_job_csfloat_item_listing_details(db_session, mock_s3):
    """
    Tests the full csfloat_item_listing_details job end to end with S3
    bronze (moto) and the real test database: exactly one gzipped bronze
    object keyed by the bronze_load operation ID, and silver rows stamped
    with that same operation ID. The CSFloat API is mocked.
    """
    _ensure_datasource(db_session)
    ids = ["900000000000000001", "900000000000000002"]
    _cleanup_listing_rows(db_session, ids)

    listings_by_name = {
        AK_NAME: [_raw_listing(ids[0], AK_NAME, float_value=0.234)],
        AWP_NAME: [_raw_listing(ids[1], AWP_NAME, float_value=0.456, price=650000)],
    }
    result, ops = _run_listing_details_event(db_session, listings_by_name)

    assert result["status"] == "success"
    assert result["stages"] == {
        "extract": 2,
        "bronze_load": 2,
        "silver_transform": 2,
    }

    assert [op.stage for op in ops] == [
        'extract',
        'bronze_load',
        'silver_transform',
    ]
    assert [op.record_count for op in ops] == [2, 2, 2]
    assert all(op.status == 'Completed' for op in ops)

    bronze_op_id = ops[1].op_id
    s3 = boto3.client("s3")
    objects = s3.list_objects_v2(
        Bucket=mock_s3, Prefix=f"csfloat/item_listing_details/{bronze_op_id}"
    )["Contents"]
    assert len(objects) == 1
    assert objects[0]["Key"] == f"csfloat/item_listing_details/{bronze_op_id}.json.gz"

    head = s3.head_object(Bucket=mock_s3, Key=objects[0]["Key"])
    assert head["ContentType"] == "application/json"
    assert head["ContentEncoding"] == "gzip"

    expected_payload = listings_by_name[AK_NAME] + listings_by_name[AWP_NAME]
    assert get_bronze(f"s3://{mock_s3}/{objects[0]['Key']}") == expected_payload

    silver_records = db_session.query(ItemListingDetail).filter(
        ItemListingDetail.listing_id.in_(ids)
    ).all()
    assert len(silver_records) == 2
    for record in silver_records:
        assert record.datasource_id == "1"
        assert record.ins_op_id == bronze_op_id
        assert record.upd_op_id == bronze_op_id
        assert record.day is None
    by_id = {r.listing_id: r for r in silver_records}
    assert by_id[ids[0]].float_value == 0.234
    assert by_id[ids[0]].list_price == 1250.0
    assert by_id[ids[1]].list_price == 6500.0


def test_listing_details_bronze_load_writes_gzip_object(mock_s3):
    """
    bronze_load writes exactly one gzipped JSON object at
    csfloat/item_listing_details/<op_id>.json.gz and returns the count written.
    """
    op_id = "22222222-2222-2222-2222-222222222222"
    payload = [_raw_listing("900000000000000010", AK_NAME, 0.234)]
    loader = CSFloatListingDetailETL(datasource_id="1")

    count = loader.bronze_load(payload, op_id=op_id)

    assert count == 1
    key = f"csfloat/item_listing_details/{op_id}.json.gz"
    head = boto3.client("s3").head_object(Bucket=mock_s3, Key=key)
    assert head["ContentType"] == "application/json"
    assert head["ContentEncoding"] == "gzip"
    assert get_bronze(f"s3://{mock_s3}/{key}") == payload


def test_listing_details_rerun_same_payload_is_unchanged(db_session, mock_s3):
    """
    Re-running the same payload under a different job (event) changes
    nothing: no row's upd_op_id or any other column changes, and the run
    reports all rows as unchanged.
    """
    _ensure_datasource(db_session)
    ids = ["900000000000000021", "900000000000000022"]
    _cleanup_listing_rows(db_session, ids)

    listings_by_name = {AK_NAME: [_raw_listing(ids[0], AK_NAME, 0.234), _raw_listing(ids[1], AK_NAME, 0.456)]}

    _, first_ops = _run_listing_details_event(db_session, listings_by_name)
    result, second_ops = _run_listing_details_event(db_session, listings_by_name)

    assert result["stages"]["silver_transform"] == 0
    assert result["stages"]["bronze_load"] == 2

    silver_records = db_session.query(ItemListingDetail).filter(
        ItemListingDetail.listing_id.in_(ids)
    ).all()
    assert len(silver_records) == 2
    for record in silver_records:
        assert record.ins_op_id == first_ops[1].op_id
        assert record.upd_op_id == first_ops[1].op_id
        assert record.upd_op_id != second_ops[1].op_id


def test_listing_details_changed_values_update_only_changed_rows(db_session, mock_s3):
    """
    A payload where some values differ updates only those rows: their
    upd_op_id moves to the new job, ins_op_id stays at the original job,
    and unchanged rows are left completely untouched.
    """
    _ensure_datasource(db_session)
    ids = ["900000000000000031", "900000000000000032"]
    _cleanup_listing_rows(db_session, ids)

    first = {AK_NAME: [_raw_listing(ids[0], AK_NAME, 0.234), _raw_listing(ids[1], AK_NAME, 0.456)]}
    changed = {AK_NAME: [_raw_listing(ids[0], AK_NAME, 0.3, price=150000), _raw_listing(ids[1], AK_NAME, 0.456)]}

    _, first_ops = _run_listing_details_event(db_session, first)
    result, second_ops = _run_listing_details_event(db_session, changed)

    assert result["stages"]["silver_transform"] == 1

    by_id = {
        r.listing_id: r
        for r in db_session.query(ItemListingDetail).filter(
            ItemListingDetail.listing_id.in_(ids)
        ).all()
    }
    assert by_id[ids[0]].ins_op_id == first_ops[1].op_id
    assert by_id[ids[0]].upd_op_id == second_ops[1].op_id
    assert by_id[ids[0]].float_value == 0.3
    assert by_id[ids[0]].list_price == 1500.0
    assert by_id[ids[1]].ins_op_id == first_ops[1].op_id
    assert by_id[ids[1]].upd_op_id == first_ops[1].op_id


def test_listing_details_null_values_compared_correctly(db_session, mock_s3):
    """
    NULL-valued data columns participate in change detection correctly:
    NULL -> value and value -> NULL count as changed; NULL vs NULL stays
    unchanged (IS DISTINCT FROM semantics, not naive equality).
    """
    _ensure_datasource(db_session)
    ids = ["900000000000000041", "900000000000000042", "900000000000000043"]
    _cleanup_listing_rows(db_session, ids)

    first = {AK_NAME: [
        _raw_listing(ids[0], AK_NAME, 0.1),
        _raw_listing(ids[1], AK_NAME, None),
        _raw_listing(ids[2], AK_NAME, None),
    ]}
    second = {AK_NAME: [
        _raw_listing(ids[0], AK_NAME, None),
        _raw_listing(ids[1], AK_NAME, None),
        _raw_listing(ids[2], AK_NAME, 0.9),
    ]}

    _, first_ops = _run_listing_details_event(db_session, first)
    result, second_ops = _run_listing_details_event(db_session, second)

    assert result["stages"]["silver_transform"] == 2

    by_id = {
        r.listing_id: r
        for r in db_session.query(ItemListingDetail).filter(
            ItemListingDetail.listing_id.in_(ids)
        ).all()
    }
    assert by_id[ids[0]].float_value is None
    assert by_id[ids[0]].upd_op_id == second_ops[1].op_id
    assert by_id[ids[1]].float_value is None
    assert by_id[ids[1]].upd_op_id == first_ops[1].op_id
    assert by_id[ids[2]].float_value == 0.9
    assert by_id[ids[2]].upd_op_id == second_ops[1].op_id


def test_listing_details_malformed_records_skipped(db_session, mock_s3):
    """
    Malformed records are skipped and logged without failing the batch:
    valid records still load, and the result reports the skip count.
    """
    _ensure_datasource(db_session)
    ids = ["900000000000000051", "900000000000000052"]
    _cleanup_listing_rows(db_session, ids)

    missing_id = _raw_listing("ignored", AK_NAME, 0.234)
    del missing_id["id"]
    missing_name = _raw_listing(ids[1], AK_NAME, 0.456)
    del missing_name["item"]["market_hash_name"]

    listings_by_name = {AK_NAME: [
        _raw_listing(ids[0], AK_NAME, 0.234),
        missing_id,
        missing_name,
    ]}
    result, _ = _run_listing_details_event(db_session, listings_by_name)

    assert result["status"] == "success"
    assert result["stages"]["extract"] == 3
    assert result["stages"]["silver_transform"] == 1

    silver_records = db_session.query(ItemListingDetail).filter(
        ItemListingDetail.listing_id.in_(ids)
    ).all()
    assert [r.listing_id for r in silver_records] == [ids[0]]


def test_listing_details_upserts_in_batches(db_session, mock_s3, monkeypatch):
    """
    Upserts are chunked into multiple statements (BATCH_SIZE) without
    losing or double-counting rows.
    """
    _ensure_datasource(db_session)
    ids = [f"9000000000000006{i}" for i in range(5)]
    _cleanup_listing_rows(db_session, ids)

    monkeypatch.setattr(
        'chalicelib.etl.csfloat.item_listing_details.BATCH_SIZE', 2
    )
    listings_by_name = {AK_NAME: [_raw_listing(i, AK_NAME, 0.1) for i in ids]}

    result, _ = _run_listing_details_event(db_session, listings_by_name)

    assert result["stages"]["silver_transform"] == 5
    assert result["stages"]["bronze_load"] == 5

    silver_records = db_session.query(ItemListingDetail).filter(
        ItemListingDetail.listing_id.in_(ids)
    ).all()
    assert len(silver_records) == 5
    assert all(r.ins_op_id == r.upd_op_id for r in silver_records)


def test_listing_details_one_item_master_row_per_name(db_session, mock_s3):
    """
    Two listings for the same (new) market hash name resolve to exactly one
    item_master row: bulk_get_or_create_items deduplicates the per-listing
    resolve entries by full_name. Scoped to a full_name unique to this test
    so reruns stay deterministic (the item row persists across runs).
    """
    _ensure_datasource(db_session)
    unique_name = "AK-47 | Regression Test (Field-Tested)"
    ids = ["90000000000000061", "90000000000000062"]
    _cleanup_listing_rows(db_session, ids)

    listings_by_name = {
        unique_name: [
            _raw_listing(ids[0], unique_name, 0.1),
            _raw_listing(ids[1], unique_name, 0.2),
        ],
    }
    result, _ = _run_listing_details_event(db_session, listings_by_name)

    assert result["stages"]["silver_transform"] == 2
    items = db_session.query(ItemMaster).filter(
        ItemMaster.full_name == unique_name
    ).all()
    assert len(items) == 1
    assert isinstance(items[0].item_id, uuid.UUID)
    assert items[0].base_item == "AK-47"
    assert items[0].item_type is None  # filled by the item master ETLs
    assert items[0].stat_track is False
    assert items[0].souvenir is False
    # Both listing rows point at that single item.
    silver_records = db_session.query(ItemListingDetail).filter(
        ItemListingDetail.listing_id.in_(ids)
    ).all()
    assert len(silver_records) == 2
    assert {r.item_id for r in silver_records} == {items[0].item_id}


def test_listing_details_without_names_pulls_tracked_items(db_session, mock_s3):
    """
    With no market_hash_names (as on a schedule), the extract pulls every
    item with item_master.track_listings = true and nothing else.
    """
    _ensure_datasource(db_session)
    tracked = f"AK-47 | CSF Tracked {uuid.uuid4().hex[:8]} (Field-Tested)"
    untracked = f"AK-47 | CSF Untracked {uuid.uuid4().hex[:8]} (Field-Tested)"
    listing_id = "900000000000000091"
    _cleanup_listing_rows(db_session, [listing_id])
    from chalicelib.etl.shared.item_master import bulk_get_or_create_items, item_attributes_from_name
    from chalicelib.models import ItemMaster

    items = bulk_get_or_create_items(
        db=db_session,
        items_data=[{"full_name": n, **item_attributes_from_name(n)} for n in (tracked, untracked)],
        op_id=uuid.uuid4(),
    )
    db_session.query(ItemMaster).filter(ItemMaster.item_id == items[tracked]).update(
        {ItemMaster.track_listings: True}, synchronize_session=False
    )
    db_session.commit()
    try:
        listings_by_name = {tracked: [_raw_listing(listing_id, tracked, 0.2)]}
        with patch(
            'chalicelib.etl.csfloat.item_listing_details.get_item_listing_details',
            side_effect=lambda name: listings_by_name.get(name, []),
        ) as fetch:
            result, ops = run_test_job('csfloat_item_listing_details')

        assert result["status"] == "success", result["error_message"]
        fetched = [c.args[0] for c in fetch.call_args_list]
        assert tracked in fetched
        assert untracked not in fetched
        assert result["stages"]["silver_transform"] >= 1
    finally:
        db_session.rollback()
        _cleanup_listing_rows(db_session, [listing_id])
        db_session.query(ItemMaster).filter(ItemMaster.item_id.in_(list(items.values()))).delete(
            synchronize_session=False
        )
        db_session.commit()
