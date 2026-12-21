"""
Tests for the Skinport jobs. skinport_item_sales_history
(SkinportSalesHistoryETL): extract -> S3 bronze (moto-mocked). Silver is
not implemented yet, so the job deliberately fails at the
silver_transform operation (see docs/flows/pipeline-run.md): extract and bronze_load
complete and keep their bronze data, the silver operation is Failed with
the NotImplementedError, and the job and its manager end 'Failed'.

Jobs are driven through the real dispatch + SQS consumer flow
(pipeline_test_utils) so the final statuses are asserted too.

The SkinPort API is mocked for the pipeline test (no network); the shape
test makes one live request (public endpoint, rate limited to 8 requests /
5 min). The database is the local test Postgres (make test-local), mirroring
the SQS consumer flow.

Run just this suite:
    ./venv/bin/python -m pytest chalicelib/tests/skinport/test_skinport.py -v
"""
import uuid

import boto3
import pytest
from unittest.mock import patch

from chalicelib.models import EventLogDetails, ManagerLogDetails
from chalicelib.storage.bronze_s3 import get_bronze
from chalicelib.tests.pipeline_test_utils import run_test_job


def _raw_sales_entry(market_hash_name: str, min_price: float = 120.0, volume: int = 3) -> dict:
    """
    Builds a raw SkinPort sales-history entry exactly as the API returns
    it (parsed JSON dict, no object mapping).
    """
    period = {"min": min_price, "max": 200.0, "avg": 150.0, "median": 148.0, "volume": volume}
    return {
        "market_hash_name": market_hash_name,
        "version": "Field-Tested",
        "currency": "USD",
        "item_page": "https://skinport.com/item/ak-47-redline-field-tested",
        "market_page": "https://skinport.com/market?item=ak-47-redline-field-tested",
        "last_24_hours": period,
        "last_7_days": {**period, "volume": 21},
        "last_30_days": {**period, "volume": 90},
        "last_90_days": {**period, "volume": 310},
    }


SAMPLE_SALES_HISTORY = [
    _raw_sales_entry("AK-47 | Redline (Field-Tested)", min_price=120.0, volume=3),
    _raw_sales_entry("AWP | Asiimov (Field-Tested)", min_price=580.0, volume=1),
]


def test_job_skinport_item_sales_history(db_session, mock_s3):
    """
    Tests the skinport_item_sales_history job end to end through the SQS
    consumer: extract and bronze_load complete with record counts and
    exactly one gzipped bronze object at
    skinport/item_sales_history/<op_id>.json.gz holding the raw API response;
    silver_transform fails with NotImplementedError, ending the job
    and its manager 'Failed' with an error message. The SkinPort API is mocked.
    """
    with patch(
        'chalicelib.etl.skinport.item_sales_history.get_sales_history',
        return_value=SAMPLE_SALES_HISTORY,
    ):
        result, ops = run_test_job('skinport_item_sales_history')

    assert result['status'] == 'failed'
    assert 'NotImplementedError' in result['error_message']
    manager = db_session.query(ManagerLogDetails).filter(
        ManagerLogDetails.manager_id == result['manager_id']
    ).one()
    assert manager.status == 'Failed'
    assert 'skinport_item_sales_history' in manager.error_message
    event = db_session.query(EventLogDetails).filter(
        EventLogDetails.event_id == result['event_id']
    ).one()
    assert event.event_name == 'manual_skinport_item_sales_history'

    assert [op.stage for op in ops] == [
        'extract',
        'bronze_load',
        'silver_transform',
    ]
    assert [op.status for op in ops] == ['Completed', 'Completed', 'Failed']
    assert [op.record_count for op in ops] == [2, 2, None]
    assert ops[0].error_message is None
    assert ops[1].error_message is None
    assert 'NotImplementedError' in ops[2].error_message

    bronze_op_id = ops[1].op_id
    s3 = boto3.client("s3")
    objects = s3.list_objects_v2(
        Bucket=mock_s3, Prefix=f"skinport/item_sales_history/{bronze_op_id}"
    )["Contents"]
    assert len(objects) == 1
    assert objects[0]["Key"] == f"skinport/item_sales_history/{bronze_op_id}.json.gz"

    head = s3.head_object(Bucket=mock_s3, Key=objects[0]["Key"])
    assert head["ContentType"] == "application/json"
    assert head["ContentEncoding"] == "gzip"
    assert get_bronze(f"s3://{mock_s3}/{objects[0]['Key']}") == SAMPLE_SALES_HISTORY


