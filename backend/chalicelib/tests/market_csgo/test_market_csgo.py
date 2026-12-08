"""
Tests for the etl_market_csgo_item_listing_details pipeline (MarketCsgoListingDetailETL):
extract -> S3 bronze (moto-mocked, one object per API file under a per-job
prefix) -> silver upsert into the test database.

The market.csgo.com API is always mocked (no network). S3 is mocked with
moto under the bucket name from chalicelib/tests/.env.test; the database is
the Neon test branch via chalicelib/tests/.env.test, mirroring the SQS
consumer flow.

Run just this suite:
    ./venv/bin/python -m pytest chalicelib/tests/market_csgo/test_market_csgo.py -v
"""
import io
from datetime import datetime, timezone
from unittest.mock import patch

import uuid

import boto3
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from chalicelib.orchestration.runner import run_event
from chalicelib.orchestration.event_logger import EventLogger
from chalicelib.etl.market_csgo.item_listing_details import MarketCsgoListingDetailETL
from chalicelib.etl.shared.item_master import bulk_get_or_create_items, item_attributes_from_name
from chalicelib.storage.bronze_s3 import get_bronze
from chalicelib.models import (
    ItemListingDetail,
    ItemMaster,
    Datasource,
    JobLogDetails,
)

AK_NAME = "AK-47 | Asiimov (Field-Tested)"
AWP_NAME = "AWP | Asiimov (Field-Tested)"
ST_NAME = "StatTrak™ AWP | Asiimov (Field-Tested)"
SOUV_NAME = "Souvenir AWP | Asiimov (Field-Tested)"
P250_NAME = "P250 | Asiimov (Field-Tested)"

# Column order from the live full-export index.
FORMAT = [
    "price", "id", "market_hash_name", "classid", "instanceid",
    "real_instance", "asset", "old_price", "stamp", "base_id", "float",
    "phase", "paintseed", "paintindex", "stickers", "type",
    "chance_to_transfer", "source", "inspect_certificate",
]

CHUNK_NAMES = ["17960000000001", "17960000000002"]

# One listing (market.csgo.com offer id, classid, instanceid) per tracked
# name. Silver keys on the offer id; classid/instanceid describe the item's
# appearance and are shared by many listings.
ROWS = {
    AK_NAME: (12546295691, 9100000001, 9100000002),
    AWP_NAME: (12546295692, 9200000001, 9200000002),
    ST_NAME: (12546295693, 9300000001, 9300000002),
    SOUV_NAME: (12546295694, 9400000001, 9400000002),
    P250_NAME: (12546295695, 9500000001, 9500000002),
}


def _index() -> dict:
    """Builds a raw full-export index exactly as the API returns it."""
    return {
        "success": True,
        "time": 1796160220,
        "currency": "USD",
        "format": list(FORMAT),
        "items": list(CHUNK_NAMES),
    }


def _row_dict(market_hash_name: str, listing_id: int, classid: int, instanceid: int, price: int,
              float_value=None, paintseed=None, paintindex=None, **overrides) -> dict:
    """
    Builds a raw full-export listing row as a named dict; use ``_project``
    to turn it into the positional array the API actually returns.
    """
    row = {
        "price": price,
        "id": listing_id,
        "market_hash_name": market_hash_name,
        "classid": classid,
        "instanceid": instanceid,
        "real_instance": instanceid,
        "asset": 0,
        "old_price": 0,
        "stamp": "2026-12-01 10:00:00",
        "base_id": 0,
        "float": float_value,
        "phase": "",
        "paintseed": paintseed,
        "paintindex": paintindex,
        "stickers": None,
        "type": "Sniper Rifle",
        "chance_to_transfer": 65,
        "source": "STEAM",
        "inspect_certificate": None,
    }
    row.update(overrides)
    return row


def _project(row: dict) -> list:
    """Projects a named row into a positional array in FORMAT order."""
    return [row.get(column) for column in FORMAT]


def _listing_id(listing_id: int, classid: int = None, instanceid: int = None) -> str:
    """Silver listing_id for a ROWS entry: the market.csgo.com offer id."""
    return str(listing_id)


def _all_listing_ids() -> list[str]:
    return [_listing_id(*pair) for pair in ROWS.values()]


