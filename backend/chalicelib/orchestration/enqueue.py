"""
Producer side of the queue: creates the event and manager rows and sends
one SQS message per manager, either on a schedule (``SCHEDULES``, one
EventBridge rule each) or on demand (``POST /events/sync``).

Message format (one per manager)::

    {"event_id": ..., "manager_id": ..., "manager_name": ...,
     "jobs": [job names, in order], "params": {...}}

The job list travels in the message, so a manager runs the jobs its event
dispatched even if MANAGERS changes before the message is consumed.
"""
import json
import logging

import boto3

from chalicelib.orchestration import run_logger
from chalicelib.orchestration.definitions import JOB_DEFINITIONS, MANAGERS, SCHEDULES
from chalicelib.utils.config import get_enabled_schedules, get_sqs_queue_url

logger = logging.getLogger('chalice')

# Default queue configuration
QUEUE_URL = get_sqs_queue_url()

sqs = boto3.client('sqs')

MANUAL_MANAGER_PREFIX = 'manual_'


def register_schedules(app, enabled: tuple[str, ...] | None = None) -> dict:
    """
    Registers one EventBridge-scheduled Lambda per enabled schedule, named
    ``scheduler_<schedule>``. ``chalice deploy`` creates the rules (and
    removes those of schedules no longer registered).

    Args:
        app: The Chalice app.
        enabled: SCHEDULES keys to register. Defaults to this stage's
            ``ENABLED_SCHEDULES`` (``.chalice/config.json``; Chalice applies
            a stage's environment variables when it loads the app to deploy).

    Raises:
        ValueError: If an enabled name is not in SCHEDULES.

    Returns:
        dict: ``{'scheduler_<schedule>': handler}``. app.py must expose each
        handler as a module-level name: Chalice's Lambda handler string is
        ``app.<function name>``.
    """
    if enabled is None:
        enabled = get_enabled_schedules()
    unknown = [name for name in enabled if name not in SCHEDULES]
    if unknown:
        raise ValueError(f"ENABLED_SCHEDULES names unknown schedules: {unknown}")
    return {
        f'scheduler_{schedule_name}': _register_schedule(app, schedule_name, SCHEDULES[schedule_name].cron)
        for schedule_name in enabled
    }


def _register_schedule(app, schedule_name: str, cron: str):
    def scheduler(event):
        event_id = dispatch_schedule(schedule_name, eventbridge_id=event.event_id)
        return {'status': 'dispatched' if event_id else 'duplicate', 'schedule': schedule_name, 'event_id': event_id}

    scheduler.__name__ = f'scheduler_{schedule_name}'
    return app.schedule(cron, name=f'scheduler_{schedule_name}')(scheduler)


def dispatch_schedule(schedule_name: str, eventbridge_id: str | None = None,
                      source: str = 'scheduled') -> str | None:
    """
    Dispatches a schedule's managers as one event.

    Args:
        schedule_name: A SCHEDULES key.
        eventbridge_id: The EventBridge event ID, used as the event ID so a
            duplicate delivery of the same trigger dispatches nothing.
            None (a manual run of the schedule) generates one.
        source: 'scheduled' from EventBridge, 'manual' otherwise.

    Returns:
        str | None: The event ID, or None for a duplicate trigger.
    """
    if schedule_name not in SCHEDULES:
        raise KeyError(f"Unknown schedule: {schedule_name}")
    managers = [(name, list(MANAGERS[name])) for name in SCHEDULES[schedule_name].managers]
    return _dispatch(managers, source=source, event_name=schedule_name, event_id=eventbridge_id)


def dispatch_manager(manager_name: str) -> str:
    """Dispatches one manager now, as a manual event. Returns the event ID."""
    if manager_name not in MANAGERS:
        raise KeyError(f"Unknown manager: {manager_name}")
    return _dispatch([(manager_name, list(MANAGERS[manager_name]))], source='manual', event_name=manager_name)


def dispatch_job(job_name: str, params: dict | None = None) -> str:
    """
    Dispatches one job now, with params, as a manual event: a one-job
    manager named ``manual_<job>``. Returns the event ID.
    """
    if job_name not in JOB_DEFINITIONS:
        raise KeyError(f"Unknown job: {job_name}")
    manager_name = f'{MANUAL_MANAGER_PREFIX}{job_name}'
    return _dispatch([(manager_name, [job_name])], source='manual', event_name=manager_name, params=params)


def _dispatch(managers: list[tuple[str, list[str]]], source: str, event_name: str,
              event_id: str | None = None, params: dict | None = None) -> str | None:
    """
    Creates the event and every manager row (Queued), then sends one
    message per manager. A send failure marks every manager not yet run
    Failed (that is where the failure is recorded) and re-raises.
    """
    created_id = run_logger.create_event(source=source, event_name=event_name, event_id=event_id)
    if created_id is None:
        logger.warning(f"Duplicate trigger for '{event_name}' (event {event_id}); nothing dispatched")
        return None
    event_id = created_id
    queued = [
        (run_logger.create_manager(event_id, manager_name, position), manager_name, jobs)
        for position, (manager_name, jobs) in enumerate(managers)
    ]
    try:
        for manager_id, manager_name, jobs in queued:
            send_to_queue({
                'event_id': event_id,
                'manager_id': manager_id,
                'manager_name': manager_name,
                'jobs': jobs,
                'params': params or {},
            })
    except Exception as e:
        for manager_id, _, _ in queued:
            try:
                run_logger.finish_manager(manager_id, success=False, error_message=f"dispatch failed: {e}")
            except RuntimeError:
                pass  # already sent and finished by the consumer
        raise
    logger.info(f"Dispatched event {event_id} ({source}): {[name for _, name, _ in queued]}")
    return event_id


def send_to_queue(message_body, queue_url=None):
    """Sends a message to an SQS queue."""
    url = queue_url or QUEUE_URL
    if not url:
        raise ValueError("SQS_QUEUE_URL is not set.")

    sqs.send_message(
        QueueUrl=url,
        MessageBody=json.dumps(message_body)
    )