@pytest.mark.live
def test_sales_history_shape_live():
    """
    Live API shape check (one filtered request): every sales-history entry
    parses as a SalesHistoryEntry model, for when silver lands and needs
    the contract. Public endpoint; respects the 8 requests / 5 min limit.
    """
    from chalicelib.connectors.skinport.client import get_sales_history
    from chalicelib.connectors.skinport.schemas import SalesHistoryEntry

    entries = get_sales_history("AK-47 | Redline (Field-Tested)")

    assert entries, "sales/history returned no entries"
    for entry in entries:
        SalesHistoryEntry(**entry)


def _raw_item(market_hash_name: str, market_page: str, version=None, quantity: int = 3) -> dict:
    """A raw Skinport /v1/items record exactly as the API returns it."""
    return {
        "market_hash_name": market_hash_name,
        "version": version,
        "currency": "USD",
        "suggested_price": 10.0,
        "item_page": "https://skinport.com/item/x",
        "market_page": market_page,
        "min_price": 9.5 if quantity else None,
        "max_price": 12.0 if quantity else None,
        "mean_price": 10.5 if quantity else None,
        "median_price": 10.4 if quantity else None,
        "quantity": quantity,
        "created_at": 1783363539,
        "updated_at": 1796756415,
    }


def test_job_skinport_item_master(db_session, mock_s3):
    """
    Tests the skinport_item_master job end to end through the SQS
    consumer: the raw /v1/items payload lands verbatim at
    skinport/item_master/<op_id>.json.gz, and silver inserts one
    item_master row per name with Skinport's category mapped to
    market.csgo.com's vocabulary (AWP -> "Sniper Rifle", Sticker Slab ->
    "Charm", Doppler phases collapsed to one row). A rerun with a different
    category for an existing item leaves its item_type alone (Skinport
    never overwrites it). The Skinport API is mocked.
    """
    from chalicelib.models import ItemMaster

    suffix = uuid.uuid4().hex[:8]
    awp = f"AWP | Skinport IM {suffix} (Field-Tested)"
    doppler = f"★ Karambit | Doppler {suffix} (Factory New)"
    slab = f"Sticker Slab | Skinport IM {suffix}"
    names = [awp, doppler, slab]
    payload = [
        _raw_item(awp, "https://skinport.com/market/rifle/awp?item=X"),
        _raw_item(doppler, "https://skinport.com/market/knife/karambit?item=Doppler", version="Phase 1"),
        _raw_item(doppler, "https://skinport.com/market/knife/karambit?item=Doppler", version="Ruby", quantity=0),
        _raw_item(slab, "https://skinport.com/market/charm?item=X"),
    ]

    try:
        with patch('chalicelib.etl.skinport.item_master.get_items', return_value=payload) as get_items:
            result, ops = run_test_job('skinport_item_master')
        get_items.assert_called_once_with(tradable=False)

        assert result['status'] == 'success', result['error_message']
        assert [(op.stage, op.status, op.record_count) for op in ops] == [
            ('extract', 'Completed', 4),
            ('bronze_load', 'Completed', 4),
            ('silver_transform', 'Completed', 3),
        ]
        assert ops[2].error_message == 'bad_rows=0'

        bronze_op_id = ops[1].op_id
        assert get_bronze(f"s3://{mock_s3}/skinport/item_master/{bronze_op_id}.json.gz") == payload

        rows = {r.full_name: r for r in db_session.query(ItemMaster).filter(ItemMaster.full_name.in_(names))}
        assert {n: rows[n].item_type for n in names} == {awp: "Sniper Rifle", doppler: "Knife", slab: "Charm"}
        assert rows[awp].base_item == "AWP"
        assert rows[awp].ins_op_id == bronze_op_id

        # Rerun with a different category: Skinport never overwrites item_type.
        payload[0]["market_page"] = "https://skinport.com/market/pistol/p250?item=X"
        with patch('chalicelib.etl.skinport.item_master.get_items', return_value=payload):
            rerun, _ = run_test_job('skinport_item_master')
        db_session.expire_all()
        assert db_session.query(ItemMaster).filter(ItemMaster.full_name == awp).one().item_type == "Sniper Rifle"
        assert rerun['stages']['silver_transform'] == 0
    finally:
        db_session.rollback()
        db_session.query(ItemMaster).filter(ItemMaster.full_name.in_(names)).delete(synchronize_session=False)
        db_session.commit()