def _rows_by_name(overrides_by_name: dict = None, base_price: int = 83545) -> dict:
    """
    Builds one raw row per tracked name. ``overrides_by_name`` applies
    per-name field overrides (e.g. price changes for update tests).
    """
    overrides_by_name = overrides_by_name or {}
    rows = {}
    for name, (listing_id, classid, instanceid) in ROWS.items():
        row = _row_dict(
            name, listing_id, classid, instanceid, price=base_price,
            float_value=None if name == SOUV_NAME else "0.3165942132473",
            paintseed=361,
            paintindex=279,
        )
        row.update(overrides_by_name.get(name, {}))
        rows[name] = [row]
    return rows


def _simple_chunks(rows_by_name: dict[str, list[dict]]) -> dict[str, list[list]]:
    """
    Packs named rows into two chunks (split at the midpoint), projecting
    each into a positional array.
    """
    projected = [_project(row) for rows in rows_by_name.values() for row in rows]
    midpoint = (len(projected) + 1) // 2
    return {
        CHUNK_NAMES[0]: projected[:midpoint],
        CHUNK_NAMES[1]: projected[midpoint:],
    }


def _run_full_export_event(db_session, chunks: dict[str, list[list]], market_hash_names=None):
    """
    Runs one full etl_market_csgo_item_listing_details event (extract -> bronze ->
    silver) with the market.csgo.com API mocked, mimicking the SQS
    consumer. Returns (result, jobs) for the event.
    """
    event_logger = EventLogger(event_type='etl_market_csgo_item_listing_details', source='test')
    event_logger.create_event()

    with patch(
        'chalicelib.etl.market_csgo.item_listing_details.get_full_export_index',
        return_value=_index(),
    ), patch(
        'chalicelib.etl.market_csgo.item_listing_details.get_full_export_chunk',
        side_effect=lambda chunk_name: chunks.get(chunk_name, []),
    ):
        if market_hash_names is None:
            result = run_event(event_logger, 'etl_market_csgo_item_listing_details')
        else:
            result = run_event(event_logger, 'etl_market_csgo_item_listing_details', market_hash_names=market_hash_names)

    jobs = db_session.query(JobLogDetails).filter(
        JobLogDetails.event_id == event_logger.event_id
    ).order_by(JobLogDetails.start_time, JobLogDetails.id).all()
    return result, jobs


def _set_tracked(db_session, names, tracked: bool) -> None:
    """Sets item_master.track_listings for the given names (creating the
    item rows first if needed)."""
    items_data = []
    for name in names:
        items_data.append({"full_name": name, **item_attributes_from_name(name)})
    item_map = bulk_get_or_create_items(db=db_session, items_data=items_data, job_id=uuid.uuid4())
    db_session.query(ItemMaster).filter(ItemMaster.item_id.in_(list(item_map.values()))).update(
        {ItemMaster.track_listings: tracked}, synchronize_session=False
    )
    db_session.commit()


@pytest.fixture
def tracked_items(db_session):
    """
    Marks every ROWS name as tracked (silver only loads tracked items) and
    resets the flag afterwards so reruns and other suites start clean.
    """
    _set_tracked(db_session, list(ROWS), True)
    yield
    _set_tracked(db_session, list(ROWS), False)


def _cleanup_listing_rows(db_session, listing_ids):
    """Removes silver rows from prior test runs so insert counts are deterministic."""
    db_session.query(ItemListingDetail).filter(
        ItemListingDetail.datasource_id == "3",
        ItemListingDetail.listing_id.in_(listing_ids)
    ).delete(synchronize_session=False)
    db_session.commit()


def _silver_rows(db_session):
    return db_session.query(ItemListingDetail).filter(
        ItemListingDetail.datasource_id == "3",
        ItemListingDetail.listing_id.in_(_all_listing_ids())
    ).all()


