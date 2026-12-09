"""
Tests for the csfloat_item_listings job (CSFloatListingETL):
extract -> S3 bronze (moto-mocked) -> silver upsert into the test database
as daily item_day_listing snapshots.

The CSFloat API is always mocked (no network/API key). S3 is mocked with
moto under the bucket name from chalicelib/tests/.env.test; the database is
the Neon test branch via chalicelib/tests/.env.test, mirroring the SQS
consumer flow.

Run just this suite:
    ./venv/bin/python -m pytest chalicelib/tests/csfloat/test_item_listings.py -v
"""
import boto3
from datetime import datetime, timezone
from unittest.mock import patch

from chalicelib.tests.pipeline_test_utils import run_test_job
from chalicelib.storage.bronze_s3 import get_bronze
from chalicelib.models import (
    ItemMaster,
    ItemDayListing,
    Datasource,
)

AK_NAME = "AK-47 | Redline (Field-Tested)"
AWP_NAME = "AWP | Asiimov (Field-Tested)"
ITEM_NAMES = [AK_NAME, AWP_NAME]


def _utc_today():
    """The UTC date: silver's day is the UTC date of the bronze operation."""
    return datetime.now(timezone.utc).date()


def _raw_price_list_entry(market_hash_name: str, min_price: float, quantity: int) -> dict:
    """
    Builds a raw CSFloat price-list entry exactly as the API returns it
    (parsed JSON dict, no object mapping).
    """
    return {
        "market_hash_name": market_hash_name,
        "min_price": min_price,
        "quantity": quantity,
    }


def _ensure_datasource(db_session):
    """Ensures the CSFloat datasource row exists (FK target for silver rows)."""
    ds = db_session.query(Datasource).filter(Datasource.datasource_id == "1").first()
    if not ds:
        db_session.add(Datasource(datasource_id="1", name="CSFloat", url="https://csfloat.com"))
        db_session.commit()


def _cleanup_day_rows(db_session):
    """
    Removes today's silver rows for the sample items so insert counts are
    deterministic across test runs (rows from earlier days are different
    natural keys and stay untouched).
    """
    item_ids = [
        row.item_id for row in db_session.query(ItemMaster.item_id).filter(
            ItemMaster.full_name.in_(ITEM_NAMES)
        ).all()
    ]
    if item_ids:
        db_session.query(ItemDayListing).filter(
            ItemDayListing.item_id.in_(item_ids),
            ItemDayListing.datasource_id == "1",
            ItemDayListing.day == _utc_today(),
        ).delete(synchronize_session=False)
        db_session.commit()


def _run_item_listings_event(db_session, raw_listings: list[dict]):
    """
    Runs one csfloat_item_listings job end to end (extract -> bronze ->
    silver) through the dispatch + SQS consumer flow, with the CSFloat API
    mocked. Returns (result, ops) for the job.
    """
    with patch(
        'chalicelib.etl.csfloat.item_listings.get_item_listings',
        return_value=raw_listings,
    ):
        return run_test_job('csfloat_item_listings')


def _today_rows(db_session):
    """Fetches today's silver snapshot rows for the sample items, by name."""
    return db_session.query(ItemDayListing).join(
        ItemMaster, ItemDayListing.item_id == ItemMaster.item_id
    ).filter(
        ItemMaster.full_name.in_(ITEM_NAMES),
        ItemDayListing.datasource_id == "1",
        ItemDayListing.day == _utc_today(),
    ).all()