def _item_record(**fields):
    from chalicelib.connectors.skinport.schemas import Item
    return Item(**{**_raw_item("X", "https://skinport.com/market/knife/karambit?item=X"), **fields})


def test_combine_skinport_records():
    """
    One listed record is used as is; several listed phases combine into
    sum of counts, lowest min, highest max, listing-weighted mean, and no
    median or suggested price; unlisted records are ignored.
    """
    from chalicelib.etl.skinport.item_listings import combine_skinport_records

    single = _item_record(quantity=4, min_price=10.0, max_price=20.0, mean_price=15.0,
                          median_price=14.0, suggested_price=16.0)
    unlisted = _item_record(version="Ruby", quantity=0, min_price=None, max_price=None,
                            mean_price=None, median_price=None)
    assert combine_skinport_records([single, unlisted]) == {
        'listings_count': 4, 'min_price': 10.0, 'max_price': 20.0,
        'mean_price': 15.0, 'median_price': 14.0, 'suggested_price': 16.0,
    }
    assert combine_skinport_records([unlisted]) is None

    phase_1 = _item_record(version="Phase 1", quantity=3, min_price=400.0, max_price=900.0, mean_price=500.0)
    ruby = _item_record(version="Ruby", quantity=1, min_price=1500.0, max_price=1600.0, mean_price=1550.0)
    assert combine_skinport_records([phase_1, ruby, unlisted]) == {
        'listings_count': 4, 'min_price': 400.0, 'max_price': 1600.0,
        'mean_price': 762.5, 'median_price': None, 'suggested_price': None,
    }


