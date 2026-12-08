"""
Shared helpers for driving runs through the real dispatch + SQS consumer
flow, without touching real SQS.

``dispatch_for_test`` runs the real dispatch path (event and manager rows,
one message per manager) with ``send_to_queue`` patched to capture the
messages; ``consume_for_test`` feeds them to ``sqs_consumer_logic``, which
runs each manager and closes the event out. ``run_test_job`` does both for
one job and returns its operations, the usual way ETL tests run a feed.
"""
import json
from unittest.mock import patch

from chalicelib.db import SessionLocal
from chalicelib.models import JobLogDetails, ManagerLogDetails, OperationLogDetails
from chalicelib.orchestration.enqueue import dispatch_job, dispatch_manager, dispatch_schedule
from chalicelib.orchestration.sqs_consumption import sqs_consumer_logic


class FakeSqsRecord:
    """Minimal stand-in for a Chalice SQS record: just a JSON body."""

    def __init__(self, body: str):
        self.body = body


def dispatch_for_test(kind: str, name: str, params: dict | None = None,
                      eventbridge_id: str | None = None) -> tuple[str | None, list[dict]]:
    """
    Dispatches a 'schedule', 'manager' or 'job' with SQS patched out.

    Returns:
        tuple[str | None, list[dict]]: The event ID (None for a duplicate
        schedule trigger) and the messages that would have been sent.
    """
    messages: list[dict] = []
    with patch('chalicelib.orchestration.enqueue.send_to_queue', side_effect=messages.append):
        if kind == 'schedule':
            event_id = dispatch_schedule(name, eventbridge_id=eventbridge_id)
        elif kind == 'manager':
            event_id = dispatch_manager(name)
        elif kind == 'job':
            event_id = dispatch_job(name, params=params)
        else:
            raise ValueError(f"Unknown kind {kind!r}")
    return event_id, messages


def consume_for_test(messages: list[dict]) -> None:
    """Feeds messages to sqs_consumer_logic, one record each, in order."""
    for message in messages:
        sqs_consumer_logic([FakeSqsRecord(json.dumps(message))])


def run_test_job(job_name: str, **params) -> tuple[dict, list[OperationLogDetails]]:
    """
    Runs one job end to end (manual dispatch -> consumer) and returns its
    result and operations.

    Returns:
        tuple[dict, list[OperationLogDetails]]: ``result`` with
        ``status`` ('success' or 'failed'), ``stages`` (stage -> record
        count for every completed operation), the job row's
        ``error_message``, and ``event_id``/``manager_id``/``job_id``; and
        the job's operation rows in run order.
    """
    event_id, messages = dispatch_for_test('job', job_name, params=params or None)
    consume_for_test(messages)
    with SessionLocal() as db:
        manager = db.query(ManagerLogDetails).filter(ManagerLogDetails.event_id == event_id).one()
        job = db.query(JobLogDetails).filter(JobLogDetails.manager_id == manager.manager_id).one()
        operations = db.query(OperationLogDetails).filter(
            OperationLogDetails.job_id == job.job_id
        ).order_by(OperationLogDetails.start_time, OperationLogDetails.id).all()
        db.expunge_all()
    result = {
        'status': 'success' if job.status == 'Completed' else 'failed',
        'job_name': job_name,
        'stages': {op.stage: op.record_count for op in operations if op.status == 'Completed'},
        'error_message': job.error_message,
        'event_id': event_id,
        'manager_id': str(manager.manager_id),
        'job_id': str(job.job_id),
    }
    return result, operations
