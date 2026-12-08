"""
Consumer side of the queue: the ``sqs-consumer`` Lambda's logic.

Each SQS message is one manager run (see chalicelib.orchestration.enqueue
for the format). The consumer claims the manager row, runs its jobs in
order, finishes the manager, and closes the event once its last manager
is done. The Lambda has reserved concurrency 1, so managers never run in
parallel.

Failures are recorded, never re-raised to SQS: the queue has no automatic
retry or dead-letter queue, and re-delivery would re-run a partially
completed manager. A redelivered manager that is already Running means the
previous attempt's Lambda ended mid-run; it is marked Failed
('interrupted') and not re-run. Re-runs are manual (POST /events/sync).
"""
import json
import logging
import time

from chalicelib.orchestration import run_logger
from chalicelib.orchestration.runner import run_manager

logger = logging.getLogger('chalice')


def sqs_consumer_logic(event):
    for record in event:
        message = json.loads(record.body)
        consume_manager_message(message)


def consume_manager_message(message: dict) -> dict | None:
    """
    Runs one manager message. Returns run_manager's result, or None when
    the manager was skipped (missing, already finished, or interrupted).
    """
    manager_id = message.get('manager_id')
    manager_name = message.get('manager_name')
    outcome, event_id = run_logger.claim_manager(manager_id)

    if outcome == 'missing':
        logger.error(f"Dropping message for unknown manager {manager_id} ({manager_name})")
        return None
    if outcome == 'finished':
        logger.warning(f"Skipping already-finished manager {manager_id} ({manager_name})")
        return None
    if outcome == 'interrupted':
        logger.error(f"Manager {manager_id} ({manager_name}) was interrupted on a previous delivery; marked Failed")
        run_logger.finish_event_if_done(event_id)
        return None

    started_at = time.monotonic()
    logger.info(f"Running manager {manager_name} (manager {manager_id}, event {event_id})")
    try:
        result = run_manager(manager_id, manager_name, message.get('jobs') or [], message.get('params') or {})
    except Exception as e:
        # run_manager records job failures itself; this only catches a
        # failure of the logging around them.
        logger.error(f"Manager {manager_id} ({manager_name}) failed: {e}")
        try:
            run_logger.finish_manager(manager_id, success=False, error_message=e)
        except RuntimeError as finish_error:
            logger.error(f"Could not mark manager {manager_id} as Failed: {finish_error}")
        result = {'status': 'Failed', 'manager': manager_name, 'jobs': {}}
    run_logger.finish_event_if_done(event_id)
    logger.info(f"Manager {manager_id} ({manager_name}) finished in {time.monotonic() - started_at:.2f}s")
    return result
