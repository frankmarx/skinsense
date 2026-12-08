"""
Producer side of the event queue: creates event rows and sends SQS messages,
either on a schedule (``SCHEDULE_GROUPS``) or on demand
(``POST /events/sync``).
"""
import json

import boto3

from chalicelib.orchestration.event_definitions import SCHEDULE_GROUPS
from chalicelib.orchestration.event_logger import EventLogger
from chalicelib.utils.config import get_sqs_queue_url

# Default queue configuration
QUEUE_URL = get_sqs_queue_url()

sqs = boto3.client('sqs')


def register_events(app):
    # Scheduled Orchestrators
    # @app.schedule('rate(12 hours)')
    # def master_scheduler_twice_daily(event):
    #     """
    #     AWS EventBridge trigger that runs every 12 hours.
    #     """
    #     trigger_events('twice_daily')
    #     return {'status': 'orchestrated', 'group': 'twice_daily'}
    # @app.schedule('rate(24 hours)')

    def master_scheduler_once_daily(event):
        """
        AWS EventBridge trigger that runs every 24 hours.
        """
        trigger_events('once_daily')
        return {'status': 'orchestrated', 'group': 'once_daily'}


def trigger_events(group_name):
    for event_type in SCHEDULE_GROUPS.get(group_name, []):
        enqueue_event(event_type, source='scheduled')


def enqueue_event(event_type, source, params=None):
    """
    Creates the event row (status 'Queued', datasource_id from the event's
    EVENT_DEFINITIONS entry) and sends one SQS message for it.
    """
    event_logger = EventLogger(event_type=event_type, source=source)
    event_logger.create_event()
    send_to_queue({
        'event_type': event_type,
        'event_id': event_logger.event_id,
        'source': source,
        'params': params or {}
    })
    return event_logger.event_id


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