def test_event_etl_market_csgo_item_listing_details(db_session, mock_s3, tracked_items):
    """
    Tests the full etl_market_csgo_item_listing_details event end to end with S3 bronze
    (moto) and the real test database: one gzipped bronze object per API
    file (index + chunks) under the 'Loading Bronze' job's prefix, and
    silver rows keyed by the market.csgo.com offer id with prices converted from
    mills to dollars. The market.csgo.com API is mocked.
    """
    _cleanup_listing_rows(db_session, _all_listing_ids())

    names = [AK_NAME, AWP_NAME, ST_NAME, SOUV_NAME]
    rows_by_name = _rows_by_name()
    chunks = _simple_chunks(rows_by_name)
    result, jobs = _run_full_export_event(
        db_session, chunks, market_hash_names=names
    )

    assert result["status"] == "success"
    assert result["stages"] == {
        "extract": 2,        # chunk files enumerated by the index
        "bronze_load": 5,    # raw chunk rows written to bronze
        "silver_transform": 4,  # rows inserted (P250 filtered out)
    }

    assert [job.stage for job in jobs] == [
        'extract',
        'bronze_load',
        'silver_transform',
    ]
    assert [job.record_count for job in jobs] == [2, 5, 4]
    assert all(job.status == 'Completed' for job in jobs)
    # Clean run: bronze and silver still note their bad-row count.
    assert [job.error_message for job in jobs] == [None, 'bad_rows=0', 'bad_rows=0']

    bronze_job_id = jobs[1].job_id
    s3 = boto3.client("s3")
    objects = s3.list_objects_v2(
        Bucket=mock_s3, Prefix=f"market_csgo/item_listing_details/{bronze_job_id}/"
    )["Contents"]
    keys = sorted(obj["Key"] for obj in objects)
    assert keys == [
        f"market_csgo/item_listing_details/{bronze_job_id}/{CHUNK_NAMES[0]}.json.gz",
        f"market_csgo/item_listing_details/{bronze_job_id}/{CHUNK_NAMES[1]}.json.gz",
        f"market_csgo/item_listing_details/{bronze_job_id}/index.json.gz",
    ]

    head = s3.head_object(Bucket=mock_s3, Key=keys[0])
    assert head["ContentType"] == "application/json"
    assert head["ContentEncoding"] == "gzip"
    assert get_bronze(f"s3://{mock_s3}/{keys[2]}") == _index()
    assert get_bronze(f"s3://{mock_s3}/{keys[0]}") == chunks[CHUNK_NAMES[0]]

    # The market.csgo.com datasource row is created for the silver FK.
    ds = db_session.query(Datasource).filter(Datasource.datasource_id == "3").one()
    assert ds.name == "market.csgo.com"

    silver_records = _silver_rows(db_session)
    assert len(silver_records) == 4
    for record in silver_records:
        assert record.ins_job_id == bronze_job_id
        assert record.upd_job_id == bronze_job_id
        assert record.day is None
        assert record.listing_type is None
        assert record.def_index is None
        assert record.list_price == 83.545
        assert record.paint_seed == 361
        assert record.paint_index == 279

    by_id = {r.listing_id: r for r in silver_records}
    awp_id = _listing_id(*ROWS[AWP_NAME])
    st_id = _listing_id(*ROWS[ST_NAME])
    souv_id = _listing_id(*ROWS[SOUV_NAME])
    ak_id = _listing_id(*ROWS[AK_NAME])
    assert by_id[awp_id].float_value == 0.3165942132473
    assert by_id[ak_id].float_value == 0.3165942132473
    assert by_id[souv_id].float_value is None
    assert by_id[st_id].is_stattrak is True
    assert by_id[st_id].is_souvenir is False
    assert by_id[awp_id].is_stattrak is False
    assert by_id[souv_id].is_souvenir is True
    assert by_id[souv_id].is_stattrak is False

    # StatTrak™ / Souvenir prefixes are stripped from base_item and
    # stat_track / souvenir are flagged on the item master.
    items = db_session.query(ItemMaster).filter(
        ItemMaster.full_name.in_(names)
    ).all()
    assert len(items) == 4
    by_name = {item.full_name: item for item in items}
    assert by_name[ST_NAME].base_item == "AWP"
    assert by_name[ST_NAME].stat_track is True
    assert by_name[ST_NAME].souvenir is False
    assert by_name[AWP_NAME].base_item == "AWP"
    assert by_name[AWP_NAME].stat_track is False
    assert by_name[SOUV_NAME].base_item == "AWP"
    assert by_name[SOUV_NAME].souvenir is True
    assert by_name[SOUV_NAME].stat_track is False


