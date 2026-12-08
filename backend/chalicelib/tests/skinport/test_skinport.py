"""
Tests for the etl_skinport_item_sales_history pipeline
(SkinportSalesHistoryETL): extract -> S3 bronze (moto-mocked). Silver is
not implemented yet, so the event deliberately fails at the
silver_transform stage (see docs/pipeline.md): extract and bronze_load
complete and keep their bronze data, the silver job is Failed with the
NotImplementedError, and the event ends 'Failed'.

Events are driven through the real SQS consumer flow
(pipeline_test_utils) so the event row's final status is asserted too.

The SkinPort API is mocked for the pipeline test (no network); the shape
test makes one live request (public endpoint, rate limited to 8 requests /
5 min). The database is the Neon test branch via .env.test, mirroring the
SQS consumer flow.

Run just this suite:
    ./venv/bin/python -m pytest chalicelib/tests/skinport/test_skinport.py -v
"""
import boto3
from unittest.mock import patch

from chalicelib.models import EventLogDetails, JobLogDetails
from chalicelib.storage.bronze_s3 import get_bronze
from chalicelib.tests.pipeline_test_utils import (
    consume_test_event,
    enqueue_test_event,
)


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


def test_event_etl_skinport_item_sales_history(db_session, mock_s3):
    """
    Tests the etl_skinport_item_sales_history event end to end through the SQS
    consumer: extract and bronze_load complete with record counts and
    exactly one gzipped bronze object at
    skinport/item_sales_history/<job_id>.json.gz holding the raw API response;
    silver_transform fails with NotImplementedError, ending the event
    'Failed' with an error message. The SkinPort API is mocked.
    """
    event_id = enqueue_test_event('etl_skinport_item_sales_history')

    with patch(
        'chalicelib.etl.skinport.item_sales_history.get_sales_history',
        return_value=SAMPLE_SALES_HISTORY,
    ):
        consume_test_event(event_id, 'etl_skinport_item_sales_history')

    event = db_session.query(EventLogDetails).filter(
        EventLogDetails.event_id == event_id
    ).one()
    assert event.status == 'Failed'
    assert event.end_time is not None
    assert event.datasource_id == 2
    assert 'NotImplementedError' in event.error_message

    jobs = db_session.query(JobLogDetails).filter(
        JobLogDetails.event_id == event_id
    ).order_by(JobLogDetails.start_time, JobLogDetails.id).all()
    assert [job.stage for job in jobs] == [
        'extract',
        'bronze_load',
        'silver_transform',
    ]
    assert [job.status for job in jobs] == ['Completed', 'Completed', 'Failed']
    assert [job.record_count for job in jobs] == [2, 2, None]
    assert all(job.datasource_id == 2 for job in jobs)
    assert jobs[0].error_message is None
    assert jobs[1].error_message is None
    assert 'NotImplementedError' in jobs[2].error_message

    bronze_job_id = jobs[1].job_id
    s3 = boto3.client("s3")
    objects = s3.list_objects_v2(
        Bucket=mock_s3, Prefix=f"skinport/item_sales_history/{bronze_job_id}"
    )["Contents"]
    assert len(objects) == 1
    assert objects[0]["Key"] == f"skinport/item_sales_history/{bronze_job_id}.json.gz"

    head = s3.head_object(Bucket=mock_s3, Key=objects[0]["Key"])
    assert head["ContentType"] == "application/json"
    assert head["ContentEncoding"] == "gzip"
    assert get_bronze(f"s3://{mock_s3}/{objects[0]['Key']}") == SAMPLE_SALES_HISTORY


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
