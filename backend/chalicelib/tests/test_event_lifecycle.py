"""
End-to-end event lifecycle tests through the SQS consumer.

Every event that reaches the consumer must end with an end_time and a
final status ('Completed' or 'Failed'); failures carry an error_message on
both the event and the failing job. Feed jobs run as three stages
(extract -> bronze_load -> silver_transform) with record counts, and
bronze/silver stay linked by the bronze_load job's ID.

The CSFloat API is always mocked (no network). S3 is mocked with moto; the
database is the Neon test branch via .env.test. Assertions are scoped to
the event and job IDs each test creates.

Run just this suite:
    ./venv/bin/python -m pytest chalicelib/tests/test_event_lifecycle.py -v
"""
import pytest
from datetime import date
from unittest.mock import patch

import boto3

from chalicelib.orchestration.event_definitions import SCHEDULE_GROUPS
from chalicelib.orchestration.runner import validate_schedule_groups
from chalicelib.tests.pipeline_test_utils import (
    consume_test_event,
    enqueue_test_event,
)
from chalicelib.storage.bronze_s3 import get_bronze
from chalicelib.models import (
    Datasource,
    EventLogDetails,
    ItemDayListing,
    ItemMaster,
    JobLogDetails,
)

AK_NAME = "AK-47 | Redline (Field-Tested)"
AWP_NAME = "AWP | Asiimov (Field-Tested)"


def _raw_price_list_entry(market_hash_name: str, min_price: float, quantity: int) -> dict:
    """Builds a raw CSFloat price-list entry exactly as the API returns it."""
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
    """Removes today's silver rows for the sample items so counts are deterministic."""
    item_ids = [
        row.item_id for row in db_session.query(ItemMaster.item_id).filter(
            ItemMaster.full_name.in_([AK_NAME, AWP_NAME])
        ).all()
    ]
    if item_ids:
        db_session.query(ItemDayListing).filter(
            ItemDayListing.item_id.in_(item_ids),
            ItemDayListing.datasource_id == "1",
            ItemDayListing.day == date.today(),
        ).delete(synchronize_session=False)
        db_session.commit()


def _event_row(db_session, event_id):
    # Expire cached instances first: the consumer mutates rows in its own
    # sessions, so a previously loaded object in this session is stale.
    db_session.expire_all()
    return db_session.query(EventLogDetails).filter(
        EventLogDetails.event_id == event_id
    ).one()


def _jobs_for(db_session, event_id):
    return db_session.query(JobLogDetails).filter(
        JobLogDetails.event_id == event_id
    ).order_by(JobLogDetails.start_time, JobLogDetails.id).all()


def test_successful_feed_event_completes_with_stages_and_counts(db_session, mock_s3):
    """
    A successful feed event: the event ends 'Completed' with an end_time,
    three jobs run with the correct stage values in order, record counts
    are stamped per job, and the bronze object and silver rows are linked
    by the bronze_load job's ID. The CSFloat API is mocked.
    """
    _ensure_datasource(db_session)
    _cleanup_day_rows(db_session)

    payload = [
        _raw_price_list_entry(AK_NAME, min_price=125000, quantity=142),
        _raw_price_list_entry(AWP_NAME, min_price=650000, quantity=48),
    ]
    event_id = enqueue_test_event('etl_csfloat_item_listings')

    # Enqueued events start 'Queued' with the pipeline's datasource_id.
    event = _event_row(db_session, event_id)
    assert event.status == 'Queued'
    assert event.datasource_id == 1
    assert event.end_time is None

    with patch(
        'chalicelib.etl.csfloat.item_listings.get_item_listings',
        return_value=payload,
    ):
        consume_test_event(event_id, 'etl_csfloat_item_listings')

    event = _event_row(db_session, event_id)
    assert event.status == 'Completed'
    assert event.end_time is not None
    assert event.error_message is None
    assert event.datasource_id == 1

    jobs = _jobs_for(db_session, event_id)
    assert [job.stage for job in jobs] == [
        'extract', 'bronze_load', 'silver_transform',
    ]
    assert all(job.status == 'Completed' for job in jobs)
    assert all(job.end_time is not None for job in jobs)
    assert all(job.error_message is None for job in jobs)
    assert all(job.datasource_id == 1 for job in jobs)
    assert [job.record_count for job in jobs] == [2, 2, 2]

    bronze_job_id = jobs[1].job_id
    s3 = boto3.client("s3")
    objects = s3.list_objects_v2(
        Bucket=mock_s3, Prefix=f"csfloat/item_listings/{bronze_job_id}"
    )["Contents"]
    assert [obj["Key"] for obj in objects] == [
        f"csfloat/item_listings/{bronze_job_id}.json.gz"
    ]
    assert get_bronze(f"s3://{mock_s3}/{objects[0]['Key']}") == payload

    silver_rows = db_session.query(ItemDayListing).join(
        ItemMaster, ItemDayListing.item_id == ItemMaster.item_id
    ).filter(
        ItemMaster.full_name.in_([AK_NAME, AWP_NAME]),
        ItemDayListing.datasource_id == "1",
        ItemDayListing.day == date.today(),
    ).all()
    assert len(silver_rows) == 2
    for row in silver_rows:
        assert row.ins_job_id == bronze_job_id
        assert row.upd_job_id == bronze_job_id