def test_market_csgo_bronze_load_writes_chunk_objects(mock_s3):
    """
    bronze_load writes one gzipped JSON object per API file (index + each
    chunk) under market_csgo/item_listing_details/<job_id>/ and returns the number
    of raw chunk rows written.
    """
    job_id = "33333333-3333-3333-3333-333333333333"
    chunks = _simple_chunks(_rows_by_name())
    loader = MarketCsgoListingDetailETL(datasource_id="3")

    with patch(
        'chalicelib.etl.market_csgo.item_listing_details.get_full_export_chunk',
        side_effect=lambda chunk_name: chunks[chunk_name],
    ):
        rows_written = loader.bronze_load(_index(), job_id=job_id)

    assert rows_written == 5
    s3 = boto3.client("s3")
    keys = sorted(
        obj["Key"] for obj in s3.list_objects_v2(
            Bucket=mock_s3, Prefix=f"market_csgo/item_listing_details/{job_id}/"
        )["Contents"]
    )
    assert keys == [
        f"market_csgo/item_listing_details/{job_id}/{CHUNK_NAMES[0]}.json.gz",
        f"market_csgo/item_listing_details/{job_id}/{CHUNK_NAMES[1]}.json.gz",
        f"market_csgo/item_listing_details/{job_id}/index.json.gz",
    ]
    for key in keys:
        head = s3.head_object(Bucket=mock_s3, Key=key)
        assert head["ContentType"] == "application/json"
        assert head["ContentEncoding"] == "gzip"
    assert get_bronze(f"s3://{mock_s3}/market_csgo/item_listing_details/{job_id}/index.json.gz") == _index()
    assert get_bronze(f"s3://{mock_s3}/market_csgo/item_listing_details/{job_id}/{CHUNK_NAMES[0]}.json.gz") == chunks[CHUNK_NAMES[0]]


def test_market_csgo_bronze_load_writes_sorted_parquet_snapshot(mock_s3):
    """
    bronze_load also writes the whole snapshot as one Parquet file under
    market_csgo/item_listing_details_parquet/snapshot_date=<index date>/<job_id>.parquet:
    every chunk row, typed, sorted by market_hash_name, with lineage
    columns, and nothing from it lands in the JSON job prefix.
    """
    job_id = "55555555-5555-5555-5555-555555555555"
    chunks = _simple_chunks(_rows_by_name())
    loader = MarketCsgoListingDetailETL(datasource_id="3")

    with patch(
        'chalicelib.etl.market_csgo.item_listing_details.get_full_export_chunk',
        side_effect=lambda chunk_name: chunks[chunk_name],
    ):
        loader.bronze_load(_index(), job_id=job_id)

    # Index time 1796160220 is 2026-12-01 UTC.
    key = f"market_csgo/item_listing_details_parquet/snapshot_date=2026-12-01/{job_id}.parquet"
    body = boto3.client("s3").get_object(Bucket=mock_s3, Key=key)["Body"].read()
    table = pq.read_table(io.BytesIO(body))

    assert table.num_rows == 5
    names = table.column('market_hash_name').to_pylist()
    assert names == sorted(ROWS)
    assert set(table.column('job_id').to_pylist()) == {job_id}
    assert set(table.column('chunk_name').to_pylist()) == set(CHUNK_NAMES)
    assert table.column('snapshot_ts').to_pylist()[0] == datetime.fromtimestamp(1796160220, tz=timezone.utc)
    assert table.column('price').to_pylist() == [83545] * 5
    assert table.schema.field('float').type == pa.float64()
    assert 'inspect_certificate' not in table.column_names
    assert 'real_instance' not in table.column_names
    souvenir = names.index(SOUV_NAME)
    assert table.column('float').to_pylist()[souvenir] is None
    assert table.column('float').to_pylist()[names.index(AK_NAME)] == 0.3165942132473
    assert table.column('id').to_pylist()[names.index(AK_NAME)] == ROWS[AK_NAME][0]
    assert table.column('classid').to_pylist()[names.index(AK_NAME)] == ROWS[AK_NAME][1]


def _bronze_then_silver(db_session, mock_s3, chunks, job_id, keep: str) -> int:
    """
    Runs bronze_load for ``job_id``, deletes either the JSON chunk objects
    (keep='parquet') or the Parquet snapshot (keep='json'), then runs
    silver_transform, so the result shows which source silver read.
    """
    loader = MarketCsgoListingDetailETL(datasource_id="3")
    with patch(
        'chalicelib.etl.market_csgo.item_listing_details.get_full_export_chunk',
        side_effect=lambda chunk_name: chunks.get(chunk_name, []),
    ):
        loader.bronze_load(_index(), job_id=job_id)

    s3 = boto3.client("s3")
    if keep == 'parquet':
        doomed = [f"market_csgo/item_listing_details/{job_id}/{name}.json.gz" for name in chunks]
    else:
        doomed = [f"market_csgo/item_listing_details_parquet/snapshot_date=2026-12-01/{job_id}.parquet"]
    for key in doomed:
        s3.delete_object(Bucket=mock_s3, Key=key)

    return loader.silver_transform(job_id, market_hash_names=[AK_NAME, AWP_NAME])


