import boto3
import json
import logging
import time
from functools import partial
from chalicelib.utils.config import get_sqs_queue_url
from chalicelib.orchestration.pipeline_registry import (
    PIPELINES,
    run_check_event,
    run_feed_event,
)
from chalicelib.orchestration.logging import EventLogger

logger = logging.getLogger('chalice')


def _make_handler(definition):
    """
    Binds a PipelineDefinition to its generic runner.

    The returned handler has the classic handler signature
    ``handler(event_logger, **params)`` used by the SQS consumer and
    ``POST /events/sync``.
    """
    runner = run_feed_event if definition.kind == 'feed' else run_check_event
    return partial(runner, definition=definition)


# Event Registry for the SQS Consumer: derived from PIPELINES so the
# pipeline registry stays the single source of truth. Keyed by event_type.
EVENT_REGISTRY = {d.event_type: _make_handler(d) for d in PIPELINES.values()}

# Default queue configuration
QUEUE_URL = get_sqs_queue_url()

sqs = boto3.client('sqs')


def _fail_event_row(event_id, error_message):
    """
    Marks an existing event row Failed when the consumer cannot run it
    (e.g. no handler registered for its event type). Events with no row at
    all (unknown event_id) are only logged.
    """
    try:
        event_logger = EventLogger(event_id=event_id)
        event_logger.finish_event(success=False, error_message=error_message)
    except (ValueError, RuntimeError) as e:
        logger.error(f"Could not mark event {event_id} as Failed: {e}")


def sqs_consumer_logic(event):
    for record in event:
        message = json.loads(record.body)
        event_type = message.get('event_type')
        event_id = message.get('event_id')
        source = message.get('source', 'scheduled')
        params = message.get('params') or {}

        handler = EVENT_REGISTRY.get(event_type)

        if not handler:
            logger.error(f"No handler found for event type: {event_type}")
            _fail_event_row(event_id, f"No handler registered for event type '{event_type}'")
            continue

        try:
            event_logger = EventLogger(event_id=event_id)
        except ValueError as e:
            # No event_log_details row exists for this ID: nothing to mark
            # Failed, so the message is dropped after logging.
            logger.error(f"Dropping event {event_id} ({event_type}): {e}")
            continue

        started_at = time.monotonic()
        try:
            event_logger.start_event()
        except RuntimeError as e:
            # Already finished — e.g. an SQS redelivery of an event that ran
            # to completion. Skip it; manual retries enqueue a new event.
            logger.warning(f"Skipping already-finished event {event_id} ({event_type}): {e}")
            continue

        logger.info(f"Executing event: {event_type} ({source}, event_id: {event_id})")

        try:
            handler(event_logger, **params)
            event_logger.finish_event(success=True)
        except Exception as e:
            # Deliberately NOT re-raised to SQS: the queue has no automatic
            # retry or dead-letter queue, and re-delivery would re-run a
            # partially completed pipeline. Instead the failure is recorded
            # on the event (status 'Failed' + error_message) and retries are
            # manual: POST /events/sync enqueues a fresh event. See
            # docs/pipeline.md.
            logger.error(f"Event {event_id} ({event_type}) failed: {e}")
            try:
                event_logger.finish_event(success=False, error_message=e)
            except RuntimeError as finish_error:
                logger.error(
                    f"Could not mark event {event_id} as Failed: {finish_error}"
                )

        duration = time.monotonic() - started_at
        logger.info(f"Event {event_id} ({event_type}) finished in {duration:.2f}s")


def register_sqs_queue(app):
    # Registration now handled in app.py
    pass

def send_to_queue(message_body, queue_url=None):

    """Sends a message to an SQS queue."""
    url = queue_url or QUEUE_URL
    print(f"DEBUG: SQS QueueUrl being used: {url}")
    if not url:
        raise ValueError("SQS_QUEUE_URL is not set.")
        
    sqs.send_message(
        QueueUrl=url,
        MessageBody=json.dumps(message_body)
    )
