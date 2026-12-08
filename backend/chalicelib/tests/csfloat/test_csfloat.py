from chalicelib.models import (
    EventLogDetails,
    JobLogDetails,
    ManagerLogDetails,
)
from chalicelib.tests.pipeline_test_utils import run_test_job


def test_job_csfloat_test_connection(db_session):
    """
    Tests the csfloat_test_connection job against the live CSFloat API:
    a manual event with one 'manual_csfloat_test_connection' manager, one
    job, and one extract operation with a real connection check.
    Requires CSFLOAT_API_KEY to be set in the environment.
    """
    result, ops = run_test_job('csfloat_test_connection')

    assert result["status"] == "success", result["error_message"]

    event = db_session.query(EventLogDetails).filter(
        EventLogDetails.event_id == result["event_id"]
    ).one()
    assert event.source == 'manual'
    assert event.schedule_name is None
    assert event.status == 'Completed'
    assert event.end_time is not None

    manager = db_session.query(ManagerLogDetails).filter(
        ManagerLogDetails.manager_id == result["manager_id"]
    ).one()
    assert manager.manager_name == 'manual_csfloat_test_connection'
    assert manager.status == 'Completed'

    job = db_session.query(JobLogDetails).filter(JobLogDetails.job_id == result["job_id"]).one()
    assert job.job_name == 'csfloat_test_connection'
    assert job.datasource_id == 1
    assert job.status == 'Completed'

    assert [op.stage for op in ops] == ['extract']
    assert list(result["stages"]) == ['extract']
    assert ops[0].record_count > 0
    assert ops[0].status == 'Completed'
    assert ops[0].end_time is not None
    assert ops[0].datasource_id == 1