def test_market_csgo_silver_reads_parquet_snapshot(db_session, mock_s3, tracked_items):
    """
    Silver reads the job's Parquet snapshot: with the JSON chunk objects
    gone, the requested tracked rows still load, with the same values the
    JSON path produces (mills -> dollars, string float parsed).
    """
    _cleanup_listing_rows(db_session, _all_listing_ids())
    job_id = str(uuid.uuid4())
    chunks = _simple_chunks(_rows_by_name())

    assert _bronze_then_silver(db_session, mock_s3, chunks, job_id, keep='parquet') == 2

    by_id = {r.listing_id: r for r in _silver_rows(db_session)}
    assert set(by_id) == {_listing_id(*ROWS[AK_NAME]), _listing_id(*ROWS[AWP_NAME])}
    ak = by_id[_listing_id(*ROWS[AK_NAME])]
    assert ak.list_price == 83.545
    assert ak.float_value == 0.3165942132473
    assert ak.paint_seed == 361
    assert ak.paint_index == 279
    # Stamp 10:00 UTC+3 -> 07:00 UTC (the column stores naive UTC).
    assert ak.listing_created_ts.replace(tzinfo=None) == datetime(2026, 12, 1, 7, 0, 0)
    assert str(ak.ins_job_id) == job_id


def test_market_csgo_silver_fails_without_parquet(db_session, mock_s3, tracked_items):
    """A job with no Parquet snapshot fails silver (the JSON chunks are
    not used as a fallback) and loads nothing."""
    _cleanup_listing_rows(db_session, _all_listing_ids())
    job_id = str(uuid.uuid4())
    chunks = _simple_chunks(_rows_by_name())

    with pytest.raises(FileNotFoundError, match=job_id):
        _bronze_then_silver(db_session, mock_s3, chunks, job_id, keep='json')
    assert _silver_rows(db_session) == []


def test_market_csgo_item_listing_details_without_names_loads_every_tracked_item(db_session, mock_s3, tracked_items):
    """
    Without market_hash_names, every tracked item in the export is loaded
    into silver — not just the ones a filtered run would target.
    """
    _cleanup_listing_rows(db_session, _all_listing_ids())

    chunks = _simple_chunks(_rows_by_name())
    result, _ = _run_full_export_event(db_session, chunks)

    assert result["status"] == "success"
    assert result["stages"]["silver_transform"] == 5
    assert len(_silver_rows(db_session)) == 5


def test_market_csgo_rerun_same_payload_is_unchanged(db_session, mock_s3, tracked_items):
    """
    Re-running the same payload under a different job (event) changes
    nothing: no row's upd_job_id or any other column changes, and the run
    reports all rows as unchanged.
    """
    _cleanup_listing_rows(db_session, _all_listing_ids())

    chunks = _simple_chunks(_rows_by_name())
    _, first_jobs = _run_full_export_event(
        db_session, chunks, market_hash_names=list(ROWS)
    )
    result, second_jobs = _run_full_export_event(
        db_session, chunks, market_hash_names=list(ROWS)
    )

    assert result["stages"]["silver_transform"] == 0
    assert result["stages"]["bronze_load"] == 5

    for record in _silver_rows(db_session):
        assert record.ins_job_id == first_jobs[1].job_id
        assert record.upd_job_id == first_jobs[1].job_id
        assert record.upd_job_id != second_jobs[1].job_id


def test_market_csgo_changed_values_update_only_changed_rows(db_session, mock_s3, tracked_items):
    """
    A payload where one row's price differs updates only that row: its
    upd_job_id moves to the new job, ins_job_id stays at the original job,
    and the other rows are left completely untouched.
    """
    _cleanup_listing_rows(db_session, _all_listing_ids())

    first = _simple_chunks(_rows_by_name())
    changed = _simple_chunks(_rows_by_name(overrides_by_name={AK_NAME: {"price": 90000}}))
    _, first_jobs = _run_full_export_event(
        db_session, first, market_hash_names=list(ROWS)
    )
    result, second_jobs = _run_full_export_event(
        db_session, changed, market_hash_names=list(ROWS)
    )

    assert result["stages"]["silver_transform"] == 1

    by_id = {r.listing_id: r for r in _silver_rows(db_session)}
    ak_id = _listing_id(*ROWS[AK_NAME])
    assert by_id[ak_id].ins_job_id == first_jobs[1].job_id
    assert by_id[ak_id].upd_job_id == second_jobs[1].job_id
    assert by_id[ak_id].list_price == 90.0
    for name, pair in ROWS.items():
        if name == AK_NAME:
            continue
        record = by_id[_listing_id(*pair)]
        assert record.upd_job_id == first_jobs[1].job_id
        assert record.list_price == 83.545


