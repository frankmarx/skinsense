"""
Tests for the skinport_sales_history pipeline
(SkinportSalesHistoryLoader): extract -> S3 bronze (moto-mocked). Silver is
not implemented yet, so there are exactly two jobs per event.

The SkinPort API is mocked for the pipeline test (no network); the shape
test makes one live request (public endpoint, rate limited to 8 requests /
5 min). The database is the Neon test branch via .env.test, mirroring the
SQS consumer flow.

Run just this suite:
    ./venv/bin/python -m pytest chalicelib/tests/skinport/test_skinport.py -v
"""
import boto3
from unittest.mock import patch

from chalicelib.orchestration.sqs_registry import EVENT_REGISTRY
from chalicelib.orchestration.logging import EventLogger
from chalicelib.connectors.skinport.client import get_sales_history
from chalicelib.connectors.skinport.schemas import SalesHistoryEntry
from chalicelib.storage.bronze_s3 import get_bronze
from chalicelib.models import JobLogDetails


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


def test_event_skinport_sales_history(db_session, mock_s3):
    """
    Tests the skinport_sales_history event: event creation, two jobs
    (extract + bronze), and exactly one gzipped bronze object at
    skinport/sales_history/<job_id>.json.gz holding the raw API response.
    The SkinPort API is mocked.
    """
    handler = EVENT_REGISTRY['skinport_sales_history']
    event_logger = EventLogger(event_type='skinport_sales_history', source='test')
    event_logger.create_event()

    with patch(
        'chalicelib.loaders.skinport.load_sales_history.get_sales_history',
        return_value=SAMPLE_SALES_HISTORY,
    ):
        result = handler(event_logger)

    assert result["status"] == "success"
    assert result["processed_items"] == 2

    jobs = db_session.query(JobLogDetails).filter(
        JobLogDetails.event_id == event_logger.event_id
    ).order_by(JobLogDetails.start_time, JobLogDetails.id).all()
    assert [job.action for job in jobs] == [
        'Extracting Sales History',
        'Loading Bronze',
    ]
    assert all(job.status == 'Completed' for job in jobs)

    bronze_job_id = jobs[1].job_id
    assert result["bronze_uri"] == f"s3://{mock_s3}/skinport/sales_history/{bronze_job_id}.json.gz"
    s3 = boto3.client("s3")
    objects = s3.list_objects_v2(
        Bucket=mock_s3, Prefix=f"skinport/sales_history/{bronze_job_id}"
    )["Contents"]
    assert len(objects) == 1
    assert objects[0]["Key"] == f"skinport/sales_history/{bronze_job_id}.json.gz"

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
    entries = get_sales_history("AK-47 | Redline (Field-Tested)")

    assert entries, "sales/history returned no entries"
    for entry in entries:
        SalesHistoryEntry(**entry)