def test_job_skinport_item_listings(db_session, mock_s3):
    """
    Tests the skinport_item_listings job end to end through the SQS
    consumer: the raw /v1/items payload lands verbatim at
    skinport/item_listings/<op_id>.json.gz, and silver writes one
    item_day_listing row (datasource '2') per listed item on the UTC date
    of Skinport's updated_at: unlisted items are skipped and Doppler phases
    are combined into one row. Each phase record is also written to
    item_paint_day_listing under its parent_item_paint paint_index,
    unlisted phases included; a phase with no paint row is counted as
    unresolved_paint. The Skinport API is mocked.
    """
    from datetime import date
    from chalicelib.models import (
        ItemDayListing, ItemMaster, ItemPaintDayListing, ParentItemMaster, ParentItemPaint,
    )

    suffix = uuid.uuid4().hex[:8]
    awp = f"AWP | Skinport L {suffix} (Field-Tested)"
    doppler = f"★ Karambit | Doppler {suffix} (Factory New)"
    unlisted = f"P250 | Skinport L {suffix} (Field-Tested)"
    names = [awp, doppler, unlisted]
    knife = "https://skinport.com/market/knife/karambit?item=Doppler"
    payload = [
        {**_raw_item(awp, "https://skinport.com/market/rifle/awp?item=X", quantity=2), "suggested_price": 11.0},
        {**_raw_item(doppler, knife, version="Phase 1", quantity=3), "mean_price": 500.0, "min_price": 400.0, "max_price": 900.0},
        {**_raw_item(doppler, knife, version="Ruby", quantity=1), "mean_price": 1550.0, "min_price": 1500.0, "max_price": 1600.0},
        {**_raw_item(doppler, knife, version="Sapphire", quantity=0), "suggested_price": 3600.0},
        _raw_item(doppler, knife, version="Emerald", quantity=0),
        _raw_item(unlisted, "https://skinport.com/market/pistol/p250?item=X", quantity=0),
    ]

    # The test's own skin catalog parent: Phase 1, Ruby and Sapphire paints, no Emerald.
    seed_op = uuid.uuid4()
    parent_id = uuid.uuid4()
    db_session.add(ParentItemMaster(
        parent_item_id=parent_id, name=f"Karambit | Doppler {suffix}", base_item="Karambit",
        finish=f"Doppler {suffix}", def_index=507, ins_op_id=seed_op, upd_op_id=seed_op,
    ))
    db_session.flush()
    db_session.add_all([
        ParentItemPaint(parent_item_id=parent_id, paint_index=paint, phase=phase, ins_op_id=seed_op, upd_op_id=seed_op)
        for paint, phase in [(418, "Phase 1"), (415, "Ruby"), (416, "Sapphire")]
    ])
    db_session.commit()

    try:
        with patch('chalicelib.etl.skinport.item_listings.get_items', return_value=payload) as get_items:
            result, ops = run_test_job('skinport_item_listings')
        get_items.assert_called_once_with(tradable=False)

        assert result['status'] == 'success', result['error_message']
        assert [(op.stage, op.record_count) for op in ops] == [
            ('extract', 6), ('bronze_load', 6), ('silver_transform', 5),
        ]
        assert ops[2].error_message == 'bad_rows=1 (unresolved_paint=1)'
        bronze_op_id = ops[1].op_id
        assert get_bronze(f"s3://{mock_s3}/skinport/item_listings/{bronze_op_id}.json.gz") == payload

        rows = {
            name: row for row, name in db_session.query(ItemDayListing, ItemMaster.full_name)
            .join(ItemMaster, ItemDayListing.item_id == ItemMaster.item_id)
            .filter(ItemMaster.full_name.in_(names), ItemDayListing.datasource_id == '2')
        }
        assert set(rows) == {awp, doppler}
        a = rows[awp]
        assert (a.day, a.listings_count, a.min_price, a.max_price, a.mean_price, a.median_price, a.suggested_price) == \
            (date(2026, 12, 8), 2, 9.5, 12.0, 10.5, 10.4, 11.0)
        assert int(a.snapshot_ts.timestamp()) == 1796756415
        d = rows[doppler]
        assert (d.listings_count, d.min_price, d.max_price, d.mean_price, d.median_price, d.suggested_price) == \
            (4, 400.0, 1600.0, 762.5, None, None)
        assert a.ins_op_id == bronze_op_id

        paints = {
            row.paint_index: row for row in db_session.query(ItemPaintDayListing)
            .filter(ItemPaintDayListing.item_id == d.item_id)
        }
        assert set(paints) == {418, 415, 416}
        assert all(p.datasource_id == '2' and p.day == date(2026, 12, 8) and p.ins_op_id == bronze_op_id
                   for p in paints.values())
        p1 = paints[418]
        assert (p1.listings_count, p1.min_price, p1.max_price, p1.mean_price, p1.median_price, p1.suggested_price) == \
            (3, 400.0, 900.0, 500.0, 10.4, 10.0)
        sapphire = paints[416]
        assert (sapphire.listings_count, sapphire.min_price, sapphire.suggested_price) == (0, None, 3600.0)
    finally:
        db_session.rollback()
        item_ids = [i for (i,) in db_session.query(ItemMaster.item_id).filter(ItemMaster.full_name.in_(names))]
        db_session.query(ItemPaintDayListing).filter(ItemPaintDayListing.item_id.in_(item_ids)).delete(synchronize_session=False)
        db_session.query(ItemDayListing).filter(ItemDayListing.item_id.in_(item_ids)).delete(synchronize_session=False)
        db_session.query(ItemMaster).filter(ItemMaster.item_id.in_(item_ids)).delete(synchronize_session=False)
        db_session.query(ParentItemMaster).filter(ParentItemMaster.parent_item_id == parent_id).delete(synchronize_session=False)
        db_session.commit()