def test_failing_extract_fails_event_and_stops_later_jobs(db_session, mock_s3):
    """
    A failing extract: the event ends 'Failed' with an error_message, the
    extract job is 'Failed' with its own error_message and no record count,
    and no later jobs (bronze/silver) or bronze objects are created.
    """
    event_id = enqueue_test_event('etl_csfloat_item_listings')

    with patch(
        'chalicelib.etl.csfloat.item_listings.get_item_listings',
        side_effect=RuntimeError("simulated extract failure"),
    ):
        consume_test_event(event_id, 'etl_csfloat_item_listings')

    event = _event_row(db_session, event_id)
    assert event.status == 'Failed'
    assert event.end_time is not None
    assert 'RuntimeError' in event.error_message
    assert 'simulated extract failure' in event.error_message

    jobs = _jobs_for(db_session, event_id)
    assert [job.stage for job in jobs] == ['extract']
    assert jobs[0].status == 'Failed'
    assert jobs[0].end_time is not None
    assert jobs[0].record_count is None
    assert 'simulated extract failure' in jobs[0].error_message

    # No bronze objects were written for this event's jobs.
    s3 = boto3.client("s3")
    for job in jobs:
        listing = s3.list_objects_v2(
            Bucket=mock_s3, Prefix=f"csfloat/item_listings/{job.job_id}"
        ).get("Contents", [])
        assert listing == []


def test_missing_required_param_fails_event_without_jobs(db_session):
    """
    A feed event missing a required param: the runner raises before any
    job is created, so the event ends 'Failed' with an error_message and
    job_log_details has no rows for it.
    """
    event_id = enqueue_test_event('etl_csfloat_item_listing_details', params={})

    consume_test_event(event_id, 'etl_csfloat_item_listing_details', params={})

    event = _event_row(db_session, event_id)
    assert event.status == 'Failed'
    assert event.end_time is not None
    assert 'market_hash_names' in event.error_message

    assert _jobs_for(db_session, event_id) == []


def test_unknown_event_type_marks_event_failed(db_session):
    """
    An event whose type has no event definition: the consumer logs the problem and
    marks the event row 'Failed' with a clear message (no jobs run).
    """
    event_id = enqueue_test_event('not_a_registered_event_type')

    consume_test_event(event_id, 'not_a_registered_event_type')

    event = _event_row(db_session, event_id)
    assert event.status == 'Failed'
    assert event.end_time is not None
    assert 'No event definition for event type' in event.error_message
    assert _jobs_for(db_session, event_id) == []


def test_unknown_event_id_is_dropped_without_row(db_session):
    """
    A message whose event_id has no event_log_details row: the consumer
    logs the problem and moves on; nothing is inserted or failed.
    """
    import uuid

    missing_id = str(uuid.uuid4())
    consume_test_event(missing_id, 'etl_csfloat_item_listings')

    assert db_session.query(EventLogDetails).filter(
        EventLogDetails.event_id == missing_id
    ).first() is None


def test_schedule_group_entry_missing_from_pipelines_fails_validation():
    """
    validate_schedule_groups raises loudly when a schedule group
    references an event type with no EventDefinition, and the real
    SCHEDULE_GROUPS pass validation.
    """
    with pytest.raises(RuntimeError, match="not_a_real_event"):
        validate_schedule_groups({'once_daily': ['not_a_real_event']})

    validate_schedule_groups(SCHEDULE_GROUPS)