def test_market_csgo_malformed_and_duplicate_rows_skipped(db_session, mock_s3, tracked_items):
    """
    Rows that pass the name filter but fail validation (missing classid,
    or a price bronze could not convert) and duplicate listings (same
    offer id) are skipped and logged without failing the batch; valid rows
    still load. Both jobs note their bad rows in error_message: bronze the
    unconvertible price, silver every skipped row.
    """
    _cleanup_listing_rows(db_session, _all_listing_ids())

    valid = _row_dict(AK_NAME, *ROWS[AK_NAME], price=83545, float_value="0.2")
    malformed = _row_dict(AK_NAME, *ROWS[AWP_NAME], price=83545)
    malformed["classid"] = None  # required field invalid (a valid null in bronze)
    bad_price = _row_dict(AK_NAME, *ROWS[ST_NAME], price="not-a-number")  # null in Parquet
    duplicate = _row_dict(AK_NAME, *ROWS[AK_NAME], price=99999)  # same listing id

    chunks = {CHUNK_NAMES[0]: [_project(valid), _project(malformed), _project(bad_price), _project(duplicate)]}
    result, jobs = _run_full_export_event(
        db_session, chunks, market_hash_names=[AK_NAME]
    )

    assert result["status"] == "success"
    assert result["stages"]["bronze_load"] == 4
    assert result["stages"]["silver_transform"] == 1
    assert all(job.status == 'Completed' for job in jobs)
    assert jobs[1].error_message == 'bad_rows=1 (price=1)'
    assert jobs[2].error_message == 'bad_rows=3 (duplicate=1, invalid=2)'

    silver_records = db_session.query(ItemListingDetail).filter(
        ItemListingDetail.datasource_id == "3",
        ItemListingDetail.listing_id.in_([
            _listing_id(*ROWS[AK_NAME]),
            _listing_id(*ROWS[AWP_NAME]),
        ])
    ).all()
    assert [r.listing_id for r in silver_records] == [_listing_id(*ROWS[AK_NAME])]
    # Last occurrence wins on a duplicate (same semantics as the CSFloat
    # loader); the duplicate row's price is the one stored.
    assert silver_records[0].list_price == 99.999


def test_market_csgo_listings_sharing_classid_instanceid_are_kept(db_session, mock_s3, tracked_items):
    """
    Regression: classid/instanceid identify an item's appearance, not a
    listing; one pair can cover thousands of offers in a real export. Two
    offers with different ids but the same classid/instanceid must both
    land in silver as separate rows, keyed by offer id.
    """
    second_id = 12546299999
    _cleanup_listing_rows(db_session, _all_listing_ids() + [str(second_id)])

    _, classid, instanceid = ROWS[AK_NAME]
    first = _row_dict(AK_NAME, ROWS[AK_NAME][0], classid, instanceid, price=83545, float_value="0.21")
    second = _row_dict(AK_NAME, second_id, classid, instanceid, price=91000, float_value="0.35")
    chunks = {CHUNK_NAMES[0]: [_project(first)], CHUNK_NAMES[1]: [_project(second)]}

    result, _ = _run_full_export_event(db_session, chunks, market_hash_names=[AK_NAME])

    assert result["stages"]["silver_transform"] == 2
    by_id = {
        r.listing_id: r for r in db_session.query(ItemListingDetail).filter(
            ItemListingDetail.datasource_id == "3",
            ItemListingDetail.listing_id.in_([_listing_id(*ROWS[AK_NAME]), str(second_id)]),
        )
    }
    assert set(by_id) == {_listing_id(*ROWS[AK_NAME]), str(second_id)}
    assert by_id[_listing_id(*ROWS[AK_NAME])].list_price == 83.545
    assert by_id[str(second_id)].list_price == 91.0
    assert by_id[str(second_id)].float_value == 0.35

    _cleanup_listing_rows(db_session, [str(second_id)])


def test_market_csgo_silver_skips_untracked_items(db_session, mock_s3, tracked_items):
    """
    Silver loads only items with track_listings = true: an untracked item
    in the export is not loaded (with or without market_hash_names), even
    though bronze still holds every row.
    """
    _cleanup_listing_rows(db_session, _all_listing_ids())
    _set_tracked(db_session, [P250_NAME], False)

    chunks = _simple_chunks(_rows_by_name())
    result, _ = _run_full_export_event(db_session, chunks)

    assert result["stages"]["bronze_load"] == 5
    assert result["stages"]["silver_transform"] == 4
    loaded = {r.listing_id for r in _silver_rows(db_session)}
    assert _listing_id(*ROWS[P250_NAME]) not in loaded

    # Requesting the untracked name explicitly still does not load it.
    result, _ = _run_full_export_event(db_session, chunks, market_hash_names=[P250_NAME, AK_NAME])
    assert result["status"] == "success"
    assert result["stages"]["silver_transform"] == 0  # AK row already loaded, unchanged
    assert _listing_id(*ROWS[P250_NAME]) not in {r.listing_id for r in _silver_rows(db_session)}


