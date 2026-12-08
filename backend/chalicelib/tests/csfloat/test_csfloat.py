from chalicelib.orchestration.runner import run_event
from chalicelib.orchestration.event_logger import EventLogger
from chalicelib.models import (
    JobLogDetails,
    EventLogDetails,
)

def test_event_etl_csfloat_test_connection(db_session):
    """
    Tests the etl_csfloat_test_connection event against the live CSFloat API:
    event creation, job logging, and a real connection check.
    Requires CSFLOAT_API_KEY to be set in the environment.
    """
    event_logger = EventLogger(event_type='etl_csfloat_test_connection', source='test')
    event_logger.create_event()

    result = run_event(event_logger, 'etl_csfloat_test_connection')

    assert result["status"] == "success"

    event = db_session.query(EventLogDetails).filter(
        EventLogDetails.event_id == event_logger.event_id
    ).one()
    assert event.source == 'test'
    assert event.event_type == 'etl_csfloat_test_connection'
    assert event.start_time is not None
    assert event.status == 'Queued'  # only the consumer sets Running/Completed
    assert event.datasource_id == 1

    jobs = db_session.query(JobLogDetails).filter(
        JobLogDetails.event_id == event_logger.event_id
    ).all()
    assert len(jobs) == 1
    assert jobs[0].stage == 'extract'
    assert list(result["stages"]) == ['extract']
    assert jobs[0].record_count > 0
    assert jobs[0].status == 'Completed'
    assert jobs[0].end_time is not None
    assert jobs[0].datasource_id == 1
