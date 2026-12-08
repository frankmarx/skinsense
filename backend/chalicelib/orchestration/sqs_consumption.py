"""
Consumer side of the event queue: the ``sqs-consumer`` Lambda's logic.

Each SQS message names an event type and an existing event row; the
consumer looks up the event's ``EventDefinition`` and runs it, finishing the
event row exactly once.
"""
import json
import logging
import time

from chalicelib.orchestration.event_definitions import EVENT_DEFINITIONS
from chalicelib.orchestration.event_logger import EventLogger
from chalicelib.orchestration.runner import run_etl_event

logger = logging.getLogger('chalice')


def _fail_event_row(event_id, error_message):
    """
    Marks an existing event row Failed when the consumer cannot run it
    (e.g. no definition for its event type). Events with no row at all
    (unknown event_id) are only logged.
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

        definition = EVENT_DEFINITIONS.get(event_type)

        if not definition:
            logger.error(f"No event definition found for event type: {event_type}")
            _fail_event_row(event_id, f"No event definition for event type '{event_type}'")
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
            run_etl_event(event_logger, definition, **params)
            event_logger.finish_event(success=True)
        except Exception as e:
            # Deliberately NOT re-raised to SQS: the queue has no automatic
            # retry or dead-letter queue, and re-delivery would re-run a
            # partially completed event. Instead the failure is recorded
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