def test_market_csgo_silver_with_no_tracked_items_loads_nothing(db_session, mock_s3, tracked_items):
    """With nothing tracked, the event still succeeds, bronze is written,
    and silver loads zero rows."""
    _cleanup_listing_rows(db_session, _all_listing_ids())
    _set_tracked(db_session, list(ROWS), False)

    chunks = _simple_chunks(_rows_by_name())
    result, jobs = _run_full_export_event(db_session, chunks)

    assert result["status"] == "success"
    assert result["stages"]["bronze_load"] == 5
    assert result["stages"]["silver_transform"] == 0
    assert jobs[2].error_message == 'bad_rows=0'
    assert _silver_rows(db_session) == []


def test_event_etl_market_csgo_item_master(db_session, mock_s3):
    """
    Tests the etl_market_csgo_item_master event end to end: it downloads
    nothing itself, but loads the latest item_listing_details Parquet
    snapshot (written by a listing-detail event) through a bronze pointer
    at market_csgo/item_master/<job_id>.json.gz. Silver loads one
    item_master row per distinct name with market.csgo.com's ``type`` as
    item_type (Sticker Slab -> "Charm"; a null type stays null). A rerun
    against a newer export (pinned with ``source_job_id``) with a changed
    type overwrites the stored category (market.csgo.com is the preferred
    source), and a null type never erases one.
    """
    suffix = uuid.uuid4().hex[:8]
    awp = f"AWP | MC IM {suffix} (Field-Tested)"
    slab = f"Sticker Slab | MC IM {suffix}"
    kit = f"Music Kit | MC IM {suffix}"
    names = [awp, slab, kit]

    def chunks(awp_type, kit_type):
        rows = [
            _row_dict(awp, 1, 1, 0, price=1000, type=awp_type),
            _row_dict(awp, 2, 1, 0, price=1100, type=awp_type),
            _row_dict(slab, 3, 2, 0, price=500, type="Sticker"),
            _row_dict(kit, 4, 3, 0, price=700, type=kit_type),
        ]
        return {CHUNK_NAMES[0]: [_project(r) for r in rows[:2]], CHUNK_NAMES[1]: [_project(r) for r in rows[2:]]}

    def run(**params):
        event_logger = EventLogger(event_type='etl_market_csgo_item_master', source='test')
        event_logger.create_event()
        with patch('chalicelib.etl.market_csgo.item_listing_details.get_full_export_index') as index, \
                patch('chalicelib.etl.market_csgo.item_listing_details.get_full_export_chunk') as chunk:
            result = run_event(event_logger, 'etl_market_csgo_item_master', **params)
        index.assert_not_called()
        chunk.assert_not_called()
        jobs = db_session.query(JobLogDetails).filter(
            JobLogDetails.event_id == event_logger.event_id
        ).order_by(JobLogDetails.start_time, JobLogDetails.id).all()
        return result, jobs

    def item_types():
        db_session.expire_all()
        return {r.full_name: r.item_type for r in db_session.query(ItemMaster).filter(ItemMaster.full_name.in_(names))}

    try:
        with pytest.raises(FileNotFoundError, match='run etl_market_csgo_item_listing_details first'):
            run()

        _, listing_jobs = _run_full_export_event(db_session, chunks("Sniper Rifle", "Music Kit"))
        result, jobs = run()
        assert result['stages'] == {'extract': 1, 'bronze_load': 1, 'silver_transform': 3}
        assert [j.stage for j in jobs] == ['extract', 'bronze_load', 'silver_transform']
        assert jobs[2].error_message == 'bad_rows=0'
        assert get_bronze(f"market_csgo/item_master/{jobs[1].job_id}.json.gz") == {
            'source_feed': 'item_listing_details', 'source_job_id': str(listing_jobs[1].job_id),
        }
        keys = {o['Key'] for o in boto3.client('s3').list_objects_v2(Bucket=mock_s3)['Contents']}
        assert not any(k.startswith('market_csgo/item_master_parquet/') for k in keys)
        assert item_types() == {awp: "Sniper Rifle", slab: "Charm", kit: "Music Kit"}

        # market.csgo.com overwrites a changed type; a null type erases nothing.
        _, listing_jobs = _run_full_export_event(db_session, chunks("Rifle", None))
        result, _ = run(source_job_id=str(listing_jobs[1].job_id))
        assert result['stages']['silver_transform'] == 1
        assert item_types() == {awp: "Rifle", slab: "Charm", kit: "Music Kit"}
    finally:
        db_session.rollback()
        db_session.query(ItemMaster).filter(ItemMaster.full_name.in_(names)).delete(synchronize_session=False)
        db_session.commit()


