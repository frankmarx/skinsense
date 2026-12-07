from chalicelib.orchestration.sqs_registry import EVENT_REGISTRY
from chalicelib.orchestration.logging import EventLogger
from chalicelib.models import (
    JobLogDetails,
    EventLogDetails,
)

def test_event_cs_float_test_connection(db_session):
    """
    Tests the cs_float_test_connection event against the live CSFloat API:
    event creation, job logging, and a real connection check.
    Requires CSFLOAT_API_KEY to be set in the environment.
    """
    handler = EVENT_REGISTRY['cs_float_test_connection']
    event_logger = EventLogger(event_type='cs_float_test_connection', source='test')
    event_logger.create_event()

    result = handler(event_logger)

    assert result["status"] == "success"

    event = db_session.query(EventLogDetails).filter(
        EventLogDetails.event_id == event_logger.event_id
    ).one()
    assert event.source == 'test'
    assert event.event_type == 'cs_float_test_connection'
    assert event.start_time is not None
    assert event.status == 'Queued'  # only the consumer sets Running/Completed
    assert event.datasource_id == 1

    jobs = db_session.query(JobLogDetails).filter(
        JobLogDetails.event_id == event_logger.event_id
    ).all()
    assert len(jobs) == 1
    assert jobs[0].action == 'Testing CSFloat Connection'
    assert jobs[0].stage == 'check'
    assert jobs[0].status == 'Completed'
    assert jobs[0].end_time is not None
    assert jobs[0].datasource_id == 1
