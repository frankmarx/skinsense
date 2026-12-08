"""
Shared helpers for driving events through the real SQS consumer flow.

Tests use these to mirror production: ``enqueue_test_event`` creates the
event row (status 'Queued') without sending a real SQS message, and
``consume_test_event`` feeds the matching message to
``sqs_consumer_logic``, which runs the pipeline and closes the event out
with a final status.
"""
import json
from unittest.mock import patch

from chalicelib.orchestration.enqueue import enqueue_event
from chalicelib.orchestration.sqs_consumption import sqs_consumer_logic


class FakeSqsRecord:
    """Minimal stand-in for a Chalice SQS record: just a JSON body."""

    def __init__(self, body: str):
        self.body = body


def enqueue_test_event(event_type: str, params: dict | None = None) -> str:
    """
    Enqueues an event for testing without touching real SQS.

    Creates the event_log_details row via the real enqueue path (status
    'Queued', datasource_id from EVENT_DEFINITIONS) with send_to_queue patched out.

    Returns:
        str: The new event's ID.
    """
    with patch('chalicelib.orchestration.enqueue.send_to_queue'):
        return enqueue_event(event_type, source='test', params=params)


def consume_test_event(event_id: str, event_type: str, params: dict | None = None) -> None:
    """
    Runs one event through sqs_consumer_logic with a fake SQS message.

    The consumer looks up the event definition, marks the event 'Running', runs it,
    and finishes it as 'Completed' or 'Failed' — never re-raising to SQS.
    """
    records = [FakeSqsRecord(json.dumps({
        'event_type': event_type,
        'event_id': str(event_id),
        'source': 'test',
        'params': params or {},
    }))]
    sqs_consumer_logic(records)
