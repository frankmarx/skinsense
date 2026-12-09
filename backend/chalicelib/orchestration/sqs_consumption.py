"""
Consumer side of the queue: the ``sqs-consumer`` Lambda's logic.

Each SQS message is one manager run (see chalicelib.orchestration.enqueue
for the format). The consumer claims the manager row, runs its jobs in
order, and finishes the manager. The Lambda has reserved concurrency 1,
so managers never run in parallel.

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
    # Chalice's SQSEvent carries the Lambda context; tests pass a plain list.
    lambda_context = getattr(event, 'context', None)
    for record in event:
        message = json.loads(record.body)
        consume_manager_message(message, lambda_context)


def consume_manager_message(message: dict, lambda_context=None) -> dict | None:
    """
    Runs one manager message. Returns run_manager's result, or None when
    the manager was skipped (missing, already finished, or interrupted).

    ``lambda_context`` (the consumer's Lambda context, if any) gives the
    CloudWatch log group, stream and request ID stored on the manager, so
    the health page can link to this invocation's logs.
    """
    manager_id = message.get('manager_id')
    manager_name = message.get('manager_name')
    outcome = run_logger.claim_manager(
        manager_id,
        log_group=getattr(lambda_context, 'log_group_name', None),
        log_stream=getattr(lambda_context, 'log_stream_name', None),
        lambda_request_id=getattr(lambda_context, 'aws_request_id', None),
    )

    if outcome == 'missing':
        logger.error(f"Dropping message for unknown manager {manager_id} ({manager_name})")
        return None
    if outcome == 'finished':
        logger.warning(f"Skipping already-finished manager {manager_id} ({manager_name})")
        return None
    if outcome == 'interrupted':
        logger.error(f"Manager {manager_id} ({manager_name}) was interrupted on a previous delivery; marked Failed")
        return None

    started_at = time.monotonic()
    logger.info(f"Running manager {manager_name} (manager {manager_id}, event {message.get('event_id')})")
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
    logger.info(f"Manager {manager_id} ({manager_name}) finished in {time.monotonic() - started_at:.2f}s")
    return result