def test_event_etl_market_csgo_item_listings(db_session, mock_s3):
    """
    Tests the etl_market_csgo_item_listings event end to end: the raw
    /v2/prices/USD.json response lands verbatim at
    market_csgo/item_listings/<job_id>.json.gz, and silver writes one
    item_day_listing row (datasource '3') per item with offers, on the UTC
    date of the response ``time``: volume -> listings_count, price (a
    dollar string) -> min_price; zero-volume items are skipped.

    A later snapshot with the same values leaves rows unchanged (including
    snapshot_ts); a changed price updates the row and its snapshot_ts.
    The market.csgo.com API is mocked.
    """
    from datetime import date
    from chalicelib.models import ItemDayListing

    suffix = uuid.uuid4().hex[:8]
    awp = f"AWP | MC L {suffix} (Field-Tested)"
    case = f"MC L {suffix} Case"
    empty = f"MC L {suffix} Capsule"
    names = [awp, case, empty]

    def prices(time, awp_price):
        return {
            "success": True, "time": time, "currency": "USD",
            "items": [
                {"market_hash_name": awp, "volume": 12, "price": awp_price},
                {"market_hash_name": case, "volume": 300, "price": "0.512"},
                {"market_hash_name": empty, "volume": 0, "price": "0"},
            ],
        }

    def run(payload):
        event_logger = EventLogger(event_type='etl_market_csgo_item_listings', source='test')
        event_logger.create_event()
        with patch('chalicelib.etl.market_csgo.item_listings.get_prices', return_value=payload):
            result = run_event(event_logger, 'etl_market_csgo_item_listings')
        jobs = db_session.query(JobLogDetails).filter(
            JobLogDetails.event_id == event_logger.event_id
        ).order_by(JobLogDetails.start_time, JobLogDetails.id).all()
        return result, jobs

    def rows():
        db_session.expire_all()
        return {
            name: row for row, name in db_session.query(ItemDayListing, ItemMaster.full_name)
            .join(ItemMaster, ItemDayListing.item_id == ItemMaster.item_id)
            .filter(ItemMaster.full_name.in_(names), ItemDayListing.datasource_id == '3')
        }

    try:
        first = prices(1796756432, "69.014")
        result, jobs = run(first)
        assert result['stages'] == {'extract': 3, 'bronze_load': 3, 'silver_transform': 2}
        assert jobs[2].error_message == 'bad_rows=0'
        assert get_bronze(f"s3://{mock_s3}/market_csgo/item_listings/{jobs[1].job_id}.json.gz") == first

        r = rows()
        assert set(r) == {awp, case}
        assert (r[awp].day, r[awp].listings_count, r[awp].min_price, r[awp].max_price) == \
            (date(2026, 12, 8), 12, 69.014, None)
        assert int(r[awp].snapshot_ts.timestamp()) == 1796756432

        # Same values an hour later: unchanged, snapshot_ts kept.
        result, _ = run(prices(1796756432 + 3600, "69.014"))
        assert result['stages']['silver_transform'] == 0
        assert int(rows()[awp].snapshot_ts.timestamp()) == 1796756432

        # Changed price: that row updates, with the new snapshot time.
        result, jobs = run(prices(1796756432 + 7200, "70.5"))
        assert result['stages']['silver_transform'] == 1
        r = rows()
        assert r[awp].min_price == 70.5
        assert int(r[awp].snapshot_ts.timestamp()) == 1796756432 + 7200
        assert r[awp].upd_job_id == jobs[1].job_id
    finally:
        db_session.rollback()
        item_ids = [i for (i,) in db_session.query(ItemMaster.item_id).filter(ItemMaster.full_name.in_(names))]
        db_session.query(ItemDayListing).filter(ItemDayListing.item_id.in_(item_ids)).delete(synchronize_session=False)
        db_session.query(ItemMaster).filter(ItemMaster.item_id.in_(item_ids)).delete(synchronize_session=False)
        db_session.commit()