def test_job_csfloat_item_listings(db_session, mock_s3):
    """
    Tests the full csfloat_item_listings job end to end with S3 bronze
    (moto) and the real test database: exactly one gzipped bronze object
    keyed by the bronze_load operation ID, and today's item_day_listing rows
    stamped with that same operation ID. The CSFloat API is mocked.
    """
    _ensure_datasource(db_session)
    _cleanup_day_rows(db_session)

    payload = [
        _raw_price_list_entry(AK_NAME, min_price=125000, quantity=142),
        _raw_price_list_entry(AWP_NAME, min_price=650000, quantity=48),
    ]
    result, ops = _run_item_listings_event(db_session, payload)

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
        Bucket=mock_s3, Prefix=f"csfloat/item_listings/{bronze_op_id}"
    )["Contents"]
    assert len(objects) == 1
    assert objects[0]["Key"] == f"csfloat/item_listings/{bronze_op_id}.json.gz"

    head = s3.head_object(Bucket=mock_s3, Key=objects[0]["Key"])
    assert head["ContentType"] == "application/json"
    assert head["ContentEncoding"] == "gzip"
    assert get_bronze(f"s3://{mock_s3}/{objects[0]['Key']}") == payload

    rows = _today_rows(db_session)
    assert len(rows) == 2
    by_name = {
        db_session.get(ItemMaster, row.item_id).full_name: row
        for row in rows
    }
    for row in rows:
        assert row.ins_op_id == bronze_op_id
        assert row.upd_op_id == bronze_op_id
        assert row.day == _utc_today()
    assert by_name[AK_NAME].listings_count == 142
    assert by_name[AK_NAME].min_price == 1250.0
    assert by_name[AWP_NAME].listings_count == 48


def test_item_listings_rerun_same_day_is_unchanged(db_session, mock_s3):
    """
    Re-running the same payload on the same day under a different job
    changes nothing: rows keep their original upd_op_id and values, and
    the run reports all rows as unchanged.
    """
    _ensure_datasource(db_session)
    _cleanup_day_rows(db_session)

    payload = [_raw_price_list_entry(AK_NAME, 125000, 142)]

    _, first_ops = _run_item_listings_event(db_session, payload)
    result, second_ops = _run_item_listings_event(db_session, payload)

    assert result["stages"]["silver_transform"] == 0
    assert result["stages"]["bronze_load"] == 1

    row = _today_rows(db_session)[0]
    assert row.ins_op_id == first_ops[1].op_id
    assert row.upd_op_id == first_ops[1].op_id
    assert row.upd_op_id != second_ops[1].op_id


def test_item_listings_changed_values_update_rows(db_session, mock_s3):
    """
    A same-day re-run with different values updates the snapshot rows:
    upd_op_id moves to the new job, ins_op_id stays at the original.
    """
    _ensure_datasource(db_session)
    _cleanup_day_rows(db_session)

    first = [_raw_price_list_entry(AK_NAME, 125000, 142)]
    changed = [_raw_price_list_entry(AK_NAME, 140000, 90)]

    _, first_ops = _run_item_listings_event(db_session, first)
    result, second_ops = _run_item_listings_event(db_session, changed)

    assert result["stages"]["silver_transform"] == 1

    row = _today_rows(db_session)[0]
    assert row.ins_op_id == first_ops[1].op_id
    assert row.upd_op_id == second_ops[1].op_id
    assert row.min_price == 1400.0
    assert row.listings_count == 90


def test_item_listings_malformed_and_duplicate_entries_skipped(db_session, mock_s3):
    """
    Malformed entries (missing required fields) and duplicate
    market_hash_names are skipped and logged without failing the batch.
    """
    _ensure_datasource(db_session)
    _cleanup_day_rows(db_session)

    malformed = _raw_price_list_entry(AK_NAME, 125000, 142)
    del malformed["market_hash_name"]
    payload = [
        _raw_price_list_entry(AK_NAME, 125000, 142),
        _raw_price_list_entry(AWP_NAME, 650000, 48),
        malformed,
        _raw_price_list_entry(AK_NAME, 99900, 1),
    ]

    result, _ = _run_item_listings_event(db_session, payload)

    assert result["status"] == "success"
    assert result["stages"]["silver_transform"] == 2
    assert result["stages"]["extract"] == 4

    assert len(_today_rows(db_session)) == 2
