"""
Tests for the admin routes' handlers: POST /events/sync dispatch and
validation, and GET /logs nesting. SQS is patched out; the database is
the local test Postgres (make test-local).
"""
import datetime
import json
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from chalicelib.routes.admin import get_logs_handler, trigger_sync_handler

ADMIN_CONTEXT = {'authorizer': {'claims': {'cognito:groups': 'admin'}}}


def _app(body=None):
    raw = json.dumps(body).encode() if body is not None else b''
    request = SimpleNamespace(raw_body=raw, json_body=body, context=ADMIN_CONTEXT)
    return SimpleNamespace(current_request=request)


def _sync(body):
    messages = []
    with patch('chalicelib.orchestration.enqueue.send_to_queue', side_effect=messages.append):
        response = trigger_sync_handler(_app(body))
    return response, messages


def test_sync_manager_queues_one_message_with_its_jobs(db_session):
    response, messages = _sync({'manager': 'load_skinport'})

    assert response.status_code == 202
    assert response.body['manager'] == 'load_skinport'
    assert [(m['manager_name'], m['jobs']) for m in messages] == [
        ('load_skinport', ['skinport_item_master', 'skinport_item_listings']),
    ]
    assert messages[0]['event_id'] == response.body['event_id']


def test_sync_job_with_params_queues_a_manual_manager(db_session):
    response, messages = _sync({
        'job': 'csfloat_item_listing_details',
        'params': {'market_hash_names': ['AK-47 | Redline (Field-Tested)'] * 2},
    })

    assert response.status_code == 202
    assert [(m['manager_name'], m['jobs'], m['params']) for m in messages] == [
        ('manual_csfloat_item_listing_details', ['csfloat_item_listing_details'],
         {'market_hash_names': ['AK-47 | Redline (Field-Tested)']}),  # deduplicated
    ]


def test_sync_schedule_queues_every_manager(db_session):
    from chalicelib.orchestration.definitions import SCHEDULES

    response, messages = _sync({'schedule': 'once_daily'})

    assert response.status_code == 202
    assert [m['manager_name'] for m in messages] == list(SCHEDULES['once_daily'].managers)


@pytest.mark.parametrize('body, message', [
    ({}, 'exactly one of schedule, manager or job'),
    ({'manager': 'load_skinport', 'job': 'csfloat_test_connection'}, 'exactly one'),
    ({'manager': 'load_nothing'}, 'Unknown manager: load_nothing'),
    ({'job': 'etl_csfloat_item_listings'}, 'Unknown job: etl_csfloat_item_listings'),
    ({'manager': 'load_skinport', 'params': {'market_hash_names': ['x']}}, 'only accepted with a job'),
    ({'job': 'csfloat_item_listing_details', 'params': {'bogus': 1}}, 'Unknown params: bogus'),
    ({'job': 'csfloat_item_listing_details', 'params': {'market_hash_names': []}}, 'at least one item'),
])
def test_sync_rejects_bad_bodies_without_dispatching(db_session, body, message):
    response, messages = _sync(body)

    assert response.status_code == 400
    assert message in response.body['message']
    assert messages == []


def test_sync_requires_the_admin_group():
    app = _app({'manager': 'load_skinport'})
    app.current_request.context = {'authorizer': {'claims': {'cognito:groups': 'viewers'}}}
    with patch('chalicelib.orchestration.enqueue.send_to_queue') as send:
        response = trigger_sync_handler(app)
    assert response.status_code == 403
    send.assert_not_called()


@pytest.fixture
def denver_machine(monkeypatch):
    """Runs the test as if on a machine whose local time is not UTC."""
    monkeypatch.setenv('TZ', 'America/Denver')
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_logs_times_are_utc_with_an_offset(db_session, denver_machine):
    from chalicelib.tests.pipeline_test_utils import consume_for_test

    before = datetime.datetime.now(datetime.timezone.utc)
    response, messages = _sync({'job': 'csfloat_test_connection'})
    with patch('chalicelib.etl.csfloat.item_listings.get_item_listings', return_value=[{'market_hash_name': 'a'}]):
        consume_for_test(messages)
    after = datetime.datetime.now(datetime.timezone.utc)

    body = get_logs_handler(_app()).body
    event = next(e for e in body['events'] if e['event_id'] == response.body['event_id'])
    [manager] = event['managers']
    [job] = manager['jobs']
    [operation] = job['operations']
    times = [event['event_time'], event['end_time']]
    times += [row[key] for row in (manager, job, operation) for key in ('start_time', 'end_time')]
    for value in times:
        parsed = datetime.datetime.fromisoformat(value)
        assert parsed.utcoffset() == datetime.timedelta(0)
        assert before <= parsed <= after


def test_logs_nest_managers_jobs_and_operations(db_session):
    from chalicelib.tests.pipeline_test_utils import consume_for_test

    response, messages = _sync({'job': 'csfloat_test_connection'})
    with patch('chalicelib.etl.csfloat.item_listings.get_item_listings', return_value=[{'market_hash_name': 'a'}]):
        consume_for_test(messages)

    body = get_logs_handler(_app()).body
    event = next(e for e in body['events'] if e['event_id'] == response.body['event_id'])
    assert event['status'] == 'Completed'  # derived from its manager
    assert event['end_time'] is not None
    assert (event['source'], event['event_name']) == ('manual', 'manual_csfloat_test_connection')
    [manager] = event['managers']
    assert manager['manager_name'] == 'manual_csfloat_test_connection'
    [job] = manager['jobs']
    assert (job['job_name'], job['status']) == ('csfloat_test_connection', 'Completed')
    assert [(op['stage'], op['status'], op['record_count']) for op in job['operations']] == [
        ('extract', 'Completed', 1),
    ]
